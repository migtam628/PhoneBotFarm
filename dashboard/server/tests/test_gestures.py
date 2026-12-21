"""Gestures: a swipe, a tap, a pinch... sent to the main phone and to every phone that is ticked.

They run against the fake phone (tests/fake_scrcpy.py), which is 144 x 256 and writes down every control
message it gets. The fake has no screen, so these tests prove what was sent to the phone and in what order,
not what an app does with it. Every gesture is the same each time it is sent: nothing is random."""
import asyncio
import time

import pytest

from app.services import gestures, stream
from test_stream import devices_file, is_sync, main_screen, run, start_sync, take, wait_for

NAMES = ["swipe-up", "swipe-down", "swipe-left", "swipe-right", "tap", "double-tap", "long-press", "pinch-in", "pinch-out"]


@pytest.fixture(autouse=True)
def fast_clip(monkeypatch):
    monkeypatch.setenv("FAKE_SCRCPY_FPS", "300")


def touches(scrcpy, serial):
    return [m for m in scrcpy.control(serial) if m["type"] == "touch"]


def finished(scrcpy, serial, fingers=1):
    """True once the phone has had as many fingers put down as lifted, and some of each."""
    t = touches(scrcpy, serial)
    downs, ups = sum(m["action"] == 0 for m in t), sum(m["action"] == 1 for m in t)
    return downs >= fingers and downs == ups


def wait_until(fn, wait=10.0):
    """The same wait as test_stream.wait_for, for a test that is not async."""
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.05)
    return bool(fn())


def shape(scrcpy, serial):
    """What the phone was told, without the pointer numbers: action and position."""
    return [(m["action"], m["x"], m["y"]) for m in touches(scrcpy, serial)]


# ---------- what each gesture is ----------

def test_the_gestures_are_the_ones_the_page_offers():
    assert list(gestures.GESTURES) == NAMES


@pytest.mark.parametrize("name", NAMES)
def test_every_gesture_has_a_label_and_stays_on_the_screen(name):
    g = gestures.GESTURES[name]
    assert g.label and g.hint
    for step in gestures.plan(name):
        assert 0 <= step.x <= 1 and 0 <= step.y <= 1 and step.delay >= 0


@pytest.mark.parametrize("name", NAMES)
def test_every_gesture_is_the_same_every_time(name):
    assert gestures.plan(name) == gestures.plan(name)


@pytest.mark.parametrize("name", NAMES)
def test_every_finger_a_gesture_puts_down_it_lifts(name):
    steps = gestures.plan(name)
    for f in {s.finger for s in steps}:
        mine = [s.action for s in steps if s.finger == f]
        assert mine.count("down") == mine.count("up") and mine[0] == "down" and mine[-1] == "up"


def test_an_unknown_gesture_has_no_plan():
    with pytest.raises(KeyError):
        gestures.plan("shake")


# ---------- on the main phone ----------

def test_a_swipe_up_is_a_finger_down_a_run_of_moves_and_an_up(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "gesture", "g": "swipe-up"})
        assert await wait_for(lambda: finished(scrcpy, P1))
        got = touches(scrcpy, P1)
        assert [m["action"] for m in got] == [0] + [2] * (len(got) - 2) + [1]
        assert len(got) >= 6                                         # a drag, not a jump
        assert {m["pointer"] for m in got} == {0}
        assert (got[0]["x"], got[0]["y"]) == (72, 192)               # three quarters down, in the middle
        assert (got[-1]["x"], got[-1]["y"]) == (72, 64)              # one quarter down: the finger went up
        ys = [m["y"] for m in got]
        assert ys == sorted(ys, reverse=True)                        # and never came back
        assert {m["x"] for m in got} == {72}
        assert {(m["w"], m["h"]) for m in got} == {(144, 256)}
    run(body)


@pytest.mark.parametrize("name, axis, sign", [("swipe-down", "y", 1), ("swipe-left", "x", -1), ("swipe-right", "x", 1)])
def test_the_other_swipes_go_the_way_they_say(stream_lab, scrcpy, name, axis, sign):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "gesture", "g": name})
        assert await wait_for(lambda: finished(scrcpy, P1))
        got = touches(scrcpy, P1)
        a, b = got[0][axis], got[-1][axis]
        assert (b - a) * sign > 0
        other = "x" if axis == "y" else "y"
        assert got[0][other] == got[-1][other]                       # straight, not diagonal
    run(body)


