"""install.sh --kiosk: the host's own monitor shows the full-screen dashboard after it logs in by itself.

Nothing here needs a desktop. The pieces that change files are functions of install.sh and are run for real on
temporary copies: GDM's config (automatic login), the system defaults that keep the screen on, the launcher that waits
for the dashboard and opens a browser full screen, and the startup entry for the lab user."""
import configparser
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
INSTALLER = (REPO / "install.sh").read_text()

# install.sh is the Ubuntu installer (bash 4+ and GNU tools), so these tests run where it runs. macOS's old bash and BSD
# tools say nothing about it, and macOS and Windows have their own installers with their own tests.
pytestmark = pytest.mark.skipif(sys.platform != "linux" or not shutil.which("bash"), reason="runs the Ubuntu installer's shell code")

# GDM's config as Ubuntu 24.04 ships it.
UBUNTU_GDM = """\
# GDM configuration storage
#
# See /usr/share/gdm/gdm.schemas for a list of available options.

[daemon]
# Uncomment the line below to force the login screen to use Xorg
#WaylandEnable=false

# Enabling automatic login
#  AutomaticLoginEnable = true
#  AutomaticLogin = user1

# Enabling timed login
#  TimedLoginEnable = true
#  TimedLogin = user1
#  TimedLoginDelay = 10

[security]

[xdmcp]

[chooser]

[debug]
# Uncomment the line below to turn on debugging
# More verbose logs
# Additionally lets the X server dump core if it crashes
#Enable=true
"""


def function_text(name: str) -> str:
    """A function of install.sh: a one-liner, or from its first line to the closing brace in column 0."""
    m = re.search(rf"^{name}\(\)\s+\{{.*\}}$", INSTALLER, re.M) or re.search(rf"^{name}\(\)\s+\{{\n.*?^\}}\n", INSTALLER, re.M | re.S)
    assert m, f"install.sh has no {name}() function"
    return m.group(0)


def run_functions(names: list[str], call: str, *, stdin: str = "", env: dict | None = None, cwd: Path | None = None):
    program = "set -Eeuo pipefail\n" + "\n".join(function_text(n) for n in names) + "\n" + call
    return subprocess.run(["bash", "-c", program], input=stdin, capture_output=True, text=True, timeout=60,
                          env={**os.environ, **(env or {})}, cwd=cwd)


def parsed(text: str) -> configparser.ConfigParser:
    cp = configparser.ConfigParser(interpolation=None, strict=False, allow_no_value=True)
    cp.optionxform = str  # GDM's keys are case sensitive
    cp.read_string(text)
    return cp


# ---- GDM automatic login -------------------------------------------------------------------------------------------

def gdm_with_autologin(old: str, user: str = "lab") -> str:
    r = run_functions(["gdm_conf_with_autologin"], f'gdm_conf_with_autologin "{user}"', stdin=old)
    assert r.returncode == 0, r.stderr
    return r.stdout


def test_automatic_login_goes_inside_the_daemon_section_of_ubuntus_own_file():
    new = gdm_with_autologin(UBUNTU_GDM)
    daemon = parsed(new)["daemon"]
    assert daemon["AutomaticLoginEnable"] == "true" and daemon["AutomaticLogin"] == "lab"
    assert "AutomaticLogin" not in parsed(new)["security"]
    # every other line is as it was
    assert [l for l in new.splitlines() if not l.startswith("AutomaticLogin")] == UBUNTU_GDM.splitlines()


def test_running_it_again_changes_nothing():
    once = gdm_with_autologin(UBUNTU_GDM)
    assert gdm_with_autologin(once) == once


def test_another_user_who_was_logging_in_by_themselves_is_replaced():
    other = UBUNTU_GDM.replace("[daemon]\n", "[daemon]\nAutomaticLoginEnable=true\nAutomaticLogin=someone\n", 1)
    new = gdm_with_autologin(other)
    assert parsed(new)["daemon"]["AutomaticLogin"] == "lab"
    active = [line for line in new.splitlines() if line.startswith("AutomaticLogin")]
    assert sorted(active) == ["AutomaticLogin=lab", "AutomaticLoginEnable=true"], "each setting once, and not for someone"


