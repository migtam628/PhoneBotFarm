"""Schedules: run UI tests or a job script at set times, and send the result to the alert webhook.

Times are wall-clock times in the time zone the schedule was made in (the browser's), so
"2:00 AM" stays 2:00 AM for you whatever the host's own clock is set to. A schedule fires
once per day it's set for. If the dashboard was off at that time, the run is skipped,
not made up later: a test run hours late would land in the middle of the day's work.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..config import STATE_DIR, settings
from . import health, jobs, phones, uitests

STATE = STATE_DIR / "schedules.json"
MAX_SCHEDULES = 30
GRACE = timedelta(minutes=15)   # how late a schedule may still start (a slow restart, a busy loop)
JOB_POLL = 5.0
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
KINDS = ("tests", "job")


class ScheduleError(ValueError):
    pass


class NotFound(KeyError):
    pass


_tasks: set[asyncio.Task] = set()


def _load() -> list[dict]:
    try:
        data = json.loads(STATE.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    items = data.get("schedules") if isinstance(data, dict) else data  # a bare list is fine too
    return [s for s in items if isinstance(s, dict) and s.get("id")] if isinstance(items, list) else []


def _save(items: list[dict]) -> None:
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps({"schedules": items}, indent=1))
    os.chmod(tmp, 0o600)  # may hold the test account values the flows use
    os.replace(tmp, STATE)


def _find(items: list[dict], sid: str) -> dict:
    for s in items:
        if s["id"] == sid:
            return s
    raise NotFound(sid)


def _clean(body: dict) -> dict:
    name = (body.get("name") or "").strip()
    if not name or len(name) > 60:
        raise ScheduleError("Give the schedule a name (up to 60 characters).")
    kind = body.get("kind")
    if kind not in KINDS:
        raise ScheduleError("A schedule runs UI tests or a job.")
    days = sorted({int(d) for d in body.get("days") or []})
    if not days or any(d < 0 or d > 6 for d in days):
        raise ScheduleError("Pick at least one day.")
    at = body.get("time") or ""
    if not TIME_RE.match(at):
        raise ScheduleError("Set a time, like 02:00.")
    tz = body.get("tz") or "UTC"
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise ScheduleError(f"Unknown time zone {tz!r}.") from None
    serials = [s for s in body.get("serials") or [] if isinstance(s, str)]
    out = {"name": name, "kind": kind, "days": days, "time": at, "tz": tz, "enabled": bool(body.get("enabled", True)),
           "serials": serials}
    if kind == "tests":
        env = body.get("env") or {}
        for k, v in env.items():
            if not uitests.ENV_KEY_RE.match(k) or not isinstance(v, str) or len(v) > 1000 or "\n" in v:
                raise ScheduleError(f"Bad variable {k!r}. Names use letters, digits and _, values one line.")
        known = {f["file"] for f in uitests.list_flows()}
        flows = [f for f in body.get("flows") or [] if isinstance(f, str)]
        missing = [f for f in flows if f not in known]
        if missing:
            raise ScheduleError(f"No flow called {missing[0]}.")
        out |= {"flows": flows, "tags": (body.get("tags") or "").replace(" ", "").strip(","), "env": env,
                "update_apps": bool(body.get("update_apps", True)), "video": bool(body.get("video", True)),
                "logcat": bool(body.get("logcat", True))}
    else:
        script = body.get("script") or ""
        if script not in {s["name"] for s in jobs.scripts()}:
            raise ScheduleError(f"No script called {script or '(none)'}.")
        out["script"] = script
    return out


def create(body: dict) -> dict:
    items = _load()
    if len(items) >= MAX_SCHEDULES:
        raise ScheduleError(f"Up to {MAX_SCHEDULES} schedules.")
    s = _clean(body) | {"id": secrets.token_hex(4), "created": time.time(), "last": None}
    _save(items + [s])
    return s


def update(sid: str, body: dict) -> dict:
    items = _load()
    s = _find(items, sid)
    keep = {k: s[k] for k in ("id", "created", "last")}
    s.clear()
    s.update(_clean(body) | keep)
    _save(items)
    return s


def delete(sid: str) -> None:
    items = _load()
    _find(items, sid)
    _save([s for s in items if s["id"] != sid])


# ---- when ----------------------------------------------------------------------------------

def _slot(s: dict, local: datetime) -> datetime:
    hh, mm = map(int, s["time"].split(":"))
    return local.replace(hour=hh, minute=mm, second=0, microsecond=0)


def due(s: dict, now: datetime) -> str | None:
    """The key of the slot to fire now ("2026-12-04 02:00"), or None."""
    if not s["enabled"]:
        return None
    local = now.astimezone(ZoneInfo(s["tz"]))
    slot = _slot(s, local)
    if local.weekday() not in s["days"] or local < slot or local - slot > GRACE:
        return None
    key = slot.strftime("%Y-%m-%d %H:%M")
    if (s.get("last") or {}).get("key") == key:
        return None
    return key


def next_run(s: dict, now: datetime) -> float | None:
    if not s["enabled"]:
        return None
    local = now.astimezone(ZoneInfo(s["tz"]))
    for d in range(8):
        day = local + timedelta(days=d)
        slot = _slot(s, day)
        if day.weekday() in s["days"] and slot > local:
            return slot.timestamp()
    return None


def describe(s: dict) -> str:
    days = s["days"]
    if days == list(range(7)):
        when = "Every day"
    elif days == list(range(5)):
        when = "Weekdays"
    elif days == [5, 6]:
        when = "Weekends"
    else:
        when = ", ".join(DAY_NAMES[d] for d in days)
    hh, mm = map(int, s["time"].split(":"))
    return f"{when} at {(hh % 12) or 12}:{mm:02d} {'AM' if hh < 12 else 'PM'} ({s['tz']})"


async def listing() -> dict:
    now = datetime.now(timezone.utc)
    all_jobs = jobs.list_jobs()
    out = []
    for s in _load():
        item = dict(s) | {"when": describe(s), "next": next_run(s, now)}
        last = s.get("last") or {}
        if last.get("run_id"):  # show how the test run ended, not just that it started
            try:
                run = uitests.get_run(last["run_id"])
                item["last"] = last | {"status": run["status"], "message": run.get("message") or last.get("message")}
            except uitests.NotFound:
                pass
        elif last.get("job_id") and last.get("status") == "running":  # ended, but not yet reported
            job = next((j for j in all_jobs if j["id"] == last["job_id"]), None)
            if job and job["status"] != "running":
                item["last"] = last | {"status": "passed" if job["status"] == "ok" else job["status"]}
        out.append(item)
    return {"schedules": out}


# ---- firing ------------------------------------------------------------------------------------

def _set_last(sid: str, **fields) -> None:
    items = _load()
    try:
        s = _find(items, sid)
    except NotFound:
        return  # deleted meanwhile
    s["last"] = (s.get("last") or {}) | fields
    _save(items)


async def _alert(text: str) -> None:
    if not settings().alert_url:
        return
    try:
        await asyncio.to_thread(health.send_alert, f"Phone farm: {text}")
    except Exception:  # an alert that can't be sent mustn't stop the schedules
        pass


async def _free_ready(serials: list[str]) -> list[str]:
    st = await phones.status(max_age=5)
    ready = {p["serial"] for p in st["phones"] if p["state"] == "device"} - jobs.busy_serials()
    return sorted(ready & set(serials)) if serials else sorted(ready)


async def fire(s: dict, key: str) -> None:
    """Start one schedule's run. A test run sends its own result alert when it ends."""
    _set_last(s["id"], key=key, at=time.time(), status="starting", message="", run_id=None, job_id=None)
    try:
        serials = await _free_ready(s["serials"])
        if not serials:
            raise ScheduleError("No phones were ready and free." if not s["serials"] else
                                "None of its phones were ready and free.")
        if s["kind"] == "tests":
            run = await uitests.start(s["flows"], serials, s.get("env") or {}, s.get("tags", ""), s["update_apps"],
                                      s["video"], s["logcat"], trigger=s["name"])
            _set_last(s["id"], status="running", run_id=run["id"], message="")
        else:
            job = await jobs.start(s["script"], serials)
            _set_last(s["id"], status="running", job_id=job["id"], message="")
            t = asyncio.create_task(_watch_job(s, job["id"]))
            _tasks.add(t)
            t.add_done_callback(_tasks.discard)
    except (ScheduleError, uitests.TestsError, jobs.JobError) as e:
        _set_last(s["id"], status="error", message=str(e))
        await _alert(f"{s['name']} didn't run: {e}")
    except Exception as e:  # anything else: say so rather than stay "starting" for good
        _set_last(s["id"], status="error", message=f"Couldn't start: {e}")
        await _alert(f"{s['name']} didn't run: {e}")


