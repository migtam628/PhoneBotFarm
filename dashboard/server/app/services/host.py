"""The host computer: load, memory, disk, temperature, the lab's services, and a few
safe actions, on Linux, macOS and Windows.

Privileged actions on Linux and macOS go through `sudo -n` and only work for the exact
commands the installer allows in /etc/sudoers.d/phonebotfarm-dashboard. On Windows the
dashboard runs as the lab user, who may restart the computer.

STF (the browser screen wall) runs in Docker and is Linux only; on macOS and Windows the
dashboard's Screen page does that job."""
from __future__ import annotations

import asyncio
import os
import shutil
import socket
import sys
import time
from pathlib import Path

import psutil

from ..config import PLATFORM, REPO_DIR, settings
from . import adb, scrcpy_proto

LINUX_SERVICES = [
    ("adb", "adb server"),
    ("pf-health.timer", "Health check timer"),
    ("pf-dashboard", "Dashboard"),
    ("tailscaled", "Tailscale"),
    ("docker", "Docker"),
]
# macOS and Windows have no systemd: these are checked directly instead.
OTHER_SERVICES = [
    ("adb", "adb server"),
    ("pf-health", "Health check (every 10 min)"),
    ("pf-dashboard", "Dashboard"),
    ("tailscale", "Tailscale"),
]
SERVICES = LINUX_SERVICES if PLATFORM == "linux" else OTHER_SERVICES
SUDO_ALLOWED = {
    "restart-adb": ["/usr/bin/systemctl", "restart", "adb"],
    "reboot-host": ["/usr/bin/systemctl", "reboot"] if PLATFORM == "linux" else ["/sbin/shutdown", "-r", "now"],
}
HEALTH_EVERY = float(os.environ.get("PF_HEALTH_TICK", "600"))  # macOS and Windows: 0 turns it off
_health = {"task": None, "last": None, "message": ""}


async def _run(*cmd: str, timeout: float = 10) -> tuple[int, str]:
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    except FileNotFoundError:
        return 127, f"{cmd[0]} not found"
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        try:
            proc.kill()
        except ProcessLookupError:
            pass  # already exited; a child it started is holding the pipe open
        await proc.wait()
        return 124, "timed out"
    return proc.returncode or 0, out.decode(errors="replace").strip()


def _meminfo() -> dict:
    try:
        m = psutil.virtual_memory()
    except (OSError, psutil.Error):
        return {}
    return {"total": m.total, "used": m.total - m.available}


def _cpu_temp() -> float | None:
    """Linux reads the thermal zones. macOS and Windows don't offer a sensor without
    extra drivers or root, so the Host page says none was found."""
    best = None
    for zone in Path("/sys/class/thermal").glob("thermal_zone*"):
        try:
            kind = (zone / "type").read_text().strip().lower()
            val = int((zone / "temp").read_text()) / 1000
        except (OSError, ValueError):
            continue
        if 0 < val < 130 and (any(k in kind for k in ("x86_pkg", "cpu", "soc", "acpi")) or best is None):
            best = max(best or 0, val)
    return best


def _uptime() -> float | None:
    try:
        return max(0.0, time.time() - psutil.boot_time())
    except (OSError, psutil.Error):
        return None


def _load() -> tuple[float, float, float]:
    try:
        return psutil.getloadavg()  # Windows: estimated from the CPU queue, 0 for the first few seconds
    except (OSError, psutil.Error):
        return (0.0, 0.0, 0.0)


def _lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 9))  # UDP connect sends nothing; it just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


def _adb_server_up() -> bool:
    """The adb server listens on 127.0.0.1:5037 on every OS."""
    try:
        with socket.create_connection(("127.0.0.1", int(os.environ.get("ANDROID_ADB_SERVER_PORT", "5037"))), 0.5):
            return True
    except OSError:
        return False


async def _service(unit: str) -> str:
    if PLATFORM != "linux":
        return await _other_service(unit)
    if not shutil.which("systemctl") or not Path("/run/systemd/system").exists():
        return "unknown"
    code, out = await _run("systemctl", "is-active", unit, timeout=5)
    return out or ("active" if code == 0 else "inactive")


async def _other_service(unit: str) -> str:
    if unit == "adb":
        return "active" if _adb_server_up() else "inactive"
    if unit == "pf-health":
        t = _health["task"]
        return "active" if t and not t.done() else "inactive"
    if unit == "pf-dashboard":
        return "active"  # it's answering this request
    if unit == "tailscale":
        ts = await _tailscale()
        return "unknown" if not ts["installed"] else "active" if ts["connected"] else "inactive"
    return "unknown"


