"""Automation jobs: run a Python script from ~/pf with the lab's venv (guide 10).

The chosen phones are passed to the script in PF_SERIALS (comma-separated). The example
run_all.py honors it. A script that never mentions PF_SERIALS (an older run_all.py, or one
you wrote) can't be limited to some phones, so it claims every phone in the lab.

One job per phone at a time (guide 10.2): a job is refused if it would touch a phone that
another running job is using. A job's phones are only freed once its whole process group
(the script and anything it started) has exited.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import signal
import time
from pathlib import Path

from ..config import STATE_DIR, settings
from . import phones

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}\.py$")
JOBS_DIR = STATE_DIR / "jobs"
INDEX = JOBS_DIR / "index.json"
KEEP = 200
MAX_SCRIPT = 512 * 1024

_procs: dict[str, asyncio.subprocess.Process] = {}
_stopping: set[str] = set()
STOP_GRACE = 8.0      # seconds between SIGTERM and SIGKILL when you press Stop
LEFTOVER_GRACE = 3.0  # the same, for processes still running after the script exits


class JobError(RuntimeError):
    pass


def _load() -> list[dict]:
    try:
        return json.loads(INDEX.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def _save(jobs: list[dict]) -> None:
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    tmp = INDEX.with_suffix(".tmp")
    tmp.write_text(json.dumps(jobs[-KEEP:], indent=1))
    os.replace(tmp, INDEX)


def _update(job_id: str, **kw) -> None:
    jobs = _load()
    for j in jobs:
        if j["id"] == job_id:
            j.update(kw)
    _save(jobs)


def recover() -> None:
    """At startup, jobs still marked running were cut off by a restart."""
    jobs = _load()
    changed = False
    for j in jobs:
        if j["status"] == "running":
            j.update(status="interrupted", ended=time.time())
            changed = True
    if changed:
        _save(jobs)


def picks_phones(path: Path) -> bool:
    """True if the script reads PF_SERIALS, so it can run on just the phones you pick."""
    try:
        return b"PF_SERIALS" in path.read_bytes()[:MAX_SCRIPT]
    except OSError:
        return False


def scripts() -> list[dict]:
    d = settings().pf_dir
    out = []
    for p in sorted(d.glob("*.py")) if d.exists() else []:
        if NAME_RE.match(p.name):
            st = p.stat()
            out.append({"name": p.name, "size": st.st_size, "modified": st.st_mtime,
                        "picks_phones": picks_phones(p)})
    return out


def save_script(name: str, data: bytes, overwrite: bool = False) -> dict:
    if not NAME_RE.match(name):
        raise JobError("Use a simple file name ending in .py (letters, numbers, - _ .).")
    if len(data) > MAX_SCRIPT:
        raise JobError("That script is larger than 512 KB.")
    path = settings().pf_dir / name
    if path.exists() and not overwrite:
        raise JobError(f"{name} already exists. Tick 'Replace' to overwrite it.")
    path.write_bytes(data)
    return {"name": name, "size": len(data)}


def list_jobs() -> list[dict]:
    return list(reversed(_load()))


def busy_serials() -> set[str]:
    """Phones a running job or the dashboard itself (an app install) is using."""
    return {s for j in _load() if j["status"] == "running" for s in j["serials"]} | set(_held)


# Phones the dashboard holds for a short task of its own, such as installing an app update.
_held: dict[str, str] = {}


def hold(serial: str, why: str) -> bool:
    """Reserve a phone so no job starts on it. False if it's already busy."""
    if serial in busy_serials():
        return False
    _held[serial] = why
    return True


def release(serial: str) -> None:
    _held.pop(serial, None)


