"""The stream session manager: one phone-side server per watched phone, fanned out to many viewers.

Everything runs against the fake phone (tests/fake_scrcpy.py) through the fake adb. There are no
phones here, so these tests prove the plumbing, not the latency. Async tests use asyncio.run, like
test_platform.py: there is no pytest-asyncio in this project."""
import asyncio
import json
import re
import struct
import time
from pathlib import Path

import psutil
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import auth
from conftest import many_phones
from app.config import settings
from app.main import app
from app.services import scrcpy_proto as proto
from app.services import stream


@pytest.fixture(autouse=True)
def fast_clip(monkeypatch):
    monkeypatch.setenv("FAKE_SCRCPY_FPS", "300")   # the clip loops in 0.1 s, so tests don't wait on video


def run(body):
    """Run one async test body in its own loop, and always stop what it started."""
    async def go():
        try:
            return await body()
        finally:
            await stream.shutdown()
    return asyncio.run(go())


def kind(item):
    return item[0] if isinstance(item, bytes) else None


def frame(*kinds):
    return lambda item: isinstance(item, bytes) and item[0] in kinds


async def take(viewer, n, timeout=15):
    return [await asyncio.wait_for(viewer.next(), timeout) for _ in range(n)]


async def until(viewer, done, timeout=15):
    """Read items until one satisfies `done`. Returns everything read, the match last."""
    seen, end = [], time.monotonic() + timeout
    while True:
        item = await asyncio.wait_for(viewer.next(), max(0.05, end - time.monotonic()))
        seen.append(item)
        if done(item):
            return seen
        if time.monotonic() > end:     # a stream of frames must not keep a missing event from timing out
            raise asyncio.TimeoutError(f"no matching item in {timeout}s; last {str(item)[:80]}")


async def wait_for(fn, wait=8.0):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        await asyncio.sleep(0.05)
    return fn()


def servers():
    """Fake phone-side servers still running, found the way an admin would: by their command line."""
    found = []
    for p in psutil.process_iter(["cmdline", "status"]):
        if "com.genymobile.scrcpy.Server" in (p.info["cmdline"] or []) and p.info["status"] != psutil.STATUS_ZOMBIE:
            found.append(p)
    return found


def log_lines(lab, needle):
    return [ln for ln in lab["log"].read_text().splitlines() if needle in ln]


def devices_file(lab, rows):
    (lab["fake"] / "devices").write_text("".join(f"{s} {st} SM_A156U {t} 80\n" for s, st, t in rows))
    stream.phones.invalidate()


# ---------- start, fan-out, late join ----------

def test_first_viewer_starts_and_receives_session_config_key(stream_lab):
    P1 = stream_lab[0]

    async def body():
        v = await stream.attach(P1, "wall")
        items = await take(v, 3)
        assert items[0]["t"] == "hello" and items[0]["profile"] == "wall" and items[0]["name"] == f"fake-{P1}"
        assert items[1] == bytes([3]) + struct.pack(">II", 144, 256)
        assert kind(items[2]) == 0 and len(items[2]) > 9          # config: SPS + PPS
        rest = await until(v, frame(1))
        assert not any(kind(i) == 2 for i in rest)                # a key frame comes before any delta
        assert v.info() == {"serial": P1, "profile": "wall", "state": "running", "width": 144, "height": 256}
        assert stream.sessions() == [{"serial": P1, "profile": "wall", "viewers": 1, "state": "running",
                                      "width": 144, "height": 256}]
    run(body)


def test_fanout_two_viewers_one_phone_server(stream_lab, lab):
    P1 = stream_lab[0]

    async def body():
        a = await stream.attach(P1, "wall")
        b = await stream.attach(P1, "wall")
        await until(a, frame(1))
        await until(b, frame(1))
        await until(a, frame(2))
        await until(b, frame(2))
        assert len(log_lines(lab, "app_process")) == 1
        assert len(log_lines(lab, " push ")) == 1
        assert stream.sessions()[0]["viewers"] == 2
    run(body)


def test_late_joiner_gets_config_and_key_first(stream_lab):
    P1 = stream_lab[0]

    async def body():
        a = await stream.attach(P1, "wall")
        await until(a, frame(2))                                   # the stream is well under way
        await asyncio.sleep(0.3)
        b = await stream.attach(P1, "wall")
        items = await take(b, 5)
        assert items[0]["t"] == "hello"
        assert [kind(i) for i in items[1:4]] == [3, 0, 1]          # session, config, key: decodable at once
    run(body)


# ---------- idle stop, jar, limits, errors ----------

def test_idle_stop_after_last_viewer(stream_lab, lab, monkeypatch):
    P1 = stream_lab[0]
    monkeypatch.setattr(stream, "IDLE_STOP_SECONDS", 0.2)

    async def body():
        a = await stream.attach(P1, "wall")
        b = await stream.attach(P1, "wall")
        await take(a, 4)
        await stream.detach(a)
        await stream.detach(b)
        c = await stream.attach(P1, "wall")                        # back within the delay: same session
        assert len(log_lines(lab, "app_process")) == 1
        await take(c, 4)
        await stream.detach(c)
        await asyncio.sleep(0.5)
        assert stream.sessions() == []
        assert await wait_for(lambda: log_lines(lab, "forward --remove"))
        assert await wait_for(lambda: not servers())               # nothing left running on the host
    run(body)


def test_second_session_does_not_repush_jar(stream_lab, lab):
    P1 = stream_lab[0]

    async def body():
        await stream.attach(P1, "wall")
        await stream.attach(P1, "focus")                           # a second server on the same phone
        assert len(log_lines(lab, "app_process")) == 2
        assert len(log_lines(lab, " push ")) == 1                  # the phone already has the right jar
    run(body)


def test_a_changed_jar_on_the_host_is_never_pushed_or_run(stream_lab, lab):
    """The phone runs whatever file is pushed to it, so the host's copy must be the pinned one at that moment."""
    P1 = stream_lab[0]
    settings().scrcpy_jar.write_bytes(b"not the file this dashboard was built for")

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "wall")
        assert e.value.reason == "version" and "installer" in e.value.detail
        assert log_lines(lab, " push ") == [] and log_lines(lab, "app_process") == []
        assert stream.sessions() == []
    run(body)


