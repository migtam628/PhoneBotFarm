"""Smart plug (TP-Link Kasa / Tapo, e.g. the EP25 from the equipment list) that powers
the USB hub. Lets you read the wattage and power-cycle the hub from the dashboard.
Login details are kept in the dashboard's private state file, not the shared conf."""
from __future__ import annotations

import asyncio
import time

from ..config import load_secrets, save_secrets

try:
    from kasa import Credentials, Discover, Module
except ImportError:  # dashboard still works without the plug library
    Discover = None


class PowerError(RuntimeError):
    pass


def config() -> dict:
    p = load_secrets().get("plug", {})
    return {"host": p.get("host", ""), "username": p.get("username", ""), "has_password": bool(p.get("password"))}


def save_config(host: str, username: str, password: str | None) -> dict:
    data = load_secrets()
    plug = data.get("plug", {})
    plug["host"] = host.strip()
    plug["username"] = username.strip()
    if password:  # blank keeps the old one
        plug["password"] = password
    if not plug["host"]:
        plug = {}
    data["plug"] = plug
    save_secrets(data)
    return config()


async def _connect():
    if Discover is None:
        raise PowerError("The smart-plug library isn't installed. Re-run the installer.")
    p = load_secrets().get("plug", {})
    if not p.get("host"):
        raise PowerError("No smart plug set up. Add it under Settings.")
    creds = Credentials(p["username"], p["password"]) if p.get("username") and p.get("password") else None
    try:
        dev = await asyncio.wait_for(Discover.discover_single(p["host"], credentials=creds), 15)
        await asyncio.wait_for(dev.update(), 10)
    except asyncio.TimeoutError as e:
        raise PowerError(f"The plug at {p['host']} didn't answer.") from e
    except Exception as e:  # kasa raises several types; show the message
        raise PowerError(f"Couldn't reach the plug: {e}") from e
    return dev


def _energy(dev) -> dict:
    mod = dev.modules.get(Module.Energy) if hasattr(dev, "modules") else None
    if not mod:
        return {}
    out = {}
    for name in ("current_consumption", "consumption_today", "voltage", "current"):
        try:
            val = getattr(mod, name)
            out[name] = round(float(val), 3) if val is not None else None
        except Exception:
            out[name] = None
    return out


async def status() -> dict:
    cfg = config()
    if not cfg["host"]:
        return {"configured": False}
    dev = await _connect()
    try:
        return {"configured": True, "host": cfg["host"], "alias": dev.alias, "model": dev.model,
                "on": dev.is_on, "energy": _energy(dev), "time": time.time()}
    finally:
        await dev.disconnect()


async def set_on(on: bool) -> dict:
    dev = await _connect()
    try:
        await (dev.turn_on() if on else dev.turn_off())
    finally:
        await dev.disconnect()
    return await status()


async def cycle(off_seconds: int = 10) -> dict:
    """Turn the hub off, wait, turn it back on. Phones fall back to battery and
    reconnect to adb on their own when power returns."""
    dev = await _connect()
    try:
        await dev.turn_off()
        await asyncio.sleep(max(3, min(off_seconds, 60)))
        await dev.turn_on()
    finally:
        await dev.disconnect()
    return await status()
