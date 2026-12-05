"""UI test runs: Maestro flows on the phones.

Each phone gets its own Maestro process on its own port, so phones run side by side and
each has its own log, report and screenshots. While a run has a phone, no job or app
install can use it. Optionally the run first installs the newest build of the apps the
flows test, records the screen and saves the phone's log; the video is kept only when a
flow fails.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import shutil
import signal
import time
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from ..config import STATE_DIR, WINDOWS, program, settings
from . import adb, apk, apps, health, jobs, phones, procs

RUNS_DIR = STATE_DIR / "tests"
SETTINGS = RUNS_DIR / "settings.json"
KEEP_RUNS = 50
BASE_PORT = 7101          # Maestro's driver port for the first phone; the next phone gets 7102...
FLOW_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.()-]{0,80}\.ya?ml$")
RUN_ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{4}$")
ENV_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
MAX_FLOW = 256 * 1024
MAX_ZIP = 50 * 1024 * 1024
VIDEO_PIECE = 175         # seconds; Android's screenrecord stops at 180
STOP_GRACE = 8.0

# Maestro asks about analytics on first use; a background run can't answer.
MAESTRO_ENV = {"MAESTRO_CLI_NO_ANALYTICS": "1", "MAESTRO_CLI_ANALYSIS_NOTIFICATION_DISABLED": "true"}


class TestsError(ValueError):
    pass


class NotFound(KeyError):
    pass


_tasks: dict[str, asyncio.Task] = {}
_procs: dict[tuple[str, str], asyncio.subprocess.Process] = {}
_stopping: set[str] = set()
_ports: set[int] = set()       # driver ports in use, so two runs at once never share one
_bg: set[asyncio.Task] = set()  # alerts and stops in flight (kept so they aren't garbage collected)


def _later(coro) -> None:
    t = asyncio.create_task(coro)
    _bg.add(t)
    t.add_done_callback(_bg.discard)


PORT_SPAN = 200
_last_port = BASE_PORT - 1


def _take_port() -> int:
    """The next free driver port after the last one handed out. Going round instead of
    taking the lowest free one means a port a phone just let go of (its adb forward or
    socket may still be closing) isn't given straight to the next phone."""
    global _last_port
    for i in range(1, PORT_SPAN + 1):
        port = BASE_PORT + (_last_port - BASE_PORT + i) % PORT_SPAN
        if port not in _ports:
            _ports.add(port)
            _last_port = port
            return port
    raise RuntimeError(f"All {PORT_SPAN} Maestro driver ports are in use.")


# ---- Maestro and settings ---------------------------------------------------------------

def maestro() -> str:
    """Path to the maestro command, or "" if it isn't installed."""
    if WINDOWS:
        own = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PhoneBotFarm" / "maestro" / "bin" / "maestro.bat"
        places = [own, Path.home() / ".maestro" / "bin" / "maestro.bat"]
    else:
        places = [Path("/opt/maestro/bin/maestro"), Path.home() / ".maestro" / "bin" / "maestro"]
    # The installer's own copy before PATH: on Windows, PATH has the installer's maestro.cmd
    # shim, and the dashboard needs the real folder (its lib/ and VERSION file).
    for cand in (os.environ.get("PF_MAESTRO", ""), *map(str, places), shutil.which("maestro") or ""):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return ""


def _java() -> str:
    for home in (os.environ.get("JAVA_HOME", ""),
                 str(Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "PhoneBotFarm" / "java")):
        exe = Path(home) / "bin" / "java.exe"
        if home and exe.is_file():
            return str(exe)
    return shutil.which("java") or "java"


def maestro_command(path: str) -> list[str]:
    """The command that starts Maestro. On Windows it starts Java directly, the way
    maestro.bat would, instead of going through the .bat: cmd.exe re-reads a .bat's
    arguments, so a test value (-e KEY=value) holding & or | could run commands."""
    home = Path(path).resolve().parent.parent
    if WINDOWS and path.lower().endswith((".bat", ".cmd")) and (home / "lib").is_dir():
        # UTF-8 output, so the ✅/❌ lines in the run log survive Windows' default code page.
        return [_java(), "--enable-native-access=ALL-UNNAMED", "-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8",
                "-classpath", str(home / "lib" / "*"), "maestro.cli.AppKt"]
    return program(path)


