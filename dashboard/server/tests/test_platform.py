"""The pieces that differ between Linux, macOS and Windows, and the pf-* commands.
CI runs this file on all three."""
import asyncio
import importlib.util
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from app import config
from app.services import host, procs, uitests

REPO = Path(__file__).resolve().parents[3]
BIN = REPO / "host" / "bin"


def _pflib():
    if "pflib" not in sys.modules:
        spec = importlib.util.spec_from_file_location("pflib", REPO / "host" / "lib" / "pflib.py")
        mod = importlib.util.module_from_spec(spec)
        sys.modules["pflib"] = mod  # dataclasses look their module up here
        spec.loader.exec_module(mod)
    return sys.modules["pflib"]


def pf(cmd: str, *args: str, env: dict | None = None, input: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(BIN / cmd), *args], capture_output=True, text=True,
                          encoding="utf-8", env={**os.environ, **(env or {})}, input=input, timeout=60)


# ---- the dashboard and the pf-* commands agree ------------------------------------------

def test_both_read_the_settings_file_the_same_way():
    text = textwrap.dedent(r'''
        # a comment
        PF_DIR="C:\Users\lab\pf"
        PF_USER=lab   # who runs the phones
        ALERT_URL=https://hooks.example/abc#frag
        PF_TEMP_WARN='41.5'
        PHONES_CSV="/srv/my # phones.csv" # quoted, so the # stays
        lower=ignored
          PF_EXPECTED=8
    ''')
    assert config.parse_conf(text) == _pflib().parse_conf(text) == {
        "PF_DIR": r"C:\Users\lab\pf", "PF_USER": "lab", "ALERT_URL": "https://hooks.example/abc#frag",
        "PF_TEMP_WARN": "41.5", "PHONES_CSV": "/srv/my # phones.csv", "PF_EXPECTED": "8"}


def test_both_look_in_the_same_places(monkeypatch):
    lib = _pflib()
    assert config._default_conf() == lib.default_conf()
    assert config._default_state() == lib.default_state_dir()
    assert config.venv_python(Path("v")) == lib.venv_python(Path("v"))
    monkeypatch.delenv("ADB", raising=False)
    assert config.default_adb() == lib.default_adb()
    expected = {"linux": "/etc/phonebotfarm.conf",
                "mac": "/Library/Application Support/PhoneBotFarm/phonebotfarm.conf"}.get(config.PLATFORM)
    if expected:
        assert str(config._default_conf()) == expected
    else:
        assert config._default_conf().parts[-2:] == ("PhoneBotFarm", "phonebotfarm.conf")


def test_settings_page_saves_windows_paths(client, lab):
    config.write_conf({"PF_TEST_PATH": r"D:\lab\pf"})
    try:
        assert config.read_conf()["PF_TEST_PATH"] == r"D:\lab\pf"
        with pytest.raises(ValueError):
            config.write_conf({"PF_TEST_PATH": 'bad"quote'})
    finally:
        lab["conf"].write_text("\n".join(x for x in lab["conf"].read_text().splitlines() if "PF_TEST_PATH" not in x) + "\n")


# ---- pf-* commands against the fake lab --------------------------------------------------

def test_pf_status(lab):
    r = pf("pf-status")
    lines = r.stdout.splitlines()
    assert lines[0].split() == ["LABEL", "SERIAL", "STATE", "MODEL", "ANDROID", "BATT", "TEMP", "NOTE"]
    assert any(x.startswith("PF-01") and "88%" in x and "31.2C" in x for x in lines)
    assert any(x.startswith("PF-02") and "warm: check the fan" in x for x in lines)
    assert any(x.startswith("?") and "R58X0004DDD" in x and "HOT: unplug it now (>= 45 C)" in x for x in lines)
    assert any("R58X0003CCC" in x and "unlock it, tap Allow" in x for x in lines)
    assert any(x.startswith("PF-05") and "missing" in x and "hub port 5" in x for x in lines)
    # mapped phones first, in label order; unmapped ("?") after them
    rows = [x.split()[0] for x in lines[1:] if x and not x[0].isdigit() and not x.startswith(("Samsung", "Ports"))]
    assert rows == ["PF-01", "PF-02", "PF-05", "?", "?"]
    assert "3 of 4 phones ready." in r.stdout
    assert r.returncode == 1  # one expected phone isn't ready