def test_a_changed_host_jar_does_not_matter_while_the_phone_has_the_right_one(stream_lab, lab):
    """Nothing is pushed then, so there is nothing to protect: the phone's own copy is what runs."""
    P1 = stream_lab[0]

    async def body():
        await stream.attach(P1, "wall")                            # first start pushes the right jar
        settings().scrcpy_jar.write_bytes(b"changed afterwards")
        await stream.attach(P1, "focus")
        assert len(log_lines(lab, " push ")) == 1
        assert len(log_lines(lab, "app_process")) == 2
    run(body)


def test_warm_phone_refuses_wall_but_not_focus(stream_lab, lab):
    P1, P2 = stream_lab[:2]
    devices_file(lab, [(P1, "device", 415), (P2, "device", 310)])

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "wall")
        assert e.value.reason == "warm" and "41.5" in e.value.detail
        v = await stream.attach(P1, "focus")
        assert (await take(v, 1))[0]["t"] == "hello"
        await stream.attach(P2, "wall")                            # a cool phone is fine
    run(body)


def test_offline_phone_is_plain_error(stream_lab, lab):
    P1, P2 = stream_lab[:2]
    devices_file(lab, [(P1, "unauthorized", 310), (P2, "device", 310)])

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "wall")
        assert e.value.reason == "offline"
        with pytest.raises(stream.StreamError) as e:
            await stream.attach("NOSUCHPHONE", "focus")
        assert e.value.reason == "offline"
        assert stream.sessions() == []
    run(body)


def test_missing_jar_is_plain_error(stream_lab):
    P1 = stream_lab[0]
    settings().scrcpy_jar.unlink()

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "wall")
        assert e.value.reason == "jar-missing" and "installer" in e.value.detail
        assert stream.sessions() == []
    run(body)


def test_version_mismatch_is_plain_error(stream_lab, lab, monkeypatch):
    P1 = stream_lab[0]
    monkeypatch.setattr(stream, "SERVER_VERSION", "5.0.0")

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "wall")
        assert e.value.reason == "version" and "5.0.1" in e.value.detail
        assert stream.sessions() == []
        assert await wait_for(lambda: not servers())
        assert log_lines(lab, "forward --remove")                  # the failed start cleaned up after itself
    run(body)


def cap(wall=None, focus=4):
    """What session_cap answers in a test; None is no limit."""
    return lambda profile: wall if profile == "wall" else focus


def test_limits(stream_lab, monkeypatch):
    P1, P2, P3, _ = stream_lab
    monkeypatch.setattr(stream, "session_cap", cap(wall=2, focus=1))

    async def body():
        await stream.attach(P1, "wall")
        await stream.attach(P2, "wall")
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P3, "wall")
        assert e.value.reason == "limit"
        await stream.attach(P1, "focus")
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P2, "focus")
        assert e.value.reason == "limit"
        await stream.attach(P1, "wall")                            # joining a session that exists never counts
    run(body)


def test_wall_has_no_cap_by_default(stream_lab):
    serials = many_phones(14)

    async def body():
        for s in serials:
            await stream.attach(s, "wall")                         # the old wall stopped at 10
        for s in serials[:4]:
            await stream.attach(s, "focus")                        # and the old full-size stopped at 2
        assert len(stream.sessions()) == 18
    run(body)


def test_session_cap_reads_the_settings(lab):
    from app.config import write_conf
    assert stream.session_cap("wall") is None and stream.session_cap("focus") == 4
    write_conf({"PF_WALL_MAX": "7", "PF_FOCUS_MAX": "0"})
    try:
        assert stream.session_cap("wall") == 7 and stream.session_cap("focus") is None
    finally:
        write_conf({"PF_WALL_MAX": "0", "PF_FOCUS_MAX": "4"})


def test_sync_follows_more_than_32_phones(stream_lab):
    serials = many_phones(40)

    async def body():
        leader = await main_screen(serials[0])
        await leader.send({"t": "sync", "serials": serials[1:]})
        ev = (await until(leader, lambda i: is_sync(i) and len(i["active"]) == 39, timeout=60))[-1]
        assert ev["skipped"] == []
    run(body)


def test_scrcpy_jar_lives_in_the_state_folder():
    jar = settings().scrcpy_jar
    assert jar.name == f"scrcpy-server-{proto.VERSION}.jar"
    assert jar.parent.name == "state"


REPO = Path(__file__).resolve().parents[3]
JAR_URL = f"https://github.com/Genymobile/scrcpy/releases/download/v{proto.VERSION}/scrcpy-server-v{proto.VERSION}"


@pytest.mark.parametrize("name", ["install.sh", "install-mac.sh", "install.ps1"])
def test_installers_pin_the_same_jar(name):
    """The server refuses a jar it was not built against, so all three installers must fetch exactly
    the one scrcpy_proto pins: same version, same hash, same URL, and the file name Settings expects."""
    text = (REPO / name).read_text(encoding="utf-8")
    assert proto.VERSION in text
    assert proto.JAR_SHA256 in text
    assert JAR_URL in text
    assert re.search(rf"scrcpy-server-(\$\{{?\w+\}}?|{re.escape(proto.VERSION)})\.jar", text), "the installer must save the jar under the name Settings.scrcpy_jar reads"


def test_the_windows_installer_stays_ascii():
    """Windows PowerShell 5 reads a script without a byte order mark in the local code page."""
    (REPO / "install.ps1").read_bytes().decode("ascii")


# ---------- unplug and replug ----------

def test_unplug_replug_recovers_viewer(stream_lab, lab, monkeypatch):
    P1 = stream_lab[0]
    monkeypatch.setattr(stream, "RECOVER_POLL_SECONDS", 0.2)

    async def body():
        v = await stream.attach(P1, "wall")
        await until(v, frame(1))
        plug = lab["fake"] / "unplugged" / P1
        plug.touch()
        await until(v, lambda i: i == {"t": "status", "state": "waiting"})
        assert v.info()["state"] == "waiting"
        plug.unlink()
        got = await until(v, lambda i: kind(i) == 3, timeout=10)    # the phone is back: a fresh session packet
        assert {"t": "status", "state": "running"} in got or v.info()["state"] in ("starting", "running")
        await until(v, frame(1), timeout=10)
        await until(v, frame(2), timeout=10)
        assert v.info()["state"] == "running"
    run(body)


def test_a_phone_that_never_returns_closes_the_viewer(stream_lab, lab, monkeypatch):
    P1 = stream_lab[0]
    monkeypatch.setattr(stream, "RECOVER_SECONDS", 0.5)
    monkeypatch.setattr(stream, "RECOVER_POLL_SECONDS", 0.1)

    async def body():
        v = await stream.attach(P1, "wall")
        await until(v, frame(1))
        (lab["fake"] / "unplugged" / P1).touch()
        got = await until(v, lambda i: isinstance(i, dict) and i["t"] == "closed", timeout=10)
        assert got[-1]["reason"] == "device-lost" and got[-1]["detail"]
        assert (await v.next())["t"] == "closed"                    # closed stays closed; nobody hangs
        assert await wait_for(lambda: stream.sessions() == [])
        assert await wait_for(lambda: not servers())
    run(body)