def maestro_info() -> dict:
    path = maestro()
    version = ""
    if path:
        vfile = Path(path).resolve().parent.parent / "VERSION"  # written by the installer
        try:
            version = vfile.read_text().strip()[:40]
        except OSError:
            pass
    return {"installed": bool(path), "path": path, "version": version}


def get_settings() -> dict:
    try:
        s = json.loads(SETTINGS.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        s = {}
    return {"parallel": int(s.get("parallel", 4)), "timeout_minutes": int(s.get("timeout_minutes", 30))}


def set_settings(parallel: int, timeout_minutes: int) -> dict:
    if not 1 <= parallel <= 10:
        raise TestsError("Run 1 to 10 phones at a time.")
    if not 5 <= timeout_minutes <= 240:
        raise TestsError("The time limit can be 5 to 240 minutes.")
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps({"parallel": parallel, "timeout_minutes": timeout_minutes}))
    return get_settings()


# ---- flows ----------------------------------------------------------------------------------

def flows_dir() -> Path:
    return settings().pf_dir / "flows"


def _flow_meta(text: str) -> dict:
    """appId, name and tags from a flow's config section (the part before ---)."""
    lines = text.splitlines()
    if "---" not in (x.strip() for x in lines):
        return {"app_id": "", "name": "", "tags": []}
    head = lines[:[x.strip() for x in lines].index("---")]
    meta = {"app_id": "", "name": "", "tags": []}
    in_tags = False
    for line in head:
        m = re.match(r"^(appId|name|tags)\s*:\s*(.*?)\s*$", line)
        if m:
            key, val = m.group(1), m.group(2).strip("'\"")
            in_tags = key == "tags"
            if key == "appId":
                meta["app_id"] = val
            elif key == "name":
                meta["name"] = val
            elif val.startswith("["):
                meta["tags"] = [t.strip(" '\"") for t in val.strip("[]").split(",") if t.strip(" '\"")]
            continue
        t = re.match(r"^\s*-\s*(.+?)\s*$", line)
        if in_tags and t:
            meta["tags"].append(t.group(1).strip("'\""))
        elif line.strip() and not line.startswith((" ", "\t")):
            in_tags = False
    return meta


def list_flows() -> list[dict]:
    d = flows_dir()
    out = []
    if not d.is_dir():
        return out
    for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
        if not p.is_file() or not FLOW_RE.match(p.name) or p.stem.lower() == "config":
            continue
        meta = _flow_meta(p.read_text(errors="replace")[:MAX_FLOW])
        out.append({"file": p.name, "name": meta["name"] or p.stem, "app_id": meta["app_id"], "tags": meta["tags"],
                    "size": p.stat().st_size, "modified": p.stat().st_mtime})
    return out


def read_flow(name: str) -> str:
    p = _flow_path(name)
    if not p.is_file():
        raise NotFound(name)
    return p.read_text(errors="replace")[:MAX_FLOW]


def _flow_path(name: str) -> Path:
    if not FLOW_RE.match(name):
        raise TestsError("Flow files are .yaml or .yml, named with letters, digits, spaces, _ . - ( ).")
    return flows_dir() / name


def save_upload(filename: str, data: bytes) -> str:
    d = flows_dir()
    d.mkdir(parents=True, exist_ok=True)
    if filename.lower().endswith((".yaml", ".yml")):
        if len(data) > MAX_FLOW:
            raise TestsError("That flow is larger than 256 KB.")
        try:
            data.decode()
        except UnicodeDecodeError as e:
            raise TestsError("That file isn't text.") from e
        _flow_path(os.path.basename(filename)).write_bytes(data)
        return f"Saved {os.path.basename(filename)}."
    if filename.lower().endswith(".zip"):
        return _unzip(data, d)
    raise TestsError("Upload a flow (.yaml) or a .zip of your flows folder.")


