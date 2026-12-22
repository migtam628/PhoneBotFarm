"""Dashboard settings.

Shared lab settings live in phonebotfarm.conf (the same file the pf-* commands read).
Dashboard-only secrets (password hash, session key, smart-plug login) live in
dashboard.json in the state folder, readable only by the lab user.

Where those are, per OS (PF_CONF and PF_STATE_DIR override both):
  Linux    /etc/phonebotfarm.conf                              /var/lib/phonebotfarm
  macOS    /Library/Application Support/PhoneBotFarm/phonebotfarm.conf   .../PhoneBotFarm/state
  Windows  C:\\ProgramData\\PhoneBotFarm\\phonebotfarm.conf              C:\\ProgramData\\PhoneBotFarm\\state
host/lib/pflib.py uses the same places; tests/test_platform.py keeps the two in step.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
PLATFORM = "windows" if WINDOWS else "mac" if MAC else "linux"
MAC_DATA_DIR = Path("/Library/Application Support/PhoneBotFarm")


def _windows_program_dir() -> Path:
    return Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PhoneBotFarm"


def _windows_data_dir() -> Path:
    return Path(os.environ.get("ProgramData", r"C:\ProgramData")) / "PhoneBotFarm"


def _default_conf() -> Path:
    if WINDOWS:
        return _windows_data_dir() / "phonebotfarm.conf"
    return MAC_DATA_DIR / "phonebotfarm.conf" if MAC else Path("/etc/phonebotfarm.conf")


def _default_state() -> Path:
    if WINDOWS:
        return _windows_data_dir() / "state"
    return MAC_DATA_DIR / "state" if MAC else Path("/var/lib/phonebotfarm")


CONF_PATH = Path(os.environ.get("PF_CONF") or _default_conf())
STATE_DIR = Path(os.environ.get("PF_STATE_DIR") or _default_state())
SECRETS_PATH = STATE_DIR / "dashboard.json"
KIOSK_KEY_PATH = STATE_DIR / "kiosk.key"  # made by install.sh --kiosk; without it the monitor sign-in does not exist
REPO_DIR = Path(__file__).resolve().parents[3]  # the installed copy of the repo: host/, dashboard/
WEB_DIST = Path(os.environ.get("PF_WEB_DIST", REPO_DIR / "dashboard" / "web" / "dist"))
VERSION = "1.0.0"

_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_LINE_RE = re.compile(r"^\s*([A-Z_][A-Z0-9_]*)=(.*)$")


def program(path: str) -> list[str]:
    """How to start a program. A .py file (the test fakes) runs with this Python."""
    return [sys.executable, path] if path.lower().endswith(".py") else [path]


def venv_python(venv: Path) -> Path:
    return venv / ("Scripts/python.exe" if WINDOWS else "bin/python")


def default_adb() -> str:
    """Google's adb from the installer's own copy when it's there (guide 6.3), else from PATH."""
    own = _windows_program_dir() / "platform-tools" / "adb.exe" if WINDOWS else Path("/opt/platform-tools/adb")
    if own.exists():
        return str(own)
    return shutil.which("adb") or "adb"


def parse_conf(text: str) -> dict[str, str]:
    """KEY=value lines, read as plain data and never run. A quoted value runs to its closing
    quote; an unquoted one stops at ' # comment'. Backslashes stay, so Windows paths work.
    Must match parse_conf in host/lib/pflib.py."""
    vals: dict[str, str] = {}
    for line in text.splitlines():
        m = _LINE_RE.match(line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        if val[:1] in ("'", '"') and val[0] in val[1:]:
            val = val[1:val.index(val[0], 1)]
        else:
            val = re.split(r"\s#", val, maxsplit=1)[0].rstrip()
        vals[key] = val
    return vals


def read_conf() -> dict[str, str]:
    try:
        return parse_conf(CONF_PATH.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return {}


def write_conf(updates: dict[str, str]) -> None:
    """Change or add KEY="value" lines, keeping comments and everything else."""
    for key, val in updates.items():
        if not _KEY_RE.match(key):
            raise ValueError(f"bad setting name {key}")
        if any(c in str(val) for c in '\n\r"`$'):
            raise ValueError(f"{key} contains a character that isn't allowed")
    lines = CONF_PATH.read_text(encoding="utf-8").splitlines() if CONF_PATH.exists() else []
    done = set()
    for i, raw in enumerate(lines):
        key = raw.split("=", 1)[0].strip()
        if key in updates and not raw.lstrip().startswith("#"):
            lines[i] = f'{key}="{updates[key]}"'
            done.add(key)
    for key, val in updates.items():
        if key not in done:
            lines.append(f'{key}="{val}"')
    # Written in place: on Linux the lab user may edit this file but can't create files in /etc.
    with CONF_PATH.open("r+" if CONF_PATH.exists() else "w", encoding="utf-8", newline="\n") as f:
        f.seek(0)
        f.write("\n".join(lines) + "\n")
        f.truncate()


def _num(val: str | None, default: float) -> float:
    try:
        return float(val) if val not in (None, "") else default
    except ValueError:
        return default


@dataclass
class Settings:
    pf_dir: Path
    expected: int
    temp_warn: float
    temp_unplug: float
    alert_url: str
    adb: str
    wall_max: int = 0      # live wall streams at once; 0 means no limit
    focus_max: int = 4     # full-size streams at once; 0 means no limit

    @property
    def phones_csv(self) -> Path:
        return self.pf_dir / "phones.csv"

    @property
    def health_csv(self) -> Path:
        return self.pf_dir / "health.csv"

    @property
    def alerts_csv(self) -> Path:
        return self.pf_dir / "alerts.csv"

    @property
    def stf_dir(self) -> Path:
        return self.pf_dir.parent / "stf"

    @property
    def scrcpy_jar(self) -> Path:
        """The pinned scrcpy server the installer downloads. services/scrcpy_proto.py pins its
        version and SHA-256; test_stream.py keeps this file name in step with that version."""
        return STATE_DIR / "scrcpy-server-5.0.1.jar"


def settings() -> Settings:
    """Read fresh each time, so edits made in the dashboard or by hand apply at once."""
    c = read_conf()
    adb = os.environ.get("ADB") or default_adb()
    return Settings(
        pf_dir=Path(os.path.expanduser(c.get("PF_DIR") or "~/pf")),
        expected=int(_num(c.get("PF_EXPECTED"), 10)),
        temp_warn=_num(c.get("PF_TEMP_WARN"), 40),
        temp_unplug=_num(c.get("PF_TEMP_UNPLUG"), 45),
        alert_url=c.get("ALERT_URL", ""),
        adb=adb,
        wall_max=max(0, int(_num(c.get("PF_WALL_MAX"), 0))),
        focus_max=max(0, int(_num(c.get("PF_FOCUS_MAX"), 4))),
    )


def load_secrets() -> dict:
    try:
        return json.loads(SECRETS_PATH.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_secrets(data: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SECRETS_PATH.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, SECRETS_PATH)
