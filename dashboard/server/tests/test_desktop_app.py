"""PhoneBotFarm Desktop (Tauri): the things about it that can be checked without building it.

The app's logic has Rust tests (desktop/core) and the app itself is built on macOS in CI. These keep the pieces that
must agree with each other honest: the app's paths against the installer's, the web view's lack of powers, and the
files the bundle needs.
"""
import json
import plistlib
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
DESKTOP = REPO / "desktop"
TAURI = DESKTOP / "src-tauri"
CORE = (DESKTOP / "core" / "src" / "lib.rs").read_text(encoding="utf-8")
INSTALLER = (REPO / "install-mac.sh").read_text(encoding="utf-8")
CONF = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    tomllib = None


def rust_const(name: str) -> str:
    # rustfmt may put the value on the next line, so allow whitespace (including a line break) after the =
    m = re.search(rf'^pub const {name}: [&\w]+ =\s*"?([^";]*)"?;$', CORE, re.M)
    assert m, f"core/src/lib.rs has no `pub const {name}`"
    return m.group(1)


def installer_var(name: str) -> str:
    m = re.search(rf'^{name}="(.*)"$', INSTALLER, re.M)
    assert m, f'install-mac.sh has no {name}="..."'
    return m.group(1)


def test_the_app_looks_where_the_installer_puts_things():
    assert rust_const("LAUNCHD_PLIST_PATH") == installer_var("PLIST")
    assert rust_const("LAUNCHD_LABEL") + ".plist" == Path(installer_var("PLIST")).name
    log_dir = installer_var("LOG_DIR")
    assert rust_const("DASHBOARD_LOG_PATH") == f"{log_dir}/dashboard.log"
    default_port = rust_const("DEFAULT_PORT")
    assert re.search(rf"^DASH_PORT={default_port}\b", INSTALLER, re.M), "the app's default port is not the installer's"


def test_the_update_command_downloads_the_same_installer_the_installer_names():
    shown = installer_var("INSTALLER_URL").replace("$BRANCH", "main")
    assert rust_const("DEFAULT_INSTALLER_URL") == shown
    assert shown.startswith("https://")


def test_the_dashboard_window_has_no_powers_over_the_app():
    """The window shows a web page the dashboard serves. It must not be able to call the app's commands."""
    assert not (TAURI / "capabilities").exists(), "a capability would let the dashboard's web page call app commands"
    assert CONF["app"]["windows"] == [], "windows are made in code, with an external address and a navigation check"
    assert CONF["app"].get("withGlobalTauri") is not True
    lib = (TAURI / "src" / "lib.rs").read_text(encoding="utf-8")
    assert "on_navigation" in lib and "allows_navigation" in lib, "the window must only show the dashboard's own address"
    cargo = (TAURI / "Cargo.toml").read_text(encoding="utf-8")
    assert "devtools" not in cargo, "no developer tools in the shipped app"


def test_it_does_not_clash_with_the_swift_menu_bar_app():
    swift = plistlib.loads((REPO / "mac" / "app" / "Info.plist").read_bytes())
    assert CONF["identifier"] != swift["CFBundleIdentifier"]
    assert CONF["productName"] != swift["CFBundleName"], "both apps would be PhoneBotFarm.app"
    assert not CONF["identifier"].endswith(".app"), "Tauri refuses an identifier that ends in .app"


def test_the_versions_agree():
    if tomllib is None:
        return
    versions = {
        "tauri.conf.json": CONF["version"],
        "src-tauri/Cargo.toml": tomllib.loads((TAURI / "Cargo.toml").read_text(encoding="utf-8"))["package"]["version"],
        "core/Cargo.toml": tomllib.loads((DESKTOP / "core" / "Cargo.toml").read_text(encoding="utf-8"))["package"]["version"],
    }
    assert len(set(versions.values())) == 1, versions


def test_it_is_a_menu_bar_app_that_may_talk_to_a_dashboard_on_this_network():
    info = plistlib.loads((TAURI / "Info.plist").read_bytes())
    assert info["LSUIElement"] is True
    assert info["NSAppTransportSecurity"]["NSAllowsLocalNetworking"] is True
    assert CONF["bundle"]["macOS"]["minimumSystemVersion"] == "12.0"