def test_a_file_without_a_daemon_section_gets_one():
    new = gdm_with_autologin("[security]\nDisallowTCP=true\n")
    cp = parsed(new)
    assert cp["security"]["DisallowTCP"] == "true"
    assert cp["daemon"]["AutomaticLogin"] == "lab"
    assert parsed(gdm_with_autologin("")).has_section("daemon")


def test_a_setting_with_spaces_around_the_equals_sign_is_replaced_too():
    new = gdm_with_autologin("[daemon]\nAutomaticLoginEnable = false\nAutomaticLogin = someone\n")
    daemon = parsed(new)["daemon"]
    assert daemon["AutomaticLoginEnable"] == "true" and daemon["AutomaticLogin"] == "lab"
    assert "someone" not in new


# ---- keeping the screen on -----------------------------------------------------------------------------------------

def test_the_dconf_profile_gets_the_local_database_once():
    def profile(old: str) -> str:
        r = run_functions(["dconf_profile_with_local"], "dconf_profile_with_local", stdin=old)
        assert r.returncode == 0, r.stderr
        return r.stdout

    stock = "user-db:user\nsystem-db:local\nsystem-db:site\n"
    assert profile(stock) == stock
    assert profile("") == "user-db:user\nsystem-db:local\n"
    assert profile("user-db:user\nsystem-db:site\n") == "user-db:user\nsystem-db:site\nsystem-db:local\n"
    assert profile(profile("user-db:user\n")) == "user-db:user\nsystem-db:local\n"


def test_the_screen_defaults_turn_off_blanking_locking_and_suspend():
    r = run_functions(["kiosk_dconf_defaults"], "kiosk_dconf_defaults")
    assert r.returncode == 0, r.stderr
    cp = parsed(r.stdout)
    assert cp["org/gnome/desktop/session"]["idle-delay"] == "uint32 0"
    assert cp["org/gnome/desktop/screensaver"]["lock-enabled"] == "false"
    assert cp["org/gnome/desktop/screensaver"]["idle-activation-enabled"] == "false"
    power = cp["org/gnome/settings-daemon/plugins/power"]
    assert power["sleep-inactive-ac-type"] == "'nothing'" and power["sleep-inactive-battery-type"] == "'nothing'"
    assert cp["org/gnome/desktop/notifications"]["show-banners"] == "false"


