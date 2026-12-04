"""Port-mapping wizard (guide 7.3), driven from the browser.

The user unplugs one cable at a time in port order. A background task watches adb,
sees which serial disappeared, records it for the current port, waits for it to come
back, and moves on. Nothing is written until the user presses Save.
"""
from __future__ import annotations

import asyncio

from . import adb, phones

_state: dict = {"phase": "idle"}
_task: asyncio.Task | None = None


def state() -> dict:
    return dict(_state)


def _reset(**kw) -> None:
    _state.clear()
    _state.update(kw)


async def start(ports: int | None = None, first: int = 1) -> dict:
    global _task
    await cancel()
    devs = await adb.devices()
    if not devs:
        raise adb.AdbError("No phones found. Plug them in and check USB debugging.")
    models = {d["serial"]: d["model"] for d in devs}
    n = ports or len(devs)
    _reset(phase="unplug", first=first, last=first + n - 1, port=first,
           all=[d["serial"] for d in devs], models=models, assignments=[],
           waiting_for=None, message=f"Unplug the cable in hub port {first}.")
    _task = asyncio.create_task(_watch())
    return state()


async def _missing() -> list[str]:
    now = {d["serial"] for d in await adb.devices()}
    return [s for s in _state["all"] if s not in now]


async def _watch() -> None:
    try:
        while _state.get("phase") in ("unplug", "replug"):
            await asyncio.sleep(1)
            try:
                miss = await _missing()
            except adb.AdbError as e:
                _state["message"] = f"adb problem: {e}"
                continue
            if _state["phase"] == "unplug":
                done = {a["serial"] for a in _state["assignments"]}
                if len(miss) > 1:
                    _state["message"] = "More than one phone is unplugged. Plug them all back in."
                elif len(miss) == 1:
                    s = miss[0]
                    if s in done:
                        label = next(a["label"] for a in _state["assignments"] if a["serial"] == s)
                        _state["message"] = f"That phone is already {label}. Plug it back in and unplug port {_state['port']}."
                    else:
                        port = _state["port"]
                        label = f"PF-{port:02d}"
                        _state["assignments"].append({"port": port, "label": label, "serial": s,
                                                      "model": _state["models"].get(s, "")})
                        _state.update(phase="replug", waiting_for=s,
                                      message=f"Got it: {label} is {s}. Plug it back in.")
            elif _state["phase"] == "replug":
                if _state["waiting_for"] not in miss:
                    _advance()
    except asyncio.CancelledError:
        pass


def _advance() -> None:
    nxt = _state["port"] + 1
    if nxt > _state["last"]:
        _state.update(phase="review", waiting_for=None,
                      message="All ports done. Check the list, then save.")
    else:
        _state.update(phase="unplug", port=nxt, waiting_for=None,
                      message=f"Unplug the cable in hub port {nxt}.")


def skip() -> dict:
    if _state.get("phase") in ("unplug", "replug"):
        _advance()
    return state()


async def save() -> dict:
    if not _state.get("assignments"):
        raise adb.AdbError("Nothing mapped yet.")
    rows = [{"label": a["label"], "serial": a["serial"], "port": a["port"], "notes": a["model"]}
            for a in sorted(_state["assignments"], key=lambda a: a["port"])]
    backup = phones.write_csv(rows)
    phones.invalidate()
    await cancel(keep=True)
    _state.update(phase="saved", message=f"Saved {len(rows)} phones to phones.csv."
                  + (f" The old file was kept as {backup.name}." if backup else ""))
    return state()


async def cancel(keep: bool = False) -> dict:
    global _task
    if _task and not _task.done():
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
    _task = None
    if not keep:
        _reset(phase="idle")
    return state()
