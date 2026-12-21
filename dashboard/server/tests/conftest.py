"""Test lab: a fake adb with four phones, a private conf, state dir and pf dir.
Everything lives under a temp folder; nothing on the real host is touched."""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = Path(tempfile.mkdtemp(prefix="pf-test-"))
FAKE = ROOT / "fake"
PF_DIR = ROOT / "pf"
STATE = ROOT / "state"
CONF = ROOT / "phonebotfarm.conf"

DEVICES = """\
R58X0001AAA device SM_A156U 312 88
R58X0002BBB device SM_A156U 415 64
R58X0003CCC unauthorized SM_A156U 0 0
R58X0004DDD device SM_A156U 462 23
"""


def _fake_venv(venv: Path) -> None:
    """A stand-in for the lab venv that runs this Python. Windows can't run a symlinked
    python.exe outside its folder, so there it's a real (empty) venv."""
    if os.name == "nt":
        subprocess.run([sys.executable, "-m", "venv", "--without-pip", "--system-site-packages", str(venv)], check=True)
        return
    venv_bin = venv / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(sys.executable)


def _setup() -> None:
    (FAKE / "screens").mkdir(parents=True)
    (FAKE / "unplugged").mkdir()
    (FAKE / "devices").write_text(DEVICES)
    Image.new("RGB", (1080, 2340), (30, 60, 90)).save(FAKE / "screens" / "default.png")
    # The fakes are Python files; the dashboard and the pf-* commands run a .py "program"
    # with the current Python, so this works on every OS.
    adb = FAKE / "adb.py"
    shutil.copy(HERE / "fake_adb.py", adb)
    maestro = FAKE / "maestro.py"
    shutil.copy(HERE / "fake_maestro.py", maestro)
    shutil.copy(HERE / "fake_scrcpy.py", FAKE / "fake_scrcpy.py")  # fake_adb imports it when an app_process runs
    shutil.copy(HERE / "fixtures" / "clip.h264", FAKE / "clip.h264")
    PF_DIR.mkdir()
    (PF_DIR / "phones.csv").write_text(
        "label,serial,hub_port,notes\n"
        "PF-01,R58X0001AAA,1,Galaxy A15\n"
        "PF-02,R58X0002BBB,2,Galaxy A15\n"
        "PF-05,R58X0005EEE,5,Galaxy A15\n")
    _fake_venv(PF_DIR / "venv")
    CONF.write_text(f'# test conf\nPF_USER=tester\nPF_DIR={PF_DIR}\nPF_EXPECTED=4\n'
                    'PF_TEMP_WARN=40\nPF_TEMP_UNPLUG=45\nALERT_URL=""\n')
    os.environ.update(FAKE=str(FAKE), ADB=str(adb), PF_CONF=str(CONF), PF_STATE_DIR=str(STATE),
                      PF_WEB_DIST=str(ROOT / "no-dist"), PF_APPS_TICK="0", PF_SCHEDULE_TICK="0", PF_HEALTH_TICK="0",
                      PF_MAESTRO=str(maestro),
                      NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")


_setup()
sys.path.insert(0, str(HERE.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
from app.main import app  # noqa: E402
from app.services import apps, jobs, phones, schedules, uitests  # noqa: E402

# ---- why a test client's event loop stopped early ----
# Windows runs have ended a test with "This portal is not running" in TestClient's own clean-up: the thread that
# runs the app's event loop had stopped before the test was done with it. anyio ends that loop without a word
# whatever the reason, so these notes keep how each portal ended and explained_portal_stop() puts them in the error.
import contextlib  # noqa: E402
import traceback  # noqa: E402
import warnings  # noqa: E402

import anyio.from_thread as _from_thread  # noqa: E402

PORTAL_NOTES: list[str] = []
ON_WINDOWS = sys.platform == "win32"
_real_portal_exit = _from_thread.BlockingPortal.__aexit__
_real_portal_stop = _from_thread.BlockingPortal.stop


async def _noting_portal_exit(self, exc_type, exc_val, exc_tb):
    how = "".join(traceback.format_exception(exc_type, exc_val, exc_tb)) if exc_type else "no error"
    PORTAL_NOTES.append(f"{time.monotonic():.3f} leaving the portal's loop with {how}")
    return await _real_portal_exit(self, exc_type, exc_val, exc_tb)


async def _noting_portal_stop(self, cancel_remaining=False):
    PORTAL_NOTES.append(f"{time.monotonic():.3f} stop(cancel_remaining={cancel_remaining}) on thread "
                        f"{threading.current_thread().name}, called from:\n" + "".join(traceback.format_stack(limit=8)))
    return await _real_portal_stop(self, cancel_remaining)


_from_thread.BlockingPortal.__aexit__ = _noting_portal_exit
_from_thread.BlockingPortal.stop = _noting_portal_stop


# The one ending that is not ours to fix: asyncio's Windows (Proactor) loop dies in its own socket polling, while the
# test client shuts down. A socket read is aborted (WinError 995), then the loop fails again marking that read's
# future done. Every piece of that must be in one note, so any other way of ending still fails the test.
_WINDOWS_LOOP_CRASH = ("windows_events.py", "WinError 995", "f.set_exception(e)", "asyncio.exceptions.InvalidStateError")


def is_known_windows_loop_crash(note: str) -> bool:
    return all(piece in note for piece in _WINDOWS_LOOP_CRASH)


@contextlib.contextmanager
def explained_portal_stop():
    """Around a TestClient: if its clean-up fails because the portal already stopped, say how the portal ended.

    On Windows, the one known crash of asyncio's own loop (see above) is let through with a warning that carries
    the whole note: it happens after the test has finished, and the test's own result stands."""
    PORTAL_NOTES.clear()
    try:
        yield
    except RuntimeError as e:
        if "portal is not running" not in str(e):
            raise
        if ON_WINDOWS and any(is_known_windows_loop_crash(n) for n in PORTAL_NOTES):
            warnings.warn("asyncio's Windows event loop crashed while the test client shut down, after the test "
                          "had finished (known, ignored):\n" + "\n".join(PORTAL_NOTES), RuntimeWarning, stacklevel=2)
            return
        threads = ", ".join(t.name for t in threading.enumerate())
        raise RuntimeError(f"{e}\nHow the portal's loop ended (oldest first):\n" + "\n".join(PORTAL_NOTES) +
                           f"\nThreads now: {threads}") from e

PASSWORD = "correct horse battery"


@pytest.fixture()
def lab():
    """Reset the fake lab between tests."""
    (FAKE / "devices").write_text(DEVICES)
    for f in (FAKE / "unplugged").iterdir():
        f.unlink()
    for d in (FAKE / "scrcpy", FAKE / "pushed", FAKE / "logcat", FAKE / "pkgs", FAKE / "install-fail", STATE / "apps", FAKE / "rec", FAKE / "maestro-fail",
              FAKE / "maestro-crash", STATE / "tests", PF_DIR / "flows", STATE / "jobs"):
        shutil.rmtree(d, ignore_errors=True)
    for f in (FAKE / "maestro-hang", FAKE / "maestro-calls.jsonl", STATE / "schedules.json"):
        f.unlink(missing_ok=True)
    jobs._held.clear()
    log = FAKE / "log"
    log.write_text("")
    phones.invalidate()
    return {"fake": FAKE, "pf": PF_DIR, "state": STATE, "conf": CONF, "log": log}


STREAM_PHONES = ["R58X0101AAA", "R58X0102BBB", "R58X0103CCC", "R58X0104DDD"]
STAND_IN_JAR = b"stand-in for the real scrcpy server jar"
STAND_IN_JAR_SHA256 = hashlib.sha256(STAND_IN_JAR).hexdigest()


@pytest.fixture()
def stream_lab(lab, monkeypatch):
    """Four cool, online phones for the stream tests, a stand-in scrcpy jar in the state folder, and a
    clean stream module. The shared DEVICES list has a warm, a hot and an unauthorized phone, so the
    stream tests bring their own. The stand-in plays the pinned jar: the dashboard's pinned hash and the
    fake phones' answer to sha256sum are both the stand-in's. Returns the serials, P1 to P4."""
    from app.services import scrcpy_proto, stream
    monkeypatch.setattr(scrcpy_proto, "JAR_SHA256", STAND_IN_JAR_SHA256)
    monkeypatch.setenv("FAKE_JAR_SHA256", STAND_IN_JAR_SHA256)
    stream.reset()
    phones._lock = asyncio.Lock()      # every asyncio.run makes a new loop; a lock keeps the first one it saw
    (FAKE / "devices").write_text("".join(f"{s} device SM_A156U 310 80\n" for s in STREAM_PHONES))
    STATE.mkdir(parents=True, exist_ok=True)
    (STATE / "scrcpy-server-5.0.1.jar").write_bytes(STAND_IN_JAR)
    phones.invalidate()
    yield list(STREAM_PHONES)
    stream.reset()


def many_phones(n: int) -> list[str]:
    """`n` cool, online fake phones for tests that need a crowd. Returns their serials."""
    serials = [f"R58X{i:04d}ZZZ" for i in range(1, n + 1)]
    (FAKE / "devices").write_text("".join(f"{s} device SM_A156U 310 80\n" for s in serials))
    phones.invalidate()
    return serials


class Scrcpy:
    """What the fake scrcpy servers recorded, and the hooks that change what they do."""

    def __init__(self) -> None:
        self.dir = FAKE / "scrcpy"

    def control(self, serial: str) -> list[dict]:
        path = self.dir / f"{serial}.control.jsonl"
        if not path.is_file():
            return []
        out = []
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                out.append(json.loads(line))
            except ValueError:
                pass  # a line the fake is still writing
        return out

    def rotate(self, serial: str) -> None:
        self.dir.mkdir(exist_ok=True)
        (self.dir / f"{serial}.rotate").touch()

    def unrotate(self, serial: str) -> None:
        (self.dir / f"{serial}.rotate").unlink(missing_ok=True)

    def die(self, serial: str, says: str) -> None:
        """The phone's server prints `says` and exits at once, like a crash at startup ("Aborted" exits like SIGABRT)."""
        self.dir.mkdir(exist_ok=True)
        (self.dir / f"{serial}.die").write_text(says)

    def logcat(self, serial: str, text: str | None) -> None:
        """What `adb logcat -d` prints for this phone; None leaves logcat unavailable (it fails)."""
        (FAKE / "logcat").mkdir(exist_ok=True)
        if text is None:
            (FAKE / "logcat" / serial).unlink(missing_ok=True)
        else:
            (FAKE / "logcat" / serial).write_text(text)

    def clear(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)
        shutil.rmtree(FAKE / "pushed", ignore_errors=True)


@pytest.fixture()
def scrcpy(lab):
    s = Scrcpy()
    s.clear()
    return s


@pytest.fixture()
def client(lab):
    auth._failures.clear()
    auth.set_password(PASSWORD)
    # Each TestClient runs its own event loop; the server only ever has one. A lock that
    # waited on an earlier test's loop can't be used on this one, so start fresh.
    phones._lock = asyncio.Lock()
    with explained_portal_stop(), TestClient(app) as c:
        r = c.post("/api/login", json={"password": PASSWORD})
        assert r.status_code == 200, r.text
        c.headers["X-PF-Request"] = "1"
        yield c
        c.portal.call(apps.wait_idle)  # let background installs and test runs finish on this loop
        c.portal.call(uitests.wait_idle)
        c.portal.call(schedules.wait_idle)


@pytest.fixture()
def anon(lab):
    auth._failures.clear()
    auth.set_password(PASSWORD)
    with explained_portal_stop(), TestClient(app) as c:
        yield c


@pytest.fixture()
def alerts(lab):
    """Point ALERT_URL at a tiny local webhook. Yields a function that returns the alert
    texts received so far (waiting briefly for at least `n`)."""
    hits: list[str] = []

    class Hook(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"])).decode()
            hits.append(urllib.parse.parse_qs(body)["text"][0])
            self.send_response(200)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Hook)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    conf = lab["conf"].read_text()
    lab["conf"].write_text(conf.replace('ALERT_URL=""', f'ALERT_URL="http://127.0.0.1:{srv.server_address[1]}/hook"'))

    def received(n: int = 1, wait: float = 5.0) -> list[str]:
        end = time.time() + wait
        while len(hits) < n and time.time() < end:
            time.sleep(0.05)
        return list(hits)

    try:
        yield received
    finally:
        lab["conf"].write_text(conf)
        srv.shutdown()