def test_a_tap_is_one_press_and_release_in_the_middle(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "gesture", "g": "tap"})
        assert await wait_for(lambda: finished(scrcpy, P1))
        assert shape(scrcpy, P1) == [(0, 72, 128), (1, 72, 128)]
    run(body)


def test_a_double_tap_is_two_taps_in_the_same_place(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "gesture", "g": "double-tap"})
        assert await wait_for(lambda: len(touches(scrcpy, P1)) >= 4)
        assert shape(scrcpy, P1) == [(0, 72, 128), (1, 72, 128), (0, 72, 128), (1, 72, 128)]
    run(body)


def test_a_long_press_holds_the_finger_down_for_over_half_a_second(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        loop = asyncio.get_running_loop()
        t0 = loop.time()
        await leader.send({"t": "gesture", "g": "long-press"})
        assert await wait_for(lambda: touches(scrcpy, P1))
        assert not finished(scrcpy, P1)                              # still held a moment later
        assert await wait_for(lambda: finished(scrcpy, P1))
        assert loop.time() - t0 >= 0.5                               # Android calls a press long after 0.5 s
        assert shape(scrcpy, P1) == [(0, 72, 128), (1, 72, 128)]
    run(body)


@pytest.mark.parametrize("name, wider", [("pinch-out", True), ("pinch-in", False)])
def test_a_pinch_moves_two_fingers_apart_or_together(stream_lab, scrcpy, name, wider):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "gesture", "g": name})
        assert await wait_for(lambda: finished(scrcpy, P1, fingers=2))
        got = touches(scrcpy, P1)
        assert {m["pointer"] for m in got} == {0, 1}                 # two fingers, so two phone-side pointers
        first = {m["pointer"]: m for m in reversed(got) if m["action"] == 0}
        last = {m["pointer"]: m for m in got if m["action"] == 1}
        gap0 = abs(first[0]["x"] - first[1]["x"])
        gap1 = abs(last[0]["x"] - last[1]["x"])
        assert (gap1 > gap0) if wider else (gap1 < gap0)
        assert sum(m["action"] == 0 for m in got) == sum(m["action"] == 1 for m in got) == 2
    run(body)


def test_a_second_gesture_waits_for_the_first_to_finish(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "gesture", "g": "swipe-up"})
        await leader.send({"t": "gesture", "g": "swipe-down"})
        assert await wait_for(lambda: sum(m["action"] == 1 for m in touches(scrcpy, P1)) >= 2)
        actions = [m["action"] for m in touches(scrcpy, P1)]
        first_up = actions.index(1)
        assert actions[first_up + 1] == 0                            # the second starts only after the first lifted
        assert actions[:first_up].count(0) == 1 and actions[first_up + 1:].count(0) == 1
    run(body)


def test_a_person_touching_while_a_gesture_runs_keeps_their_own_finger(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "gesture", "g": "long-press"})
        assert await wait_for(lambda: touches(scrcpy, P1))
        for a in ("down", "up"):
            await leader.send({"t": "touch", "a": a, "id": 0, "x": 0.1, "y": 0.1})
        assert await wait_for(lambda: finished(scrcpy, P1, fingers=2))
        got = touches(scrcpy, P1)
        assert {m["pointer"] for m in got} == {0, 1}                 # the gesture did not take the person's finger
        assert sum(m["action"] == 0 for m in got) == sum(m["action"] == 1 for m in got) == 2
    run(body)


# ---------- what is ignored ----------

@pytest.mark.parametrize("msg", [
    {"t": "gesture", "g": "shake"}, {"t": "gesture"}, {"t": "gesture", "g": 4}, {"t": "gesture", "g": None},
    {"t": "gesture", "g": ["tap"]}, {"t": "gesture", "g": "TAP"}, {"t": "gesture", "g": "tap; reboot"},
])
def test_a_bad_gesture_message_does_nothing(stream_lab, scrcpy, msg):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send(msg)
        await leader.send({"t": "ping", "n": 3})
        await asyncio.sleep(0.4)
        assert scrcpy.control(P1) == []
        assert (await leader.next()) is not None                     # and the viewer is still alive
    run(body)


