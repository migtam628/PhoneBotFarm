"""PhoneBotFarm.app, the menu-bar app the macOS installer builds: the things that can be checked without a Mac.

Swift is only compiled on macOS (the real-install job builds it and runs its --self-test), so these tests keep the
pieces that must agree with each other honest: the app's paths against the installer's, the installer's step count,
the bundle's Info.plist and the build script's safety rails.
"""
import plistlib
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
APP = REPO / "mac" / "app"
INSTALLER = (REPO / "install-mac.sh").read_text()


def swift_const(name: str) -> str:
    m = re.search(rf'^let {name} = "(.*)"$', (APP / "Core.swift").read_text(), re.M)
    assert m, f"Core.swift has no `let {name} = \"...\"`"
    return m.group(1)


def installer_var(name: str) -> str:
    m = re.search(rf'^{name}="(.*)"$', INSTALLER, re.M)
    assert m, f"install-mac.sh has no {name}=\"...\""
    return m.group(1)


def test_the_app_has_its_sources_plist_and_build_script():
    for name in ("Core.swift", "main.swift", "Info.plist", "build.sh"):
        assert (APP / name).is_file(), f"mac/app/{name} is missing"


def test_info_plist_describes_a_menu_bar_app():
    info = plistlib.loads((APP / "Info.plist").read_bytes())
    assert info["CFBundleExecutable"] == "PhoneBotFarm"
    assert info["CFBundleIdentifier"] == "com.phonebotfarm.app"
    assert info["CFBundlePackageType"] == "APPL"
    assert info["LSUIElement"] is True, "a menu-bar app has no Dock icon"
    assert info["LSMinimumSystemVersion"] == "12.0"
    assert info["NSAppTransportSecurity"]["NSAllowsLocalNetworking"] is True, "the app asks the dashboard on this Mac over http"
    assert info["PFInstallerURL"] == "__INSTALLER_URL__", "build.sh fills this in"
    assert "PFInstallerURL" in (APP / "main.swift").read_text(), "main.swift never reads the installer address"


def test_the_app_looks_where_the_installer_puts_things():
    assert swift_const("launchdPlistPath") == installer_var("PLIST")
    assert swift_const("launchdLabel") == "com.phonebotfarm.dashboard"
    assert installer_var("PLIST").endswith(f"/{swift_const('launchdLabel')}.plist")
    log_dir = installer_var("LOG_DIR")
    assert swift_const("dashboardLogPath") == f"{log_dir}/dashboard.log"
    default_port = re.search(r"^let defaultPort = (\d+)$", (APP / "Core.swift").read_text(), re.M).group(1)
    assert re.search(rf"^DASH_PORT={default_port}\b", INSTALLER, re.M), "the app's default port is not the installer's"


def test_the_installer_builds_the_app_and_counts_its_steps():
    assert re.search(r"^step_app\(\) \{", INSTALLER, re.M), "install-mac.sh has no step_app"
    main = INSTALLER[INSTALLER.index("\nmain() {"):]
    calls = re.findall(r"^  (step_\w+)$", main, re.M)
    assert calls.count("step_app") == 1
    total = int(re.search(r"\bTOTAL=(\d+)", INSTALLER).group(1))
    assert total == len(calls), f"TOTAL={total} but main() runs {len(calls)} steps: {calls}"
    assert "--no-app" in INSTALLER.split("parse_args() {")[1].split("\n}")[0], "--no-app is not parsed"
    assert INSTALLER.count("--no-app") >= 2, "--no-app is not in --help"
    assert re.search(r"^INSTALLER_URL=", INSTALLER, re.M), "the installer has no INSTALLER_URL to give the app"


def test_the_build_script_is_careful_and_builds_for_older_macs():
    text = (APP / "build.sh").read_text()
    assert text.startswith("#!/bin/bash")
    assert "-target" in text and "macos12.0" in text, "the app must run on the macOS it claims"
    assert "codesign --force --sign -" in text, "Apple silicon refuses an unsigned binary"
    assert "plutil -lint" in text
    assert "--self-test" in text, "the build must run the app's own checks"
    for line in text.splitlines():
        if re.search(r"\brm\b.*-\w*r", line) and not line.lstrip().startswith("#"):
            assert ":?" in line, f"an rm -r without a guarded path: {line.strip()}"