# ---------- input ----------

def test_focus_input_bytes(stream_lab, scrcpy):
    P1, P2 = stream_lab[:2]

    async def body():
        v = await stream.attach(P1, "focus")
        await take(v, 3)                                            # hello, session, config: size is known
        for a in ("down", "move", "up"):
            await v.send({"t": "touch", "a": a, "id": 0, "x": 0.5, "y": 0.5})
        await v.send({"t": "scroll", "x": 0.5, "y": 0.5, "dx": 0, "dy": -2})
        await v.send({"t": "key", "a": "down", "code": 66})
        await v.send({"t": "key", "a": "up", "code": 66})
        await v.send({"t": "wake"})
        await v.send({"t": "text", "s": "é"})
        await v.send({"t": "paste", "s": "ñandú"})
        await v.send({"t": "text", "s": "abc"})
        await v.send({"t": "ping", "n": 7})
        assert await wait_for(lambda: len(scrcpy.control(P1)) >= 11)
        got = scrcpy.control(P1)
        touches = [m for m in got if m["type"] == "touch"]
        assert [(m["action"], m["x"], m["y"], m["w"], m["h"], m["pressure"]) for m in touches] == [
            (0, 72, 128, 144, 256, 65535), (2, 72, 128, 144, 256, 65535), (1, 72, 128, 144, 256, 0)]
        assert {m["pointer"] for m in touches} == {0}
        assert {"type": "scroll", "x": 72, "y": 128, "w": 144, "h": 256, "h_raw": 0, "v_raw": -4096,
                "buttons": 0} in got
        keys = [(m["action"], m["code"]) for m in got if m["type"] == "key"]
        assert keys == [(0, 66), (1, 66), (0, 224), (1, 224)]       # Enter, then wake (KEYCODE_WAKEUP)
        clips = [m for m in got if m["type"] == "clipboard"]
        assert [(m["text"], m["paste"]) for m in clips] == [("é", True), ("ñandú", True)]
        assert {"type": "text", "text": "abc"} in got
        assert (await until(v, lambda i: isinstance(i, dict) and i["t"] == "pong"))[-1] == {"t": "pong", "n": 7}

        w = await stream.attach(P2, "wall")                         # a browser on the wall may look, not touch
        await take(w, 3)
        await w.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        await w.send({"t": "key", "a": "down", "code": 4})
        await w.send({"t": "text", "s": "x"})
        await w.send({"t": "ping", "n": 1})
        assert (await until(w, lambda i: isinstance(i, dict) and i["t"] == "pong"))[-1]["n"] == 1
        await asyncio.sleep(0.4)
        assert scrcpy.control(P2) == []
    run(body)