async def _watch_job(s: dict, job_id: str) -> None:
    while True:
        await asyncio.sleep(JOB_POLL)
        job = next((j for j in jobs.list_jobs() if j["id"] == job_id), None)
        if not job or job["status"] != "running":
            break
    if not job:
        return
    took = _took((job["ended"] or time.time()) - job["started"])
    n = len(job["serials"])
    where = f"on {n} phone{'s' if n != 1 else ''}"
    if job["status"] == "ok":
        msg = f"{s['name']}: {s['script']} finished {where} in {took}."
    elif job["status"] == "failed":
        msg = f"{s['name']}: {s['script']} failed {where} (exit code {job['exit_code']}) after {took}. The log is on the Jobs page."
    else:
        msg = f"{s['name']}: {s['script']} was {job['status']} {where} after {took}."
    _set_last(s["id"], status="passed" if job["status"] == "ok" else job["status"], message=msg)
    await _alert(msg)


def _took(sec: float) -> str:
    sec = max(1, int(sec))
    if sec < 60:
        return f"{sec} s"
    if sec < 3600:
        return f"{sec // 60} min"
    return f"{sec // 3600} h {sec % 3600 // 60} min"


async def tick(now: datetime | None = None) -> list[str]:
    """Fire every schedule that's due. Returns the ids fired."""
    now = now or datetime.now(timezone.utc)
    fired = []
    for s in _load():
        try:
            key = due(s, now)
        except (ZoneInfoNotFoundError, ValueError):
            continue
        if key:
            fired.append(s["id"])
            await fire(s, key)
    return fired


async def run_now(sid: str) -> dict:
    s = _find(_load(), sid)
    await fire(s, "now " + time.strftime("%Y-%m-%d %H:%M:%S"))
    return _find(_load(), sid)["last"]


async def run_forever() -> None:
    every = float(os.environ.get("PF_SCHEDULE_TICK", "20"))
    if every <= 0:
        return
    while True:
        try:
            await tick()
        except Exception:  # a bad schedule file mustn't stop the loop for good
            pass
        await asyncio.sleep(every)


async def wait_idle() -> None:
    for t in list(_tasks):
        if not t.done():
            await asyncio.wait({t})
