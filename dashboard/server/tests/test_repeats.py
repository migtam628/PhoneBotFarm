"""Repeating gestures: the same gesture on the same phones every so many seconds, until it is stopped.

The interval is fixed (no jitter), the first run is at once, and a run never starts while the one before it is
still playing. Nothing is remembered when the dashboard stops: it never starts swiping on its own after a reboot.
Real time is used with a shortened minimum interval, so these tests take a few seconds each at most."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from app import auth
from app.main import app
from app.services import phones, repeats, stream
from conftest import PASSWORD
from test_gestures import finished, touches
from test_stream import devices_file, wait_for


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setenv("FAKE_SCRCPY_FPS", "300")
    monkeypatch.setenv("FAKE_SCRCPY_START_DELAY", "0.9")                     # a slow CI machine: a phone takes most of a second to show a picture
    monkeypatch.setattr(repeats, "MIN_EVERY", 0.2)


def run(body):
    async def go():
        try:
            return await body()
        finally:
            await repeats.stop_all()
            await stream.shutdown()
    return asyncio.run(go())


def taps(scrcpy, serial):
    return sum(m["action"] == 0 for m in touches(scrcpy, serial))


# ---------- the loop ----------

def test_a_repeat_plays_at_once_and_does_not_wait_for_a_whole_interval_first(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        info = await repeats.start("tap", [P1], 60)                          # a minute apart: waiting that long first would never show up in time
        assert info["gesture"] == "tap" and info["every"] == 60 and info["serials"] == [P1]
        assert await wait_for(lambda: taps(scrcpy, P1) >= 1, wait=10)
        assert await wait_for(lambda: finished(scrcpy, P1))                  # and the tap was lifted again
    run(body)


def test_a_repeat_plays_again_every_interval(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        t0 = time.monotonic()
        await repeats.start("tap", [P1], 1.0)
        seen = {}                                                            # when the phone had been tapped n times
        while len(seen) < 3 and time.monotonic() - t0 < 15:
            for n in (1, 2, 3):
                if n not in seen and taps(scrcpy, P1) >= n:
                    seen[n] = time.monotonic()
            await asyncio.sleep(0.02)
        assert len(seen) == 3
        assert 0.6 <= seen[3] - seen[2] <= 1.6                               # one about every second, however long the first one took to start
        assert await wait_for(lambda: finished(scrcpy, P1))                  # and each tap was lifted again
        [r] = repeats.listing()
        assert r["runs"] >= 2 and r["last"]["ok"] == 1 and r["last"]["total"] == 1
    run(body)


def test_a_repeat_says_what_it_is_and_what_it_did_last(stream_lab, scrcpy):
    P1, P2, _, _ = stream_lab

    async def body():
        info = await repeats.start("swipe-up", [P1, P2], 30)
        assert await wait_for(lambda: repeats.listing() and repeats.listing()[0]["last"], wait=10)
        [r] = repeats.listing()
        assert r["id"] == info["id"]
        assert (r["gesture"], r["label"], r["serials"], r["every"]) == ("swipe-up", "Swipe up", [P1, P2], 30)
        assert r["runs"] == 1 and r["last"]["message"] == "Swipe up: done on 2 of 2 phones."
        assert isinstance(r["last"]["at"], float) and 0 <= r["next_in"] <= 30 and r["running"] is False
    run(body)


def test_stopping_ends_it_and_nothing_more_is_sent(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        info = await repeats.start("tap", [P1], 0.4)
        assert await wait_for(lambda: taps(scrcpy, P1) >= 2, wait=5)
        await repeats.stop(info["id"])
        assert repeats.listing() == []
        assert await wait_for(lambda: finished(scrcpy, P1))
        n = taps(scrcpy, P1)
        await asyncio.sleep(1.2)
        assert taps(scrcpy, P1) == n
        with pytest.raises(repeats.NotFound):
            await repeats.stop(info["id"])
    run(body)


def test_stopping_in_the_middle_of_a_gesture_lifts_the_finger(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        info = await repeats.start("long-press", [P1], 5)
        assert await wait_for(lambda: touches(scrcpy, P1), wait=5)
        await repeats.stop(info["id"])
        assert await wait_for(lambda: finished(scrcpy, P1))
    run(body)


def test_a_phone_that_cannot_take_it_is_reported_and_the_rest_carry_on(stream_lab, scrcpy, lab):
    P1, P2, _, _ = stream_lab

    async def body():
        devices_file(lab, [(P1, "device", 310), (P2, "offline", 310)])
        await repeats.start("tap", [P1, P2], 0.5)
        assert await wait_for(lambda: repeats.listing() and repeats.listing()[0]["runs"] >= 2, wait=10)
        [r] = repeats.listing()
        assert (r["last"]["ok"], r["last"]["total"]) == (1, 2)
        assert r["last"]["message"] == "Tap: done on 1 of 2 phones."
        assert taps(scrcpy, P2) == 0
    run(body)


def test_a_run_never_starts_while_the_one_before_is_still_playing(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        await repeats.start("long-press", [P1], 0.2)                           # asks for a run far more often than one takes
        assert await wait_for(lambda: len(touches(scrcpy, P1)) >= 4, wait=15)  # two presses, however long the phone took to start
        await asyncio.sleep(1.0)                                               # and a little longer, in case a second press starts too soon
        acts = [m["action"] for m in touches(scrcpy, P1)]
        assert 4 <= len(acts) <= 8
        assert all(acts[i] == i % 2 for i in range(len(acts)))                 # down, up, down, up: never two fingers
    run(body)


def test_two_repeats_are_two_repeats(stream_lab, scrcpy):
    P1, P2, _, _ = stream_lab

    async def body():
        a = await repeats.start("tap", [P1], 5)
        b = await repeats.start("swipe-down", [P2], 5)
        assert a["id"] != b["id"]
        assert await wait_for(lambda: finished(scrcpy, P1) and finished(scrcpy, P2), wait=10)
        assert [r["gesture"] for r in repeats.listing()] == ["tap", "swipe-down"]
        await repeats.stop(a["id"])
        assert [r["gesture"] for r in repeats.listing()] == ["swipe-down"]
    run(body)


def test_stop_all_stops_every_repeat(stream_lab, scrcpy):
    P1, P2, _, _ = stream_lab

    async def body():
        await repeats.start("tap", [P1], 0.3)
        await repeats.start("tap", [P2], 0.3)
        assert await wait_for(lambda: taps(scrcpy, P1) >= 1 and taps(scrcpy, P2) >= 1, wait=15)   # both phones have been tapped
        await repeats.stop_all()
        assert repeats.listing() == []
        assert await wait_for(lambda: finished(scrcpy, P1) and finished(scrcpy, P2))
        n = (taps(scrcpy, P1), taps(scrcpy, P2))
        await asyncio.sleep(1.0)
        assert (taps(scrcpy, P1), taps(scrcpy, P2)) == n
    run(body)


# ---------- what is refused ----------

@pytest.mark.parametrize("gesture, serials, every, why", [
    ("shake", ["x"], 30, "gesture"),
    ("tap", [], 30, "phone"),
    ("tap", ["x"], 0.1, "seconds"),
    ("tap", ["x"], 0, "seconds"),
    ("tap", ["x"], -5, "seconds"),
    ("tap", ["x"], repeats.MAX_EVERY + 1, "seconds"),
    ("tap", ["x"], float("nan"), "seconds"),
    ("tap", ["x"], float("inf"), "seconds"),
])
def test_a_repeat_that_makes_no_sense_is_refused(stream_lab, scrcpy, gesture, serials, every, why):
    async def body():
        with pytest.raises(repeats.RepeatError) as e:
            await repeats.start(gesture, serials, every)
        assert why in str(e.value)
        assert repeats.listing() == []
    run(body)


def test_there_is_a_limit_on_repeats(stream_lab, scrcpy, monkeypatch):
    monkeypatch.setattr(repeats, "MAX_REPEATS", 2)

    async def body():
        await repeats.start("tap", [stream_lab[0]], 30)
        await repeats.start("tap", [stream_lab[1]], 30)
        with pytest.raises(repeats.RepeatError) as e:
            await repeats.start("tap", [stream_lab[2]], 30)
        assert "Stop one" in str(e.value)
    run(body)


def test_the_same_phone_is_named_once(stream_lab, scrcpy):
    P1 = stream_lab[0]

    async def body():
        info = await repeats.start("tap", [P1, P1], 30)
        assert info["serials"] == [P1]
    run(body)


# ---------- the web address ----------

def wait_until(fn, wait=10.0):
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.05)
    return bool(fn())


def test_the_web_address_starts_lists_and_stops_a_repeat(client, stream_lab, scrcpy):
    P1, P2, P3, _ = stream_lab
    r = client.post("/api/repeats", json={"gesture": "swipe-up", "serials": [P1, P2], "every": 30})
    assert r.status_code == 200, r.text
    rid = r.json()["id"]
    assert r.json()["message"] == "Swipe up every 30 seconds on 2 phones."
    assert wait_until(lambda: finished(scrcpy, P1) and finished(scrcpy, P2))             # the first run is at once
    assert touches(scrcpy, P3) == []
    [item] = client.get("/api/repeats").json()["repeats"]
    assert item["id"] == rid and item["gesture"] == "swipe-up" and item["every"] == 30 and item["serials"] == [P1, P2]
    assert wait_until(lambda: client.get("/api/repeats").json()["repeats"][0]["runs"] >= 1)
    d = client.delete(f"/api/repeats/{rid}")
    assert d.status_code == 200 and d.json()["message"] == "Stopped Swipe up every 30 seconds."
    assert client.get("/api/repeats").json() == {"repeats": []}
    assert client.delete(f"/api/repeats/{rid}").status_code == 404


def test_one_phone_reads_as_one_phone(client, stream_lab):
    r = client.post("/api/repeats", json={"gesture": "tap", "serials": [stream_lab[0]], "every": 60})
    assert r.json()["message"] == "Tap every 60 seconds on 1 phone."


@pytest.mark.parametrize("body, status", [
    ({"gesture": "shake", "serials": ["x"], "every": 30}, 400),
    ({"gesture": "tap", "serials": [], "every": 30}, 400),
    ({"gesture": "tap", "serials": ["x"], "every": 4}, 400),
    ({"gesture": "tap", "serials": ["x"], "every": 3601}, 400),
    ({"gesture": "tap", "serials": ["../etc"], "every": 30}, 400),
    ({"gesture": "tap", "serials": ["x"]}, 422),
    ({"gesture": "tap", "serials": ["x"], "every": "soon"}, 422),
    ({"gesture": "tap", "serials": [f"P{i}" for i in range(101)], "every": 30}, 422),
])
def test_the_web_address_refuses_what_makes_no_sense(client, stream_lab, scrcpy, monkeypatch, body, status):
    monkeypatch.setattr(repeats, "MIN_EVERY", 5.0)                        # the real floor, not the shortened one the loop tests use
    r = client.post("/api/repeats", json=body)
    assert r.status_code == status, r.text
    assert client.get("/api/repeats").json() == {"repeats": []}


def test_the_web_address_needs_a_sign_in(anon, stream_lab):
    assert anon.get("/api/repeats").status_code == 401
    assert anon.post("/api/repeats", json={"gesture": "tap", "serials": [stream_lab[0]], "every": 30}).status_code == 401
    assert anon.delete("/api/repeats/x").status_code == 401


def test_stopping_the_dashboard_stops_every_repeat(lab, stream_lab, scrcpy):
    auth._failures.clear()
    auth.set_password(PASSWORD)
    phones._lock = asyncio.Lock()
    with TestClient(app) as c:
        assert c.post("/api/login", json={"password": PASSWORD}).status_code == 200
        c.headers["X-PF-Request"] = "1"
        assert c.post("/api/repeats", json={"gesture": "tap", "serials": [stream_lab[0]], "every": 30}).status_code == 200
        assert len(repeats.listing()) == 1
    assert repeats.listing() == []
