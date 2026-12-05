"""Test lab: a fake adb with four phones, a private conf, state dir and pf dir.
Everything lives under a temp folder; nothing on the real host is touched."""
from __future__ import annotations

import asyncio
import os
import shutil
import stat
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


def _setup() -> None:
    (FAKE / "screens").mkdir(parents=True)
    (FAKE / "unplugged").mkdir()
    (FAKE / "devices").write_text(DEVICES)
    Image.new("RGB", (1080, 2340), (30, 60, 90)).save(FAKE / "screens" / "default.png")
    adb = FAKE / "adb"
    shutil.copy(HERE / "fake_adb", adb)
    adb.chmod(adb.stat().st_mode | stat.S_IEXEC)
    maestro = FAKE / "maestro"
    shutil.copy(HERE / "fake_maestro", maestro)
    maestro.chmod(maestro.stat().st_mode | stat.S_IEXEC)
    PF_DIR.mkdir()
    (PF_DIR / "phones.csv").write_text(
        "label,serial,hub_port,notes\n"
        "PF-01,R58X0001AAA,1,Galaxy A15\n"
        "PF-02,R58X0002BBB,2,Galaxy A15\n"
        "PF-05,R58X0005EEE,5,Galaxy A15\n")
    venv_bin = PF_DIR / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    (venv_bin / "python").symlink_to(sys.executable)
    CONF.write_text(f'# test conf\nPF_USER=tester\nPF_DIR={PF_DIR}\nPF_EXPECTED=4\n'
                    'PF_TEMP_WARN=40\nPF_TEMP_UNPLUG=45\nALERT_URL=""\n')
    os.environ.update(FAKE=str(FAKE), ADB=str(adb), PF_CONF=str(CONF), PF_STATE_DIR=str(STATE),
                      PF_WEB_DIST=str(ROOT / "no-dist"), PF_APPS_TICK="0", PF_MAESTRO=str(maestro),
                      NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")


_setup()
sys.path.insert(0, str(HERE.parent))

from fastapi.testclient import TestClient  # noqa: E402

from app import auth  # noqa: E402
from app.main import app  # noqa: E402
from app.services import apps, jobs, phones, uitests  # noqa: E402

PASSWORD = "correct horse battery"


@pytest.fixture()
def lab():
    """Reset the fake lab between tests."""
    (FAKE / "devices").write_text(DEVICES)
    for f in (FAKE / "unplugged").iterdir():
        f.unlink()
    for d in (FAKE / "pkgs", FAKE / "install-fail", STATE / "apps", FAKE / "rec", FAKE / "maestro-fail",
              FAKE / "maestro-crash", STATE / "tests", PF_DIR / "flows"):
        shutil.rmtree(d, ignore_errors=True)
    for f in (FAKE / "maestro-hang", FAKE / "maestro-calls.jsonl"):
        f.unlink(missing_ok=True)
    jobs._held.clear()
    log = FAKE / "log"
    log.write_text("")
    phones.invalidate()
    return {"fake": FAKE, "pf": PF_DIR, "state": STATE, "conf": CONF, "log": log}


@pytest.fixture()
def client(lab):
    auth._failures.clear()
    auth.set_password(PASSWORD)
    # Each TestClient runs its own event loop; the server only ever has one. A lock that
    # waited on an earlier test's loop can't be used on this one, so start fresh.
    phones._lock = asyncio.Lock()
    with TestClient(app) as c:
        r = c.post("/api/login", json={"password": PASSWORD})
        assert r.status_code == 200, r.text
        c.headers["X-PF-Request"] = "1"
        yield c
        c.portal.call(apps.wait_idle)  # let background installs and test runs finish on this loop
        c.portal.call(uitests.wait_idle)


@pytest.fixture()
def anon(lab):
    auth._failures.clear()
    auth.set_password(PASSWORD)
    with TestClient(app) as c:
        yield c