def test_pf_health_logs_and_alerts(lab):
    health_csv, alerts_csv = lab["pf"] / "health.csv", lab["pf"] / "alerts.csv"
    before = health_csv.read_text().count("\n") if health_csv.exists() else 0
    r = pf("pf-health")
    assert r.returncode == 0, r.stderr
    assert "ALERT: Phone farm: only 3/4 phones online" in r.stdout
    assert "ALERT: Phone farm: PF-02 battery at 41.5C. Check it." in r.stdout
    assert "ALERT: Phone farm: R58X0004DDD battery at 46.2C. Unplug it now." in r.stdout
    assert r.stdout.rstrip().endswith(f"3 of 4 phones online, logged to {health_csv}")
    rows = health_csv.read_text().splitlines()
    assert rows[0] == "time,label,serial,battery_pct,temp_c" and len(rows) - max(before, 1) == 3
    assert rows[-3].endswith(",PF-01,R58X0001AAA,88,31.2")
    assert '"Phone farm: R58X0004DDD battery at 46.2C. Unplug it now."' in alerts_csv.read_text()


def test_pf_configure_and_reboot(lab):
    r = pf("pf-configure", "pf-02", "R58X0004DDD")
    assert r.returncode == 0, r.stdout + r.stderr
    assert "configured PF-02 (R58X0002BBB)" in r.stdout and "2 of 2 phones configured." in r.stdout
    log = lab["log"].read_text()
    assert "R58X0002BBB shell settings put global window_animation_scale 0" in log
    assert "R58X0004DDD shell cmd uimode night yes" in log
    r = pf("pf-configure", "R58X0003CCC")  # unauthorized
    assert r.returncode == 1 and "FAILED     R58X0003CCC (R58X0003CCC)" in r.stdout

    lab["log"].write_text("")
    assert "Cancelled." in pf("pf-reboot-all", input="n\n").stdout
    assert lab["log"].read_text() == ""
    r = pf("pf-reboot-all", "--yes", "--delay", "0")
    assert r.returncode == 0 and "rebooting PF-01 (R58X0001AAA)" in r.stdout
    assert lab["log"].read_text().count(" reboot") == 3


def test_pf_map_with_nothing_unplugged(lab, tmp_path):
    csv = tmp_path / "phones.csv"
    r = pf("pf-map", "--ports", "1", "--timeout", "1", env={"PHONES_CSV": str(csv)})
    assert r.returncode == 0, r.stderr
    assert "Found 4 phones. Mapping hub ports 1 to 1." in r.stdout
    assert "Nothing was unplugged in 1s. Skipping port 1." in r.stdout
    assert csv.read_text() == "label,serial,hub_port,notes\n"
    assert pf("pf-map", "--bogus").returncode == 2


def test_pf_run_uses_the_lab_venv(lab):
    (lab["pf"] / "hello.py").write_text("import sys, os\nprint('hi from', os.path.basename(os.getcwd()), sys.argv[1:])\nsys.exit(3)\n")
    try:
        r = pf("pf-run", "hello.py", "a", "b")
        assert r.returncode == 3 and "hi from pf ['a', 'b']" in r.stdout
    finally:
        (lab["pf"] / "hello.py").unlink()


def test_health_check_button_runs_pf_health(client, lab):
    r = client.post("/api/health/run")
    assert r.status_code == 200, r.text
    assert "3 of 4 phones online" in r.json()["message"]


# ---- process groups ----------------------------------------------------------------------

def test_a_process_group_is_ended_with_its_children(tmp_path):
    pidfile = tmp_path / "child.pid"
    code = ("import subprocess, sys, time\n"
            "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            f"open({str(pidfile)!r}, 'w').write(str(c.pid))\n"
            "time.sleep(60)\n")

    async def go():
        proc = await procs.spawn(sys.executable, "-c", code, stdin=asyncio.subprocess.DEVNULL)
        for _ in range(100):
            if pidfile.exists() and pidfile.read_text():
                break
            await asyncio.sleep(0.1)
        child = int(pidfile.read_text())
        assert procs.members(proc.pid) == 2 and procs.alive(child)
        assert await procs.end_group(proc.pid, 2.0) == 2
        await proc.wait()
        assert not procs.alive(child) and procs.members(proc.pid) == 0

    asyncio.run(go())


# ---- per-OS details ----------------------------------------------------------------------