async def _stf() -> dict:
    s = settings()
    if PLATFORM != "linux":
        return {"installed": False, "supported": False, "containers": []}
    if not shutil.which("docker"):
        return {"installed": False, "containers": []}
    code, out = await _run("docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}\t{{.Status}}", timeout=8)
    if code != 0:
        return {"installed": True, "error": out.splitlines()[-1] if out else "docker error", "containers": []}
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 3 and any(k in parts[0] for k in ("stf", "rethink")):
            rows.append({"name": parts[0], "state": parts[1], "status": parts[2]})
    return {"installed": True, "compose": (s.stf_dir / "docker-compose.yml").exists(), "containers": rows,
            "url": f"http://{_lan_ip()}:7100" if rows else ""}


async def _tailscale() -> dict:
    if not shutil.which("tailscale"):
        return {"installed": False}
    code, ip = await _run("tailscale", "ip", "-4", timeout=5)
    return {"installed": True, "connected": code == 0 and bool(ip), "ip": ip.splitlines()[0] if code == 0 and ip else ""}


async def info() -> dict:
    load = _load()
    disk = shutil.disk_usage(Path.home().anchor or "/")
    svc_states, stf, ts, adb_ver = await asyncio.gather(
        asyncio.gather(*(_service(u) for u, _ in SERVICES)), _stf(), _tailscale(), adb.version())
    return {
        "platform": PLATFORM, "hostname": socket.gethostname(), "lan_ip": _lan_ip(), "uptime": _uptime(),
        "load": [round(x, 2) for x in load], "cpus": os.cpu_count(),
        "memory": _meminfo(), "disk": {"total": disk.total, "used": disk.used},
        "cpu_temp": _cpu_temp(), "adb_version": adb_ver, "scrcpy_server": scrcpy_proto.VERSION,
        "services": [{"unit": u, "name": n, "state": st} for (u, n), st in zip(SERVICES, svc_states)],
        "stf": stf, "tailscale": ts, "time": time.time(),
    }


async def _sudo(action: str) -> str:
    code, out = await _run("sudo", "-n", *SUDO_ALLOWED[action], timeout=30)
    if code != 0:
        raise RuntimeError(out or f"{action} failed")
    return out


async def restart_adb() -> str:
    """Prefer the systemd unit on Linux; otherwise adb's own kill/start (same user, no sudo)."""
    if PLATFORM == "linux" and await _service("adb") != "unknown":
        try:
            await _sudo("restart-adb")
            return "adb service restarted."
        except RuntimeError:
            pass
    await adb.restart_server()
    return "adb server restarted."


async def restart_stf() -> str:
    if PLATFORM != "linux":
        raise RuntimeError("STF runs on Linux hosts only. Use the Screen page instead.")
    d = settings().stf_dir
    if not (d / "docker-compose.yml").exists():
        raise RuntimeError("STF isn't set up on this host.")
    code, out = await _run("docker", "compose", "-f", str(d / "docker-compose.yml"), "restart", timeout=120)
    if code != 0:
        raise RuntimeError(out.splitlines()[-1] if out else "docker compose failed")
    return "STF restarted."


def _health_command() -> list[str]:
    """pf-health from the installed copy of the repo, run with this Python (it only needs
    the standard library), so it works the same on every OS."""
    script = REPO_DIR / "host" / "bin" / "pf-health"
    if script.is_file():
        return [sys.executable, str(script)]
    return [shutil.which("pf-health") or "/usr/local/bin/pf-health"]


async def run_health() -> str:
    code, out = await _run(*_health_command(), timeout=120)
    if code == 127:
        raise RuntimeError("pf-health isn't installed.")
    _health.update(last=time.time(), message=out.splitlines()[-1] if out else "")
    return out or "Health check finished."


async def health_forever() -> None:
    """macOS and Windows: run pf-health every 10 minutes, the job systemd's
    pf-health.timer does on Linux. The first run waits 5 minutes, like the timer's
    OnBootSec, so phones that are still connecting after a reboot don't raise an alert."""
    await asyncio.sleep(min(300.0, HEALTH_EVERY))
    while True:
        try:
            await run_health()
        except Exception as e:  # keep going; the next round may work
            _health.update(last=time.time(), message=f"Health check failed: {e}")
        await asyncio.sleep(HEALTH_EVERY)


def start_health_timer() -> asyncio.Task | None:
    if PLATFORM == "linux" or HEALTH_EVERY <= 0:
        return None
    _health["task"] = asyncio.create_task(health_forever())
    return _health["task"]


async def _reboot_now() -> None:
    if PLATFORM == "windows":
        code, out = await _run("shutdown", "/r", "/t", "5", "/c", "PhoneBotFarm dashboard: reboot requested", timeout=30)
        if code != 0:
            raise RuntimeError(out or "shutdown failed")
    else:
        await _sudo("reboot-host")


async def reboot_host() -> str:
    asyncio.get_running_loop().call_later(2, lambda: asyncio.ensure_future(_reboot_now()))
    return "The host is rebooting. The dashboard will be back in a minute or two."