async def start(script: str, serials: list[str]) -> dict:
    s = settings()
    if not NAME_RE.match(script) or not (s.pf_dir / script).is_file():
        raise JobError(f"No script called {script} in {s.pf_dir}.")
    py = s.pf_dir / "venv" / "bin" / "python"
    if not py.exists():
        raise JobError(f"No Python env at {s.pf_dir}/venv. Run the installer.")
    all_phones = not picks_phones(s.pf_dir / script)
    if all_phones:
        # It can't be limited, so it may touch every phone the lab knows about.
        known = await phones.status()
        serials = sorted({p["serial"] for p in known["phones"] if p["state"] != "missing"}
                         | {r["serial"] for r in phones.read_csv() if r.get("serial")})
    elif not serials:
        serials = [p["serial"] for p in (await phones.status())["phones"] if p["state"] == "device"]
    if not serials:
        raise JobError("No phones are ready.")
    clash = busy_serials() & set(serials)
    if clash:
        names = {r["serial"]: r["label"] for r in phones.read_csv()}
        labels = ", ".join(sorted(names.get(x, x) for x in clash))
        held = sorted(clash & set(_held))
        if held:
            raise JobError(f"{', '.join(names.get(x, x) for x in held)} is {_held[held[0]]}. "
                           "Try again in a minute.")
        if all_phones:
            raise JobError(f"{script} runs on every phone (it doesn't read PF_SERIALS), and {labels} "
                           "is busy with another job. Wait for it to finish, or update the script.")
        raise JobError(f"Already running a job on {labels}. One job per phone at a time.")

    job_id = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    logfile = JOBS_DIR / f"{job_id}.log"
    job = {"id": job_id, "script": script, "serials": serials, "all_phones": all_phones,
           "status": "running", "started": time.time(), "ended": None, "exit_code": None}
    _save(_load() + [job])

    log = open(logfile, "ab")  # append mode, so the dashboard's own notes can't overwrite output
    env = dict(os.environ, PF_SERIALS=",".join(serials), PYTHONUNBUFFERED="1")
    proc = await asyncio.create_subprocess_exec(
        str(py), script, cwd=str(s.pf_dir), env=env,
        stdin=asyncio.subprocess.DEVNULL, stdout=log, stderr=asyncio.subprocess.STDOUT,
        start_new_session=True)
    _procs[job_id] = proc
    asyncio.create_task(_wait(job_id, proc, log))
    return job


def _note(job_id: str, text: str) -> None:
    try:
        with open(JOBS_DIR / f"{job_id}.log", "ab") as f:
            f.write(f"\n[dashboard] {text}\n".encode())
    except OSError:
        pass


def _group_members(pgid: int) -> list[int]:
    """Live (non-zombie) processes in a process group, read from /proc."""
    out = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            stat = (d / "stat").read_text()
        except OSError:
            continue
        fields = stat[stat.rfind(")") + 2:].split()
        if len(fields) > 2 and fields[2] == str(pgid) and fields[0] != "Z":
            out.append(int(d.name))
    return out


def _signal_group(pgid: int, sig: int) -> None:
    try:
        os.killpg(pgid, sig)
    except (ProcessLookupError, PermissionError):
        pass


async def _end_group(pgid: int, grace: float) -> int:
    """SIGTERM the group, then SIGKILL whatever is left after `grace` seconds.
    Returns how many processes had to be stopped."""
    left = _group_members(pgid)
    if not left:
        return 0
    count = len(left)
    _signal_group(pgid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while _group_members(pgid) and time.monotonic() < deadline:
        await asyncio.sleep(0.2)
    if _group_members(pgid):
        _signal_group(pgid, signal.SIGKILL)
        for _ in range(25):
            if not _group_members(pgid):
                break
            await asyncio.sleep(0.2)
    return count


async def _wait(job_id: str, proc: asyncio.subprocess.Process, log) -> None:
    code = await proc.wait()
    # The phones stay reserved until everything the script started has exited too.
    leftovers = await _end_group(proc.pid, LEFTOVER_GRACE)
    log.close()
    if leftovers:
        _note(job_id, f"Stopped {leftovers} process(es) the script left running.")
    _procs.pop(job_id, None)
    stopped = job_id in _stopping
    _stopping.discard(job_id)
    status = "stopped" if stopped or code in (-15, -9) else ("ok" if code == 0 else "failed")
    _update(job_id, status=status, exit_code=code, ended=time.time())


async def stop(job_id: str) -> None:
    """Stop the script and everything it started (the job runs in its own process group)."""
    proc = _procs.get(job_id)
    if not proc or job_id in _stopping:
        raise JobError("That job isn't running." if not proc else "That job is already stopping.")
    _stopping.add(job_id)
    _note(job_id, "Stop requested.")
    asyncio.create_task(_end_group(proc.pid, STOP_GRACE))


def log_path(job_id: str) -> Path:
    if not re.match(r"^[0-9-]+[0-9a-f]{4}$", job_id):
        raise JobError("bad job id")
    return JOBS_DIR / f"{job_id}.log"


def read_log(job_id: str, offset: int = 0, limit: int = 256 * 1024, tail: int = 0) -> dict:
    """Read the log from `offset`. With `tail` and offset 0, skip to the last `tail` bytes.
    `more` is true while unread output is left, even after the job has ended."""
    path = log_path(job_id)
    job = next((j for j in _load() if j["id"] == job_id), None)
    if not job:
        raise JobError("No such job.")
    data, size, skipped = b"", 0, 0
    if path.exists():
        size = path.stat().st_size
        if tail and offset == 0 and size > tail:
            offset = skipped = size - tail
        with path.open("rb") as f:
            f.seek(offset)
            data = f.read(limit)
    end = offset + len(data)
    return {"text": data.decode(errors="replace"), "offset": end, "size": size,
            "skipped": skipped, "more": end < size, "job": job}
