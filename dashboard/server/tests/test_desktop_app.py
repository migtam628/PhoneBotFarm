"""PhoneBotFarm Desktop (Tauri): the things about it that can be checked without building it.

The app's logic has Rust tests (desktop/core) and the app itself is built on macOS in CI. These keep the pieces that
must agree with each other honest: the app's paths against the installer's, the web view's lack of powers, and the
files the bundle needs.
"""
import hashlib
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
WINDOWS_INSTALLER = (REPO / "install.ps1").read_text(encoding="utf-8")
CONF = json.loads((TAURI / "tauri.conf.json").read_text(encoding="utf-8"))

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    tomllib = None


def rust_const(name: str) -> str:
    # rustfmt may put the value on the next line, so allow whitespace (including a line break) after the =
    m = re.search(rf'^pub const {name}: [&\w]+ =\s*r?"?([^";]*)"?;$', CORE, re.M)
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



# ---- Windows: the app finds what install.ps1 sets up, the way it finds what install-mac.sh sets up ----

def ps_assign(name: str) -> str:
    m = re.search(rf'^\s*\${name} = (.*)$', WINDOWS_INSTALLER, re.M)
    assert m, f'install.ps1 has no ${name} = ...'
    return m.group(1).strip()


def test_the_windows_app_looks_where_install_ps1_puts_things():
    assert rust_const("WINDOWS_TASK_NAME") == ps_assign("TaskName").strip('"')
    # the launcher: %ProgramFiles%\PhoneBotFarm\app\dashboard\run-dashboard.cmd
    assert ps_assign("ProgDir") == 'Join-Path $env:ProgramFiles "PhoneBotFarm"'
    assert ps_assign("AppDir") == 'Join-Path $ProgDir "app"'
    assert ps_assign("dash") == 'Join-Path $AppDir "dashboard"'
    assert 'Save-Text (Join-Path $dash "run-dashboard.cmd")' in WINDOWS_INSTALLER
    assert rust_const("WINDOWS_LAUNCHER_RELATIVE") == r"PhoneBotFarm\app\dashboard\run-dashboard.cmd"
    # the log: %ProgramData%\PhoneBotFarm\logs\dashboard.log
    assert ps_assign("DataDir") == 'Join-Path $env:ProgramData "PhoneBotFarm"'
    assert ps_assign("LogDir") == 'Join-Path $DataDir "logs"'
    assert ps_assign("logFile") == 'Join-Path $LogDir "dashboard.log"'
    assert rust_const("WINDOWS_LOG_RELATIVE") == r"PhoneBotFarm\logs\dashboard.log"
    assert re.search(rf"^\s*\[int\]\$DashboardPort = {rust_const('DEFAULT_PORT')},?$", WINDOWS_INSTALLER, re.M), \
        "the app's default port is not install.ps1's"


def test_the_windows_launcher_has_one_uvicorn_line_and_that_line_has_the_port():
    """The app reads the port from the launcher's only line that runs uvicorn."""
    start = WINDOWS_INSTALLER.index('Save-Text (Join-Path $dash "run-dashboard.cmd")')
    block = WINDOWS_INSTALLER[start: WINDOWS_INSTALLER.index("-join", start)]
    uvicorn_lines = [line for line in block.splitlines() if "uvicorn" in line]
    assert len(uvicorn_lines) == 1, uvicorn_lines
    assert re.search(r"uvicorn app\.main:app .*--port \$DashboardPort\b", uvicorn_lines[0])


def test_the_windows_update_downloads_the_installer_this_repo_publishes():
    url = rust_const("DEFAULT_WINDOWS_INSTALLER_URL")
    assert url == "https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.ps1"
    assert (REPO / Path(url).name).is_file()
    assert url in (REPO / "README.md").read_text(encoding="utf-8"), "the README's one-liner and the app's must be the same file"