def test_a_wall_tile_may_look_but_not_gesture(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        w = await stream.attach(P1, "wall")
        await take(w, 3)
        await w.send({"t": "gesture", "g": "tap"})
        await asyncio.sleep(0.4)
        assert scrcpy.control(P1) == []
    run(body)


def test_a_gesture_before_the_picture_size_is_known_leaves_no_finger(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        v = await stream.attach(P1, "focus")                         # attached, but nothing read yet
        v.session.width = v.session.height = 0
        await v.send({"t": "gesture", "g": "tap"})
        await asyncio.sleep(0.3)
        assert touches(scrcpy, P1) == []
    run(body)


@pytest.mark.parametrize("name", ["long-press", "double-tap"])
def test_closing_the_tab_in_the_middle_of_a_gesture_lifts_the_finger(stream_lab, scrcpy, name):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        await leader.send({"t": "gesture", "g": name})
        assert await wait_for(lambda: touches(scrcpy, P1))
        await stream.detach(leader)
        assert await wait_for(lambda: finished(scrcpy, P1))
        await asyncio.sleep(0.9)                                     # the rest of the plan must not run
        assert shape(scrcpy, P1) == [(0, 72, 128), (1, 72, 128)]
    run(body)


def test_a_flood_of_gestures_is_cut_to_a_short_queue(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        leader = await main_screen(P1)
        for _ in range(40):
            await leader.send({"t": "gesture", "g": "tap"})
        assert await wait_for(lambda: finished(scrcpy, P1))
        await asyncio.sleep(0.8)
        downs = sum(m["action"] == 0 for m in touches(scrcpy, P1))
        assert 1 <= downs <= stream.GESTURE_QUEUE + 1
        assert finished(scrcpy, P1)
    run(body)


# ---------- with "Control all phones" on ----------

def test_a_gesture_goes_to_every_ticked_phone_and_no_other(stream_lab, scrcpy):
    P1, P2, P3, P4 = stream_lab

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        await leader.send({"t": "gesture", "g": "swipe-up"})
        assert await wait_for(lambda: all(finished(scrcpy, s) for s in (P1, P2, P3)))
        main = scrcpy.control(P1)
        assert scrcpy.control(P2) == main and scrcpy.control(P3) == main
        await asyncio.sleep(0.3)
        assert scrcpy.control(P4) == []
    run(body)


def test_a_gesture_skips_a_phone_that_is_turned_sideways(stream_lab, scrcpy):
    """A swipe up on a phone lying on its side is not a swipe up for the person looking at the main phone."""
    P1, P2, P3, _ = stream_lab

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        scrcpy.rotate(P2)
        await until_skipped(leader, P2)
        await leader.send({"t": "gesture", "g": "tap"})
        assert await wait_for(lambda: finished(scrcpy, P1) and finished(scrcpy, P3))
        await asyncio.sleep(0.3)
        assert touches(scrcpy, P2) == []
    run(body)


async def until_skipped(leader, serial):
    from test_stream import until
    return await until(leader, lambda i: is_sync(i) and any(s["serial"] == serial for s in i["skipped"]), timeout=20)


def test_a_queued_gesture_is_not_played_on_a_phone_that_was_turned_while_it_waited(stream_lab, scrcpy, monkeypatch):
    """Two long presses queue up on every phone. If a follower is turned sideways during the first, the second
    must not put a finger down on it, though it was fine when it was queued."""
    P1, P2, P3, _ = stream_lab
    monkeypatch.setattr(gestures, "HOLD_SECONDS", 1.5)      # a long first press, so a slow machine still turns the phone inside it

    def downs(serial):
        return sum(m["action"] == 0 for m in touches(scrcpy, serial))

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2, P3])
        await leader.send({"t": "gesture", "g": "long-press"})
        await leader.send({"t": "gesture", "g": "long-press"})
        assert await wait_for(lambda: downs(P2) == 1)           # the first press is down on the follower
        scrcpy.rotate(P2)
        await until_skipped(leader, P2)
        assert await wait_for(lambda: downs(P1) == 2 and downs(P3) == 2 and finished(scrcpy, P1, 2) and finished(scrcpy, P3, 2), wait=15)
        await asyncio.sleep(0.3)
        assert downs(P2) == 1 and finished(scrcpy, P2)          # only the first press, and it came up again
    run(body)


def test_a_queued_gesture_is_not_played_on_a_follower_once_the_main_phone_has_stopped(stream_lab, lab, scrcpy, monkeypatch):
    """The main screen freezes (its phone is unplugged) while a gesture is playing and another is queued. Nobody is
    steering any more, so the follower must lift its finger and not put another one down."""
    P1, P2, _, _ = stream_lab
    monkeypatch.setattr(gestures, "HOLD_SECONDS", 1.5)
    monkeypatch.setattr(stream, "RECOVER_SECONDS", 30)
    monkeypatch.setattr(stream, "RECOVER_POLL_SECONDS", 0.2)

    def downs(serial):
        return sum(m["action"] == 0 for m in touches(scrcpy, serial))

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2])
        await leader.send({"t": "gesture", "g": "long-press"})
        await leader.send({"t": "gesture", "g": "long-press"})
        assert await wait_for(lambda: downs(P2) == 1)
        (lab["fake"] / "unplugged" / P1).touch()
        from test_stream import until
        await until(leader, lambda i: i == {"t": "status", "state": "waiting"}, timeout=20)
        assert await wait_for(lambda: finished(scrcpy, P2))
        await asyncio.sleep(2.0)                                # longer than the press: the queued one would have started
        assert downs(P2) == 1 and finished(scrcpy, P2)
    run(body)