@pytest.mark.skipif(not shutil.which("dconf"), reason="dconf is not installed here")
def test_dconf_accepts_the_defaults(tmp_path):
    r = run_functions(["kiosk_dconf_defaults"], "kiosk_dconf_defaults")
    (tmp_path / "keys").mkdir()
    (tmp_path / "keys" / "50-pf").write_text(r.stdout)
    done = subprocess.run(["dconf", "compile", str(tmp_path / "db"), str(tmp_path / "keys")], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


# ---- the launcher ---------------------------------------------------------------------------------------------------

def write_launcher(tmp_path: Path, port: int, key_file: Path | None = None) -> Path:
    key_file = key_file or tmp_path / "no-such-kiosk.key"
    r = run_functions(["kiosk_launcher"], f"kiosk_launcher {port} {key_file}")
    assert r.returncode == 0, r.stderr
    path = tmp_path / "pf-kiosk"
    path.write_text(r.stdout)
    path.chmod(0o755)
    return path


def fake_browsers(tmp_path: Path, *names: str) -> tuple[Path, Path]:
    """A PATH folder holding the named browsers (each writes its own name and arguments to a log) and the tools the
    launcher itself uses."""
    bin_dir, log = tmp_path / "bin", tmp_path / "browser.log"
    bin_dir.mkdir()
    for name in names:
        exe = bin_dir / name
        exe.write_text(f'#!/bin/sh\necho "{name} $*" >> "{log}"\n')
        exe.chmod(0o755)
    for tool in ("sleep", "seq", "tr", "sed"):
        found = shutil.which(tool)
        if found:
            (bin_dir / tool).symlink_to(found)
    return bin_dir, log


def run_launcher(launcher: Path, bin_dir: Path, **env):
    return subprocess.run(["/bin/bash", str(launcher)], capture_output=True, text=True, timeout=30,
                          env={"PATH": str(bin_dir), "HOME": str(launcher.parent), "PF_KIOSK_NAP": "0", **env})


@pytest.fixture()
def listening():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen(5)
    yield s
    s.close()


def test_the_launcher_opens_the_dashboard_full_screen_in_firefox(tmp_path, listening):
    port = listening.getsockname()[1]
    bin_dir, log = fake_browsers(tmp_path, "firefox")
    r = run_launcher(write_launcher(tmp_path, port), bin_dir)
    assert r.returncode == 0, r.stderr
    assert log.read_text().strip() == f"firefox --kiosk http://localhost:{port}/screen"


def test_the_launcher_uses_localhost_because_only_that_gets_the_fast_video_path(tmp_path, listening):
    text = write_launcher(tmp_path, listening.getsockname()[1]).read_text()
    assert "http://localhost:" in text and "127.0.0.1/" not in text.replace("/dev/tcp/127.0.0.1/", "")


def test_the_launcher_falls_back_to_a_chromium_style_browser(tmp_path, listening):
    port = listening.getsockname()[1]
    bin_dir, log = fake_browsers(tmp_path, "chromium")
    r = run_launcher(write_launcher(tmp_path, port), bin_dir)
    assert r.returncode == 0, r.stderr
    assert log.read_text().strip() == f"chromium --kiosk --noerrdialogs --disable-infobars http://localhost:{port}/screen"


def test_the_launcher_says_so_when_there_is_no_browser(tmp_path, listening):
    bin_dir, log = fake_browsers(tmp_path)
    r = run_launcher(write_launcher(tmp_path, listening.getsockname()[1]), bin_dir)
    assert r.returncode == 1 and "no browser" in r.stderr and not log.exists()


def test_the_launcher_waits_for_the_dashboard_then_opens_the_browser_anyway(tmp_path):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()  # nothing listens on it
    bin_dir, log = fake_browsers(tmp_path, "firefox")
    r = run_launcher(write_launcher(tmp_path, port), bin_dir, PF_KIOSK_TRIES="3")
    assert r.returncode == 0
    assert "isn't answering" in r.stderr
    assert log.read_text().strip() == f"firefox --kiosk http://localhost:{port}/screen"


# ---- the launcher signs the monitor in ------------------------------------------------------------------------------

KEY = "Zk3y-from_the-installer-0123456789abcdefgh"


def fake_curl(tmp_path: Path, bin_dir: Path, *, prints: str = '{"ticket":"tick3t_abc-1"}', exits: int = 0) -> Path:
    """A curl that records its command line and what it was sent on stdin, and answers with `prints`."""
    log = tmp_path / "curl.log"
    exe = bin_dir / "curl"
    exe.write_text(f'#!/bin/sh\necho "ARGS $*" >> "{log}"\nIFS= read -r body\necho "STDIN $body" >> "{log}"\nprintf \'%s\' \'{prints}\'\nexit {exits}\n')
    exe.chmod(0o755)
    return log


def key_file_with(tmp_path: Path, text: str = KEY + "\n") -> Path:
    path = tmp_path / "kiosk.key"
    path.write_text(text)
    return path


def test_the_launcher_swaps_its_key_for_a_ticket_and_opens_the_page_that_signs_in(tmp_path, listening):
    port = listening.getsockname()[1]
    bin_dir, log = fake_browsers(tmp_path, "firefox")
    curl_log = fake_curl(tmp_path, bin_dir)
    r = run_launcher(write_launcher(tmp_path, port, key_file_with(tmp_path)), bin_dir)
    assert r.returncode == 0, r.stderr
    assert log.read_text().strip() == f"firefox --kiosk http://localhost:{port}/api/kiosk/enter?ticket=tick3t_abc-1"
    sent = curl_log.read_text()
    assert f"http://127.0.0.1:{port}/api/kiosk/ticket" in sent.splitlines()[0]
    assert sent.splitlines()[1] == f'STDIN {{"key":"{KEY}"}}', "the key goes in the request body"


def test_the_key_is_never_on_a_command_line(tmp_path, listening):
    """Command lines can be read by every user of the host (ps), so the key travels on stdin only."""
    port = listening.getsockname()[1]
    bin_dir, log = fake_browsers(tmp_path, "firefox")
    curl_log = fake_curl(tmp_path, bin_dir)
    r = run_launcher(write_launcher(tmp_path, port, key_file_with(tmp_path)), bin_dir)
    assert KEY not in log.read_text() and KEY not in r.stdout and KEY not in r.stderr
    assert KEY not in curl_log.read_text().splitlines()[0]


def test_without_a_key_file_the_launcher_just_opens_the_screen_page(tmp_path, listening):
    port = listening.getsockname()[1]
    bin_dir, log = fake_browsers(tmp_path, "firefox")
    curl_log = fake_curl(tmp_path, bin_dir)
    r = run_launcher(write_launcher(tmp_path, port), bin_dir)
    assert r.returncode == 0 and r.stderr == ""
    assert log.read_text().strip() == f"firefox --kiosk http://localhost:{port}/screen"
    assert not curl_log.exists(), "nothing to sign in with, so nothing is asked of the dashboard"


@pytest.mark.parametrize("prints,exits", [("", 22), ('{"detail":"Wrong key."}', 0), ("not json", 0), ('{"ticket":""}', 0)])
def test_a_sign_in_that_fails_says_so_and_still_opens_the_browser(tmp_path, listening, prints, exits):
    port = listening.getsockname()[1]
    bin_dir, log = fake_browsers(tmp_path, "firefox")
    fake_curl(tmp_path, bin_dir, prints=prints, exits=exits)
    r = run_launcher(write_launcher(tmp_path, port, key_file_with(tmp_path)), bin_dir)
    assert r.returncode == 0
    assert "sign the monitor in" in r.stderr and KEY not in r.stderr
    assert log.read_text().strip() == f"firefox --kiosk http://localhost:{port}/screen", "the sign-in page shows, so someone can type"


def test_a_missing_curl_is_a_failed_sign_in_not_a_crash(tmp_path, listening):
    port = listening.getsockname()[1]
    bin_dir, log = fake_browsers(tmp_path, "firefox")
    r = run_launcher(write_launcher(tmp_path, port, key_file_with(tmp_path)), bin_dir)
    assert r.returncode == 0 and "sign the monitor in" in r.stderr
    assert log.read_text().strip() == f"firefox --kiosk http://localhost:{port}/screen"


def test_a_key_file_with_odd_characters_cannot_break_the_request(tmp_path, listening):
    import json
    port = listening.getsockname()[1]
    bin_dir, _ = fake_browsers(tmp_path, "firefox")
    curl_log = fake_curl(tmp_path, bin_dir)
    run_launcher(write_launcher(tmp_path, port, key_file_with(tmp_path, ' ab"c\\d}\r\n ')), bin_dir)
    body = curl_log.read_text().splitlines()[1].removeprefix("STDIN ")
    assert json.loads(body) == {"key": "abcd"}


@pytest.mark.skipif(not shutil.which("shellcheck"), reason="shellcheck is not installed here")
def test_the_launcher_passes_shellcheck(tmp_path):
    done = subprocess.run(["shellcheck", "-S", "warning", str(write_launcher(tmp_path, 8080))], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout


def test_the_startup_entry_runs_the_launcher_without_a_terminal():
    r = run_functions(["kiosk_autostart_entry"], 'KIOSK_BIN=/usr/local/bin/pf-kiosk\nkiosk_autostart_entry')
    entry = parsed(r.stdout)["Desktop Entry"]
    assert entry["Type"] == "Application" and entry["Exec"] == "/usr/local/bin/pf-kiosk"
    assert entry["Terminal"] == "false" and entry["X-GNOME-Autostart-enabled"] == "true"


# ---- the whole step ------------------------------------------------------------------------------------------------

STEP_FUNCTIONS = ["step", "info", "ok", "warn", "have", "run", "root", "as_user", "write_file",
                  "gdm_conf_with_autologin", "dconf_profile_with_local", "kiosk_dconf_defaults", "kiosk_launcher",
                  "kiosk_new_key", "kiosk_autostart_entry", "step_kiosk"]


class Host:
    """A temporary stand-in for the host: GDM's config, the dconf folders, the lab user's home, /usr/local/bin."""

    def __init__(self, tmp_path: Path, *, desktop: bool = True):
        self.root = tmp_path / "host"
        self.home = self.root / "home" / "lab"
        self.gdm = self.root / "etc" / "gdm3" / "custom.conf"
        self.profile = self.root / "etc" / "dconf" / "profile" / "user"
        self.defaults = self.root / "etc" / "dconf" / "db" / "local.d" / "50-phonebotfarm-kiosk"
        self.launcher = self.root / "usr" / "local" / "bin" / "pf-kiosk"
        self.entry = self.home / ".config" / "autostart" / "phonebotfarm-kiosk.desktop"
        self.key = self.root / "var" / "lib" / "phonebotfarm" / "kiosk.key"
        self.calls = tmp_path / "calls.log"
        self.bin = tmp_path / "stubs"
        self.home.mkdir(parents=True)
        self.bin.mkdir()
        if desktop:
            self.gdm.parent.mkdir(parents=True)
            self.gdm.write_text(UBUNTU_GDM)
        # The real step runs these as root through sudo. Here nobody is root, so changing the owner is only recorded.
        for tool in ("dconf", "chown"):
            stub = self.bin / tool
            stub.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{self.calls}"\n')
            stub.chmod(0o755)
        # chmod is real, but it notes who could read the file just before it ran: the key must never be readable by
        # others, not even for the moment between writing it and setting its mode.
        chmod = self.bin / "chmod"
        chmod.write_text(f'#!/bin/sh\nfor last; do :; done\necho "chmod $* before=$(stat -c %a "$last")" >> "{self.calls}"\nexec /bin/chmod "$@"\n')
        chmod.chmod(0o755)

    def run(self, *, kiosk: bool = True, dry_run: bool = False, dashboard: bool = True):
        env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}", "CALLS": str(self.calls), "STUBS": str(self.bin),
            "GDM_CONF": str(self.gdm), "DCONF_PROFILE": str(self.profile), "DCONF_DEFAULTS": str(self.defaults),
            "KIOSK_BIN": str(self.launcher), "KIOSK_KEY": str(self.key), "PF_HOME": str(self.home),
            "DO_KIOSK": "1" if kiosk else "0", "DRY_RUN": "1" if dry_run else "0", "DO_DASHBOARD": "1" if dashboard else "0",
        }
        call = ('B="" G="" Y="" R="" D="" N=""; STEP=0 TOTAL=13 NEED_REBOOT=0 WARNINGS=() SUDO=()\n'
                'PF_USER=$(id -un); DASH_PORT=8090\n'
                'apt_get() {\n'
                '  echo "apt-get $*" >> "$CALLS"\n'
                '  # installing dconf-cli puts dconf on the PATH\n'
                '  if [ "$2" = dconf-cli ]; then printf \'#!/bin/sh\\necho "dconf $*" >> "$CALLS"\\n\' > "$STUBS/dconf"; chmod +x "$STUBS/dconf"; fi\n'
                '}\n'
                'step_kiosk\n'
                'echo "NEED_REBOOT=$NEED_REBOOT WARNINGS=${#WARNINGS[@]}"\n')
        return run_functions(STEP_FUNCTIONS, call, env=env)