def test_the_windows_tray_pictures_are_coloured_not_templates():
    """macOS tints black pictures to suit the menu bar. A Windows taskbar does not, so black would vanish on a dark one."""
    for name in ("tray-running-win.png", "tray-down-win.png"):
        width, height, color_type = _png_header(TAURI / "icons" / name)
        assert (width, height) == (44, 44), name
        assert color_type == 6, f"{name} needs an alpha channel"
    assert (TAURI / "icons" / "tray-running-win.png").read_bytes() != (TAURI / "icons" / "tray-running.png").read_bytes()
    assert (TAURI / "icons" / "tray-down-win.png").read_bytes() != (TAURI / "icons" / "tray-down.png").read_bytes()
    lib = (TAURI / "src" / "lib.rs").read_text(encoding="utf-8")
    assert "tray-running-win.png" in lib and "tray-down-win.png" in lib


def test_the_windows_build_script_matches_the_app_and_builds_in_a_copy():
    script = (DESKTOP / "build-windows.ps1").read_text(encoding="utf-8")
    script.encode("ascii")  # Windows PowerShell 5.1 reads a script with no byte-order mark as ANSI
    assert f'$Name = "{CONF["productName"]}"' in script
    package = (TAURI / "Cargo.toml").read_text(encoding="utf-8")
    exe = re.search(r'^name = "([^"]+)"', package, re.M).group(1)
    assert f'$Exe = "{exe}.exe"' in script
    assert re.search(r"^robocopy \$Here \$work /MIR /XD target gen ", script, re.M), "it copies the sources first"
    assert re.search(r"^\s*Push-Location \$work$", script, re.M), "and builds there, not where it was started"
    assert '"--locked"' in script and '"custom-protocol"' in script
    assert "'^https://'" in script, "an installer address that is not https is refused"
    assert "PF_WINDOWS_INSTALLER_URL" in script
    lib = (TAURI / "src" / "lib.rs").read_text(encoding="utf-8")
    assert 'option_env!("PF_WINDOWS_INSTALLER_URL")' in lib


def test_the_window_app_is_a_gui_program_on_windows():
    main = (TAURI / "src" / "main.rs").read_text(encoding="utf-8")
    assert 'windows_subsystem = "windows"' in main, "a console window would open behind the tray icon"


def test_the_build_script_builds_in_a_copy_it_can_write_to():
    """The installer's folder belongs to root and the Tauri build writes next to its sources."""
    script = (DESKTOP / "build-mac.sh").read_text(encoding="utf-8")
    assert re.search(r'^rsync [^\n]*--exclude /target [^\n]*"\$here/" "\$work/"$', script, re.M), "it copies the folder first"
    assert re.search(r'^cd "\$work"$', script, re.M), "and builds there, not in the folder it was started from"
    assert "chmod -R u+w" in script, "a copy of a read-only folder is read-only too"


# ---- the installer puts the desktop app in /Applications and keeps it up to date, so one command does everything ----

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
# These run the installer's shell functions. The installer is for macOS, and CI runs them there and on Linux.
needs_bash = pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="runs shell functions with POSIX paths")


