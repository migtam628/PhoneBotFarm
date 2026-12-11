"""The stream session manager: one phone-side server per watched phone, fanned out to many viewers.

Everything runs against the fake phone (tests/fake_scrcpy.py) through the fake adb. There are no
phones here, so these tests prove the plumbing, not the latency. Async tests use asyncio.run, like
test_platform.py: there is no pytest-asyncio in this project."""
import asyncio
import struct
import time

import psutil
import pytest

from app.config import settings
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


def test_limits(stream_lab, monkeypatch):
    P1, P2, P3, _ = stream_lab
    monkeypatch.setattr(stream, "MAX_SESSIONS", {"wall": 2, "focus": 1})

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


def test_scrcpy_jar_lives_in_the_state_folder():
    jar = settings().scrcpy_jar
    assert jar.name == f"scrcpy-server-{proto.VERSION}.jar"
    assert jar.parent.name == "state"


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
