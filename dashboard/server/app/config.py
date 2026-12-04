"""Dashboard settings.

Shared lab settings live in /etc/phonebotfarm.conf (the same file the pf-* commands read).
Dashboard-only secrets (password hash, session key, smart-plug login) live in
/var/lib/phonebotfarm/dashboard.json, readable only by the lab user.
"""
from __future__ import annotations

import json
import os
import re
import shlex
from dataclasses import dataclass
from pathlib import Path

CONF_PATH = Path(os.environ.get("PF_CONF", "/etc/phonebotfarm.conf"))
STATE_DIR = Path(os.environ.get("PF_STATE_DIR", "/var/lib/phonebotfarm"))
SECRETS_PATH = STATE_DIR / "dashboard.json"
WEB_DIST = Path(os.environ.get("PF_WEB_DIST", Path(__file__).resolve().parents[2] / "web" / "dist"))
VERSION = "1.0.0"

_KEY_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")


def read_conf() -> dict[str, str]:
    """Parse the shell-style KEY=value file."""
    vals: dict[str, str] = {}
    if not CONF_PATH.exists():
        return vals
    for raw in CONF_PATH.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        try:
            parts = shlex.split(val, comments=True)
            val = parts[0] if parts else ""
        except ValueError:
            val = val.strip().strip('"')
        vals[key.strip()] = val
    return vals


def write_conf(updates: dict[str, str]) -> None:
    """Change or add KEY="value" lines, keeping comments and everything else."""
    for key, val in updates.items():
        if not _KEY_RE.match(key):
            raise ValueError(f"bad setting name {key}")
        if any(c in str(val) for c in '\n\r"`$\\'):
            raise ValueError(f"{key} contains a character that isn't allowed")
    lines = CONF_PATH.read_text().splitlines() if CONF_PATH.exists() else []
    done = set()
    for i, raw in enumerate(lines):
        key = raw.split("=", 1)[0].strip()
        if key in updates and not raw.lstrip().startswith("#"):
            lines[i] = f'{key}="{updates[key]}"'
            done.add(key)
    for key, val in updates.items():
        if key not in done:
            lines.append(f'{key}="{val}"')
    # Written in place: the lab user may edit this file but can't create files in /etc.
    with CONF_PATH.open("r+" if CONF_PATH.exists() else "w") as f:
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


def settings() -> Settings:
    """Read fresh each time, so edits made in the dashboard or by hand apply at once."""
    c = read_conf()
    adb = os.environ.get("ADB") or ("/opt/platform-tools/adb" if Path("/opt/platform-tools/adb").exists() else "adb")
    return Settings(
        pf_dir=Path(os.path.expanduser(c.get("PF_DIR") or "~/pf")),
        expected=int(_num(c.get("PF_EXPECTED"), 10)),
        temp_warn=_num(c.get("PF_TEMP_WARN"), 40),
        temp_unplug=_num(c.get("PF_TEMP_UNPLUG"), 45),
        alert_url=c.get("ALERT_URL", ""),
        adb=adb,
    )


def load_secrets() -> dict:
    try:
        return json.loads(SECRETS_PATH.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save_secrets(data: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SECRETS_PATH.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    os.replace(tmp, SECRETS_PATH)