def test_internal_viewer_may_write_to_a_wall_session(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        watcher = await stream.attach(P1, "wall")
        await take(watcher, 3)
        follower = await stream.attach(P1, "wall", internal=True)
        assert follower.queued() == 0                               # internal viewers are never sent frames
        await asyncio.sleep(0.3)
        assert follower.queued() == 0
        await follower.send({"t": "key", "a": "down", "code": 3})
        assert await wait_for(lambda: scrcpy.control(P1))
        assert scrcpy.control(P1)[0] == {"type": "key", "action": 0, "code": 3, "repeat": 0, "meta": 0}
    run(body)


def test_malformed_input_is_ignored(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        v = await stream.attach(P1, "focus")
        await take(v, 3)
        for bad in ({"t": "touch"}, {"t": "touch", "a": "down", "id": 99, "x": 0.5, "y": 0.5},
                    {"t": "touch", "a": "down", "id": 0, "x": "nope", "y": 0.5},
                    {"t": "touch", "a": "move", "id": 3, "x": 0.5, "y": 0.5},      # a move with no finger down
                    {"t": "scroll", "x": 0.5, "y": 0.5, "dx": float("nan"), "dy": 1},
                    {"t": "key", "a": "sideways", "code": 4}, {"t": "bogus"}, {}):
            await v.send(bad)
        await v.send({"t": "key", "a": "down", "code": 4})           # a good one after the bad ones still works
        assert await wait_for(lambda: scrcpy.control(P1))
        assert scrcpy.control(P1) == [{"type": "key", "action": 0, "code": 4, "repeat": 0, "meta": 0}]
    run(body)


def test_touch_before_the_picture_size_is_known_leaves_no_finger(stream_lab, scrcpy):
    """Just after a phone starts there is a moment with no picture size. A finger put down then must not be
    remembered as down when nothing was sent: its 'up' would lift a finger that never landed."""
    P1 = stream_lab[0]

    async def body():
        v = await stream.attach(P1, "focus")
        await take(v, 3)
        s = stream._sessions[(P1, "focus")]
        size = (s.width, s.height)
        s.width = s.height = 0
        await v.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        assert s.slots == {}
        s.width, s.height = size
        await v.send({"t": "touch", "a": "up", "id": 0, "x": 0.5, "y": 0.5})
        await asyncio.sleep(0.2)
        assert scrcpy.control(P1) == []
    run(body)


def test_two_viewers_use_different_pointer_ids(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        a = await stream.attach(P1, "focus")
        b = await stream.attach(P1, "focus")
        await take(a, 3)
        await take(b, 3)
        await a.send({"t": "touch", "a": "down", "id": 0, "x": 0.25, "y": 0.25})
        await b.send({"t": "touch", "a": "down", "id": 0, "x": 0.75, "y": 0.75})
        assert await wait_for(lambda: len(scrcpy.control(P1)) >= 2)
        downs = scrcpy.control(P1)
        assert downs[0]["pointer"] != downs[1]["pointer"]
        await a.send({"t": "touch", "a": "up", "id": 0, "x": 0.25, "y": 0.25})
        assert await wait_for(lambda: len(scrcpy.control(P1)) >= 3)
        up = scrcpy.control(P1)[2]
        assert (up["action"], up["pointer"], up["x"]) == (1, downs[0]["pointer"], 36)   # a's own finger, at a's own spot
    run(body)


def test_detach_with_finger_down_sends_up(stream_lab, scrcpy):
    """Review focus 3: a closed tab must not leave a finger held on the phone."""
    P1 = stream_lab[0]

    async def body():
        v = await stream.attach(P1, "focus")
        await take(v, 3)
        await v.send({"t": "touch", "a": "down", "id": 2, "x": 0.5, "y": 0.5})
        await v.send({"t": "touch", "a": "move", "id": 2, "x": 0.25, "y": 0.5})
        assert await wait_for(lambda: len(scrcpy.control(P1)) >= 2)
        await stream.detach(v)
        assert await wait_for(lambda: len(scrcpy.control(P1)) >= 3)
        last = scrcpy.control(P1)[-1]
        assert (last["type"], last["action"], last["pointer"], last["x"]) == ("touch", 1, 0, 36)   # up, where it last was
    run(body)


def test_rotation_changes_input_scale(stream_lab, scrcpy):
    """Review focus 2: after the phone rotates, the same fraction must land on the rotated screen."""
    P1 = stream_lab[0]

    async def body():
        v = await stream.attach(P1, "focus")
        await until(v, frame(1))
        scrcpy.rotate(P1)
        await until(v, lambda i: i == bytes([3]) + struct.pack(">II", 256, 144))
        assert (v.info()["width"], v.info()["height"]) == (256, 144)
        await v.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        assert await wait_for(lambda: scrcpy.control(P1))
        m = scrcpy.control(P1)[0]
        assert (m["x"], m["y"], m["w"], m["h"]) == (128, 72, 256, 144)
    run(body)


# ---------- review focus: stalled tab, start storm ----------

def test_stalled_viewer_does_not_stall_others(stream_lab, monkeypatch):
    """Review focus 1: a browser tab that stops reading must not slow the phone or other tabs."""
    P1 = stream_lab[0]
    monkeypatch.setenv("FAKE_SCRCPY_FPS", "500")

    async def body():
        a = await stream.attach(P1, "wall")                         # never reads
        b = await stream.attach(P1, "wall")
        pts = []
        while len(pts) < 200:
            item = await asyncio.wait_for(b.next(), 5)
            if kind(item) in (1, 2):
                pts.append(struct.unpack(">Q", item[1:9])[0])
        steps = {later - earlier for earlier, later in zip(pts, pts[1:])}
        assert steps <= {33333, 33334}                              # 200 frames in a row, none missing
        assert stream.VIEWER_QUEUE == 120 and a.queued() <= 120        # the stalled tab is capped, not growing
        drained = [await a.next() for _ in range(a.queued())]
        video = [i for i in drained if isinstance(i, bytes)]
        assert kind(video[0]) in (1, 3) or (kind(video[0]) == 0 and kind(video[1]) == 1)   # never starts on a delta
        assert not any(kind(i) == 2 for i in video[:video.index(next(i for i in video if kind(i) == 1))])
    run(body)


def test_start_storm_is_capped(stream_lab, monkeypatch):
    """Review focus 5: opening the wall must not start every phone's server at the same instant."""
    monkeypatch.setattr(stream, "MAX_CONCURRENT_STARTS", 2)
    state = {"active": 0, "peak": 0}
    original = stream.Session._do_start

    async def spy(self):
        state["active"] += 1
        state["peak"] = max(state["peak"], state["active"])
        try:
            await asyncio.sleep(0.2)                                # long enough for the others to pile up
            return await original(self)
        finally:
            state["active"] -= 1
    monkeypatch.setattr(stream.Session, "_do_start", spy)

    async def body():
        viewers = await asyncio.gather(*(stream.attach(p, "wall") for p in stream_lab))
        assert len(viewers) == 4
        assert state["peak"] == 2
    run(body)


def test_shutdown_closes_viewers_and_stops_servers(stream_lab):
    P1, P2 = stream_lab[:2]

    async def body():
        a = await stream.attach(P1, "wall")
        b = await stream.attach(P2, "focus")
        await take(a, 3)
        await stream.shutdown()
        for v in (a, b):
            got = await until(v, lambda i: isinstance(i, dict) and i["t"] == "closed")
            assert got[-1]["reason"] == "shutdown"
        assert stream.sessions() == []
        assert await wait_for(lambda: not servers())
    run(body)


# ---------- lifecycle edges ----------

def test_concurrent_attaches_share_one_start(stream_lab, lab):
    """Two tabs opening the same phone at the same moment start one server, and both get the stream."""
    P1 = stream_lab[0]

    async def body():
        a, b = await asyncio.gather(stream.attach(P1, "wall"), stream.attach(P1, "wall"))
        for v in (a, b):
            assert (await take(v, 1))[0]["t"] == "hello"
            await until(v, frame(1))
        assert len(log_lines(lab, "app_process")) == 1
        assert stream.sessions()[0]["viewers"] == 2
    run(body)


def test_concurrent_attaches_all_hear_a_failed_start(stream_lab):
    P1 = stream_lab[0]
    settings().scrcpy_jar.unlink()

    async def body():
        results = await asyncio.gather(stream.attach(P1, "wall"), stream.attach(P1, "wall"), return_exceptions=True)
        assert [r.reason for r in results] == ["jar-missing", "jar-missing"]
        assert stream.sessions() == []
    run(body)


def test_tab_closed_during_start_leaves_nothing_running(stream_lab, monkeypatch):
    """A WebSocket that drops while the phone is still starting must not strand a phone-side server."""
    P1 = stream_lab[0]
    monkeypatch.setattr(stream, "IDLE_STOP_SECONDS", 0.2)
    original = stream.Session._do_start

    async def slow(self):
        await asyncio.sleep(0.5)
        return await original(self)
    monkeypatch.setattr(stream.Session, "_do_start", slow)

    async def body():
        tab = asyncio.create_task(stream.attach(P1, "wall"))
        await asyncio.sleep(0.2)
        tab.cancel()
        with pytest.raises(asyncio.CancelledError):
            await tab
        assert await wait_for(lambda: stream.sessions() == [], wait=10)
        assert await wait_for(lambda: not servers(), wait=10)
    run(body)


# ---------- sync control: one main screen drives many phones ----------

def is_sync(item, **want):
    return isinstance(item, dict) and item.get("t") == "sync" and all(item[k] == v for k, v in want.items())


async def start_sync(leader, serials, active=None):
    """Turn sync on the way the browser does, then wait for the server's report that settles it."""
    await leader.send({"t": "sync", "serials": serials})
    want = serials if active is None else active
    return (await until(leader, lambda i: is_sync(i, active=want), timeout=20))[-1]


def keys(scrcpy, serial):
    return [(m["action"], m["code"]) for m in scrcpy.control(serial) if m["type"] == "key"]


async def main_screen(P1):
    leader = await stream.attach(P1, "focus")
    await take(leader, 3)                           # hello, session, config: the picture size is known
    return leader


def test_sync_event_lists_active_and_skipped(stream_lab):
    P1, P2, P3, _ = stream_lab

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "sync", "serials": [P2, P3]})
        first = (await until(leader, is_sync))[-1]
        assert first == {"t": "sync", "active": [P2, P3], "skipped": []}
        assert {s["profile"] for s in stream.sessions() if s["serial"] in (P2, P3)} == {"wall"}
    run(body)


def test_sync_copies_input_to_followers(stream_lab, scrcpy):
    P1, P2, P3, P4 = stream_lab

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        for a in ("down", "move", "up"):
            await leader.send({"t": "touch", "a": a, "id": 0, "x": 0.25, "y": 0.75})
        await leader.send({"t": "key", "a": "down", "code": 66})
        await leader.send({"t": "paste", "s": "ñ"})
        assert await wait_for(lambda: all(len(scrcpy.control(s)) >= 5 for s in (P1, P2, P3)))
        main = scrcpy.control(P1)
        assert [m["type"] for m in main] == ["touch", "touch", "touch", "key", "clipboard"]
        assert (main[0]["x"], main[0]["y"]) == (36, 192)
        assert scrcpy.control(P2) == main and scrcpy.control(P3) == main      # identical fields, every phone
        await asyncio.sleep(0.3)
        assert scrcpy.control(P4) == []                                        # P4 was never ticked
    run(body)


def test_sync_ignored_from_wall_viewer_and_unknown_serial(stream_lab):
    P1, P2, P3, _ = stream_lab

    async def body():
        wall = await stream.attach(P2, "wall")
        await take(wall, 3)
        await wall.send({"t": "sync", "serials": [P3]})
        await asyncio.sleep(0.5)
        assert all(s["serial"] != P3 for s in stream.sessions())               # nothing was started for it
        # Whatever is queued for the wall viewer, none of it is a sync event. (The queue's length is no check: an unread
        # viewer's queue cycles between 0 and VIEWER_QUEUE by design, so any bound on it fails some of the time.)
        assert not any(is_sync(i) for i in [await wall.next() for _ in range(wall.queued())])
        leader = await main_screen(P1)
        await leader.send({"t": "sync", "serials": ["NOSUCHPHONE", P1, P1]})   # own serial is ignored
        ev = (await until(leader, is_sync))[-1]
        assert ev == {"t": "sync", "active": [], "skipped": [{"serial": "NOSUCHPHONE", "reason": "offline"}]}
    run(body)


def test_sync_reports_skipped_and_recovers(stream_lab, lab, scrcpy, monkeypatch):
    """Review focus 4: a synced phone must never silently fall behind."""
    P1, P2, P3, P4 = stream_lab
    monkeypatch.setattr(stream, "RECOVER_POLL_SECONDS", 0.2)

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        plug = lab["fake"] / "unplugged" / P3
        plug.touch()
        ev = (await until(leader, lambda i: is_sync(i) and i["skipped"], timeout=20))[-1]
        assert ev == {"t": "sync", "active": [P2], "skipped": [{"serial": P3, "reason": "waiting"}]}
        await leader.send({"t": "key", "a": "down", "code": 4})
        assert await wait_for(lambda: keys(scrcpy, P2) == [(0, 4)])
        assert keys(scrcpy, P3) == []                                          # the missing phone got nothing
        plug.unlink()
        await until(leader, lambda i: is_sync(i, active=[P2, P3], skipped=[]), timeout=20)
        await leader.send({"t": "key", "a": "down", "code": 3})
        assert await wait_for(lambda: keys(scrcpy, P3) == [(0, 3)])            # it rejoined by itself
    run(body)


def test_sync_reports_a_warm_phone_and_takes_it_when_sync_is_sent_again(stream_lab, lab, scrcpy):
    P1, P2, P3, P4 = stream_lab

    async def body():
        devices_file(lab, [(P1, "device", 310), (P2, "device", 310), (P3, "device", 310), (P4, "device", 415)])
        leader = await main_screen(P1)
        ev = await start_sync(leader, [P2, P4], active=[P2])
        assert ev["skipped"] == [{"serial": P4, "reason": "warm"}]
        devices_file(lab, [(P1, "device", 310), (P2, "device", 310), (P3, "device", 310), (P4, "device", 320)])
        await leader.send({"t": "sync", "serials": [P2, P4]})                   # the person ticks it again
        await until(leader, lambda i: is_sync(i, active=[P2, P4], skipped=[]), timeout=20)
        await leader.send({"t": "key", "a": "down", "code": 4})
        assert await wait_for(lambda: keys(scrcpy, P4) == [(0, 4)])
    run(body)


def test_sync_over_the_wall_limit_is_reported(stream_lab, monkeypatch):
    P1, P2, P3, P4 = stream_lab
    monkeypatch.setattr(stream, "session_cap", cap(wall=2, focus=2))

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "sync", "serials": [P2, P3, P4]})
        ev = (await until(leader, is_sync, timeout=20))[-1]
        assert len(ev["active"]) == 2
        assert [s["reason"] for s in ev["skipped"]] == ["limit"]
    run(body)


