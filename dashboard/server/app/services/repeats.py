"""Repeats: the same gesture on the same phones every so many seconds, until it is stopped.

A fixed timer for the lab, not a random one: the first run is at once, then one run every `every` seconds
counted from the start of the one before. A run never starts while the one before it is still playing; if a
run overruns, the ticks it missed are skipped rather than piled up. Repeats live in memory only: stopping
the dashboard stops them all, so no phone starts swiping by itself after a reboot.
"""
from __future__ import annotations

import asyncio
import logging
import math
import secrets
import time

from . import gestures, stream

log = logging.getLogger(__name__)

MIN_EVERY = 5.0         # seconds; a gesture and a stream start fit well inside this
MAX_EVERY = 3600.0
MAX_REPEATS = 10


class RepeatError(ValueError):
    pass


class NotFound(KeyError):
    pass


class _Repeat:
    def __init__(self, gesture: str, serials: list[str], every: float) -> None:
        self.id = secrets.token_hex(4)
        self.gesture = gesture
        self.serials = serials
        self.every = every
        self.runs = 0
        self.running = False
        self.last: dict | None = None
        self.next_at: float | None = None       # time.monotonic() of the next run
        self.task: asyncio.Task | None = None

    def info(self) -> dict:
        now = time.monotonic()
        wait = 0.0 if self.running or self.next_at is None else max(0.0, self.next_at - now)
        return {"id": self.id, "gesture": self.gesture, "label": gestures.GESTURES[self.gesture].label,
                "serials": list(self.serials), "every": self.every, "runs": self.runs,
                "running": self.running, "last": dict(self.last) if self.last else None,
                "next_in": round(wait, 1)}


_repeats: dict[str, _Repeat] = {}


def seconds(n: float) -> str:
    """'30 seconds', '1 second', '0.6 seconds'."""
    return f"{n:g} second{'' if n == 1 else 's'}"


def describe(item: dict) -> str:
    return f"{item['label']} every {seconds(item['every'])}"


def listing() -> list[dict]:
    return [r.info() for r in _repeats.values()]


async def start(gesture: str, serials: list[str], every: float) -> dict:
    if gesture not in gestures.GESTURES:
        raise RepeatError("That isn't a gesture the dashboard knows.")
    order: list[str] = []
    for s in serials:
        if s not in order:
            order.append(s)
    if not order:
        raise RepeatError("Pick at least one phone.")
    if isinstance(every, bool) or not isinstance(every, (int, float)) or not math.isfinite(every) \
            or not MIN_EVERY <= every <= MAX_EVERY:
        raise RepeatError(f"Pick a gap between {seconds(MIN_EVERY)} and {seconds(MAX_EVERY)}.")
    if len(_repeats) >= MAX_REPEATS:
        raise RepeatError(f"{MAX_REPEATS} repeats are already running. Stop one first.")
    r = _Repeat(gesture, order, every)
    _repeats[r.id] = r
    r.task = asyncio.create_task(_loop(r))
    return r.info()


async def stop(rid: str) -> dict:
    """Stop one repeat and wait until its gesture, if one is playing, has let go of the phones."""
    r = _repeats.pop(rid, None)
    if r is None:
        raise NotFound(rid)
    info = r.info()
    await _end(r)
    return info


async def stop_all() -> None:
    items = list(_repeats.values())
    _repeats.clear()
    for r in items:
        await _end(r)


async def _end(r: _Repeat) -> None:
    if r.task is not None:
        r.task.cancel()
        await asyncio.wait({r.task})


async def _loop(r: _Repeat) -> None:
    label = gestures.GESTURES[r.gesture].label
    n = len(r.serials)
    while True:
        started = time.monotonic()
        r.running = True
        try:
            results = await stream.broadcast_gesture(r.gesture, r.serials)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("repeat %s (%s) failed", r.id, r.gesture)
            results = [{"serial": s, "ok": False, "message": "The run failed."} for s in r.serials]
        ok = sum(1 for x in results if x["ok"])
        bad = next((x["message"] for x in results if not x["ok"]), None)
        r.last = {"at": time.time(), "ok": ok, "total": n, "problem": bad,
                  "message": f"{label}: done on {ok} of {n} phone{'' if n == 1 else 's'}."}
        r.runs += 1
        r.running = False
        # The next tick is a whole number of intervals after this run began, and always still ahead.
        ticks = math.floor((time.monotonic() - started) / r.every) + 1
        r.next_at = started + ticks * r.every
        await asyncio.sleep(max(0.0, r.next_at - time.monotonic()))
