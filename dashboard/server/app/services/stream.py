"""Live phone streams. One scrcpy server runs on a phone while someone watches it; its H.264
packets fan out to every browser tab watching, and each tab's touches, keys and text go back to it.

    browser tab <-- Viewer queue <-- Session <-- adb forward <-- scrcpy server on the phone
    browser tab --> Viewer.send  --> Session --> control socket --> scrcpy server

A phone can have a `wall` session (small, 10 fps, many phones at once) and a `focus` session (large,
60 fps, a few at once); the two never share a stream. The wire format to the browser is documented at
the top of the plan: binary frames `kind u8 | pts_us u64 | data` (0 config, 1 key, 2 delta), a binary
`3 | width u32 | height u32` session packet, and JSON events (hello, status, closed, pong, sync).

Nothing here may block on a slow browser: a viewer's queue is bounded, and when it fills the viewer
drops frames and waits for the next key frame. Loop-bound objects (the start semaphore, the session
table) are rebuilt for each event loop, because tests and the web server both make new loops.
"""
from __future__ import annotations

import asyncio
import collections
import hashlib
import itertools
import logging
import math
import re
import secrets
import signal
import struct
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ..config import program, settings
from . import adb, gestures, phones, procs
from . import scrcpy_proto as proto

log = logging.getLogger("pf.stream")


@dataclass(frozen=True)
class Profile:
    max_size: int      # longest side of the picture, in pixels
    max_fps: int
    bit_rate: int      # bits per second
    control: bool      # open a control socket, so input can be sent
    iframe_s: int      # seconds between key frames: short, so a late joiner never waits long


PROFILES = {
    "wall": Profile(360, 10, 700_000, True, 1),
    "focus": Profile(1280, 60, 8_000_000, True, 2),
}
IDLE_STOP_SECONDS = 5.0        # the last viewer left: stop the phone's server after this long
RECOVER_SECONDS = 120.0        # a phone that dropped out gets this long to come back
RECOVER_POLL_SECONDS = 2.0
MAX_CONCURRENT_STARTS = 6      # servers being started at once; opening a big wall must not stampede adb (the rest queue)
VIEWER_QUEUE = 120             # items a viewer may fall behind before it drops frames
GOP_MAX = 1200                 # frames cached for late joiners, as a ceiling for encoders that ignore the interval
CONNECT_TRIES = 50             # connecting to the forwarded port, 100 ms apart
CONNECT_SECONDS = 15.0         # and never longer than this in all
SERVER_VERSION = proto.VERSION
REMOTE_JAR = "/data/local/tmp/scrcpy-server-5.0.1.jar"
PASTE_MAX = 100_000            # characters; scrcpy's own clipboard limit is far larger
SYNC_MAX = 500                 # a sanity ceiling on one request, not a limit on the lab: phones one main screen may follow
SYNC_REPORT_GAP = 0.2          # the sync event goes out at most this often
SYNC_READY_SECONDS = 5.0       # how long a newly started follower may take to send its first picture

K_CONFIG, K_KEY, K_DELTA, K_SESSION = 0, 1, 2, 3
KEYCODE_WAKEUP = 224
INPUT = ("touch", "scroll", "key", "text", "paste", "wake", "gesture")
FINGER_BASE = 10               # a gesture's fingers are numbered from here, clear of the browser's 0 to 9
GESTURE_QUEUE = 4              # gestures that may wait behind the one a phone is playing; more are dropped


class StreamError(Exception):
    """A stream couldn't start or had to end. `reason` is a short code the browser can switch on and
    `detail` is a plain sentence a person can read."""

    def __init__(self, reason: str, detail: str = ""):
        super().__init__(f"{reason}: {detail}" if detail else reason)
        self.reason = reason
        self.detail = detail


# ---------- module state (rebuilt per event loop) ----------

_sessions: dict[tuple[str, str], "Session"] = {}
_tasks: set[asyncio.Task] = set()
_loop: asyncio.AbstractEventLoop | None = None
_starts_sem: asyncio.Semaphore | None = None
_starts_n = 0
_ids = itertools.count(1)


def _guard_loop() -> None:
    """Sessions from a loop that has ended (a test's, or a restarted server's) can't be used again."""
    global _loop
    now = asyncio.get_running_loop()
    if _loop is not now:
        if _loop is not None or _sessions:
            reset()
        _loop = now


def session_cap(profile: str) -> int | None:
    """How many sessions of this kind may run at once. None means no limit (the setting is 0)."""
    s = settings()
    n = s.wall_max if profile == "wall" else s.focus_max
    return n if n > 0 else None


def _starts() -> asyncio.Semaphore:
    global _starts_sem, _starts_n
    if _starts_sem is None or _starts_n != MAX_CONCURRENT_STARTS:
        _starts_sem, _starts_n = asyncio.Semaphore(MAX_CONCURRENT_STARTS), MAX_CONCURRENT_STARTS
    return _starts_sem


def reset() -> None:
    """Forget every session without waiting for anything. For tests, and for a loop that has ended:
    phone-side servers are killed, sockets dropped, and the loop-bound objects thrown away."""
    global _loop, _starts_sem
    for s in list(_sessions.values()):
        s._kill_now()
    _sessions.clear()
    for t in list(_tasks):
        try:
            t.cancel()
        except RuntimeError:
            pass  # its loop is already closed
    _tasks.clear()
    _loop, _starts_sem = None, None