@pytest.mark.skipif(sys.platform == "win32" or not shutil.which("bash"), reason="needs a real bash and LF line endings (Windows checkouts have neither)")
def test_the_build_script_parses():
    subprocess.run(["bash", "-n", str(APP / "build.sh")], check=True)


def test_the_installer_finds_swiftc_the_way_both_xcode_and_the_command_line_tools_allow():
    """Full Xcode keeps swiftc in its toolchain, not in `xcode-select -p`'s usr/bin, so the install step must ask xcrun.
    xcrun may open Apple's install window when no developer tools exist, so it must only run after `xcode-select -p` succeeds."""
    step = INSTALLER[INSTALLER.index("step_app() {"):]
    step = step[: step.index("\n}\n")]
    assert 'usr/bin/swiftc' not in step, "swiftc is not in $(xcode-select -p)/usr/bin on a machine with full Xcode"
    look, ask = step.find("xcode-select -p"), step.find("xcrun --find swiftc")
    assert 0 <= look < ask, "xcrun must only be asked after xcode-select -p has found developer tools"
    assert re.search(r"xcode-select -p [^\n]*\|\|[^\n]*xcrun --find swiftc", step), "the two checks must be joined with ||, so xcrun is skipped when there are no tools"


def _plist_the_installer_writes(port: str) -> str:
    """The LaunchDaemon text the installer writes, with its own port placeholder filled in."""
    found = [m.group(0) for m in re.finditer(r"^<\?xml.*?^</plist>$", INSTALLER, re.M | re.S)]
    daemon = [t for t in found if "com.phonebotfarm.dashboard" in t]  # the installer also writes a Python.pkg choices plist
    assert len(daemon) == 1, "install-mac.sh no longer writes the LaunchDaemon plist as one heredoc"
    return (daemon[0].replace("$DASH_PORT", port)
            .replace("$(xml \"$PF_USER\")", "lab").replace("$venv", "/opt/v").replace("$app", "/opt/a"))


def _kept_port(plist_text: str | None, tmp_path: Path) -> str:
    """Runs the installer's own plist_port function against a plist file (or none) and returns what it prints."""
    m = re.search(r"^plist_port\(\) \{\n.*?^\}\n", INSTALLER, re.M | re.S)
    assert m, "install-mac.sh has no plist_port() function"
    plist = tmp_path / "dashboard.plist"
    if plist_text is not None:
        plist.write_text(plist_text)
    bash = shutil.which("bash")
    if not bash or sys.platform == "win32":
        pytest.skip("needs bash")
    out = subprocess.run([bash, "-c", f'PLIST="$1"\n{m.group(0)}\nplist_port', "bash", str(plist)],
                         capture_output=True, text=True, timeout=20)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


def test_a_rerun_keeps_the_port_the_dashboard_already_uses(tmp_path):
    """The app's Update runs the installer without --dashboard-port, so the installer must read the port back."""
    assert _kept_port(_plist_the_installer_writes("8090"), tmp_path) == "8090"
    assert _kept_port(_plist_the_installer_writes("8080"), tmp_path) == "8080"


def test_no_plist_or_an_odd_one_keeps_nothing(tmp_path):
    assert _kept_port(None, tmp_path) == ""
    assert _kept_port("<plist><dict></dict></plist>", tmp_path) == ""
    assert _kept_port(_plist_the_installer_writes("99999999"), tmp_path) == "", "more than five digits is not a port"


def test_an_explicit_dashboard_port_still_wins_over_the_kept_one():
    parse = INSTALLER[INSTALLER.index("parse_args() {"):]
    parse = parse[: parse.index("\n}\n")]
    assert "--dashboard-port) DASH_PORT=$2; DASH_PORT_GIVEN=1;" in parse
    assert re.search(r'\[ "\$DASH_PORT_GIVEN" = 0 \][^\n]*plist_port', parse), "the kept port is only used without the flag"
    assert parse.index("plist_port") > parse.index("done"), "the kept port is read after all the flags are parsed"
    assert parse.index("plist_port") < parse.index("--dashboard-port needs a port number"), "and it is validated like any port"