def test_a_gesture_the_main_phone_dropped_is_not_sent_to_the_followers(stream_lab, scrcpy, monkeypatch):
    """The main phone's queue is full, so it drops the next gesture. A follower that was sideways until now (and so
    has an empty queue) must not play what the main phone refused."""
    P1, P2, _, _ = stream_lab
    monkeypatch.setattr(gestures, "HOLD_SECONDS", 3.0)       # the queue stays full for the whole test

    async def body():
        from test_stream import until
        leader = await main_screen(P1)
        await start_sync(leader, [P2])
        scrcpy.rotate(P2)
        await until_skipped(leader, P2)
        for _ in range(stream.GESTURE_QUEUE + 1):            # the one playing and the whole queue
            await leader.send({"t": "gesture", "g": "long-press"})
        scrcpy.unrotate(P2)
        await until(leader, lambda i: is_sync(i, active=[P2]), timeout=20)
        await leader.send({"t": "gesture", "g": "swipe-up"})   # dropped by the main phone
        await asyncio.sleep(1.0)
        assert touches(scrcpy, P2) == []
        assert sum(m["action"] == 0 for m in touches(scrcpy, P1)) == 1      # the main phone is still on its first press
    run(body)


def test_turning_sync_off_in_the_middle_of_a_gesture_lifts_every_finger(stream_lab, scrcpy):
    P1, P2, _, _ = stream_lab

    async def body():
        leader = await main_screen(P1)
        await start_sync(leader, [P2])
        await leader.send({"t": "gesture", "g": "long-press"})
        assert await wait_for(lambda: touches(scrcpy, P2))
        await leader.send({"t": "sync", "serials": []})
        assert await wait_for(lambda: finished(scrcpy, P2))
        await asyncio.sleep(0.9)
        assert shape(scrcpy, P2) == [(0, 72, 128), (1, 72, 128)]
    run(body)


# ---------- from the wall, with no main phone ----------

def test_the_wall_sends_a_gesture_to_the_phones_it_names(stream_lab, scrcpy):
    P1, P2, P3, P4 = stream_lab

    async def body():
        t0 = asyncio.get_running_loop().time()
        results = await stream.broadcast_gesture("swipe-up", [P1, P3])
        assert results == [{"serial": P1, "ok": True, "message": "done"}, {"serial": P3, "ok": True, "message": "done"}]
        assert asyncio.get_running_loop().time() - t0 >= gestures.DRAG_SECONDS    # it answers when the gesture is over
        assert await wait_for(lambda: finished(scrcpy, P1) and finished(scrcpy, P3))
        assert scrcpy.control(P1) == scrcpy.control(P3)
        assert scrcpy.control(P2) == [] and scrcpy.control(P4) == []
        assert (touches(scrcpy, P1)[0]["x"], touches(scrcpy, P1)[0]["y"]) == (72, 192)
    run(body)


def test_the_wall_gesture_lets_go_of_the_phones_when_it_is_done(stream_lab, scrcpy, monkeypatch):
    P1 = stream_lab[0]
    monkeypatch.setattr(stream, "IDLE_STOP_SECONDS", 0.2)

    async def body():
        await stream.broadcast_gesture("tap", [P1])
        assert await wait_for(lambda: stream.sessions() == [], wait=10)      # nobody is watching: it stops
    run(body)