def test_the_step_sets_up_the_monitor(tmp_path):
    host = Host(tmp_path)
    r = host.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "NEED_REBOOT=1 WARNINGS=0" in r.stdout
    assert parsed(host.gdm.read_text())["daemon"]["AutomaticLogin"] == subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    assert (host.gdm.parent / "custom.conf.phonebotfarm-orig").read_text() == UBUNTU_GDM
    assert "system-db:local" in host.profile.read_text()
    assert "idle-delay=uint32 0" in host.defaults.read_text()
    assert "dconf update" in host.calls.read_text()
    assert host.launcher.stat().st_mode & stat.S_IXUSR and "port=8090" in host.launcher.read_text()
    assert f"Exec={host.launcher}" in host.entry.read_text()
    assert "apt-get" not in host.calls.read_text(), "dconf was there already"
    calls = host.calls.read_text().splitlines()
    me = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    assert f"chown root:root {host.gdm}" in calls, "system files belong to root"
    assert f"chown root:root {host.launcher}" in calls
    assert f"chown {me}: {host.entry}" in calls, "the startup entry belongs to the lab user, who may edit or remove it"


def test_the_step_makes_a_key_only_the_lab_user_can_read_and_points_the_launcher_at_it(tmp_path):
    host = Host(tmp_path)
    r = host.run()
    assert r.returncode == 0, r.stdout + r.stderr
    key = host.key.read_text()
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}\n", key), "32 random bytes, in characters that are safe in a request"
    assert stat.S_IMODE(host.key.stat().st_mode) == 0o600
    calls = host.calls.read_text().splitlines()
    me = subprocess.run(["id", "-un"], capture_output=True, text=True).stdout.strip()
    assert f"chown {me}: {host.key}" in calls, "the dashboard runs as the lab user, so it can read the key"
    assert f"chmod 600 {host.key} before=600" in calls, "private from the first moment, not only after chmod"
    assert str(host.key) in host.launcher.read_text()
    assert key.strip() not in r.stdout + r.stderr, "the key is never printed"