def _frame(kind: int, pts_us: int, data: bytes) -> bytes:
    return struct.pack(">BQ", kind, pts_us) + data


def _frac(v) -> float:
    f = float(v)
    if not math.isfinite(f):
        raise ValueError("not a number")
    return min(1.0, max(0.0, f))


def _label(p: dict | None, serial: str) -> str:
    return (p and p.get("label")) or serial


async def _require_pinned_jar(path: Path) -> None:
    """The phone runs whatever file is pushed to it, so push only the file this dashboard is pinned to. The
    installer checked it when it saved it; this checks it again at the moment it is about to be used. (It is
    a check on the file as it is now, not a lock: someone who can write to the state folder is already
    inside the dashboard's own trust boundary.)"""
    try:
        digest = await asyncio.to_thread(lambda: hashlib.sha256(path.read_bytes()).hexdigest())
    except OSError:
        raise StreamError("jar-missing", "The scrcpy server file isn't installed on this computer. "
                                         "Run the PhoneBotFarm installer again.") from None
    if digest != proto.JAR_SHA256:
        raise StreamError("version", f"The scrcpy server file on this computer isn't the one this dashboard "
                                     f"needs (version {proto.VERSION}). Run the PhoneBotFarm installer again.")


SILENT_DEATHS = ("Aborted", "Segmentation fault", "Bus error", "Illegal instruction", "Killed", "Terminated")
CRASH_LOG_LINES = 5            # the newest few lines about the crash are kept
CRASH_LOG_LINE_CHARS = 120
_LOG_LINE = re.compile(r"^([A-Z])/(\S+?)\s*\(\s*\d+\)\s*:\s*(.*)$")        # `adb logcat -v brief`: F/libc    (1234): text
_ABOUT_THE_CRASH = re.compile(r"app_process|scrcpy|genymobile|AndroidRuntime|libc|DEBUG|crash_dump|\bart\b|dex|"
                              r"MediaCodec|OMX|Codec|Exynos|abort|SIGABRT|Fatal signal", re.I)
_SAYS_WHY = re.compile(r"error|exception|does not match|failed|denied|refused", re.I)   # output that already holds a reason
_ADDRESS = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b|\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", re.I)


def _redact(text: str, serial: str) -> str:
    """This text ends up in a log and in a report people paste around: no serial number, no address."""
    return _ADDRESS.sub("<address>", text.replace(serial, "<phone>"))


async def _phone_crash_log(serial: str) -> str:
    """The few lines of the phone's log that explain a crash of the server, or "" when it can't be read."""
    try:
        got = await adb.run("logcat", "-d", "-t", "400", "-v", "brief", serial=serial, timeout=8)
    except Exception:
        return ""
    if got.code != 0:
        return ""
    keep = []
    for raw in got.text.splitlines():
        m = _LOG_LINE.match(raw.strip())
        if not m:
            continue
        level, tag, text = m.groups()
        if "Access denied finding property" in text:    # the adb shell user logs this all the time and it explains nothing
            continue
        if (level in "FEW" and _ABOUT_THE_CRASH.search(f"{tag} {text}")) or re.search(r"scrcpy|genymobile", f"{tag} {text}", re.I):
            keep.append(f"{level}/{tag}: {' '.join(text.split())}"[:CRASH_LOG_LINE_CHARS])
    return " | ".join(keep[-CRASH_LOG_LINES:])


def _as_stream_error(e: Exception) -> StreamError:
    if isinstance(e, StreamError):
        return e
    if isinstance(e, adb.AdbError):
        return StreamError("start-failed", str(e))
    if isinstance(e, asyncio.TimeoutError):
        return StreamError("start-failed", "The phone didn't answer in time.")
    return StreamError("start-failed", f"{type(e).__name__}: {e}")


# ---------- the viewer a browser tab (or sync control) holds ----------