def _png_header(path: Path) -> tuple[int, int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n", f"{path.name} is not a PNG"
    width, height, _depth, color_type = struct.unpack(">IIBB", data[16:26])
    return width, height, color_type


def test_the_bundle_has_every_icon_it_names_and_the_menu_bar_icons_have_transparency():
    for name in CONF["bundle"]["icon"]:
        assert (TAURI / name).is_file(), f"tauri.conf.json names {name}, which does not exist"
    for name in ("tray-running.png", "tray-down.png"):
        width, height, color_type = _png_header(TAURI / "icons" / name)
        assert (width, height) == (44, 44), name
        assert color_type == 6, f"{name} needs an alpha channel (RGBA) to be a menu-bar template image"


def test_the_window_files_the_bundle_needs_exist():
    assert (DESKTOP / CONF["build"]["frontendDist"].removeprefix("../") / "index.html").is_file()
    assert (DESKTOP / "Cargo.lock").is_file(), "builds use --locked, so the lock file must be committed"



def test_the_build_script_builds_in_a_copy_it_can_write_to():
    """The installer's folder belongs to root and the Tauri build writes next to its sources."""
    script = (DESKTOP / "build-mac.sh").read_text(encoding="utf-8")
    assert re.search(r'^rsync [^\n]*--exclude /target [^\n]*"\$here/" "\$work/"$', script, re.M), "it copies the folder first"
    assert re.search(r'^cd "\$work"$', script, re.M), "and builds there, not in the folder it was started from"
    assert "chmod -R u+w" in script, "a copy of a read-only folder is read-only too"


# ---- the installer keeps the desktop app up to date too, so one command updates everything ----

def installer_function(name: str) -> str:
    """The text of one function of install-mac.sh (one-line or multi-line), to run it on its own."""
    m = re.search(rf"^{name}\(\)[^\n]*\{{[^\n]*\n", INSTALLER, re.M)
    assert m, f"install-mac.sh has no {name}()"
    if m.group(0).rstrip().endswith("}"):
        return m.group(0)
    end = re.search(r"^\}\n", INSTALLER[m.start():], re.M)
    assert end, f"{name}() never ends"
    return INSTALLER[m.start(): m.start() + end.end()]


INSTALLER_ADDRESS = "https://example.com/install-mac.sh"
# These run the installer's shell function. The installer is for macOS, and CI runs them there and on Linux.
needs_bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="runs a shell function with POSIX paths")


def run_step_desktop(tmp_path, *, mode="auto", installed=False, running=False, build_ok=True, cargo=True, dry_run=0):
    """Runs install-mac.sh's step_desktop() with its real helpers and stand-ins for the build script and the system tools."""
    home, src, tools = tmp_path / "home", tmp_path / "src", tmp_path / "tools"
    for d in (home, src / "desktop", tools):
        d.mkdir(parents=True)
    calls, app = tmp_path / "calls", home / "Applications" / f"{CONF['productName']}.app"
    if installed:
        app.mkdir(parents=True)

    def tool(path: Path, body: str):
        path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
        path.chmod(0o755)

    tool(src / "desktop" / "build-mac.sh", f'echo "build $PF_INSTALLER_URL" >> "{calls}"\n' + (
        f'mkdir -p "{app}"\n' if build_ok else 'echo "error: the build broke" >&2\nexit 1\n'))
    tool(tools / "pgrep", f"exit {0 if running else 1}\n")
    tool(tools / "open", f'echo "open $*" >> "{calls}"\n')
    if cargo:
        tool(tools / "cargo", "exit 0\n")
    helpers = "".join(installer_function(n) for n in ("run", "root", "quiet", "have"))
    harness = f"""
set -Eeo pipefail
HOME="{home}"; SRC_DIR="{src}"; DO_DESKTOP={mode}; DRY_RUN={dry_run}; LOG="{tmp_path}/install.log"; WARNINGS=()
INSTALLER_URL="{INSTALLER_ADDRESS}"
step() {{ echo "STEP $*"; }}
info() {{ echo "INFO $*"; }}
ok()   {{ echo "OK $*"; }}
warn() {{ echo "WARN $*"; WARNINGS+=("$*"); }}
{helpers}
{installer_function("step_desktop")}
step_desktop
echo DONE
"""
    env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(home)}
    result = subprocess.run(["bash", "-c", harness], capture_output=True, text=True, env=env, timeout=60)
    done = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    return result, done, app