def test_running_the_step_again_keeps_the_same_key(tmp_path):
    host = Host(tmp_path)
    host.run()
    first = host.key.read_text()
    assert host.run().returncode == 0
    assert host.key.read_text() == first


def test_an_empty_key_file_is_replaced(tmp_path):
    host = Host(tmp_path)
    host.key.parent.mkdir(parents=True)
    host.key.write_text("")
    assert host.run().returncode == 0
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}\n", host.key.read_text())


def test_each_install_makes_its_own_key(tmp_path):
    keys = set()
    for n in range(3):
        host = Host(tmp_path / str(n))
        host.run()
        keys.add(host.key.read_text())
    assert len(keys) == 3


def test_running_the_step_again_keeps_the_first_backup_and_changes_nothing(tmp_path):
    host = Host(tmp_path)
    host.run()
    before = {p: p.read_text() for p in (host.gdm, host.profile, host.defaults, host.launcher, host.entry, host.key)}
    again = host.run()
    assert again.returncode == 0, again.stdout + again.stderr
    assert before == {p: p.read_text() for p in before}
    assert (host.gdm.parent / "custom.conf.phonebotfarm-orig").read_text() == UBUNTU_GDM


def test_without_the_flag_nothing_is_touched(tmp_path):
    host = Host(tmp_path)
    r = host.run(kiosk=False)
    assert r.returncode == 0 and "Skipped" in r.stdout and "NEED_REBOOT=0 WARNINGS=0" in r.stdout
    assert host.gdm.read_text() == UBUNTU_GDM
    assert not host.launcher.exists() and not host.entry.exists() and not host.defaults.exists() and not host.key.exists()