def test_the_wall_gesture_reuses_a_stream_that_is_already_up(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        watcher = await stream.attach(P1, "wall")
        await take(watcher, 3)
        await stream.broadcast_gesture("tap", [P1])
        assert len(stream.sessions()) == 1
        assert await wait_for(lambda: finished(scrcpy, P1))
        await stream.detach(watcher)
    run(body)


def test_the_wall_gesture_says_why_a_phone_was_left_out(stream_lab, scrcpy, lab):
    P1, P2, P3, _ = stream_lab

    async def body():
        devices_file(lab, [(P1, "device", 310), (P2, "offline", 310), (P3, "device", 450)])
        results = await stream.broadcast_gesture("tap", [P1, P2, P3])
        by = {r["serial"]: r for r in results}
        assert by[P1]["ok"] is True
        assert by[P2]["ok"] is False and "isn't ready" in by[P2]["message"]
        assert by[P3]["ok"] is False and "warm" in by[P3]["message"]
        assert [r["serial"] for r in results] == [P1, P2, P3]                # in the order asked
        assert touches(scrcpy, P2) == [] and touches(scrcpy, P3) == []
    run(body)


def test_the_wall_gesture_names_each_phone_once(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        results = await stream.broadcast_gesture("tap", [P1, P1])
        assert [r["serial"] for r in results] == [P1]
        assert await wait_for(lambda: len(touches(scrcpy, P1)) >= 2)
        await asyncio.sleep(0.2)
        assert len(touches(scrcpy, P1)) == 2                                   # one tap, not two
    run(body)


def test_the_wall_gesture_refuses_an_unknown_name(stream_lab, scrcpy):
    async def body():
        with pytest.raises(KeyError):
            await stream.broadcast_gesture("shake", [stream_lab[0]])
        assert scrcpy.control(stream_lab[0]) == []
    run(body)


# ---------- the web address ----------

def test_the_gesture_address_sends_it_and_answers_when_it_is_over(client, stream_lab, scrcpy, monkeypatch):
    monkeypatch.setenv("FAKE_SCRCPY_RECORD_DELAY", "0.4")      # the fake phone is another process: it writes down what it got a moment later
    P1, P2, P3, _ = stream_lab
    r = client.post("/api/phones/gesture", json={"gesture": "swipe-left", "serials": [P1, P2]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert [x["ok"] for x in body["results"]] == [True, True]
    assert body["message"] == "Swipe left: done on 2 of 2 phones."
    assert wait_until(lambda: finished(scrcpy, P1) and finished(scrcpy, P2))
    assert touches(scrcpy, P3) == []


def test_the_gesture_address_reports_a_phone_that_could_not_take_it(client, stream_lab, scrcpy, lab):
    P1, P2, _, _ = stream_lab
    devices_file(lab, [(P1, "device", 310), (P2, "offline", 310)])
    r = client.post("/api/phones/gesture", json={"gesture": "tap", "serials": [P1, P2]})
    assert r.status_code == 200
    body = r.json()
    assert [x["ok"] for x in body["results"]] == [True, False]
    assert body["message"] == "Tap: done on 1 of 2 phones."


@pytest.mark.parametrize("body, status", [
    ({"gesture": "shake", "serials": ["x"]}, 400),
    ({"gesture": "tap", "serials": []}, 400),
    ({"gesture": "tap"}, 400),
    ({"serials": ["x"]}, 422),
    ({"gesture": "tap", "serials": ["../etc"]}, 400),
    ({"gesture": "tap", "serials": [f"P{i}" for i in range(101)]}, 422),
])
def test_the_gesture_address_refuses_what_makes_no_sense(client, stream_lab, scrcpy, body, status):
    r = client.post("/api/phones/gesture", json=body)
    assert r.status_code == status, r.text
    assert all(scrcpy.control(s) == [] for s in stream_lab)


def test_the_gesture_address_needs_a_sign_in(anon, stream_lab):
    r = anon.post("/api/phones/gesture", json={"gesture": "tap", "serials": [stream_lab[0]]})
    assert r.status_code == 401


def test_the_page_offers_the_same_gestures_with_the_same_names():
    """The page keeps its own list (gestures.ts) so its buttons never wait on a request. This keeps the two lists one list."""
    import re
    from pathlib import Path
    text = (Path(__file__).resolve().parents[2] / "web" / "src" / "gestures.ts").read_text(encoding="utf-8")
    page = re.findall(r'key:\s*"([^"]+)",\s*label:\s*"([^"]+)",\s*hint:\s*"([^"]+)"', text)
    assert page == [(k, g.label, g.hint) for k, g in gestures.GESTURES.items()]
