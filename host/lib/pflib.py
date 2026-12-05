"""Shared settings and helpers for the pf-* commands, on Linux, macOS and Windows.

Standard library only, and Python 3.9 or newer, so the commands run with whatever
Python the host has (the system one on Ubuntu and macOS, the installer's on Windows).
"""
from __future__ import annotations

import csv
import datetime
import getpass
import os
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"


# ------------------------------------------------------------------ where things live
# The installers put things here. The dashboard's app/config.py uses the same places.
def windows_program_dir() -> Path:
    """Read-only program files on Windows: the code, adb, Java, Maestro and the command shims."""
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PhoneBotFarm"


def windows_data_dir() -> Path:
    """Settings and private data on Windows."""
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "PhoneBotFarm"


MAC_DATA_DIR = Path("/Library/Application Support/PhoneBotFarm")


def install_dir() -> Path:
    """The copy of the PhoneBotFarm repo the installer made (host/, dashboard/)."""
    if os.environ.get("PF_INSTALL_DIR"):
        return Path(os.environ["PF_INSTALL_DIR"])
    if WINDOWS:
        return windows_program_dir() / "app"
    return Path("/opt/phonebotfarm")


def default_conf() -> Path:
    if WINDOWS:
        return windows_data_dir() / "phonebotfarm.conf"
    if MAC:
        return MAC_DATA_DIR / "phonebotfarm.conf"
    return Path("/etc/phonebotfarm.conf")


def default_state_dir() -> Path:
    if WINDOWS:
        return windows_data_dir() / "state"
    if MAC:
        return MAC_DATA_DIR / "state"
    return Path("/var/lib/phonebotfarm")


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if WINDOWS else "bin/python")


def default_adb() -> str:
    """Google's adb from the installer's own copy when it's there (guide 6.3), else from PATH."""
    if WINDOWS:
        own = windows_program_dir() / "platform-tools" / "adb.exe"
    else:
        own = Path("/opt/platform-tools/adb")
    if own.exists():
        return str(own)
    return shutil.which("adb") or "adb"


def command(path: str) -> list[str]:
    """How to run a program. A .py file (the test fakes) runs with this Python."""
    return [sys.executable, path] if path.endswith(".py") else [path]


def whoami() -> str:
    """The user this runs as, like `id -un` (sudo counts as root)."""
    if WINDOWS:
        return getpass.getuser()
    import pwd
    return pwd.getpwuid(os.geteuid()).pw_name


# ------------------------------------------------------------------ settings
KEYS = ("PF_USER", "PF_DIR", "PF_EXPECTED", "PF_TEMP_WARN", "PF_TEMP_UNPLUG", "ALERT_URL", "PHONES_CSV")
_LINE = re.compile(r"^\s*([A-Z_][A-Z0-9_]*)=(.*)$")