def test_sync_skips_rotated_follower_for_touch_only(stream_lab, scrcpy):
    """Review focus 2: a touch aimed at a sideways phone would land somewhere else entirely."""
    P1, P2, P3, _ = stream_lab

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        scrcpy.rotate(P2)
        ev = (await until(leader, lambda i: is_sync(i) and i["skipped"], timeout=20))[-1]
        assert ev == {"t": "sync", "active": [P3], "skipped": [{"serial": P2, "reason": "rotated"}]}
        await leader.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        await leader.send({"t": "touch", "a": "up", "id": 0, "x": 0.5, "y": 0.5})
        await leader.send({"t": "scroll", "x": 0.5, "y": 0.5, "dx": 0, "dy": 1})
        await leader.send({"t": "key", "a": "down", "code": 4})
        assert await wait_for(lambda: len(scrcpy.control(P1)) >= 4 and len(scrcpy.control(P3)) >= 4)    # down, up, scroll, key
        assert [m["type"] for m in scrcpy.control(P2)] == ["key"]              # keys still go; touch and scroll don't
        scrcpy.unrotate(P2)
        await until(leader, lambda i: is_sync(i, active=[P2, P3], skipped=[]), timeout=20)
        await leader.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        assert await wait_for(lambda: [m["type"] for m in scrcpy.control(P2)] == ["key", "touch"])
    run(body)