def test_a_host_without_a_desktop_says_so_and_is_left_alone(tmp_path):
    host = Host(tmp_path, desktop=False)
    r = host.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "needs Ubuntu Desktop" in r.stdout and "NEED_REBOOT=0 WARNINGS=1" in r.stdout
    assert not host.launcher.exists() and not host.entry.exists() and not host.defaults.exists() and not host.profile.exists()
    assert not host.key.exists()


def test_without_the_dashboard_there_is_nothing_to_show(tmp_path):
    host = Host(tmp_path)
    r = host.run(dashboard=False)
    assert r.returncode == 0 and "Skipped" in r.stdout
    assert host.gdm.read_text() == UBUNTU_GDM


def test_a_dry_run_changes_nothing(tmp_path):
    host = Host(tmp_path)
    r = host.run(dry_run=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert host.gdm.read_text() == UBUNTU_GDM
    assert not host.launcher.exists() and not host.entry.exists() and not host.defaults.exists() and not host.key.exists()
    assert not host.calls.exists() or "dconf update" not in host.calls.read_text()


def test_dconf_is_installed_when_it_is_missing(tmp_path):
    host = Host(tmp_path)
    (host.bin / "dconf").unlink()
    r = host.run()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "apt-get install dconf-cli" in host.calls.read_text()


# ---- the option itself ---------------------------------------------------------------------------------------------

def test_the_option_is_off_unless_asked_for_and_is_documented():
    assert re.search(r"^DO_UPGRADE=1 .*DO_KIOSK=0", INSTALLER, re.M), "off by default"
    assert "--kiosk) DO_KIOSK=1; shift ;;" in INSTALLER
    usage = INSTALLER[INSTALLER.index("usage() {"):INSTALLER.index("\nEOF", INSTALLER.index("usage() {"))]
    assert "--kiosk" in usage
    assert re.search(r"^TOTAL=13|TOTAL=13", INSTALLER, re.M), "the new step is counted"
    main = INSTALLER[INSTALLER.index("main() {"):]
    assert main.index("step_stf") < main.index("step_kiosk") < main.index("step_check")
