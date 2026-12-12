"""PhoneBotFarm Desktop (Tauri): the things about it that can be checked without building it.

The app's logic has Rust tests (desktop/core) and the app itself is built on macOS in CI. These keep the pieces that
must agree with each other honest: the app's paths against the installer's, the web view's lack of powers, and the
files the bundle needs.
"""
import json
import plistlib
import re
import struct
import sys
from pathlib import Path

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
