"""Every Python the installers start for `-m venv`, `-m pip` or `-c` runs isolated (`-I`).

`python -m` and `python -c` look in the current folder before the standard library, so an installer started from a
folder holding someone else's venv.py, pip.py or secrets.py ran that file instead (with sudo, for the pip step on a
Mac). `-I` leaves the current folder, the user's site-packages and PYTHON* variables out of it. The app.auth steps
need PYTHONPATH and are handled by running them from the dashboard's own folder instead.
"""
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]

# A python (by any of the names the installers use) followed straight by -m venv, -m pip or -c: no -I in between.
SHELL_UNISOLATED = re.compile(r'(?:python3?|\$PY"?|bin/python"?)\s+-(?:m\s+(?:venv|pip)\b|c\b)')
# The same in install.ps1, where the arguments are an array: @("-m", "venv", ...) or @("-c", ...).
POWERSHELL_UNISOLATED = re.compile(r'@\("-(?:m"\s*,\s*"(?:venv|pip)"|c")')


def code_lines(script: str):
    for n, line in enumerate((REPO / script).read_text().splitlines(), 1):
        if not line.lstrip().startswith("#"):
            yield n, line


@pytest.mark.parametrize("script", ["install.sh", "install-mac.sh"])
def test_shell_installers_isolate_python_for_venv_pip_and_c(script):
    loose = [f"{script}:{n}: {line.strip()}" for n, line in code_lines(script) if SHELL_UNISOLATED.search(line)]
    assert not loose, "run these with -I:\n" + "\n".join(loose)


def test_windows_installer_isolates_python_for_venv_pip_and_c():
    loose = [f"install.ps1:{n}: {line.strip()}" for n, line in code_lines("install.ps1") if POWERSHELL_UNISOLATED.search(line)]
    assert not loose, "run these with -I:\n" + "\n".join(loose)


@pytest.mark.parametrize("script", ["install.sh", "install-mac.sh", "install.ps1"])
def test_the_isolated_calls_are_really_there(script):
    """A guard for the guard: the patterns above must still find the calls they are written for."""
    isolated = re.compile(r'(?:python3?|\$PY"?|bin/python"?)\s+-I\s+-(?:m\s+(?:venv|pip)\b|c\b)|@\("-I",\s*"-(?:m"|c")')
    assert sum(1 for _, line in code_lines(script) if isolated.search(line)) >= 3