class Viewer:
    def __init__(self, session: "Session", internal: bool):
        self.vid = next(_ids)
        self.session = session
        self.internal = internal          # sync control's hand on a wall session: no frames, may write input
        self._q: collections.deque = collections.deque()
        self._waiter: asyncio.Future | None = None
        self._need_key = False
        self._closed: dict | None = None
        self._gone = False
        self._cbs: list[Callable[[], None]] = []
        self._sync: "Sync | None" = None          # a focus viewer that is steering other phones
        self.allowed: Callable[[], bool] | None = None   # asked before each finger goes down; False leaves this phone out

    # -- what the browser reads --

    async def next(self) -> bytes | dict:
        """The next frame (bytes) or event (dict). After the stream has closed this returns the
        closed event again and again, so a reader never hangs."""
        while True:
            if self._q:
                return self._q.popleft()
            if self._closed is not None:
                return self._closed
            self._waiter = asyncio.get_running_loop().create_future()
            try:
                await self._waiter
            finally:
                self._waiter = None

    def queued(self) -> int:
        return len(self._q)

    def info(self) -> dict:
        s = self.session
        return {"serial": s.serial, "profile": s.profile, "state": "closed" if self._closed else s.state,
                "width": s.width, "height": s.height}

    def on_change(self, cb: Callable[[], None]) -> None:
        """Call `cb` when the session's state or picture size changes."""
        self._cbs.append(cb)

    # -- what the browser writes --

    async def send(self, msg: dict) -> None:
        self.session._input(self, msg)

    def _steer(self, serials) -> None:
        """A focus viewer's list of phones to follow (sync control). An empty list switches it off."""
        if not isinstance(serials, list) or not all(isinstance(x, str) for x in serials):
            raise TypeError("serials must be a list of strings")
        if self._sync is None:
            self._sync = Sync(self)
        self._sync.follow(serials)

    # -- the session's side --

    def _wake(self) -> None:
        w = self._waiter
        if w is not None and not w.done():
            w.set_result(None)

    def _push(self, item: bytes | dict) -> None:
        self._q.append(item)
        self._wake()

    def _drop_frames(self) -> None:
        self._q = collections.deque(i for i in self._q if isinstance(i, dict))

    def _prime(self) -> None:
        """Everything a viewer needs to start decoding now: hello, the picture size, the codec config,
        and the frames since the last key frame."""
        s = self.session
        if self.internal:
            return
        self._push({"t": "hello", "name": s.name, "profile": s.profile})
        if s.state != "running":
            self._push({"t": "status", "state": s.state})
        if s.session_pkt:
            self._push(s.session_pkt)
        if s.cfg:
            self._push(s.cfg)
        for f in s.gop:
            self._push(f)
        if s.state == "running" and not s.gop_ok:
            self._need_key = True     # joined mid-GOP with no cache: wait for the next key frame

    def _offer(self, kind: int, data: bytes) -> None:
        """A packet from the phone. Never waits: a viewer that is behind drops frames instead."""
        if self.internal or self._closed is not None:
            return
        s = self.session
        if kind == K_SESSION:                       # a new picture: whatever was queued is obsolete
            self._drop_frames()
            self._need_key = False
            self._push(data)
            return
        if not self._need_key and len(self._q) >= VIEWER_QUEUE:
            self._drop_frames()
            self._need_key = True
        if self._need_key:
            if kind == K_DELTA:
                return
            if kind == K_KEY:                       # back in step: size, config, then the key frame itself
                for item in (s.session_pkt, s.cfg):
                    if item:
                        self._push(item)
                self._need_key = False
        self._push(data)

    def _close(self, reason: str, detail: str = "") -> None:
        if self._closed is None:
            self._drop_frames()
            self._closed = {"t": "closed", "reason": reason, "detail": detail}
            self._wake()


# ---------- one scrcpy server on one phone ----------