def _unzip(data: bytes, dest: Path) -> str:
    import io
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise TestsError("That .zip can't be opened.") from e
    files = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")
             and not os.path.basename(i.filename).startswith(".")]
    if not files:
        raise TestsError("That .zip is empty.")
    if len(files) > 500 or sum(i.file_size for i in files) > MAX_ZIP:
        raise TestsError("That .zip is too big: up to 500 files and 50 MB.")
    names = [i.filename for i in files]
    # A zip of a folder has everything under one top folder; drop it.
    top = names[0].split("/", 1)[0] + "/"
    strip = len(top) if all(n.startswith(top) for n in names) else 0
    root = dest.resolve()
    count = 0
    for i in files:
        rel = i.filename[strip:]
        target = (dest / rel).resolve()
        if not rel or rel.startswith("/") or ".." in Path(rel).parts or root not in target.parents:
            raise TestsError(f"The .zip has an unsafe path: {i.filename}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(z.read(i))
        count += 1
    flows = sum(1 for n in names if FLOW_RE.match(os.path.basename(n)) and "/" not in n[strip:])
    return f"Unpacked {count} files, {flows} of them flows."


def delete_flow(name: str) -> None:
    p = _flow_path(name)
    if not p.is_file():
        raise NotFound(name)
    p.unlink()


# ---- run records ------------------------------------------------------------------------------

def _run_dir(run_id: str) -> Path:
    if not RUN_ID_RE.match(run_id):
        raise NotFound(run_id)
    return RUNS_DIR / run_id


def get_run(run_id: str) -> dict:
    try:
        return json.loads((_run_dir(run_id) / "run.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        raise NotFound(run_id) from None


def _save_run(run: dict) -> None:
    d = RUNS_DIR / run["id"]
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "run.json.tmp"
    tmp.write_text(json.dumps(run, indent=1))
    os.replace(tmp, d / "run.json")


def _edit_phone(run_id: str, serial: str, **fields) -> dict:
    run = get_run(run_id)
    run["phones"][serial].update(fields)
    _save_run(run)
    return run


def list_runs() -> list[dict]:
    if not RUNS_DIR.is_dir():
        return []
    out = []
    for d in sorted((p for p in RUNS_DIR.iterdir() if RUN_ID_RE.match(p.name)), reverse=True):
        try:
            run = json.loads((d / "run.json").read_text())
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        out.append({k: run.get(k) for k in ("id", "status", "started", "ended", "trigger", "summary", "flows",
                                              "tested", "message")} | {"phones": len(run["phones"])})
    return out


def busy() -> bool:
    return any(not t.done() for t in _tasks.values())


def recover() -> None:
    """After a restart, runs that were going can't be finished."""
    for r in list_runs():
        if r["status"] == "running":
            run = get_run(r["id"])
            run["status"] = "interrupted"
            run["ended"] = run["ended"] or time.time()
            for p in run["phones"].values():
                if p["status"] in ("queued", "updating", "running"):
                    p["status"], p["message"] = "interrupted", "The dashboard restarted during the run."
            _save_run(run)


def _prune() -> None:
    runs = sorted(p for p in RUNS_DIR.iterdir() if RUN_ID_RE.match(p.name)) if RUNS_DIR.is_dir() else []
    for d in runs[:-KEEP_RUNS]:
        shutil.rmtree(d, ignore_errors=True)


# ---- starting and stopping -----------------------------------------------------------------------

async def start(flows: list[str], serials: list[str], env: dict[str, str] | None = None, tags: str = "",
                update_apps: bool = True, video: bool = True, logcat: bool = True,
                trigger: str = "manual") -> dict:
    tool = maestro()
    if not tool:
        raise TestsError("Maestro isn't installed on the host. Run the installer again; it installs Maestro and Java.")
    available = {f["file"]: f for f in list_flows()}
    if not available:
        raise TestsError(f"There are no flows yet. Upload one, or put them in {flows_dir()}.")
    chosen = flows or sorted(available)
    missing = [f for f in chosen if f not in available]
    if missing:
        raise TestsError(f"No flow called {missing[0]}.")
    env = env or {}
    for k, v in env.items():
        if not ENV_KEY_RE.match(k) or len(v) > 1000 or "\n" in v:
            raise TestsError(f"Bad variable {k!r}. Names use letters, digits and _, values one line.")
    tags = tags.replace(" ", "").strip(",")
    if tags and not re.match(r"^[A-Za-z0-9_.-]+(,[A-Za-z0-9_.-]+)*$", tags):
        raise TestsError("Tags are a comma-separated list, like smoke,login.")
    if tags:
        want = set(tags.split(","))
        chosen = [f for f in chosen if want & set(available[f]["tags"])]
        if not chosen:
            raise TestsError(f"None of those flows has the tag {tags.replace(',', ' or ')}.")

    st = await phones.status(max_age=5)
    ready = {p["serial"]: p for p in st["phones"] if p["state"] == "device"}
    if serials:
        not_ready = [s for s in serials if s not in ready]
        if not_ready:
            raise TestsError(f"{_labels(not_ready)} isn't ready.")
    else:
        serials = sorted(s for s in ready if s not in jobs.busy_serials())
    if not serials:
        raise TestsError("No phones are ready and free.")
    taken = []
    for s in serials:
        if not jobs.hold(s, "running UI tests"):
            for t in taken:
                jobs.release(t)
            raise TestsError(f"{_labels([s])} is busy with a job or an install. Pick other phones or wait.")
        taken.append(s)

    _prune()
    run_id = time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
    names = {r["serial"]: r["label"] for r in phones.read_csv()}
    app_ids = sorted({available[f]["app_id"] for f in chosen if available[f]["app_id"]})
    run = {"id": run_id, "status": "running", "started": time.time(), "ended": None, "trigger": trigger,
           "flows": chosen, "tags": tags, "env_keys": sorted(env), "app_ids": app_ids,
           "options": {"update_apps": update_apps, "video": video, "logcat": logcat},
           "summary": None, "tested": "",
           "phones": {s: {"label": names.get(s, ""), "status": "queued", "message": "", "apps": {},
                          "started": None, "ended": None, "flows": [], "files": {}} for s in serials}}
    _save_run(run)
    _tasks[run_id] = asyncio.create_task(_run(run_id, tool, chosen, serials, env, run["options"], app_ids))
    return run


def _labels(serials: list[str]) -> str:
    names = {r["serial"]: r["label"] for r in phones.read_csv()}
    return ", ".join(names.get(s) or s for s in serials)


async def stop(run_id: str) -> None:
    run = get_run(run_id)
    if run["status"] != "running":
        raise TestsError("That run has finished.")
    _stopping.add(run_id)
    for (rid, _serial), proc in list(_procs.items()):
        if rid == run_id and proc.returncode is None:
            _later(procs.end_group(proc.pid, STOP_GRACE))


# ---- running ------------------------------------------------------------------------------------

async def _run(run_id: str, tool: str, flows: list[str], serials: list[str], env: dict,
               opts: dict, app_ids: list[str]) -> None:
    held = set(serials)  # phones this run still holds; each is let go as soon as it's done
    cancelled = False
    try:
        if opts["update_apps"] and app_ids:
            await _update_apps(run_id, serials, app_ids)
        sem = asyncio.Semaphore(get_settings()["parallel"])
        await asyncio.gather(*(_one(run_id, tool, s, sem, flows, env, opts, app_ids, held) for s in serials))
    except asyncio.CancelledError:  # the dashboard is shutting down
        cancelled = True
        raise
    finally:
        # Only phones still held: one finished early may already be in a job or an install.
        for s in held:
            jobs.release(s)
        _finish(run_id, interrupted=cancelled)
        _stopping.discard(run_id)


async def _update_apps(run_id: str, serials: list[str], app_ids: list[str]) -> None:
    """Install the newest build of each app the flows test, on the run's phones."""
    for s in serials:
        _edit_phone(run_id, s, status="updating")
    for a in apps._load()["apps"]:
        cur = a.get("current") or {}
        if cur.get("package") in app_ids and run_id not in _stopping:
            try:
                await apps.install_pass(a["id"], serials, force=True, owned=True)
            except Exception:  # the phone's row on the Apps page says why; the tests still run
                pass


async def _versions(serial: str, app_ids: list[str]) -> dict[str, str]:
    out = {}
    for pkg in app_ids:
        try:
            have = await apps.installed_version(serial, pkg)
        except adb.AdbError:
            have = None
        out[pkg] = apk.describe(have) if have else "not installed"
    return out


def _let_go(serial: str, held: set[str]) -> None:
    if serial in held:
        held.discard(serial)
        jobs.release(serial)


async def _one(run_id, tool, serial, sem, flows, env, opts, app_ids, held: set[str]) -> None:
    async with sem:
        if run_id in _stopping:
            _edit_phone(run_id, serial, status="stopped", message="Stopped before it started.")
            _let_go(serial, held)
            return
        d = RUNS_DIR / run_id / serial
        d.mkdir(parents=True, exist_ok=True)
        logcat = rec = None
        try:
            _edit_phone(run_id, serial, status="running", started=time.time(),
                        apps=await _versions(serial, app_ids))
            await _free_ui_automation(serial)
            if opts["logcat"]:
                logcat = await _start_logcat(serial, d)
            if opts["video"]:
                rec = Recorder(serial, d)
                await rec.start()
            status, message = await _maestro(run_id, tool, serial, d, flows, env)
        except Exception as e:  # one phone's problem must not stop the others
            status, message = "error", f"Couldn't run the tests on this phone: {e}"
        results = parse_report(d / "report.xml")
        videos = []
        if rec:
            try:
                videos = await rec.stop(keep=status in ("failed", "error"))
            except Exception:  # a missing video is not worth failing the run over
                pass
        if logcat:
            await _stop_proc(logcat)
        files = {"log": "maestro.log" if (d / "maestro.log").exists() else "",
                 "report": "report.xml" if (d / "report.xml").exists() else "",
                 "logcat": "logcat.txt" if (d / "logcat.txt").exists() else "",
                 "shots": sorted(p.relative_to(d).as_posix() for p in d.rglob("*.png"))[:40],
                 "videos": videos}
        _edit_phone(run_id, serial, status=status, message=message, flows=results, files=files, ended=time.time())
        _let_go(serial, held)  # free it for jobs and installs while the other phones finish


async def _maestro(run_id: str, tool: str, serial: str, d: Path, flows: list[str], env: dict) -> tuple[str, str]:
    port = _take_port()
    cmd = [*maestro_command(tool), "test", "--device", serial, "--driver-host-port", str(port),
           "--format", "JUNIT", "--output", str(d / "report.xml"),
           "--test-output-dir", str(d / "output"), "--debug-output", str(d / "debug"), "--flatten-debug-output"]
    for k, v in env.items():
        cmd += ["-e", f"{k}={v}"]
    cmd += [str(flows_dir() / f) for f in flows]
    limit = get_settings()["timeout_minutes"] * 60
    timed_out = False
    try:
        with open(d / "maestro.log", "ab") as log:
            proc = await procs.spawn(
                *cmd, cwd=str(flows_dir()), env=dict(os.environ, **MAESTRO_ENV),
                stdin=asyncio.subprocess.DEVNULL, stdout=log, stderr=asyncio.subprocess.STDOUT)
        _procs[(run_id, serial)] = proc
        try:
            await asyncio.wait_for(proc.wait(), limit)
        except TimeoutError:
            timed_out = True
            await procs.end_group(proc.pid, STOP_GRACE)
            await proc.wait()
        finally:
            _procs.pop((run_id, serial), None)
            await procs.end_group(proc.pid, 2.0)  # anything Maestro left behind
    finally:
        _ports.discard(port)

    results = parse_report(d / "report.xml")
    if run_id in _stopping:
        return "stopped", "Stopped."
    if timed_out:
        return "error", f"Stopped after the {limit // 60}-minute time limit."
    if not results:
        tail = _log_tail(d / "maestro.log")
        if "--driver-host-port" in tail or "no such option" in tail.lower():
            return "error", "This Maestro is too old for the dashboard. Run the installer again to update it."
        return "error", tail or f"Maestro stopped (exit code {proc.returncode}) without a report."
    if any(r["status"] == "failed" for r in results):
        return "failed", ""
    return "passed", ""


def parse_report(path: Path) -> list[dict]:
    """Flow results from Maestro's JUnit report."""
    try:
        root = ET.parse(path).getroot()
    except (FileNotFoundError, ET.ParseError):
        return []
    out = []
    for c in root.iter("testcase"):
        bad = c.find("failure")
        if bad is None:
            bad = c.find("error")
        status = "failed" if bad is not None or (c.get("status") or "").upper() in ("ERROR", "FAILURE") else \
            "skipped" if c.find("skipped") is not None else "passed"
        msg = ""
        if bad is not None:
            msg = (bad.get("message") or bad.text or "").strip()
        try:
            secs = round(float(c.get("time") or 0), 1)
        except ValueError:
            secs = 0.0
        out.append({"name": c.get("name") or c.get("id") or "flow", "status": status, "time": secs,
                    "message": msg[:2000]})
    return out


def _log_tail(path: Path, lines: int = 6) -> str:
    try:
        text = path.read_bytes()[-8000:].decode(errors="replace")
    except OSError:
        return ""
    keep = [x.strip() for x in text.splitlines() if x.strip()][-lines:]
    return "\n".join(keep)[:1500]


async def _free_ui_automation(serial: str) -> None:
    """Android lets one UI-automation client drive a phone at a time, and Maestro's driver is one.
    Stop a uiautomator2 server that a job (run_all.py uses it) may have left on the phone. The
    phone is reserved for this run, so nothing else of ours is using it. The pattern is bracketed
    so pkill doesn't match the device shell that runs it."""
    for args in (("shell", "pkill", "-f", "'com[.]github[.]uiautomator'"),  # uiautomator2 3.x server
                 ("shell", "am", "force-stop", "com.github.uiautomator")):  # 2.x app
        try:
            await adb.run(*args, serial=serial, timeout=15)
        except adb.AdbError:
            pass


async def _start_logcat(serial: str, d: Path):
    a = settings().adb
    try:
        await adb.run("logcat", "-c", serial=serial, timeout=15)
    except adb.AdbError:
        pass
    f = open(d / "logcat.txt", "ab")
    proc = await asyncio.create_subprocess_exec(*program(a), "-s", serial, "logcat", "-v", "threadtime",
                                                stdin=asyncio.subprocess.DEVNULL, stdout=f,
                                                stderr=asyncio.subprocess.STDOUT)
    f.close()  # the child has its own copy
    return proc


async def _stop_proc(proc) -> None:
    if proc.returncode is None:
        try:
            proc.terminate()
            await asyncio.wait_for(proc.wait(), 5)
        except ProcessLookupError:
            pass
        except TimeoutError:
            proc.kill()
            await proc.wait()


class Recorder:
    """Records the phone's screen in pieces of just under 3 minutes (Android's limit per
    recording) until stopped, keeping only the last two pieces on the phone."""

    def __init__(self, serial: str, folder: Path):
        self.serial, self.folder = serial, folder
        self.pieces: list[str] = []
        self.proc = None
        self.done = False
        self.task: asyncio.Task | None = None

    async def start(self) -> None:
        self.task = asyncio.create_task(self._loop())

    async def _loop(self) -> None:
        n = 0
        while not self.done:
            n += 1
            remote = f"/sdcard/pf-rec-{n}.mp4"
            self.pieces.append(remote)
            self.proc = await asyncio.create_subprocess_exec(
                *program(settings().adb), "-s", self.serial, "shell", "screenrecord", "--time-limit", str(VIDEO_PIECE),
                "--bit-rate", "4000000", remote,
                stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
            started = time.time()
            await self.proc.wait()
            if len(self.pieces) > 2:
                old = self.pieces.pop(0)
                await adb.run("shell", "rm", "-f", old, serial=self.serial)
            if time.time() - started < 2 and not self.done:
                break  # screenrecord can't run on this phone; don't spin

    async def stop(self, keep: bool) -> list[str]:
        self.done = True
        # SIGINT makes screenrecord finish the file properly.
        await adb.run("shell", "pkill", "-INT", "screenrecord", serial=self.serial, timeout=10)
        try:
            await asyncio.wait_for(asyncio.shield(self.task), 15)
        except TimeoutError:
            if self.proc and self.proc.returncode is None:
                self.proc.kill()
        saved = []
        if keep:
            await asyncio.sleep(0.5)  # let the phone close the file
            for i, remote in enumerate(self.pieces[-2:], 1):
                local = self.folder / f"video-{i}.mp4"
                r = await adb.run("pull", remote, str(local), serial=self.serial, timeout=180)
                if r.code == 0 and local.exists() and local.stat().st_size > 0:
                    saved.append(local.name)
        if self.pieces:
            await adb.run("shell", "rm", "-f", *self.pieces, serial=self.serial)
        return saved


def _finish(run_id: str, interrupted: bool = False) -> None:
    run = get_run(run_id)
    ps = run["phones"].values()
    for p in ps:
        if p["status"] in ("queued", "updating", "running"):
            if interrupted:
                p["status"], p["message"] = "interrupted", "The dashboard restarted during the run."
            else:
                p["status"], p["message"] = "error", p["message"] or "The run ended before this phone finished."
    statuses = {p["status"] for p in ps}
    if interrupted:
        run["status"] = "interrupted"
    elif run_id in _stopping:
        run["status"] = "stopped"
    elif "failed" in statuses:
        run["status"] = "failed"
    elif statuses & {"error", "interrupted"}:
        run["status"] = "error"
    else:
        run["status"] = "passed"
    total = sum(len(p["flows"]) for p in ps)
    passed = sum(1 for p in ps for f in p["flows"] if f["status"] == "passed")
    failed = sum(1 for p in ps for f in p["flows"] if f["status"] == "failed")
    failures: dict[str, list[str]] = {}
    for s, p in run["phones"].items():
        for f in p["flows"]:
            if f["status"] == "failed":
                failures.setdefault(f["name"], []).append(p["label"] or s)
    run["summary"] = {"flows": total, "passed": passed, "failed": failed, "failures": failures,
                      "errors": sum(1 for p in ps if p["status"] == "error")}
    versions = sorted({v for p in ps for v in p["apps"].values() if v != "not installed"})
    run["tested"] = ", ".join(versions[:3])
    run["ended"] = time.time()
    run["message"] = message = summary_text(run)
    _save_run(run)
    if settings().alert_url and not interrupted and (run["status"] != "passed" or run["trigger"] != "manual"):
        _later(_alert(message))


async def _alert(text: str) -> None:
    try:
        await asyncio.to_thread(health.send_alert, f"Phone farm: {text}")
    except Exception:  # an alert that can't be sent mustn't break anything
        pass


def summary_text(run: dict) -> str:
    s = run["summary"]
    n = len(run["phones"])
    phones_txt = f"{n} phone{'s' if n != 1 else ''}"
    what = f"UI tests ({run['trigger']})" if run["trigger"] != "manual" else "UI tests"
    tested = f" on {run['tested']}" if run.get("tested") else ""
    if run["status"] == "stopped":
        return f"{what} stopped: {s['passed']} of {s['flows']} flows passed on {phones_txt}."
    if run["status"] == "interrupted":
        return f"{what} were cut off by a restart: {s['passed']} of {s['flows']} flows passed on {phones_txt}."
    if run["status"] == "passed":
        return f"{what} passed: {s['flows']} flows on {phones_txt}{tested}."
    parts = []
    if s["failed"]:
        worst = "; ".join(f"{name} on {', '.join(who[:4])}{' and more' if len(who) > 4 else ''}"
                          for name, who in list(s["failures"].items())[:3])
        parts.append(f"{s['failed']} of {s['flows']} flows failed on {phones_txt}{tested}: {worst}")
    if s["errors"]:
        parts.append(f"{s['errors']} phone{'s' if s['errors'] != 1 else ''} couldn't run the tests")
    return f"{what}: " + (". ".join(parts) or "something went wrong") + "."


def file_path(run_id: str, serial: str, rel: str) -> Path:
    base = (_run_dir(run_id) / serial).resolve()
    target = (base / rel).resolve()
    if base not in target.parents or not target.is_file():
        raise NotFound(rel)
    return target


async def wait_idle() -> None:
    for t in list(_tasks.values()):
        if not t.done():
            await asyncio.wait({t})


def cancel_all() -> None:
    """At shutdown: end every Maestro process so none outlives the dashboard."""
    for proc in _procs.values():
        procs.signal_group(proc.pid, signal.SIGTERM)
    for t in _tasks.values():
        t.cancel()