def test_a_follower_that_turns_mid_gesture_does_not_keep_a_finger_down(stream_lab, scrcpy):
    P1, P2, _, _ = stream_lab

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2])
        await leader.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        assert await wait_for(lambda: len(scrcpy.control(P2)) >= 1)
        scrcpy.rotate(P2)
        await until(leader, lambda i: is_sync(i, skipped=[{"serial": P2, "reason": "rotated"}]), timeout=20)
        await leader.send({"t": "touch", "a": "move", "id": 0, "x": 0.6, "y": 0.5})
        assert await wait_for(lambda: scrcpy.control(P2)[-1]["action"] == 1)   # lifted, not left held
    run(body)


def test_sync_off_lifts_fingers_everywhere(stream_lab, scrcpy):
    """Review focus 3."""
    P1, P2, P3, _ = stream_lab

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        await leader.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        assert await wait_for(lambda: all(len(scrcpy.control(s)) >= 1 for s in (P1, P2, P3)))
        await leader.send({"t": "sync", "serials": []})
        ev = (await until(leader, is_sync))[-1]
        assert ev == {"t": "sync", "active": [], "skipped": []}
        assert await wait_for(lambda: all(scrcpy.control(s)[-1]["action"] == 1 for s in (P2, P3)))
        assert scrcpy.control(P1)[-1]["action"] == 0                           # the main phone's finger is still down
        await leader.send({"t": "key", "a": "down", "code": 4})                # and nothing is copied any more
        assert await wait_for(lambda: keys(scrcpy, P1) == [(0, 4)])
        await asyncio.sleep(0.3)
        assert keys(scrcpy, P2) == [] and keys(scrcpy, P3) == []
    run(body)


def test_leader_disconnect_with_sync_sends_up_everywhere(stream_lab, scrcpy, monkeypatch):
    P1, P2, P3, _ = stream_lab
    monkeypatch.setattr(stream, "IDLE_STOP_SECONDS", 0.2)

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        await leader.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        assert await wait_for(lambda: all(len(scrcpy.control(s)) >= 1 for s in (P1, P2, P3)))
        await stream.detach(leader)
        assert await wait_for(lambda: all(len(scrcpy.control(s)) >= 2 and scrcpy.control(s)[-1]["action"] == 1
                                          for s in (P1, P2, P3)))
        assert await wait_for(lambda: stream.sessions() == [])                   # followers don't keep phones streaming
        assert await wait_for(lambda: not servers())
    run(body)


def test_followers_get_no_frames_but_share_the_session(stream_lab, lab, monkeypatch):
    P1, P2, P3, _ = stream_lab
    monkeypatch.setattr(stream, "IDLE_STOP_SECONDS", 0.2)

    async def body():
        watcher = await stream.attach(P2, "wall")                               # a wall tile someone is looking at
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        assert len([ln for ln in log_lines(lab, "app_process") if P2 in ln]) == 1   # one phone-side server for P2
        followers = leader._sync.followers
        await until(watcher, frame(2))
        await asyncio.sleep(0.3)
        assert followers[P2].queued() == 0 and followers[P3].queued() == 0      # they are never sent frames
        assert {s["serial"]: s["viewers"] for s in stream.sessions() if s["profile"] == "wall"} == {P2: 2, P3: 1}
        await leader.send({"t": "sync", "serials": []})
        await until(leader, lambda i: is_sync(i, active=[]))
        await asyncio.sleep(0.6)
        assert [(s["serial"], s["profile"]) for s in stream.sessions() if s["profile"] == "wall"] == [(P2, "wall")]
        await until(watcher, frame(2))                                         # the tile never blinked
    run(body)


def test_sync_keeps_order_per_follower(stream_lab, scrcpy):
    P1, P2, P3, _ = stream_lab

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        await leader.send({"t": "touch", "a": "down", "id": 0, "x": 0.0, "y": 0.5})
        for i in range(1, 51):
            await leader.send({"t": "touch", "a": "move", "id": 0, "x": i / 100, "y": 0.5})
        await leader.send({"t": "touch", "a": "up", "id": 0, "x": 0.5, "y": 0.5})
        assert await wait_for(lambda: all(len(scrcpy.control(s)) >= 52 for s in (P1, P2, P3)))
        xs = {s: [m["x"] for m in scrcpy.control(s)] for s in (P1, P2, P3)}
        assert xs[P1] == xs[P2] == xs[P3]
        assert xs[P1][1:51] == sorted(xs[P1][1:51])                             # in the order they were made
    run(body)


def test_sync_stops_copying_when_the_main_phone_is_not_running(stream_lab, lab, scrcpy, monkeypatch):
    """The person is looking at a frozen main screen; phones they can't see must not be tapped blind."""
    P1, P2, _, _ = stream_lab
    monkeypatch.setattr(stream, "RECOVER_SECONDS", 30)
    monkeypatch.setattr(stream, "RECOVER_POLL_SECONDS", 0.2)

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2])
        await leader.send({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5})
        assert await wait_for(lambda: len(scrcpy.control(P2)) >= 1)
        (lab["fake"] / "unplugged" / P1).touch()
        await until(leader, lambda i: i == {"t": "status", "state": "waiting"}, timeout=20)
        assert await wait_for(lambda: scrcpy.control(P2)[-1]["action"] == 1)     # no finger left down on a phone nobody is steering
        await leader.send({"t": "key", "a": "down", "code": 4})
        await asyncio.sleep(0.4)
        assert keys(scrcpy, P2) == []
    run(body)


def test_switching_sync_on_respects_the_start_cap(stream_lab, monkeypatch):
    P1, P2, P3, P4 = stream_lab
    state = {"active": 0, "peak": 0}
    original = stream.Session._do_start

    async def spy(self):
        if self.profile == "wall":
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
        try:
            await asyncio.sleep(0.2)
            return await original(self)
        finally:
            if self.profile == "wall":
                state["active"] -= 1
    monkeypatch.setattr(stream, "MAX_CONCURRENT_STARTS", 2)
    monkeypatch.setattr(stream.Session, "_do_start", spy)

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3, P4])
        assert state["peak"] == 2
    run(body)


# ---------- the WebSocket and its wiring ----------

SAME_ORIGIN = {"origin": "http://testserver"}


def ws_url(ident, profile="focus"):
    return f"/api/stream/{ident}?profile={profile}"