class Session:
    def __init__(self, serial: str, profile: str):
        self.serial, self.profile, self.prof = serial, profile, PROFILES[profile]
        self.scid = f"{secrets.randbits(31):08x}"
        self.state = "starting"                     # starting | waiting | running
        self.width = self.height = 0
        self.name = ""
        self.viewers: list[Viewer] = []
        self.session_pkt: bytes | None = None
        self.cfg: bytes | None = None
        self.gop: list[bytes] = []
        self.gop_ok = False
        self.slots: dict[tuple[int, int], list] = {}   # (viewer id, browser pointer id) -> [phone slot, fx, fy]
        self.first: asyncio.Future = asyncio.get_running_loop().create_future()
        self.first.add_done_callback(lambda f: f.cancelled() or f.exception())   # never "not retrieved"
        self.task: asyncio.Task | None = None
        self.idle: asyncio.Task | None = None
        self.started = self.stopping = self.dead = False
        self.proc = None
        self.vr = self.vw = self.cr = self.cw = None
        self.port = 0
        self.output = ""
        self.out_task: asyncio.Task | None = None
        self.clip_seq = 0
        self.plays: set[asyncio.Task] = set()       # gestures running or waiting their turn
        self._turn: asyncio.Lock | None = None      # one gesture at a time on a phone

    @property
    def key(self) -> tuple[str, str]:
        return (self.serial, self.profile)

    # -- viewers --

    def _add_viewer(self, internal: bool) -> Viewer:
        v = Viewer(self, internal)
        self.viewers.append(v)
        if self.idle:
            self.idle.cancel()
            self.idle = None
        if self.started:
            v._prime()
        return v

    def _release(self, v: Viewer) -> None:
        """Lift every finger this viewer still has down. Positions are fractions, so a phone that
        rotated meanwhile still gets the finger released on its current screen."""
        for key in [k for k in self.slots if k[0] == v.vid]:
            slot, fx, fy = self.slots.pop(key)
            self._send_touch(1, slot, fx, fy)

    def _schedule_idle(self) -> None:
        if self.dead or self.stopping or self.idle:
            return
        self.idle = asyncio.get_running_loop().create_task(self._idle_wait())

    async def _idle_wait(self) -> None:
        try:
            await asyncio.sleep(IDLE_STOP_SECONDS)
        finally:
            if self.idle is asyncio.current_task():
                self.idle = None
        if not self.viewers:
            self.stop()

    def _set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        for v in self.viewers:
            if not v.internal:
                v._push({"t": "status", "state": state})
        self._changed()

    def _changed(self) -> None:
        for v in list(self.viewers):
            for cb in v._cbs:
                try:
                    cb()
                except Exception:
                    log.exception("stream change callback failed")

    def _close_viewers(self, reason: str, detail: str = "") -> None:
        for v in self.viewers:
            v._close(reason, detail)
        self._changed()                             # sync control reports a follower that just ended

    def stop(self, closed: tuple[str, str] | None = None) -> None:
        if closed:
            self._close_viewers(*closed)
        if self.stopping:
            return
        self.stopping = True
        if _sessions.get(self.key) is self:
            del _sessions[self.key]
        if not self.first.done():
            self.first.set_exception(StreamError("start-failed", "The stream was stopped before it started."))
        if self.task and not self.task.done():
            self.task.cancel()
        for t in list(self.plays):
            t.cancel()

    # -- the life of the session --

    async def run(self) -> None:
        try:
            try:
                await self._start_once()
            except Exception as e:
                err = _as_stream_error(e)
                log.warning("stream %s/%s didn't start: %s", self.serial, self.profile, err)
                if _sessions.get(self.key) is self:
                    del _sessions[self.key]
                if not self.first.done():
                    self.first.set_exception(err)
                self._close_viewers(err.reason, err.detail)
                return
            self.state, self.started = "running", True
            for v in self.viewers:
                v._prime()
            if not self.first.done():
                self.first.set_result(None)
            self._changed()
            if not self.viewers:
                self._schedule_idle()
            while True:
                await self._serve()
                if self.stopping or not await self._recover():
                    break
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.exception("stream %s/%s failed", self.serial, self.profile)
            self._close_viewers("device-lost", f"The stream stopped unexpectedly ({type(e).__name__}).")
        finally:
            await self._teardown()

    async def _teardown(self) -> None:
        self.dead = self.stopping = True
        if _sessions.get(self.key) is self:
            del _sessions[self.key]
        if self.idle:
            self.idle.cancel()
        if not self.first.done():
            self.first.set_exception(StreamError("start-failed", "The stream ended before it started."))
        await self._drop_connection()

    async def _serve(self) -> None:
        """Move packets from the phone to the viewers until the connection is lost."""
        parser = proto.PacketParser()

        async def video() -> None:
            while True:
                chunk = await self.vr.read(65536)
                if not chunk:
                    return
                for pkt in parser.feed(chunk):
                    self._on_packet(pkt)

        async def control() -> None:
            while await self.cr.read(4096):
                pass                                # device messages (clipboard acks); we don't use them

        async def never() -> None:
            await asyncio.Event().wait()

        tasks = [asyncio.create_task(video()), asyncio.create_task(control() if self.cr else never()),
                 asyncio.create_task(self.proc.wait())]
        try:
            await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in tasks:
                t.cancel()
            for r in await asyncio.gather(*tasks, return_exceptions=True):
                if isinstance(r, Exception):
                    log.warning("stream %s/%s: %r", self.serial, self.profile, r)

    def _on_packet(self, p: proto.Packet) -> None:
        if p.kind == "session":
            kind = K_SESSION
            self.width, self.height = p.width, p.height
            data = self.session_pkt = struct.pack(">BII", K_SESSION, p.width, p.height)
            self.cfg, self.gop, self.gop_ok = None, [], False
        else:
            kind = {"config": K_CONFIG, "key": K_KEY}.get(p.kind, K_DELTA)
            data = _frame(kind, p.pts_us, p.data)
            if kind == K_CONFIG:
                self.cfg = data
            elif kind == K_KEY:
                self.gop, self.gop_ok = [data], True
            elif self.gop_ok:
                self.gop.append(data)
                if len(self.gop) > GOP_MAX:
                    self.gop, self.gop_ok = [], False
        for v in list(self.viewers):
            v._offer(kind, data)
        if kind == K_SESSION:
            self._changed()

    async def _recover(self) -> bool:
        """The phone went away. Wait for it (up to RECOVER_SECONDS), then start again. False means
        the viewers have been told the stream is over."""
        await self._drop_connection()
        self.slots.clear()                          # the fingers died with the server
        self.width = self.height = 0
        self.session_pkt, self.cfg, self.gop, self.gop_ok = None, None, [], False
        self._set_state("waiting")
        deadline = time.monotonic() + RECOVER_SECONDS
        last: StreamError | None = None
        while not self.stopping:
            if await self._device_back():
                self._set_state("starting")
                try:
                    await self._start_once(recover=True)
                except Exception as e:
                    last = _as_stream_error(e)
                    await self._drop_connection()
                    if last.reason in ("version", "jar-missing"):      # retrying can't fix these
                        self._close_viewers(last.reason, last.detail)
                        return False
                    self._set_state("waiting")
                else:
                    self._set_state("running")
                    return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(RECOVER_POLL_SECONDS, remaining))
        if self.stopping:
            return False
        if last and last.reason == "warm":
            self._close_viewers("warm", last.detail)
        else:
            self._close_viewers("device-lost", f"{self.serial} didn't come back within {RECOVER_SECONDS:.0f} seconds. "
                                                "Check its cable, then open it again.")
        return False

    async def _device_back(self) -> bool:
        try:
            return any(d["serial"] == self.serial and d["state"] == "device" for d in await adb.devices())
        except adb.AdbError:
            return False

    # -- starting and stopping the phone-side server --

    async def _start_once(self, recover: bool = False) -> None:
        if recover:
            phones.invalidate()
            await _admit(self.serial, self.profile)
        try:
            async with _starts():
                await self._do_start()
        except Exception as e:
            await self._drop_connection()
            raise _as_stream_error(e) from e

    async def _do_start(self) -> None:
        s = settings()
        if not s.scrcpy_jar.is_file():
            raise StreamError("jar-missing", "The scrcpy server file isn't installed on this computer. "
                                             "Run the PhoneBotFarm installer again.")
        serial, prof = self.serial, self.prof
        have = await adb.run("shell", "sha256sum", REMOTE_JAR, serial=serial, timeout=10)
        if have.code != 0 or have.text.split()[:1] != [proto.JAR_SHA256]:
            await _require_pinned_jar(s.scrcpy_jar)
            pushed = await adb.run("push", str(s.scrcpy_jar), REMOTE_JAR, serial=serial, timeout=60)
            if pushed.code != 0:
                raise StreamError("start-failed", "Couldn't copy the scrcpy server to the phone: "
                                  + ((pushed.err or pushed.out).decode(errors="replace").strip() or f"adb exited {pushed.code}"))
        out = await adb.check("forward", "tcp:0", f"localabstract:scrcpy_{self.scid}", serial=serial, timeout=10)
        self.port = int(out.strip().splitlines()[-1])
        self.output = ""
        self.proc = await procs.spawn(
            *program(s.adb), "-s", serial, "shell", f"CLASSPATH={REMOTE_JAR}", "app_process", "/",
            "com.genymobile.scrcpy.Server", SERVER_VERSION, f"scid={self.scid}", "log_level=info",
            "tunnel_forward=true", "audio=false", f"control={'true' if prof.control else 'false'}",
            f"video_bit_rate={prof.bit_rate}", f"max_size={prof.max_size}", f"max_fps={prof.max_fps}",
            "clipboard_autosync=false", f"video_codec_options=i-frame-interval={prof.iframe_s}",
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        self.out_task = asyncio.create_task(self._pump_output())
        # Forward mode: connect the video socket (the server answers with one dummy byte), then the
        # control socket, then read the device name and the codec id.
        self.vr, self.vw = await self._connect(read_dummy=True)
        if prof.control:
            self.cr, self.cw = await self._connect(read_dummy=False)
        raw = await asyncio.wait_for(self.vr.readexactly(64 + 4), 15)
        self.name = raw[:64].split(b"\0", 1)[0].decode(errors="replace")
        if struct.unpack(">I", raw[64:])[0] != proto.CODEC_H264:
            raise StreamError("start-failed", "The phone's encoder isn't offering H.264 video.")

    async def _connect(self, read_dummy: bool):
        end = time.monotonic() + CONNECT_SECONDS
        for _ in range(CONNECT_TRIES):
            if self.proc.returncode is not None or time.monotonic() > end:
                break
            try:
                r, w = await asyncio.open_connection("127.0.0.1", self.port)
            except OSError:
                await asyncio.sleep(0.1)
                continue
            if not read_dummy:
                return r, w
            try:                        # adb accepts the connection before the server is up; only a byte proves it is
                await asyncio.wait_for(r.readexactly(1), 2)
                return r, w
            except (asyncio.IncompleteReadError, asyncio.TimeoutError, OSError):
                w.close()
                await asyncio.sleep(0.1)
        raise await self._diagnose()

    async def _diagnose(self) -> StreamError:
        """The server never answered. Its own output usually says why."""
        for waiting in (self.proc.wait(), self.out_task):
            try:
                await asyncio.wait_for(asyncio.shield(waiting), 1.5)
            except Exception:
                pass
        if "does not match the client" in self.output:
            return StreamError("version", f"The scrcpy server file doesn't match what this dashboard needs "
                                          f"(version {proto.VERSION}). Run the PhoneBotFarm installer again.")
        tail = " ".join(self.output.split())[-200:]
        message = "The phone's scrcpy server didn't start" + (f": {tail}" if tail else ".")
        if not tail or tail.endswith(SILENT_DEATHS) or not _SAYS_WHY.search(tail):
            # It died, or hung, and said nothing useful: a crash prints only the shell's one word, and some phones print
            # their device line and then go quiet. The phone's own log has the reason.
            crash = await _phone_crash_log(self.serial)
            if crash:
                message = f"{message.rstrip('.')}. Phone log: {crash}"
        return StreamError("start-failed", _redact(message, self.serial))

    async def _pump_output(self) -> None:
        try:
            while chunk := await self.proc.stdout.read(4096):
                self.output = (self.output + chunk.decode(errors="replace"))[-4000:]
        except Exception:
            pass

    async def _drop_connection(self) -> None:
        for w in (self.cw, self.vw):
            if w is not None:
                try:
                    w.close()
                except Exception:
                    pass
        self.vr = self.vw = self.cr = self.cw = None
        proc, port, self.proc, self.port = self.proc, self.port, None, 0
        if self.out_task:
            self.out_task.cancel()
            self.out_task = None
        if proc is not None:
            await procs.end_group(proc.pid, 1.0)
        if port:
            try:
                await adb.run("forward", "--remove", f"tcp:{port}", serial=self.serial, timeout=5)
            except Exception:
                pass                                # the phone may be gone already

    def _kill_now(self) -> None:
        """reset(): no waiting, no loop. Just make sure nothing stays running on this computer."""
        for w in (self.cw, self.vw):
            try:
                if w is not None:
                    w.close()
            except Exception:
                pass
        if self.proc is not None:
            procs.signal_group(self.proc.pid, getattr(signal, "SIGKILL", 9))

    # -- input from viewers --

    def _input(self, v: Viewer, msg: dict) -> None:
        try:
            t = msg.get("t")
            if t == "ping":
                v._push({"t": "pong", "n": int(msg.get("n", 0))})
                return
            if t == "sync":
                if self.profile == "focus" and not v.internal and not v._gone:
                    v._steer(msg["serials"])
                return
            if t not in INPUT or v._gone:
                return
            if self.profile == "wall" and not v.internal:
                return                              # a wall tile is for looking at
            if self.cw is None or self.state != "running" or not self.width:
                return                              # not up yet: a finger put down now would be remembered, never sent
            getattr(self, f"_in_{t}")(v, msg)
            if v._sync:
                v._sync.copy(msg)                   # only after the main phone took it: a bad message goes nowhere
        except (KeyError, TypeError, ValueError, AttributeError):
            pass                                    # a malformed message from a browser is ignored

    def _ctl(self, data: bytes, droppable: bool = False) -> None:
        w = self.cw
        if w is None or w.is_closing():
            return
        if droppable and w.transport.get_write_buffer_size() > 65536:
            return                                  # the phone is behind: skip a finger move rather than queue it
        w.write(data)

    def _px(self, fx: float, fy: float) -> tuple[int, int, int, int] | None:
        w, h = self.width, self.height
        if not w or not h:
            return None
        return min(w - 1, int(fx * w)), min(h - 1, int(fy * h)), w, h

    def _send_touch(self, action: int, slot: int, fx: float, fy: float) -> None:
        pos = self._px(fx, fy)
        if pos:
            self._ctl(proto.touch(action, slot, *pos, 0.0 if action == 1 else 1.0), droppable=action == 2)

    def _in_touch(self, v: Viewer, msg: dict) -> None:
        a, bid = msg["a"], int(msg["id"])
        fx, fy = _frac(msg["x"]), _frac(msg["y"])
        if not 0 <= bid <= 9:
            return
        self._touch(v, a, bid, fx, fy)

    def _touch(self, v: Viewer, a: str, bid: int, fx: float, fy: float) -> None:
        """One finger of one viewer: down, move or up. `bid` names the finger within the viewer."""
        key = (v.vid, bid)
        cur = self.slots.get(key)
        if a == "down":
            if cur:                                 # a finger the browser lost track of: lift it first
                self._send_touch(1, cur[0], cur[1], cur[2])
                del self.slots[key]
            used = {c[0] for c in self.slots.values()}
            slot = next((n for n in range(10) if n not in used), None)
            if slot is None:
                return
            self.slots[key] = [slot, fx, fy]
            self._send_touch(0, slot, fx, fy)
        elif a == "move" and cur:
            cur[1], cur[2] = fx, fy
            self._send_touch(2, cur[0], fx, fy)
        elif a == "up" and cur:
            del self.slots[key]
            self._send_touch(1, cur[0], fx, fy)

    def _in_gesture(self, v: Viewer, msg: dict) -> None:
        name = msg["g"]
        if not isinstance(name, str) or name not in gestures.GESTURES:
            raise ValueError("not a gesture")
        if len(self.plays) > GESTURE_QUEUE:
            raise ValueError("busy")                # a button held down or a page gone wrong: the phone is busy enough, and nobody follows what it refused
        task = asyncio.get_running_loop().create_task(self.play(v, name))
        self.plays.add(task)
        task.add_done_callback(self.plays.discard)
        task.add_done_callback(lambda t: t.cancelled() or t.exception())      # never "not retrieved"

    async def play(self, v: Viewer, name: str) -> bool:
        """Play a gesture's plan on this phone through viewer `v`, after any gesture already playing.
        True if it ran to its last step. It stops, with every finger it put down lifted, if the viewer
        goes or the phone does."""
        if self._turn is None:
            self._turn = asyncio.Lock()
        async with self._turn:
            ids = {FINGER_BASE + st.finger for st in gestures.plan(name)}
            try:
                for st in gestures.plan(name):
                    if st.delay:
                        await asyncio.sleep(st.delay)
                    if v._gone or self.cw is None or self.state != "running" or not self.width:
                        return False
                    if v.allowed is not None and not v.allowed():       # turned sideways while it waited: nothing goes down
                        return False
                    self._touch(v, st.action, FINGER_BASE + st.finger, st.x, st.y)
                return True
            finally:
                for bid in ids:                     # cut short (or cancelled): no finger stays on the glass
                    cur = self.slots.pop((v.vid, bid), None)
                    if cur:
                        self._send_touch(1, cur[0], cur[1], cur[2])

    def _in_scroll(self, v: Viewer, msg: dict) -> None:
        pos = self._px(_frac(msg["x"]), _frac(msg["y"]))
        dx, dy = float(msg["dx"]), float(msg["dy"])
        if pos and math.isfinite(dx) and math.isfinite(dy):
            self._ctl(proto.scroll(*pos, dx, dy))

    def _in_key(self, v: Viewer, msg: dict) -> None:
        action = {"down": 0, "up": 1}[msg["a"]]
        code = int(msg["code"])
        if 0 <= code <= 1023:
            self._ctl(proto.keycode(action, code))

    def _in_wake(self, v: Viewer, msg: dict) -> None:
        self._ctl(proto.keycode(0, KEYCODE_WAKEUP))
        self._ctl(proto.keycode(1, KEYCODE_WAKEUP))

    def _in_text(self, v: Viewer, msg: dict) -> None:
        s = str(msg["s"])
        if s.isascii():                             # scrcpy types ASCII; anything else has to be pasted
            for i in range(0, len(s), proto.TEXT_MAX):
                self._ctl(proto.text(s[i:i + proto.TEXT_MAX]))
        else:
            self._in_paste(v, msg)

    def _in_paste(self, v: Viewer, msg: dict) -> None:
        s = str(msg["s"])[:PASTE_MAX]
        if s:
            self._ctl(proto.set_clipboard(0, s, True))      # sequence 0: the phone sends no acknowledgement


# ---------- sync control: one main screen steers many phones ----------

class Sync:
    """Held by a focus viewer. Follows other phones through internal viewers on their wall sessions,
    copies the main screen's input to them, and tells the browser which phones are keeping up.

    The phones are the same model, so a position is a fraction of the screen and carries over. A follower
    that is not running is left out (it catches up by itself when its session recovers), and one turned
    sideways is left out of touch and scroll, which would otherwise land somewhere else entirely."""

    def __init__(self, leader: Viewer):
        self.leader = leader
        self.wanted: list[str] = []
        self.followers: dict[str, Viewer] = {}
        self.refused: dict[str, str] = {}           # wanted, but could not be followed: serial -> reason
        self._task: asyncio.Task | None = None
        self._dirty = False
        self._closed = False
        self._timer: asyncio.TimerHandle | None = None
        self._last = float("-inf")
        self._sent: dict | None = None
        leader.on_change(self._changed)

    # -- choosing who follows --

    def follow(self, serials: list[str]) -> None:
        """The browser's list. Every call tries the phones that were left out again."""
        own, want = self.leader.session.serial, []
        for raw in serials[:SYNC_MAX]:
            serial = phones.resolve(raw)
            if serial != own and serial not in want:
                want.append(serial)
        self.wanted = want
        self._dirty = True
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._work())

    async def _work(self) -> None:
        try:
            while self._dirty and not self._closed:
                self._dirty = False
                for serial in [s for s, f in self.followers.items() if s not in self.wanted or f._closed is not None]:
                    await self._drop(serial)
                self.refused.clear()
                await asyncio.gather(*(self._join(s) for s in self.wanted if s not in self.followers))
        finally:
            if not self._closed:
                self._report(force=True)

    async def _join(self, serial: str) -> None:
        try:
            fv = await attach(serial, "wall", internal=True)
        except StreamError as e:
            self.refused[serial] = e.reason if e.reason in ("offline", "warm", "limit") else "start-failed"
            return
        except Exception:
            log.exception("sync: attaching %s failed", serial)
            self.refused[serial] = "start-failed"
            return
        if self._closed or serial not in self.wanted:
            await detach(fv)                        # sync ended while this phone was starting
            return
        ready = asyncio.Event()
        fv.on_change(lambda: ready.set() if fv.session.width else None)
        fv.on_change(self._changed)
        fv.allowed = lambda session=fv.session: self._steering() and not self._turned(session)   # also asked by gestures that were queued
        self.followers[serial] = fv
        if not fv.session.width:                    # started a moment ago: let its first picture arrive, so the report is true
            try:
                await asyncio.wait_for(ready.wait(), SYNC_READY_SECONDS)
            except asyncio.TimeoutError:
                pass                                # it stays listed as waiting

    async def _drop(self, serial: str) -> None:
        fv = self.followers.pop(serial, None)
        if fv is not None:
            await detach(fv)

    async def close(self) -> None:
        """The main screen is gone, or sync was switched off for good. Every follower is let go."""
        self._closed = True
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        t = self._task
        if t is not None and not t.done():
            t.cancel()
            await asyncio.gather(t, return_exceptions=True)
        for serial in list(self.followers):
            await self._drop(serial)

    # -- copying input --

    def _steering(self) -> bool:
        """The main screen is there and running, so what it did may still be copied."""
        return self.leader._closed is None and self.leader.session.state == "running"

    def _turned(self, follower: "Session") -> bool:
        a, b = self.leader.session, follower
        return bool(a.width and b.width) and (a.width < a.height) != (b.width < b.height)

    def copy(self, msg: dict) -> None:
        """Do what the main screen just did on every follower, with each one's own screen size."""
        if not self._steering():
            return
        touchy = msg.get("t") in ("touch", "scroll", "gesture")
        for fv in list(self.followers.values()):
            if fv._closed is not None:
                continue
            if touchy and self._turned(fv.session):
                fv.session._release(fv)             # a finger it already holds comes up; none goes down
                continue
            fv.session._input(fv, msg)

    # -- telling the browser --

    def _changed(self) -> None:
        """A state or size changed, on the main phone or a follower."""
        if not self._steering():
            for fv in self.followers.values():      # nobody is steering: no finger stays down on a follower
                fv.session._release(fv)
        if self._closed or self._timer is not None or (self._task is not None and not self._task.done()):
            return                                  # while phones are being added, one report follows when that's done
        loop = asyncio.get_running_loop()
        self._timer = loop.call_later(max(0.0, self._last + SYNC_REPORT_GAP - loop.time()), self._tick)

    def _tick(self) -> None:
        self._timer = None
        if not self._closed:
            self._report()

    def _status(self) -> dict:
        active, skipped = [], []
        for serial in self.wanted:
            fv = self.followers.get(serial)
            if fv is None:
                skipped.append({"serial": serial, "reason": self.refused.get(serial, "waiting")})
            elif fv._closed is not None:
                why = fv._closed["reason"]
                skipped.append({"serial": serial, "reason": why if why in ("warm", "offline", "limit") else
                                "offline" if why == "device-lost" else "start-failed"})
            elif fv.session.state != "running" or not fv.session.width:
                skipped.append({"serial": serial, "reason": "waiting"})
            elif self._turned(fv.session):
                skipped.append({"serial": serial, "reason": "rotated"})
            else:
                active.append(serial)
        return {"t": "sync", "active": active, "skipped": skipped}

    def _report(self, force: bool = False) -> None:
        if self.leader._gone:
            return
        status = self._status()
        self._last = asyncio.get_running_loop().time()
        if force or status != self._sent:
            self._sent = status
            self.leader._push(status)


