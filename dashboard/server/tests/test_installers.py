"""The shell installers' password helper, run for real.

The helper runs `python -m app.auth` with the dashboard on PYTHONPATH. But `python -m` puts the current
directory ahead of PYTHONPATH, so an installer started from a folder that has its own app.py (or an app/
folder) ran that file instead of the dashboard's, and stopped at the dashboard step with a Flask import error.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="runs the shell installers")


def helper_text(script: str) -> str:
    """dash_auth() from a shell installer, from its first line to the closing brace in column 0."""
    lines = (REPO / script).read_text().splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("dash_auth() {"))
    end = next(i for i in range(start, len(lines)) if lines[i] == "}")
    return "\n".join(lines[start : end + 1])


@pytest.mark.parametrize("script", ["install.sh", "install-mac.sh"])
def test_the_password_helper_ignores_an_app_py_in_the_folder_the_installer_started_from(script, tmp_path):
    # A lab layout: the dashboard's real code, and a "venv" python that is this test's own python.
    install = tmp_path / "opt"
    venv_bin = install / "dashboard" / "venv" / "bin"
    venv_bin.mkdir(parents=True)
    (install / "dashboard" / "server").symlink_to(REPO / "dashboard" / "server")
    python = venv_bin / "python"
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)

    # The folder the person happened to be in, with someone else's app.py in it.
    decoy = tmp_path / "samfw_tool"
    decoy.mkdir()
    (decoy / "app.py").write_text('raise SystemExit("someone else\'s app.py ran")\n')

    state = tmp_path / "state"
    state.mkdir()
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
    assert "someone else's app.py ran" not in r.stderr + r.stdout
    assert r.returncode == 0, r.stderr
