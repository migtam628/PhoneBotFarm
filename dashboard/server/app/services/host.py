"""The host computer: load, memory, disk, temperature, the lab's services, and a few
safe actions. Privileged actions go through `sudo -n` and only work for the exact
commands the installer allows in /etc/sudoers.d/phonebotfarm-dashboard."""
from __future__ import annotations

import asyncio
import os
import shutil
import socket
import time
from pathlib import Path

from ..config import settings
from . import adb

SERVICES = [
    ("adb", "adb server"),
    ("pf-health.timer", "Health check timer"),
    ("pf-dashboard", "Dashboard"),
    ("tailscaled", "Tailscale"),
    ("docker", "Docker"),
]
SUDO_ALLOWED = {
    "restart-adb": ["/usr/bin/systemctl", "restart", "adb"],
    "reboot-host": ["/usr/bin/systemctl", "reboot"],
}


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
    vals = {}
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            k, v = line.split(":", 1)
            vals[k] = int(v.split()[0]) * 1024
    except (OSError, ValueError):
        return {}
    total = vals.get("MemTotal", 0)
    avail = vals.get("MemAvailable", 0)
    return {"total": total, "used": total - avail}


def _cpu_temp() -> float | None:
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
        return float(Path("/proc/uptime").read_text().split()[0])
    except (OSError, ValueError):
        return None


def _lan_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("1.1.1.1", 9))  # UDP connect sends nothing; it just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return ""
    finally:
        s.close()


async def _service(unit: str) -> str:
    if not shutil.which("systemctl") or not Path("/run/systemd/system").exists():
        return "unknown"
    code, out = await _run("systemctl", "is-active", unit, timeout=5)
    return out or ("active" if code == 0 else "inactive")


async def _stf() -> dict:
    s = settings()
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
    load = os.getloadavg() if hasattr(os, "getloadavg") else (0, 0, 0)
    disk = shutil.disk_usage("/")
    svc_states, stf, ts, adb_ver = await asyncio.gather(
        asyncio.gather(*(_service(u) for u, _ in SERVICES)), _stf(), _tailscale(), adb.version())
    return {
        "hostname": socket.gethostname(), "lan_ip": _lan_ip(), "uptime": _uptime(),
        "load": [round(x, 2) for x in load], "cpus": os.cpu_count(),
        "memory": _meminfo(), "disk": {"total": disk.total, "used": disk.used},
        "cpu_temp": _cpu_temp(), "adb_version": adb_ver,
        "services": [{"unit": u, "name": n, "state": st} for (u, n), st in zip(SERVICES, svc_states)],
        "stf": stf, "tailscale": ts, "time": time.time(),
    }


async def _sudo(action: str) -> str:
    code, out = await _run("sudo", "-n", *SUDO_ALLOWED[action], timeout=30)
    if code != 0:
        raise RuntimeError(out or f"{action} failed")
    return out


async def restart_adb() -> str:
    """Prefer the systemd unit; fall back to adb's own kill/start (same user, no sudo)."""
    if await _service("adb") != "unknown":
        try:
            await _sudo("restart-adb")
            return "adb service restarted."
        except RuntimeError:
            pass
    await adb.restart_server()
    return "adb server restarted."


async def restart_stf() -> str:
    d = settings().stf_dir
    if not (d / "docker-compose.yml").exists():
        raise RuntimeError("STF isn't set up on this host.")
    code, out = await _run("docker", "compose", "-f", str(d / "docker-compose.yml"), "restart", timeout=120)
    if code != 0:
        raise RuntimeError(out.splitlines()[-1] if out else "docker compose failed")
    return "STF restarted."


async def run_health() -> str:
    exe = shutil.which("pf-health") or "/usr/local/bin/pf-health"
    code, out = await _run(exe, timeout=120)
    if code == 127:
        raise RuntimeError("pf-health isn't installed.")
    return out or "Health check finished."


async def reboot_host() -> str:
    asyncio.get_running_loop().call_later(2, lambda: asyncio.ensure_future(_sudo("reboot-host")))
    return "The host is rebooting. The dashboard will be back in a minute or two."