def recv(ws):
    """The next thing the server sent: bytes for a frame, a dict for an event. A close raises."""
    m = ws.receive()
    if m["type"] == "websocket.close":
        raise WebSocketDisconnect(m.get("code", 1000), m.get("reason"))
    return m["bytes"] if m.get("bytes") is not None else json.loads(m["text"])


def recv_until(ws, done, seconds=15):
    """Read until `done(item)`. Frames keep arriving, so the deadline is checked on every item."""
    seen, end = [], time.monotonic() + seconds
    while time.monotonic() < end:
        item = recv(ws)
        seen.append(item)
        if done(item):
            return seen
    raise AssertionError(f"nothing matched in {seconds}s; last {str(seen[-1:])[:100]}")


def poll(fn, seconds=8.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(0.05)
    return fn()


def test_ws_requires_login(anon, stream_lab):
    with anon.websocket_connect(ws_url(stream_lab[0]), headers=SAME_ORIGIN) as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            recv(ws)
    assert e.value.code == 4401


def test_ws_wrong_origin_rejected(client, stream_lab):
    with client.websocket_connect(ws_url(stream_lab[0]), headers={"origin": "http://evil.example"}) as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            recv(ws)
    assert e.value.code == 4403


def test_ws_missing_origin_rejected(client, stream_lab):
    with client.websocket_connect(ws_url(stream_lab[0])) as ws:
        with pytest.raises(WebSocketDisconnect) as e:
            recv(ws)
    assert e.value.code == 4403
    assert not servers()                                                      # nothing was started for it


def test_ws_forwarded_host_is_what_the_origin_must_match(client, stream_lab):
    """Behind `tailscale serve` the Host header is the local one; the browser's Origin is the public name."""
    headers = {"origin": "https://farm.tail1234.ts.net", "x-forwarded-host": "farm.tail1234.ts.net"}
    with client.websocket_connect(ws_url(stream_lab[0], "wall"), headers=headers) as ws:
        assert recv(ws)["t"] == "hello"


def test_ws_unknown_phone_4404(client, stream_lab):
    for ident in ("NOSUCHPHONE", "a b", "x;reboot"):
        with client.websocket_connect(ws_url(ident), headers=SAME_ORIGIN) as ws:
            with pytest.raises(WebSocketDisconnect) as e:
                recv(ws)
        assert e.value.code == 4404, ident


def test_ws_streams_binary_and_json(client, stream_lab, scrcpy):
    P1 = stream_lab[0]
    with client.websocket_connect(ws_url(P1), headers=SAME_ORIGIN) as ws:
        hello = recv(ws)
        assert hello["t"] == "hello" and hello["profile"] == "focus" and hello["name"] == f"fake-{P1}"
        assert recv(ws) == bytes([3]) + struct.pack(">II", 144, 256)
        seen = recv_until(ws, lambda i: kind(i) == 1)
        assert kind(seen[0]) == 0                                              # codec config comes before the key frame
        ws.send_text(json.dumps({"t": "ping", "n": 7}))
        assert {"t": "pong", "n": 7} in recv_until(ws, lambda i: i == {"t": "pong", "n": 7})
        ws.send_text(json.dumps({"t": "touch", "a": "down", "id": 0, "x": 0.25, "y": 0.75}))
        assert poll(lambda: scrcpy.control(P1))
        assert scrcpy.control(P1)[0]["type"] == "touch" and (scrcpy.control(P1)[0]["x"], scrcpy.control(P1)[0]["y"]) == (36, 192)


def test_ws_ignores_garbage_from_the_browser(client, stream_lab):
    with client.websocket_connect(ws_url(stream_lab[0]), headers=SAME_ORIGIN) as ws:
        recv(ws)
        for junk in ("not json", "[1, 2]", "null", '{"t": 5}', '{"t": "touch"}', "x" * 600_000):
            ws.send_text(junk)
        ws.send_bytes(b"\x00\x01")
        ws.send_text(json.dumps({"t": "ping", "n": 1}))
        assert {"t": "pong", "n": 1} in recv_until(ws, lambda i: i == {"t": "pong", "n": 1})


def test_ws_sync_event_roundtrip(client, stream_lab, scrcpy):
    P1, P2, _, _ = stream_lab
    with client.websocket_connect(ws_url(P1), headers=SAME_ORIGIN) as ws:
        recv(ws)
        ws.send_text(json.dumps({"t": "sync", "serials": [P2]}))
        ev = recv_until(ws, lambda i: isinstance(i, dict) and i.get("t") == "sync", seconds=20)[-1]
        assert ev == {"t": "sync", "active": [P2], "skipped": []}
        ws.send_text(json.dumps({"t": "touch", "a": "down", "id": 0, "x": 0.5, "y": 0.5}))
        assert poll(lambda: scrcpy.control(P1) and scrcpy.control(P2))
        assert scrcpy.control(P1)[0] == scrcpy.control(P2)[0]


def test_ws_closes_session_on_disconnect(client, stream_lab, monkeypatch):
    monkeypatch.setattr(stream, "IDLE_STOP_SECONDS", 0.2)
    with client.websocket_connect(ws_url(stream_lab[0], "wall"), headers=SAME_ORIGIN) as ws:
        recv(ws)
        assert [s["viewers"] for s in stream.sessions()] == [1]
    assert poll(lambda: stream.sessions() == [])
    assert poll(lambda: not servers())


def test_ws_a_busy_phone_is_a_closed_event_not_a_crash(client, stream_lab, lab):
    P1 = stream_lab[0]
    devices_file(lab, [(P1, "unauthorized", 310)])
    with client.websocket_connect(ws_url(P1), headers=SAME_ORIGIN) as ws:
        ev = recv(ws)
        assert ev["t"] == "closed" and ev["reason"] == "offline" and "unauthorized" in ev["detail"]
        with pytest.raises(WebSocketDisconnect) as e:
            recv(ws)
    assert e.value.code == 1000


def test_ws_over_the_limit_is_4429_with_the_reason_first(client, stream_lab, monkeypatch):
    monkeypatch.setattr(stream, "session_cap", cap(wall=0, focus=2))
    with client.websocket_connect(ws_url(stream_lab[0], "wall"), headers=SAME_ORIGIN) as ws:
        ev = recv(ws)
        assert ev["t"] == "closed" and ev["reason"] == "limit"
        with pytest.raises(WebSocketDisconnect) as e:
            recv(ws)
    assert e.value.code == 4429


def test_status_endpoint_needs_login_and_lists_sessions(anon, client, stream_lab):
    assert anon.get("/api/stream/status").status_code == 401
    r = client.get("/api/stream/status")
    assert r.status_code == 200
    assert r.json() == {"version": "5.0.1", "jar": True, "sessions": []}
    with client.websocket_connect(ws_url(stream_lab[1], "wall"), headers=SAME_ORIGIN) as ws:
        recv(ws)
        got = client.get("/api/stream/status").json()["sessions"]
        assert [(s["serial"], s["profile"], s["viewers"], s["state"]) for s in got] == [(stream_lab[1], "wall", 1, "running")]
    settings().scrcpy_jar.unlink()
    assert client.get("/api/stream/status").json()["jar"] is False


def test_csp_allows_same_origin_websocket(client):
    csp = client.get("/api/stream/status").headers["content-security-policy"]
    assert "connect-src 'self'" in csp


def test_csp_lets_the_page_play_its_own_live_video(client):
    """The plain-http engine plays the phone's video from a blob: URL; without media-src the page's CSP blocks it."""
    csp = client.get("/api/stream/status").headers["content-security-policy"]
    media = next(d for d in csp.split(";") if d.strip().startswith("media-src"))
    assert media.split()[1:] == ["'self'", "blob:"]


def test_app_shutdown_stops_phone_servers(stream_lab, lab, monkeypatch):
    """Stopping the dashboard must not leave scrcpy servers running on the phones."""
    monkeypatch.setattr(stream, "IDLE_STOP_SECONDS", 60)
    auth._failures.clear()
    auth.set_password("correct horse battery")
    stream.phones._lock = asyncio.Lock()
    with TestClient(app) as c:
        assert c.post("/api/login", json={"password": "correct horse battery"}).status_code == 200
        with c.websocket_connect(ws_url(stream_lab[0], "wall"), headers=SAME_ORIGIN) as ws:
            recv(ws)
        assert poll(lambda: servers())                                         # idle timer is 60 s: still running
    assert not servers()                                                       # the app's shutdown stopped it


# ---------- a server that dies without saying why ----------

SILENT_CRASH_LOG = """\
I/ActivityManager(  700): Start proc 12001:com.example.chat/u0a99 for service
E/chatty  ( 1234): uid=2000(shell) app_process identical 3 lines
F/libc    (11999): Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 11999 (main), pid 11999 (app_process)
E/other   (  555): unrelated trouble in some other app
F/DEBUG   (12010): Abort message: 'art/runtime/class_linker.cc:42] Check failed: dex version'
I/scrcpy  (11999): starting for {serial} on 192.168.7.20
"""


def test_a_server_that_aborts_without_a_word_is_explained_from_the_phones_crash_log(stream_lab, scrcpy):
    P1 = stream_lab[0]
    scrcpy.die(P1, "Aborted")
    scrcpy.logcat(P1, SILENT_CRASH_LOG.format(serial=P1))

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "focus")
        d = e.value.detail
        assert e.value.reason == "start-failed"
        assert d.startswith("The phone's scrcpy server didn't start: Aborted. Phone log: "), d
        assert "Fatal signal 6" in d and "Abort message" in d, d
        assert "unrelated trouble" not in d and "ActivityManager" not in d, "only the lines about the crash are kept"
        assert P1 not in d and "192.168.7.20" not in d, "no serial or address in text that gets pasted around"
        assert len(d) < 700, len(d)
    run(body)


