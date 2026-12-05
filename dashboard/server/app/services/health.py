"""Battery and temperature history from pf-health's log, and its alert log."""
from __future__ import annotations

import csv
import json
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from ..config import settings

TAIL_BYTES = 4 * 1024 * 1024


def _tail_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    size = path.stat().st_size
    with path.open("rb") as f:
        if size > TAIL_BYTES:
            f.seek(size - TAIL_BYTES)
            f.readline()  # drop the partial line
        return f.read().decode(errors="replace").splitlines()


def _ts(s: str) -> float | None:
    try:
        return datetime.fromisoformat(s.strip()).timestamp()
    except ValueError:
        return None


def history(hours: float = 24) -> dict:
    """Rows shaped for charts: {"t": epoch, "PF-01": value, ...} for temperature and battery.
    Reads both the dashboard-era format (time,label,serial,battery,temp) and the guide's
    original 4-column format (time,serial,battery,temp)."""
    since = time.time() - hours * 3600
    temp: dict[float, dict] = {}
    batt: dict[float, dict] = {}
    names: set[str] = set()
    for row in csv.reader(_tail_lines(settings().health_csv)):
        if not row or row[0] == "time":
            continue
        if len(row) >= 5:
            t, label, serial, lvl, tmp = row[:5]
        elif len(row) == 4:
            t, serial, lvl, tmp = row
            label = serial
        else:
            continue
        ts = _ts(t)
        if ts is None or ts < since:
            continue
        name = label or serial
        names.add(name)
        bucket = round(ts / 60) * 60  # one health run = one point
        try:
            temp.setdefault(bucket, {"t": bucket})[name] = float(tmp)
            batt.setdefault(bucket, {"t": bucket})[name] = float(lvl)
        except ValueError:
            continue
    return {"phones": sorted(names), "temp": [temp[k] for k in sorted(temp)],
            "battery": [batt[k] for k in sorted(batt)]}


def alerts(limit: int = 50) -> list[dict]:
    out = []
    for row in csv.reader(_tail_lines(settings().alerts_csv)):
        if len(row) >= 2 and row[0] != "time":
            out.append({"time": _ts(row[0]), "message": row[1]})
    return list(reversed(out))[:limit]


def last_run() -> float | None:
    p = settings().health_csv
    return p.stat().st_mtime if p.exists() else None


def send_alert(text: str) -> int:
    """POST text=... to the alert webhook, like pf-health does. Returns the HTTP status."""
    url = settings().alert_url
    if not url:
        raise ValueError("Set an alert webhook URL first.")
    data = urllib.parse.urlencode({"text": text}).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data, method="POST"), timeout=10) as r:
        return r.status


def send_test_alert() -> str:
    if not settings().alert_url:
        raise ValueError("Set an alert webhook URL first.")
    try:
        return f"Sent. The webhook answered {send_alert('Phone farm: test alert from the dashboard')}."
    except Exception as e:  # report any network/HTTP problem to the user
        raise ValueError(f"The webhook didn't accept it: {e}") from e


def as_json() -> str:
    return json.dumps(history())
