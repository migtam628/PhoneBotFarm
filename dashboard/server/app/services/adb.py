"""Async wrappers around the adb command line. Every call has a timeout, so one stuck
phone can't hang the dashboard."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass

from ..config import program, settings

LAB_SETTINGS = [  # guide 7.2
    ("global", "window_animation_scale", "0"),
    ("global", "transition_animation_scale", "0"),
    ("global", "animator_duration_scale", "0"),
    ("system", "screen_brightness_mode", "0"),
    ("system", "screen_brightness", "20"),
    ("system", "screen_off_timeout", "120000"),
]

KEYS = {
    "home": "KEYCODE_HOME", "back": "KEYCODE_BACK", "recents": "KEYCODE_APP_SWITCH",
    "power": "KEYCODE_POWER", "wake": "KEYCODE_WAKEUP", "sleep": "KEYCODE_SLEEP",
    "volume_up": "KEYCODE_VOLUME_UP", "volume_down": "KEYCODE_VOLUME_DOWN",
    "enter": "KEYCODE_ENTER", "delete": "KEYCODE_DEL",
}


class AdbError(RuntimeError):
    pass


@dataclass
class Result:
    code: int
    out: bytes
    err: bytes

    @property
    def text(self) -> str:
        return self.out.decode(errors="replace").replace("\r", "")


async def run(*args: str, serial: str | None = None, timeout: float = 15) -> Result:
    cmd = program(settings().adb) + (["-s", serial] if serial else []) + list(args)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError as e:
        raise AdbError("adb isn't installed. Run the PhoneBotFarm installer.") from e
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass  # it already exited; a forked adb server was holding the pipe open
        await proc.wait()
        raise AdbError(f"adb timed out after {timeout:.0f}s")
    return Result(proc.returncode or 0, out, err)


async def check(*args: str, serial: str | None = None, timeout: float = 15) -> str:
    r = await run(*args, serial=serial, timeout=timeout)
    if r.code != 0:
        raise AdbError((r.err or r.out).decode(errors="replace").strip() or f"adb exited {r.code}")
    return r.text


async def shell(serial: str, *cmd: str, timeout: float = 15) -> str:
    return (await check("shell", *cmd, serial=serial, timeout=timeout)).strip()


async def devices() -> list[dict]:
    """Every phone adb can see, in any state."""
    text = await check("devices", "-l", timeout=10)
    found = []
    for line in text.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 2 or line.startswith("*"):
            continue
        state = "no-permissions" if parts[1] == "no" else parts[1]
        info = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
        found.append({"serial": parts[0], "state": state,
                      "model": info.get("model", "").replace("_", " "), "usb": info.get("usb", "")})
    return found


async def battery(serial: str) -> tuple[int | None, float | None]:
    text = await shell(serial, "dumpsys", "battery", timeout=8)
    lvl = re.search(r"^\s*level:\s*(\d+)", text, re.M)
    tmp = re.search(r"^\s*temperature:\s*(-?\d+)", text, re.M)
    return (int(lvl.group(1)) if lvl else None, int(tmp.group(1)) / 10 if tmp else None)


async def getprop(serial: str, name: str) -> str:
    return await shell(serial, "getprop", name, timeout=8)


async def screencap(serial: str) -> bytes:
    r = await run("exec-out", "screencap", "-p", serial=serial, timeout=12)
    if r.code != 0 or not r.out.startswith(b"\x89PNG"):
        raise AdbError("Couldn't capture the screen. Is the phone unlocked and connected?")
    return r.out


async def tap(serial: str, x: int, y: int) -> None:
    await shell(serial, "input", "tap", str(x), str(y))


async def swipe(serial: str, x1: int, y1: int, x2: int, y2: int, ms: int = 250) -> None:
    await shell(serial, "input", "swipe", str(x1), str(y1), str(x2), str(y2), str(ms))


async def key(serial: str, name: str) -> None:
    code = KEYS.get(name)
    if not code:
        raise AdbError(f"unknown key {name}")
    await shell(serial, "input", "keyevent", code)


def _escape_text(s: str) -> str:
    """`input text` runs through the phone's shell: escape it and encode spaces as %s."""
    s = "".join(ch for ch in s if 32 <= ord(ch) < 127)
    out = []
    for ch in s:
        if ch == " ":
            out.append("%s")
        elif ch in "\\'\"`$&|;<>()*~?![]{}#%":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out)


async def text(serial: str, s: str) -> None:
    esc = _escape_text(s)
    if esc:
        await shell(serial, "input", "text", esc)


async def wake(serial: str) -> None:
    await key(serial, "wake")


async def reboot(serial: str) -> None:
    await check("reboot", serial=serial, timeout=15)


async def configure(serial: str) -> None:
    for ns, name, val in LAB_SETTINGS:
        await shell(serial, "settings", "put", ns, name, val)
    await shell(serial, "cmd", "uimode", "night", "yes")


async def install(serial: str, apk_path: str) -> str:
    out = await check("install", "-r", "-g", apk_path, serial=serial, timeout=300)
    return out.strip().splitlines()[-1] if out.strip() else "Success"


async def version() -> str:
    try:
        text = await check("version", timeout=5)
    except AdbError:
        return ""
    m = re.search(r"^Version (\S+)", text, re.M)
    return m.group(1) if m else ""


async def start_server() -> None:
    """Start the adb server with no pipes attached. The server forks into the background
    and would otherwise hold our stdout open, making the call hang."""
    try:
        proc = await asyncio.create_subprocess_exec(
            *program(settings().adb), "start-server", stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    except FileNotFoundError as e:
        raise AdbError("adb isn't installed. Run the PhoneBotFarm installer.") from e
    try:
        code = await asyncio.wait_for(proc.wait(), 20)
    except asyncio.TimeoutError:
        raise AdbError("The adb server didn't start within 20 seconds.")
    if code != 0:
        raise AdbError(f"adb start-server failed (exit {code}).")


async def restart_server() -> None:
    await run("kill-server", timeout=10)
    await start_server()