def test_a_server_that_only_prints_its_device_line_and_stops_is_explained_from_the_phones_crash_log(stream_lab, scrcpy):
    """The Samsung phones in the field print `[server] INFO: Device: ...` and then go quiet. That line explains nothing,
    so the phone's own log is pulled, just as for a bare "Aborted"."""
    P1 = stream_lab[0]
    scrcpy.die(P1, "[server] INFO: Device: [samsung] samsung SM-A102U (Android 9)")
    scrcpy.logcat(P1, SILENT_CRASH_LOG.format(serial=P1))

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "focus")
        d = e.value.detail
        assert d.startswith("The phone's scrcpy server didn't start: [server] INFO: Device: [samsung] samsung SM-A102U (Android 9). Phone log: "), d
        assert "Fatal signal 6" in d and "unrelated trouble" not in d, d
    run(body)


def test_the_phones_harmless_property_warnings_do_not_push_the_real_reason_out_of_the_crash_log(stream_lab, scrcpy):
    """Pixel phones log `Access denied finding property` for the adb shell user all the time. Five of them in a row
    used to fill the whole report and hide the line that said why the server died."""
    P1 = stream_lab[0]
    scrcpy.die(P1, "Aborted")
    noise = 'W/libc    (12001): Access denied finding property "ro.vendor.example.prop"\n' * 8
    scrcpy.logcat(P1, "F/libc    (11999): Fatal signal 6 (SIGABRT), code -1 in tid 11999 (main), pid 11999 (app_process)\n" + noise)

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "focus")
        d = e.value.detail
        assert "Fatal signal 6" in d and "Access denied" not in d, d
    run(body)


def test_a_server_that_explains_itself_does_not_trigger_a_log_pull(stream_lab, scrcpy, lab):
    P1 = stream_lab[0]
    scrcpy.die(P1, "[server] ERROR: Could not open video stream")
    scrcpy.logcat(P1, SILENT_CRASH_LOG.format(serial=P1))

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "focus")
        assert "Could not open video stream" in e.value.detail and "Fatal signal" not in e.value.detail
        assert not log_lines(lab, "logcat"), "a server that already said why needs no log pull"
    run(body)


def test_an_unreadable_crash_log_leaves_the_plain_message(stream_lab, scrcpy):
    P1 = stream_lab[0]
    scrcpy.die(P1, "Aborted")
    scrcpy.logcat(P1, None)

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "focus")
        assert e.value.detail == "The phone's scrcpy server didn't start: Aborted"
    run(body)


def test_a_crash_log_full_of_matches_is_cut_to_the_last_few_lines(stream_lab, scrcpy):
    P1 = stream_lab[0]
    scrcpy.die(P1, "Aborted")
    scrcpy.logcat(P1, "".join(f"F/libc    ({n}): Fatal signal 6 number {n} " + "x" * 300 + "\n" for n in range(60)))

    async def body():
        with pytest.raises(stream.StreamError) as e:
            await stream.attach(P1, "focus")
        d = e.value.detail
        assert "number 59" in d and "number 0 " not in d, "the newest lines win"
        assert len(d) < 900, len(d)
    run(body)