# ---------- the module's public face ----------

async def _admit(serial: str, profile: str) -> None:
    """Is this phone fit to stream? Raises offline or warm."""
    try:
        data = await phones.status()
    except adb.AdbError as e:
        raise StreamError("start-failed", str(e)) from e
    p = next((x for x in data["phones"] if x["serial"] == serial), None)
    if p is None or p["state"] != "device":
        state = p["state"] if p else "missing"
        raise StreamError("offline", f"{_label(p, serial)} isn't ready ({state}). "
                                     + ((p or {}).get("hint") or "Check that it is plugged in and unlocked."))
    if profile == "wall" and p["temp_level"] in ("warm", "hot"):
        raise StreamError("warm", f"{_label(p, serial)} is at {p['temp']:.1f} °C, above the {data['summary']['temp_warn']:g} °C "
                                  "warm limit, so the wall leaves it off. Open it on its own to watch it anyway.")


async def attach(serial: str, profile: str, *, internal: bool = False) -> Viewer:
    """Start watching a phone. Starts the phone's server if nobody is watching it yet."""
    _guard_loop()
    if profile not in PROFILES:
        raise StreamError("start-failed", f"There is no {profile!r} stream.")
    serial = phones.resolve(serial)
    s = _sessions.get((serial, profile))
    if s is None:
        await _admit(serial, profile)
        s = _sessions.get((serial, profile))        # another tab may have started it while we checked
        if s is None:
            n = session_cap(profile)
            if n is not None and sum(x.profile == profile for x in _sessions.values()) >= n:
                raise StreamError("limit", f"The wall can show {n} phones at a time." if profile == "wall" else
                                           f"Only {n} phone{'s' if n != 1 else ''} can be open full size at a time. "
                                           "Close one first.")
            s = Session(serial, profile)
            _sessions[s.key] = s
            s.task = asyncio.create_task(s.run())
            _tasks.add(s.task)
            s.task.add_done_callback(_tasks.discard)
    v = s._add_viewer(internal)
    try:
        await asyncio.shield(s.first)
    except BaseException:
        await detach(v)
        raise
    return v


