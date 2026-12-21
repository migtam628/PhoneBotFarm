"""The lab's phones: adb state merged with phones.csv labels, plus quick actions."""
from __future__ import annotations

import asyncio
import csv
import io
import shutil
import time
from pathlib import Path

from PIL import Image

from ..config import settings
from . import adb

HINTS = {
    "unauthorized": "Unlock it, tap Allow, tick Always allow.",
    "offline": "Replug the cable, or restart the adb server (Host page).",
    "no-permissions": "USB permission problem. Re-run the installer, then reboot.",
    "missing": "Not seen at all. Swap the cable or port, check USB debugging.",
}

_static: dict[str, dict] = {}        # serial -> model / android (don't change while plugged in)
_screen_size: dict[str, tuple[int, int]] = {}
_thumbs: dict[str, tuple[float, bytes]] = {}
_cache: tuple[float, dict] | None = None
_lock = asyncio.Lock()


def read_csv(path: Path | None = None) -> list[dict]:
    path = path or settings().phones_csv
    if not path.exists():
        return []
    rows = []
    with path.open(newline="") as f:
        for r in csv.DictReader(f):
            if r.get("serial"):
                rows.append({"label": r.get("label", ""), "serial": r["serial"],
                             "port": r.get("hub_port", ""), "notes": r.get("notes", "")})
    return rows


def write_csv(rows: list[dict]) -> Path | None:
    """Write phones.csv, keeping a dated backup of the old one. Returns the backup path."""
    path = settings().phones_csv
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if path.exists() and path.stat().st_size:
        backup = path.with_name(f"phones.csv.{time.strftime('%Y%m%d-%H%M%S')}.bak")
        shutil.copy2(path, backup)
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["label", "serial", "hub_port", "notes"])
    for r in rows:
        w.writerow([r["label"], r["serial"], r["port"], r.get("notes", "")])
    path.write_text(buf.getvalue())
    return backup


def temp_level(temp: float | None) -> str:
    s = settings()
    if temp is None:
        return "unknown"
    if temp >= s.temp_unplug:
        return "hot"
    if temp >= s.temp_warn:
        return "warm"
    return "ok"


async def _details(dev: dict) -> dict:
    serial = dev["serial"]
    out = {"model": dev.get("model") or "", "android": "", "battery": None, "temp": None, "error": ""}
    try:
        if serial not in _static:
            model, android = await asyncio.gather(adb.getprop(serial, "ro.product.model"),
                                                  adb.getprop(serial, "ro.build.version.release"))
            _static[serial] = {"model": model, "android": android}
        out.update(_static[serial])
        out["battery"], out["temp"] = await adb.battery(serial)
    except adb.AdbError as e:
        out["error"] = str(e)
    return out


async def status(max_age: float = 2.0) -> dict:
    """All phones with state, battery and temperature. Cached briefly so many browser tabs
    don't multiply the adb traffic."""
    global _cache
    async with _lock:
        if _cache and time.time() - _cache[0] < max_age:
            return _cache[1]
        s = settings()
        mapped = {r["serial"]: r for r in read_csv()}
        devs = await adb.devices()
        ready = [d for d in devs if d["state"] == "device"]
        details = dict(zip([d["serial"] for d in ready], await asyncio.gather(*(_details(d) for d in ready))))
        phones = []
        seen = set()
        for d in devs:
            seen.add(d["serial"])
            row = mapped.get(d["serial"], {})
            det = details.get(d["serial"], {})
            temp = det.get("temp")
            phones.append({
                "serial": d["serial"], "label": row.get("label") or "", "port": row.get("port") or "",
                "state": d["state"], "model": det.get("model") or d.get("model") or "",
                "android": det.get("android") or "", "battery": det.get("battery"), "temp": temp,
                "temp_level": temp_level(temp), "usb": d.get("usb", ""),
                "hint": det.get("error") or HINTS.get(d["state"], ""),
                "has_thumb": d["serial"] in _thumbs,
            })
        for serial, row in mapped.items():
            if serial not in seen:
                phones.append({"serial": serial, "label": row["label"], "port": row["port"], "state": "missing",
                               "model": row.get("notes", ""), "android": "", "battery": None, "temp": None,
                               "temp_level": "unknown", "usb": "", "hint": HINTS["missing"], "has_thumb": False})

        def sort_key(p):
            port = p["port"]
            return (0, int(port)) if str(port).isdigit() else (1, p["label"] or p["serial"])

        phones.sort(key=sort_key)
        temps = [p["temp"] for p in phones if p["temp"] is not None]
        batts = [p["battery"] for p in phones if p["battery"] is not None]
        summary = {
            "ready": sum(p["state"] == "device" for p in phones), "expected": s.expected,
            "seen": len(devs), "mapped": len(mapped),
            "hottest": max(temps) if temps else None,
            "avg_battery": round(sum(batts) / len(batts)) if batts else None,
            "warn": sum(p["temp_level"] in ("warm", "hot") for p in phones),
            "problems": sum(p["state"] != "device" for p in phones),
            "temp_warn": s.temp_warn, "temp_unplug": s.temp_unplug,
        }
        result = {"phones": phones, "summary": summary, "time": time.time()}
        _cache = (time.time(), result)
        return result


