"""Automation jobs: run a Python script from ~/pf with the lab's venv (guide 10).

The chosen phones are passed to the script in PF_SERIALS (comma-separated). The example
run_all.py honors it. One job per phone at a time (guide 10.2): a job is refused if it
would touch a phone that another running job is using.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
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


def scripts() -> list[dict]:
    d = settings().pf_dir
    out = []
    for p in sorted(d.glob("*.py")) if d.exists() else []:
        if NAME_RE.match(p.name):
            st = p.stat()
            out.append({"name": p.name, "size": st.st_size, "modified": st.st_mtime})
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
    return {s for j in _load() if j["status"] == "running" for s in j["serials"]}


async def start(script: str, serials: list[str]) -> dict:
    s = settings()
    if not NAME_RE.match(script) or not (s.pf_dir / script).is_file():
        raise JobError(f"No script called {script} in {s.pf_dir}.")
    py = s.pf_dir / "venv" / "bin" / "python"
    if not py.exists():
        raise JobError(f"No Python env at {s.pf_dir}/venv. Run the installer.")
    if not serials:
        serials = [p["serial"] for p in (await phones.status())["phones"] if p["state"] == "device"]
    if not serials:
        raise JobError("No phones are ready.")
    clash = busy_serials() & set(serials)
    if clash:
        names = {r["serial"]: r["label"] for r in phones.read_csv()}
        labels = ", ".join(sorted(names.get(x, x) for x in clash))
        raise JobError(f"Already running a job on {labels}. One job per phone at a time.")

    job_id = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    log_path = JOBS_DIR / f"{job_id}.log"
    job = {"id": job_id, "script": script, "serials": serials, "status": "running",
           "started": time.time(), "ended": None, "exit_code": None}
    _save(_load() + [job])

    log = open(log_path, "wb")
    env = dict(os.environ, PF_SERIALS=",".join(serials), PYTHONUNBUFFERED="1")
    proc = await asyncio.create_subprocess_exec(
        str(py), script, cwd=str(s.pf_dir), env=env,
        stdin=asyncio.subprocess.DEVNULL, stdout=log, stderr=asyncio.subprocess.STDOUT,
        start_new_session=True)
    _procs[job_id] = proc
    asyncio.create_task(_wait(job_id, proc, log))
    return job


async def _wait(job_id: str, proc: asyncio.subprocess.Process, log) -> None:
    code = await proc.wait()
    log.close()
    _procs.pop(job_id, None)
    status = "stopped" if code in (-15, -9) else ("ok" if code == 0 else "failed")
    _update(job_id, status=status, exit_code=code, ended=time.time())


def stop(job_id: str) -> None:
    proc = _procs.get(job_id)
    if not proc:
        raise JobError("That job isn't running.")
    proc.terminate()


def read_log(job_id: str, offset: int = 0, limit: int = 256 * 1024) -> dict:
    if not re.match(r"^[0-9-]+[0-9a-f]{4}$", job_id):
        raise JobError("bad job id")
    path = JOBS_DIR / f"{job_id}.log"
    job = next((j for j in _load() if j["id"] == job_id), None)
    if not job:
        raise JobError("No such job.")
    data = b""
    if path.exists():
        with path.open("rb") as f:
            f.seek(offset)
            data = f.read(limit)
    return {"text": data.decode(errors="replace"), "offset": offset + len(data), "job": job}