async def detach(viewer: Viewer) -> None:
    """Stop watching. Fingers this viewer left down are lifted; the last viewer out starts the idle timer."""
    s = viewer.session
    if viewer._gone:
        return
    viewer._gone = True
    if viewer in s.viewers:
        s._release(viewer)
        s.viewers.remove(viewer)
        if not s.viewers:
            s._schedule_idle()
    if viewer._sync:
        await viewer._sync.close()                  # the followers' fingers come up too


async def broadcast_gesture(name: str, serials: list[str]) -> list[dict]:
    """Play a gesture on each named phone at the same time, through the wall's streams (started if nobody
    is watching, let go again afterwards). Answers when every phone has finished, one result for each
    phone in the order asked: {serial, ok, message}. Raises KeyError for a name that isn't a gesture."""
    gestures.plan(name)
    order: list[str] = []
    for raw in serials:
        serial = phones.resolve(raw)
        if serial not in order:
            order.append(serial)

    async def one(serial: str) -> dict:
        try:
            v = await attach(serial, "wall", internal=True)
        except StreamError as e:
            return {"serial": serial, "ok": False, "message": e.detail or e.reason}
        except Exception:
            log.exception("gesture: attaching %s failed", serial)
            return {"serial": serial, "ok": False, "message": "Couldn't reach the phone."}
        try:
            if not v.session.width:                 # just started: the picture size arrives a moment after the start
                ready = asyncio.Event()
                v.on_change(lambda: ready.set() if v.session.width else None)
                try:
                    await asyncio.wait_for(ready.wait(), SYNC_READY_SECONDS)
                except asyncio.TimeoutError:
                    pass
            done = await v.session.play(v, name)
        finally:
            await detach(v)
        return {"serial": serial, "ok": True, "message": "done"} if done else \
               {"serial": serial, "ok": False, "message": "The phone's screen went away before the gesture finished."}

    return list(await asyncio.gather(*(one(s) for s in order)))


def sessions() -> list[dict]:
    return [{"serial": s.serial, "profile": s.profile, "viewers": len(s.viewers), "state": s.state,
             "width": s.width, "height": s.height} for s in _sessions.values()]


async def shutdown() -> None:
    """Stop every session and wait until the phone-side servers are gone."""
    for s in list(_sessions.values()):
        s.stop(("shutdown", "The dashboard is stopping."))
    if _tasks:
        await asyncio.gather(*list(_tasks), return_exceptions=True)