class Desktop:
    """install-mac.sh's step_desktop(), run on its own with the installer's real helpers and stand-ins for the system."""

    def __init__(self, tmp_path, **kw):
        self.tmp = tmp_path
        self.home = tmp_path / "home"
        self.app = tmp_path / "Applications" / f"{CONF['productName']}.app"
        self.old = self.home / "Applications" / f"{CONF['productName']}.app"
        self.calls_file = tmp_path / "calls"
        self.scratch = tmp_path / "scratch"
        self.kw = dict(mode=1, installed=False, old_copy=False, running=False, build_ok=True, cargo=True, clt=True,
                       rustup="ok", arch="arm64", dry_run=0)
        self.kw.update(kw)

    @property
    def calls(self):
        return self.calls_file.read_text(encoding="utf-8").splitlines() if self.calls_file.exists() else []

    def run(self):
        k, tmp = self.kw, self.tmp
        src, tools = tmp / "src", tmp / "tools"
        for d in (self.home, src / "desktop", tools, self.scratch, self.app.parent):  # /Applications always exists
            d.mkdir(parents=True, exist_ok=True)
        calls = self.calls_file
        name = CONF["productName"]

        def tool(path: Path, body: str):
            path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
            path.chmod(0o755)

        for existing, marker in ((self.app, "installed"), (self.old, "old")):
            if (existing is self.app and k["installed"]) or (existing is self.old and k["old_copy"]):
                (existing / "Contents" / "MacOS").mkdir(parents=True)
                (existing / "Contents" / "MacOS" / "phonebotfarm-desktop").write_text(marker, encoding="utf-8")
        # the build script is given the folder to build into, like the real one
        make_app = f'mkdir -p "$1/{name}.app/Contents/MacOS"\necho fresh > "$1/{name}.app/Contents/MacOS/phonebotfarm-desktop"\n'
        tool(src / "desktop" / "build-mac.sh", f'echo "build $PF_INSTALLER_URL" >> "{calls}"\n' + (
            make_app if k["build_ok"] else 'echo "error: the build broke" >&2\nexit 1\n'))
        tool(tools / "pgrep", f"exit {0 if k['running'] else 1}\n")
        tool(tools / "pkill", f'echo "pkill $*" >> "{calls}"\n')
        tool(tools / "open", f'echo "open $*" >> "{calls}"\n')
        tool(tools / "xcode-select", f"exit {0 if k['clt'] else 1}\n")
        if k["cargo"]:
            tool(tools / "cargo", "exit 0\n")
        # Rust's installer: a fake rustup-init, its published checksum, and a curl that serves both
        fake_init = tmp / "fake-rustup-init"
        tool(fake_init, f'echo "rustup-init $*" >> "{calls}"\n' + (
            'exit 1\n' if k["rustup"] == "fails" else
            'mkdir -p "$HOME/.cargo/bin"\nprintf "#!/bin/bash\\nexit 0\\n" > "$HOME/.cargo/bin/cargo"\nchmod +x "$HOME/.cargo/bin/cargo"\n'))
        good = hashlib.sha256(fake_init.read_bytes()).hexdigest()
        sha = tmp / "fake-rustup-init.sha256"
        sha.write_text(f"{'0' * 64 if k['rustup'] == 'bad_checksum' else good} *./rustup-init\n", encoding="utf-8")
        tool(tools / "curl", f'''out=""; url=""
while [ $# -gt 0 ]; do case "$1" in -o) out=$2; shift 2 ;; -*) shift ;; *) url=$1; shift ;; esac; done
echo "curl $url" >> "{calls}"
case "$url" in
  *rustup-init.sha256) cp "{sha}" "$out" ;;
  *rustup-init) cp "{fake_init}" "$out" ;;
  *) exit 22 ;;
esac
''')
        helpers = "".join(installer_function(n) for n in ("run", "root", "quiet", "have"))
        harness = f"""
set -Eeo pipefail
HOME="{self.home}"; SRC_DIR="{src}"; DO_DESKTOP={k['mode']}; DRY_RUN={k['dry_run']}; LOG="{tmp}/install.log"; WARNINGS=()
INSTALLER_URL="{INSTALLER_ADDRESS}"; ARCH={k['arch']}; DESKTOP_APP_PATH="{self.app}"; TMPDIR="{self.scratch}"
step() {{ echo "STEP $*"; }}
info() {{ echo "INFO $*"; }}
ok()   {{ echo "OK $*"; }}
warn() {{ echo "WARN $*"; WARNINGS+=("$*"); }}
sudo() {{ "$@"; }}
{helpers}
{installer_function("install_rust")}
{installer_function("step_desktop")}
step_desktop
echo DONE
"""
        env = {"PATH": f"{tools}:/usr/bin:/bin", "HOME": str(self.home)}
        self.result = subprocess.run(["bash", "-c", harness], capture_output=True, text=True, env=env, timeout=60)
        return self

    @property
    def out(self):
        return self.result.stdout + self.result.stderr

    def build_call(self):
        return f"build {INSTALLER_ADDRESS}"

    def kill_call(self):
        return f"pkill -f {self.app}/Contents/MacOS/phonebotfarm-desktop"