@needs_bash
def test_the_installer_rebuilds_the_desktop_app_that_is_already_installed(tmp_path):
    result, calls, app = run_step_desktop(tmp_path, installed=True)
    assert result.returncode == 0 and "DONE" in result.stdout, result.stdout + result.stderr
    assert calls == [f"build {INSTALLER_ADDRESS}"], f"expected one build, for the app's Update item to use this installer's address, and no relaunch of an app that was not running: {calls}"
    assert "OK" in result.stdout and "WARN" not in result.stdout, result.stdout


@needs_bash
def test_the_installer_does_not_add_the_desktop_app_to_a_mac_that_never_had_it(tmp_path):
    result, calls, _ = run_step_desktop(tmp_path, installed=False)
    assert result.returncode == 0 and "DONE" in result.stdout, result.stdout + result.stderr
    assert calls == [], "a Mac that never tried the desktop app should not get a multi-minute Rust build"
    assert "--desktop" in result.stdout, "it should say how to add the app"


@needs_bash
def test_desktop_flag_builds_it_for_the_first_time_and_no_desktop_skips_it(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    result, calls, _ = run_step_desktop(first, installed=False, mode=1)
    assert result.returncode == 0 and calls == [f"build {INSTALLER_ADDRESS}"], (result.stdout, calls)
    result, calls, _ = run_step_desktop(second, installed=True, mode=0)
    assert result.returncode == 0 and calls == [] and "--no-desktop" in result.stdout, (result.stdout, calls)


@needs_bash
def test_the_desktop_app_comes_back_when_it_was_running(tmp_path):
    result, calls, app = run_step_desktop(tmp_path, installed=True, running=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert calls == [f"build {INSTALLER_ADDRESS}", f"open {app}"], f"build first, then open the new app: {calls}"


@needs_bash
def test_a_desktop_build_that_fails_is_a_warning_and_the_running_app_comes_back(tmp_path):
    result, calls, app = run_step_desktop(tmp_path, installed=True, running=True, build_ok=False)
    assert result.returncode == 0 and "DONE" in result.stdout, "the dashboard update must not stop because the desktop app did not build"
    assert "WARN" in result.stdout and "dashboard is not affected" in result.stdout, result.stdout
    assert calls == [f"build {INSTALLER_ADDRESS}", f"open {app}"], f"the app that was running should be reopened: {calls}"


@needs_bash
def test_without_rust_the_desktop_step_says_so_and_does_not_try(tmp_path):
    result, calls, _ = run_step_desktop(tmp_path, installed=True, cargo=False)
    assert result.returncode == 0 and "DONE" in result.stdout, result.stdout + result.stderr
    assert calls == [] and "WARN" in result.stdout and "rustup" in result.stdout, (result.stdout, calls)


@needs_bash
def test_a_dry_run_builds_and_opens_nothing(tmp_path):
    result, calls, _ = run_step_desktop(tmp_path, installed=True, running=True, dry_run=1)
    assert result.returncode == 0 and "DONE" in result.stdout, result.stdout + result.stderr
    assert calls == [], f"a dry run changed something: {calls}"


def test_the_installer_offers_both_desktop_options_and_counts_its_steps():
    usage = installer_function("usage")
    assert "--desktop " in usage and "--no-desktop " in usage
    assert re.search(r"^\s+--desktop\) DO_DESKTOP=1; shift ;;$", INSTALLER, re.M)
    assert re.search(r"^\s+--no-desktop\) DO_DESKTOP=0; shift ;;$", INSTALLER, re.M)
    assert re.search(r"\bDO_DESKTOP=auto\b", INSTALLER), "by default the app is rebuilt only when it is installed"
    main = installer_function("main")
    steps = re.findall(r"^  (step_\w+)$", main, re.M)
    assert re.search(r"^STEP=0 TOTAL=(\d+)$", INSTALLER, re.M).group(1) == str(len(steps)), "the [n/N] counter must match the steps run"
    assert steps.index("step_desktop") == steps.index("step_app") + 1


def test_the_installer_looks_for_the_desktop_app_where_its_build_script_puts_it():
    build = (DESKTOP / "build-mac.sh").read_text(encoding="utf-8")
    assert re.search(r'^out=\$\{1:-\$HOME/Applications\}$', build, re.M)
    assert f'$HOME/Applications/{CONF["productName"]}.app' in installer_function("step_desktop")
