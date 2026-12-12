"""The password helpers, run for real: the shell installers' dash_auth() and the pf-dashboard-passwd command.

Each runs `python -m app.auth` with the dashboard on PYTHONPATH. But `python -m` puts the current directory
ahead of PYTHONPATH, so one started from a folder that has its own app.py (or an app/ folder) ran that file
instead of the dashboard's, and the installer stopped at the dashboard step with a Flask import error.
"""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
DECOY_MESSAGE = "a stray app.py ran"

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="runs the shell installers")


def helper_text(script: str) -> str:
    """dash_auth() from a shell installer, from its first line to the closing brace in column 0."""
    lines = (REPO / script).read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("dash_auth() {"))
    end = next(i for i in range(start, len(lines)) if lines[i] == "}")
    return "\n".join(lines[start : end + 1])


def lab_layout(tmp_path: Path) -> tuple[Path, Path, Path]:
    """An install folder holding the dashboard's real code and a "venv" python that is this test's own python,
    a state folder, and the folder the person happened to be in, with someone else's app.py in it."""
    install = tmp_path / "opt"
    venv_bin = install / "dashboard" / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    (install / "dashboard" / "server").symlink_to(REPO / "dashboard" / "server")
    python = venv_bin / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)

    decoy = tmp_path / "samfw_tool"
    decoy.mkdir()
    (decoy / "app.py").write_text(f'raise SystemExit("{DECOY_MESSAGE}")\n')

    state = tmp_path / "state"
    state.mkdir()
    return install, state, decoy


@pytest.mark.parametrize("script", ["install.sh", "install-mac.sh"])
def test_the_password_helper_ignores_an_app_py_in_the_folder_the_installer_started_from(script, tmp_path):
    install, state, decoy = lab_layout(tmp_path)
    env = {
        **os.environ,
        "INSTALL_DIR": str(install),
        "STATE_DIR": str(state),
        "CONF": str(tmp_path / "phonebotfarm.conf"),
        "PF_USER": subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip(),
    }
    program = (
        f"set -eu\n{helper_text(script)}\n"
        'printf "%s\\n" "correct horse battery" | dash_auth set-password\n'
        "dash_auth has-password\n"
    )
    r = subprocess.run(["bash", "-c", program], cwd=decoy, env=env, capture_output=True, text=True, timeout=60)
    assert DECOY_MESSAGE not in r.stderr + r.stdout
    assert r.returncode == 0, r.stderr


def test_pf_dashboard_passwd_ignores_an_app_py_in_the_folder_it_is_run_from(tmp_path):
    install, state, decoy = lab_layout(tmp_path)
    env = {
        **os.environ,
        "PF_INSTALL_DIR": str(install),
        "PF_STATE_DIR": str(state),
        "PF_CONF": str(tmp_path / "phonebotfarm.conf"),
        "PF_DASHBOARD_PASSWORD": "correct horse battery",
    }
    command = REPO / "host" / "bin" / "pf-dashboard-passwd"
    r = subprocess.run([sys.executable, str(command)], cwd=decoy, env=env, capture_output=True, text=True, timeout=60)
    assert DECOY_MESSAGE not in r.stderr + r.stdout
    assert r.returncode == 0, r.stderr
    assert (state / "secrets.json").exists() or any(state.iterdir()), "the password was saved in the state folder"


# --- a re-run keeps the dashboard port -------------------------------------------------------------------------

LINUX_INSTALLER = (REPO / "install.sh").read_text()


def _unit_the_installer_writes(port: str) -> str:
    """The pf-dashboard.service text install.sh writes, with its own placeholders filled in."""
    m = re.search(r"^  write_file /etc/systemd/system/pf-dashboard\.service [^\n]*<<UNIT\n(.*?)^UNIT$", LINUX_INSTALLER, re.M | re.S)
    assert m, "install.sh no longer writes pf-dashboard.service as one heredoc"
    return (m.group(1).replace("$DASH_PORT", port).replace("$PF_USER", "lab")
            .replace("$venv", "/opt/v").replace("$app", "/opt/a").replace("$STATE_DIR", "/var/lib/phonebotfarm")
            .replace("$CONF", "/etc/phonebotfarm.conf"))


def _kept_port(unit_text: str | None, tmp_path: Path) -> str:
    """Runs install.sh's own unit_port function against a unit file (or none) and returns what it prints."""
    m = re.search(r"^unit_port\(\) \{\n.*?^\}\n", LINUX_INSTALLER, re.M | re.S)
    assert m, "install.sh has no unit_port() function"
    unit = tmp_path / "pf-dashboard.service"
    if unit_text is not None:
        unit.write_text(unit_text)
    out = subprocess.run([shutil.which("bash"), "-c", f'DASH_UNIT="$1"\n{m.group(0)}\nunit_port', "bash", str(unit)],
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_a_rerun_keeps_the_port_the_dashboard_already_uses(tmp_path):
    """Same as the Mac installer: running install.sh again without --dashboard-port must not move the dashboard to 8080."""
    assert _kept_port(_unit_the_installer_writes("8090"), tmp_path) == "8090"
    assert _kept_port(_unit_the_installer_writes("8080"), tmp_path) == "8080"
    assert _kept_port(_unit_the_installer_writes("443"), tmp_path) == "443"


def test_no_unit_or_an_odd_one_keeps_nothing(tmp_path):
    assert _kept_port(None, tmp_path) == ""
    assert _kept_port("[Service]\nExecStart=/bin/true\n", tmp_path) == ""
    assert _kept_port("[Service]\nExecStart=/opt/v/bin/uvicorn app.main:app --port 99999999 --log-level warning\n", tmp_path) == "", \
        "more than five digits is not a port"
    assert _kept_port("[Service]\n# ExecStart=/x --port 9000\nExecStart=/x --port 8123", tmp_path) == "8123", "a comment is not the command"


def test_an_explicit_dashboard_port_still_wins_over_the_kept_one():
    parse = LINUX_INSTALLER[LINUX_INSTALLER.index("parse_args() {"):]
    parse = parse[: parse.index("\n}\n")]
    assert "--dashboard-port) DASH_PORT=$2; DASH_PORT_GIVEN=1;" in parse
    assert re.search(r'\[ "\$DASH_PORT_GIVEN" = 0 \][^\n]*unit_port', parse), "the kept port is only used without the flag"
    assert parse.index("unit_port") > parse.index("done"), "the kept port is read after all the flags are parsed"
    assert parse.index("unit_port") < parse.index("--dashboard-port needs a port number"), "and it is validated like any port"
    assert "a re-run keeps the port" in LINUX_INSTALLER, "--help says so"