def test_maestro_on_windows_starts_java_not_the_bat(monkeypatch, tmp_path):
    bat = tmp_path / "maestro" / "bin" / "maestro.bat"
    bat.parent.mkdir(parents=True)
    bat.write_text("@echo off\n")
    (tmp_path / "maestro" / "lib").mkdir()
    java_home = tmp_path / "jre"
    (java_home / "bin").mkdir(parents=True)
    (java_home / "bin" / "java.exe").write_text("")
    monkeypatch.setattr(uitests, "WINDOWS", True)
    monkeypatch.setenv("JAVA_HOME", str(java_home))
    cmd = uitests.maestro_command(str(bat))
    assert cmd[0] == str(java_home / "bin" / "java.exe")
    assert cmd[-3:] == ["-classpath", str(bat.resolve().parent.parent / "lib" / "*"), "maestro.cli.AppKt"]
    assert not any(c.lower().endswith(".bat") for c in cmd)
    monkeypatch.setattr(uitests, "WINDOWS", False)
    assert uitests.maestro_command("/opt/maestro/bin/maestro") == ["/opt/maestro/bin/maestro"]
    assert uitests.maestro_command("x/fake.py") == [sys.executable, "x/fake.py"]


def test_the_installed_maestro_wins_over_one_on_path(monkeypatch, tmp_path):
    """On Windows the installer puts a maestro.cmd shim on PATH for people to use; the
    dashboard must find the real install, whose folder has lib/ and the VERSION file."""
    own = tmp_path / "pf" / "PhoneBotFarm" / "maestro" / "bin" / "maestro.bat"
    own.parent.mkdir(parents=True)
    own.write_text("@echo off\n")
    own.chmod(0o755)
    (own.parent.parent / "VERSION").write_text("2.13.0\n")
    shims = tmp_path / "shims"
    shims.mkdir()
    for name in ("maestro", "maestro.cmd"):
        (shims / name).write_text("@echo off\n")
        (shims / name).chmod(0o755)
    monkeypatch.setattr(uitests, "WINDOWS", True)
    monkeypatch.setenv("ProgramFiles", str(tmp_path / "pf"))
    monkeypatch.setenv("PATH", str(shims) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.delenv("PF_MAESTRO", raising=False)
    assert uitests.maestro() == str(own)
    assert uitests.maestro_info()["version"] == "2.13.0"


def test_health_timer_runs_only_off_linux(monkeypatch):
    calls = []

    async def fake_health():
        calls.append(1)
        return "ok"

    async def go(platform):
        monkeypatch.setattr(host, "PLATFORM", platform)
        monkeypatch.setattr(host, "HEALTH_EVERY", 0.05)
        monkeypatch.setattr(host, "run_health", fake_health)
        t = host.start_health_timer()
        await asyncio.sleep(0.3)
        state = await host._service("pf-health") if platform != "linux" else None
        if t:
            t.cancel()
        return t, state

    t, _ = asyncio.run(go("linux"))
    assert t is None and not calls
    t, state = asyncio.run(go("mac"))
    assert t is not None and len(calls) >= 2 and state == "active"


def test_password_tool_reads_utf8_or_the_environment(lab):
    """The installers and pf-dashboard-passwd hand the password to app.auth. It must arrive
    unchanged on every OS: as UTF-8 on stdin (any console code page), or in the environment
    (the Windows installer, since Windows PowerShell re-encodes what it pipes)."""
    from app import auth
    env = {k: v for k, v in os.environ.items() if k != "PF_NEW_DASHBOARD_PASSWORD"}
    env["PYTHONPATH"] = str(Path(__file__).resolve().parents[1])
    tool = [sys.executable, "-m", "app.auth", "set-password"]
    pw = "contraseña ñandú 1"
    r = subprocess.run(tool, input=(pw + "\r\n").encode("utf-8"), env=env, capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert auth.check_password(pw, auth.load_secrets()["password_hash"])
    r = subprocess.run(tool, input=b"", env={**env, "PF_NEW_DASHBOARD_PASSWORD": "from the environment"},
                       capture_output=True, timeout=60)
    assert r.returncode == 0, r.stderr
    assert auth.check_password("from the environment", auth.load_secrets()["password_hash"])
    r = subprocess.run(tool, input="short\n".encode(), env=env, capture_output=True, timeout=60)
    assert r.returncode == 1 and b"8 characters" in r.stderr