@needs_bash
def test_a_first_install_puts_the_desktop_app_in_applications_and_opens_it(tmp_path):
    d = Desktop(tmp_path).run()
    assert d.result.returncode == 0 and "DONE" in d.result.stdout, d.out
    assert (d.app / "Contents" / "MacOS" / "phonebotfarm-desktop").read_text().strip() == "fresh", "the built app is not in Applications"
    assert d.calls == [d.build_call(), f"open {d.app}"], f"build, then open it (nothing to close the first time): {d.calls}"
    assert "OK Installed" in d.result.stdout and "WARN" not in d.result.stdout, d.out
    assert not list(d.scratch.iterdir()), "the temporary build folder was left behind"


@needs_bash
def test_an_update_replaces_the_app_and_only_reopens_it_if_it_was_running(tmp_path):
    d = Desktop(tmp_path / "idle", installed=True).run()
    assert d.result.returncode == 0, d.out
    assert (d.app / "Contents" / "MacOS" / "phonebotfarm-desktop").read_text().strip() == "fresh"
    assert d.calls == [d.build_call(), d.kill_call()], f"closes the old copy after the build, and does not reopen an app that was not running: {d.calls}"
    d = Desktop(tmp_path / "busy", installed=True, running=True).run()
    assert d.calls == [d.build_call(), d.kill_call(), f"open {d.app}"], d.calls


@needs_bash
def test_no_desktop_leaves_the_desktop_app_alone(tmp_path):
    d = Desktop(tmp_path, mode=0, installed=True).run()
    assert d.result.returncode == 0 and d.calls == [] and "--no-desktop" in d.result.stdout, d.out
    assert (d.app / "Contents" / "MacOS" / "phonebotfarm-desktop").read_text().strip() == "installed"


@needs_bash
def test_a_failed_build_keeps_the_installed_app_and_the_dashboard_update_goes_on(tmp_path):
    d = Desktop(tmp_path, installed=True, running=True, build_ok=False).run()
    assert d.result.returncode == 0 and "DONE" in d.result.stdout, "the dashboard update must not stop because the desktop app did not build"
    assert "WARN" in d.result.stdout and "dashboard is not affected" in d.result.stdout, d.out
    assert d.calls == [d.build_call()], f"a running app should be left running when there is nothing new to replace it with: {d.calls}"
    assert (d.app / "Contents" / "MacOS" / "phonebotfarm-desktop").read_text().strip() == "installed"
    assert not list(d.scratch.iterdir())


@needs_bash
def test_without_rust_the_installer_fetches_it_checks_it_and_leaves_the_shell_profile_alone(tmp_path):
    d = Desktop(tmp_path, cargo=False).run()
    assert d.result.returncode == 0 and "WARN" not in d.result.stdout, d.out
    base = "https://static.rust-lang.org/rustup/dist/aarch64-apple-darwin"
    assert d.calls[:3] == [f"curl {base}/rustup-init", f"curl {base}/rustup-init.sha256",
                           "rustup-init -y --profile minimal --no-modify-path"], d.calls
    assert d.calls[3] == d.build_call(), "then the app is built with it"
    assert (d.home / ".cargo" / "bin" / "cargo").exists()


@needs_bash
def test_an_intel_mac_gets_the_intel_rust_installer(tmp_path):
    d = Desktop(tmp_path, cargo=False, arch="x86_64").run()
    assert d.calls[0] == "curl https://static.rust-lang.org/rustup/dist/x86_64-apple-darwin/rustup-init", d.calls