def invalidate() -> None:
    global _cache
    _cache = None


def resolve(ident: str) -> str:
    """Accept a label (PF-03) or a serial."""
    for r in read_csv():
        if r["label"].lower() == ident.lower():
            return r["serial"]
    return ident


THUMB_PARALLEL = 3   # thumbnail captures at once; a wall of 100 phones queues instead of starting 100 captures
_gate: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None
_flights: dict[tuple[asyncio.AbstractEventLoop, str, int, int], asyncio.Task] = {}


def _thumb_gate() -> asyncio.Semaphore:
    """One queue per running loop (the tests start a new loop per run, and a semaphore keeps the first it saw)."""
    global _gate
    loop = asyncio.get_running_loop()
    if _gate is None or _gate[0] is not loop:
        _gate = (loop, asyncio.Semaphore(THUMB_PARALLEL))
    return _gate[1]


async def _capture(serial: str, width: int, quality: int) -> bytes:
    png = await adb.screencap(serial)
    try:
        img = Image.open(io.BytesIO(png)).convert("RGB")
    except (OSError, ValueError, SyntaxError):   # a phone that drops off the cable mid-capture hands over half a PNG, or none
        raise adb.AdbError("The phone's picture came through cut off. It may have just been unplugged. Try again.") from None
    _screen_size[serial] = img.size
    if img.width > width:
        img = img.resize((width, round(img.height * width / img.width)), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    data = buf.getvalue()
    if width <= 320:
        _thumbs[serial] = (time.time(), data)
    return data


async def _queued_thumb(serial: str, width: int, quality: int) -> bytes:
    async with _thumb_gate():
        return await _capture(serial, width, quality)


async def screenshot(serial: str, width: int = 480, quality: int = 70) -> bytes:
    if width > 320:
        return await _capture(serial, width, quality)
    # Thumbnails: a few at a time, and requests for the same phone at the same size at the same moment share one capture.
    key = (asyncio.get_running_loop(), serial, width, quality)
    flight = _flights.get(key)
    if flight is None:
        flight = asyncio.ensure_future(_queued_thumb(serial, width, quality))
        _flights[key] = flight
        flight.add_done_callback(lambda _t, k=key: _flights.pop(k, None))
    return await asyncio.shield(flight)


def thumb(serial: str) -> tuple[float, bytes] | None:
    return _thumbs.get(serial)


async def screen_size(serial: str) -> tuple[int, int]:
    if serial not in _screen_size:
        await screenshot(serial, width=240)
    return _screen_size[serial]


async def touch(serial: str, kind: str, body: dict) -> None:
    """Input from the remote screen. Coordinates arrive as 0..1 fractions of the image."""
    if kind == "key":
        await adb.key(serial, body.get("key", ""))
        return
    if kind == "text":
        await adb.text(serial, str(body.get("text", ""))[:500])
        return
    w, h = await screen_size(serial)
    landscape = body.get("landscape")
    if landscape is not None and (w > h) != bool(landscape):
        w, h = h, w  # the phone rotated since our last screenshot; trust the picture clicked on

    def px(fx, fy):
        return (round(min(max(float(fx), 0), 1) * (w - 1)), round(min(max(float(fy), 0), 1) * (h - 1)))

    if kind == "tap":
        await adb.tap(serial, *px(body["x"], body["y"]))
    elif kind == "swipe":
        x1, y1 = px(body["x"], body["y"])
        x2, y2 = px(body["x2"], body["y2"])
        await adb.swipe(serial, x1, y1, x2, y2, int(min(max(body.get("ms", 250), 50), 3000)))
    else:
        raise adb.AdbError(f"unknown input {kind}")


ACTIONS = {
    "wake": adb.wake,
    "reboot": adb.reboot,
    "configure": adb.configure,
    "home": lambda s: adb.key(s, "home"),
    "sleep": lambda s: adb.key(s, "sleep"),
}


async def bulk(action: str, serials: list[str]) -> list[dict]:
    """Run one quick action on many phones at once."""
    if action == "screenshot":
        async def one(s):
            await screenshot(s, width=240)
    elif action in ACTIONS:
        one = ACTIONS[action]
    else:
        raise adb.AdbError(f"unknown action {action}")

    async def wrapped(s):
        try:
            await one(s)
            return {"serial": s, "ok": True, "message": "done"}
        except Exception as e:  # report per phone, never abort the batch
            return {"serial": s, "ok": False, "message": str(e)}

    results = await asyncio.gather(*(wrapped(s) for s in serials))
    invalidate()
    return list(results)


async def install_apk(path: str, serials: list[str]) -> list[dict]:
    sem = asyncio.Semaphore(4)  # all phones share one USB link

    async def one(s):
        async with sem:
            try:
                return {"serial": s, "ok": True, "message": await adb.install(s, path)}
            except Exception as e:
                return {"serial": s, "ok": False, "message": str(e)}

    return list(await asyncio.gather(*(one(s) for s in serials)))