def parse_conf(text: str) -> dict[str, str]:
    """KEY=value lines, read as plain data and never run, since the dashboard can edit the file.
    A quoted value runs to its closing quote; an unquoted one stops at ' # comment'.
    Backslashes are kept as they are, so Windows paths work.
    The dashboard's app/config.py has the same parser; a test keeps the two in step."""
    vals: dict[str, str] = {}
    for line in text.splitlines():
        m = _LINE.match(line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if val[:1] in ("'", '"') and val[0] in val[1:]:
            val = val[1:val.index(val[0], 1)]
        else:
            val = re.split(r"\s#", val, maxsplit=1)[0].rstrip()
        vals[key] = val
    return vals


def _num(val: str | None, default: float) -> float:
    try:
        return float(val) if val else default
    except ValueError:
        return default


@dataclass
class Lab:
    conf: Path
    user: str
    pf_dir: Path
    expected: int
    temp_warn: float
    temp_unplug: float
    alert_url: str
    phones_csv: Path
    adb: str


def lab() -> Lab:
    conf = Path(os.environ.get("PF_CONF") or default_conf())
    try:
        c = {k: v for k, v in parse_conf(conf.read_text(encoding="utf-8", errors="replace")).items() if k in KEYS}
    except OSError:
        c = {}
    for k in KEYS:  # like the bash version: the file wins, the environment fills gaps
        if not c.get(k) and os.environ.get(k):
            c[k] = os.environ[k]
    pf_dir = Path(os.path.expanduser(c.get("PF_DIR") or "~/pf"))
    return Lab(
        conf=conf,
        user=c.get("PF_USER") or whoami(),
        pf_dir=pf_dir,
        expected=int(_num(c.get("PF_EXPECTED"), 10)),
        temp_warn=_num(c.get("PF_TEMP_WARN"), 40),
        temp_unplug=_num(c.get("PF_TEMP_UNPLUG"), 45),
        alert_url=c.get("ALERT_URL", ""),
        phones_csv=Path(os.path.expanduser(c.get("PHONES_CSV") or pf_dir / "phones.csv")),
        adb=os.environ.get("ADB") or default_adb(),
    )


# ------------------------------------------------------------------ output
def die(msg: str, code: int = 1) -> None:
    print(f"error: {msg}", file=sys.stderr)
    sys.exit(code)


def wants_help(argv: list[str]) -> bool:
    return bool(argv) and argv[0] in ("-h", "--help")


def now_iso() -> str:
    """Like `date -Is`: 2026-12-04T09:00:00-05:00"""
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def num(x: float) -> str:
    """31.2 stays 31.2 and 31.0 prints as 31, like awk."""
    return f"{x:g}"


def natural_key(text: str) -> list:
    """Sort like `sort -V`: PF-2 before PF-10, and letters before other characters,
    so unmapped phones ("?") come after the labelled ones."""
    return [int(p) if p.isdigit() else [ord(c) if c.isalpha() else ord(c) + 256 for c in p]
            for p in re.split(r"(\d+)", text)]


# ------------------------------------------------------------------ adb
class Adb:
    def __init__(self, lab: Lab):
        self.exe = lab.adb

    def run(self, *args: str, serial: str | None = None, timeout: float = 30) -> subprocess.CompletedProcess:
        cmd = command(self.exe) + (["-s", serial] if serial else []) + list(args)
        try:
            return subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired:
            return subprocess.CompletedProcess(cmd, 124, "", "timed out")
        except OSError as e:
            return subprocess.CompletedProcess(cmd, 127, "", str(e))

    def need(self) -> None:
        found = Path(self.exe).exists() or shutil.which(self.exe)
        if not found:
            die("adb not found. Run the PhoneBotFarm installer first.")
        self.run("start-server", timeout=30)

    def devices(self) -> list[tuple[str, str]]:
        """(serial, state) for every phone adb can see, in any state."""
        out = []
        for i, line in enumerate(self.run("devices").stdout.splitlines()):
            parts = line.split()
            if i == 0 or len(parts) < 2 or parts[0].startswith("*"):
                continue
            out.append((parts[0], "no-permissions" if parts[1] == "no" else parts[1]))
        return out

    def ready(self) -> list[str]:
        return [s for s, st in self.devices() if st == "device"]

    def models(self) -> dict[str, str]:
        """serial -> model, from `adb devices -l`."""
        out = {}
        for line in self.run("devices", "-l").stdout.splitlines()[1:]:
            parts = line.split()
            for p in parts[2:]:
                if p.startswith("model:"):
                    out[parts[0]] = p[len("model:"):]
        return out

    def sh(self, serial: str, *cmd: str, timeout: float = 30) -> str:
        return self.run("shell", *cmd, serial=serial, timeout=timeout).stdout.replace("\r", "").strip()

    def battery(self, serial: str) -> tuple[str, float | None]:
        """(level, temperature in °C) from dumpsys battery; level is "?" when unknown."""
        level, temp = "?", None
        for line in self.sh(serial, "dumpsys", "battery").splitlines():
            key, _, val = line.strip().partition(": ")
            if key == "level" and level == "?":
                level = val.strip() or "?"
            elif key == "temperature" and temp is None:
                try:
                    temp = int(val) / 10
                except ValueError:
                    pass
        return level, temp


# ------------------------------------------------------------------ phones.csv
def read_csv(path: Path) -> list[dict[str, str]]:
    try:
        with open(path, newline="", encoding="utf-8") as f:
            return [r for r in csv.DictReader(f) if r.get("serial")]
    except OSError:
        return []


class Names:
    """Labels and hub ports from phones.csv."""

    def __init__(self, path: Path):
        self.rows = read_csv(path)

    def label(self, serial: str) -> str:
        return next((r["label"] for r in self.rows if r["serial"] == serial), serial)

    def port(self, serial: str) -> str:
        return next((r.get("hub_port") or "-" for r in self.rows if r["serial"] == serial), "-")

    def serial_for(self, name: str) -> str:
        """A label like PF-03 (any case) becomes its serial; anything else is taken as a serial."""
        return next((r["serial"] for r in self.rows if r["label"].upper() == name.upper()), name)


# ------------------------------------------------------------------ alerts
def post_alert(url: str, text: str) -> None:
    """POST text=... to the webhook, like `curl --data-urlencode text=...`. Errors are ignored."""
    if not url:
        return
    data = urllib.parse.urlencode({"text": text}).encode()
    try:
        urllib.request.urlopen(urllib.request.Request(url, data=data, method="POST"), timeout=10).close()
    except Exception:
        pass