@needs_bash
def test_a_rust_installer_that_does_not_match_its_checksum_is_never_run(tmp_path):
    d = Desktop(tmp_path, cargo=False, rustup="bad_checksum").run()
    assert d.result.returncode == 0 and "DONE" in d.result.stdout, d.out
    assert "WARN" in d.result.stdout and "checksum" in d.result.stdout, d.out
    assert not any(c.startswith("rustup-init") or c.startswith("build") for c in d.calls), d.calls
    assert not list(d.scratch.iterdir())


@needs_bash
def test_a_rust_install_that_fails_is_a_warning_and_nothing_is_built(tmp_path):
    d = Desktop(tmp_path, cargo=False, rustup="fails").run()
    assert d.result.returncode == 0 and "DONE" in d.result.stdout and "WARN" in d.result.stdout, d.out
    assert not any(c.startswith("build") for c in d.calls), d.calls


@needs_bash
def test_without_apples_command_line_tools_it_says_how_to_get_them_and_builds_nothing(tmp_path):
    d = Desktop(tmp_path, clt=False).run()
    assert d.result.returncode == 0 and "DONE" in d.result.stdout, d.out
    assert "xcode-select --install" in d.result.stdout and d.calls == [], (d.out, d.calls)


@needs_bash
def test_a_copy_built_by_hand_in_the_users_applications_folder_is_replaced(tmp_path):
    d = Desktop(tmp_path, old_copy=True).run()
    assert d.result.returncode == 0 and (d.app / "Contents" / "MacOS").is_dir(), d.out
    assert not d.old.exists(), "two copies of the app would be confusing: the old one should go once the new one is in Applications"
    d = Desktop(tmp_path / "failed", old_copy=True, build_ok=False).run()
    assert d.old.exists(), "when the build fails the old copy is all there is"


@needs_bash
def test_a_dry_run_builds_copies_and_opens_nothing(tmp_path):
    d = Desktop(tmp_path, installed=True, running=True, dry_run=1).run()
    assert d.result.returncode == 0 and "DONE" in d.result.stdout, d.out
    assert d.calls == [], f"a dry run changed something: {d.calls}"
    assert (d.app / "Contents" / "MacOS" / "phonebotfarm-desktop").read_text().strip() == "installed"
    assert not list(d.scratch.iterdir())


def test_the_installer_offers_no_desktop_still_accepts_desktop_and_counts_its_steps():
    assert "--no-desktop " in installer_function("usage")
    assert re.search(r"^\s+--desktop\) DO_DESKTOP=1; shift ;;", INSTALLER, re.M), "older commands that say --desktop must keep working"
    assert re.search(r"^\s+--no-desktop\) DO_DESKTOP=0; shift ;;$", INSTALLER, re.M)
    assert re.search(r"\bDO_DESKTOP=1\b", INSTALLER), "the desktop app is part of a normal install"
    main = installer_function("main")
    steps = re.findall(r"^  (step_\w+)$", main, re.M)
    assert re.search(r"^STEP=0 TOTAL=(\d+)$", INSTALLER, re.M).group(1) == str(len(steps)), "the [n/N] counter must match the steps run"
    assert steps.index("step_desktop") == steps.index("step_app") + 1


def test_the_desktop_app_goes_where_the_swift_app_goes_and_the_build_script_takes_the_folder():
    assert installer_var("DESKTOP_APP_PATH") == f'/Applications/{CONF["productName"]}.app'
    assert installer_var("APP_PATH").rsplit("/", 1)[0] == installer_var("DESKTOP_APP_PATH").rsplit("/", 1)[0]
    build = (DESKTOP / "build-mac.sh").read_text(encoding="utf-8")
    assert re.search(r'^out=\$\{1:-\$HOME/Applications\}$', build, re.M), "the installer passes the folder to build into as the first argument"
