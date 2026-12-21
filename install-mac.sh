#!/bin/bash
# PhoneBotFarm host installer for macOS
#
# Sets up a Mac (a Mac mini works well) as the host for the 10-phone test lab:
#   adb from Google, Python automation env, pf-* commands, the PhoneBotFarm dashboard
#   (port 8080, starts at boot without anyone logged in), Maestro for UI tests,
#   no-sleep power settings, Tailscale, and a menu-bar app (PhoneBotFarm.app) that shows whether the
#   dashboard is running and opens, restarts and updates it, and PhoneBotFarm Desktop.app (the same in a
#   window of its own, with a Full screen item), built on this Mac. Running this again updates both.
# The Linux installer (install.sh) also sets up STF; on macOS the dashboard's Screen
# page does that job.
#
# Run it on the Mac as your normal user (it asks for your password when it needs sudo):
#   curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install-mac.sh | bash
# or from a clone of the repo:
#   ./install-mac.sh
#
# It's safe to run again: finished steps are skipped and adb is updated to Google's latest.
# Written for the bash 3.2 that ships with macOS. Run ./install-mac.sh --help for options.

set -Eeo pipefail

REPO_URL="https://github.com/migtam628/PhoneBotFarm.git"
BRANCH="${PBF_BRANCH:-main}"
INSTALLER_URL="https://raw.githubusercontent.com/migtam628/PhoneBotFarm/$BRANCH/install-mac.sh"
APP_PATH="/Applications/PhoneBotFarm.app"
DESKTOP_APP_PATH="/Applications/PhoneBotFarm Desktop.app"
INSTALL_DIR="/opt/phonebotfarm"
PT_URL="https://dl.google.com/android/repository/platform-tools-latest-darwin.zip"
# Maestro (UI tests). Pinned and checked: update all three together, and in install.sh and install.ps1.
MAESTRO_VERSION=2.13.0
MAESTRO_URL="https://github.com/mobile-dev-inc/Maestro/releases/download/cli-$MAESTRO_VERSION/maestro.zip"
MAESTRO_SHA256=ccc536679ed35e3a84b7e9e5c364f2371204c291fb331fec8c00e3e496dda5ff
# scrcpy server (live screens): the jar the dashboard pushes to each phone. Pinned and checked: update all
# three installers together, and VERSION and JAR_SHA256 in dashboard/server/app/services/scrcpy_proto.py.
SCRCPY_VERSION=5.0.1
SCRCPY_URL="https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-server-v5.0.1"
SCRCPY_SHA256=764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536
# Python from python.org (the last 3.12 with a macOS installer; also used by install.ps1).
# The package is signed by the Python Software Foundation (team BMM5U3QVKW) and pinned here.
PY_VERSION=3.12.10
PY_PKG_URL="https://www.python.org/ftp/python/$PY_VERSION/python-$PY_VERSION-macos11.pkg"
PY_PKG_SHA256=8373e58da4ea146b3eb1c1f9834f19a319440b6b679b06050b1f9ee3237aa8e4
PY="/Library/Frameworks/Python.framework/Versions/3.12/bin/python3.12"
# Java 17 for Maestro: Eclipse Temurin's latest 17 runtime, checked against Adoptium's checksum.
JAVA_API="https://api.adoptium.net/v3/assets/latest/17/hotspot?image_type=jre&os=mac&vendor=eclipse&architecture="
JAVA_DIR="/Library/Java/JavaVirtualMachines/phonebotfarm-temurin-17.jre"
DATA_DIR="/Library/Application Support/PhoneBotFarm"
CONF="$DATA_DIR/phonebotfarm.conf"
STATE_DIR="$DATA_DIR/state"
LOG_DIR="/Library/Logs/PhoneBotFarm"
PLIST="/Library/LaunchDaemons/com.phonebotfarm.dashboard.plist"
LOG="/tmp/phonebotfarm-install.log"

DO_TAILSCALE=1 DO_DASHBOARD=1 DO_MAESTRO=1 DO_APP=1 DO_DESKTOP=1 ASSUME_YES=0 DRY_RUN=0
DASH_PORT=8080 DASH_PORT_GIVEN=0 DASH_PASSWORD=${PF_DASHBOARD_PASSWORD:-} DASH_GENERATED=""
PF_USER="" NEW_HOSTNAME="" ALERT_URL_ARG="" EXPECTED=10
TS_AUTHKEY=${TS_AUTHKEY:-}
STEP=0 TOTAL=13
WARNINGS=()

usage() {
  cat <<'EOF'
PhoneBotFarm host installer for macOS

Usage: install-mac.sh [options]

  --phones N           number of phones in the lab (default 10)
  --alert-url URL      webhook for health alerts (n8n, a Telegram relay, ...)
  --tailscale-authkey K  join Tailscale without the browser login (or set TS_AUTHKEY)
  --hostname NAME      rename this Mac (the guide uses pf-host)
  --no-dashboard       skip the PhoneBotFarm dashboard
  --no-maestro         skip Java and Maestro (UI test runs)
  --no-app             skip the menu-bar app (PhoneBotFarm.app in Applications)
  --no-desktop         skip the desktop app (PhoneBotFarm Desktop.app in Applications, built here; Rust is installed for it)
  --dashboard-port N   port for the dashboard (default 8080; a re-run keeps the port it already uses)
  --dashboard-password PW  set the dashboard password without asking (or set PF_DASHBOARD_PASSWORD)
  --no-tailscale       skip Tailscale
  -y, --yes            don't ask any questions
  --dry-run            show what would be done, change nothing
  -h, --help           show this help
EOF
}

# ------------------------------------------------------------------ output
if [ -t 1 ]; then B=$'\e[1m' G=$'\e[32m' Y=$'\e[33m' R=$'\e[31m' D=$'\e[2m' N=$'\e[0m'; else B="" G="" Y="" R="" D="" N=""; fi
step() { STEP=$((STEP + 1)); printf '\n%s[%d/%d] %s%s\n' "$B" "$STEP" "$TOTAL" "$*" "$N"; }
info() { printf '      %s\n' "$*"; }
ok()   { printf '   %s✓%s  %s\n' "$G" "$N" "$*"; }
warn() { printf '   %s!%s  %s\n' "$Y" "$N" "$*"; WARNINGS+=("$*"); }
die()  { printf '\n%sError:%s %s\n' "$R" "$N" "$*" >&2; exit 1; }
on_err() { printf '\n%sThe installer stopped at step %d (line %s).%s Fix the error above and run it again; it picks up where it left off. Full output: %s.detail\n' "$R" "$STEP" "$1" "$N" "$LOG" >&2; }

# ------------------------------------------------------------------ helpers
run()   { if [ "$DRY_RUN" = 1 ]; then printf '      %s+ %s%s\n' "$D" "$*" "$N"; else "$@"; fi; }
root()  { run sudo "$@"; }
quiet() {
  if [ "$DRY_RUN" = 1 ]; then printf '      %s+ %s%s\n' "$D" "$*" "$N"; return; fi
  local rc=0
  "$@" >>"$LOG.detail" 2>&1 || rc=$?
  if [ "$rc" != 0 ]; then tail -n 25 "$LOG.detail" >&2; return "$rc"; fi
}
have()    { command -v "$1" >/dev/null 2>&1; }
has_tty() { { : </dev/tty; } 2>/dev/null; }

# write_file PATH MODE OWNER  (content on stdin)
write_file() {
  local path=$1 mode=$2 owner=$3
  if [ "$DRY_RUN" = 1 ]; then printf '      %s+ write %s%s\n' "$D" "$path" "$N"; cat >/dev/null; return; fi
  sudo mkdir -p "$(dirname "$path")"
  sudo tee "$path" >/dev/null
  sudo chmod "$mode" "$path"
  sudo chown "$owner" "$path"
}

ask() {
  local q=$1 def=$2 ans
  [ "$ASSUME_YES" = 1 ] && return 0
  if ! has_tty; then [ "$def" = y ]; return; fi
  if [ "$def" = y ]; then q="$q [Y/n] "; else q="$q [y/N] "; fi
  read -r -p "$q" ans </dev/tty || ans=""
  ans=${ans:-$def}
  case "$ans" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

src() { if [ -e "$SRC_DIR/$1" ]; then echo "$SRC_DIR/$1"; else echo /dev/null; fi; }
SRC_DIR=$INSTALL_DIR

lan_ip() {
  local ifc
  ifc=$( { route -n get default 2>/dev/null || true; } | awk '/interface:/ { print $2; exit }')
  [ -n "$ifc" ] && { ipconfig getifaddr "$ifc" 2>/dev/null || true; }
}

xml() { printf '%s' "$1" | sed -e 's/&/\&amp;/g' -e 's/</\&lt;/g' -e 's/>/\&gt;/g'; }

# ------------------------------------------------------------------ steps
# The port the dashboard already runs on, read from its LaunchDaemon; nothing when there isn't one yet.
plist_port() {
  [ -r "$PLIST" ] || return 0
  sed -n 's|.*<string>--port</string><string>\([0-9]\{1,5\}\)</string>.*|\1|p' "$PLIST" | head -n 1
}

parse_args() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --phones) EXPECTED=$2; shift 2 ;;
      --alert-url) ALERT_URL_ARG=$2; shift 2 ;;
      --tailscale-authkey) TS_AUTHKEY=$2; shift 2 ;;
      --hostname) NEW_HOSTNAME=$2; shift 2 ;;
      --no-dashboard) DO_DASHBOARD=0; shift ;;
      --no-maestro) DO_MAESTRO=0; shift ;;
      --no-app) DO_APP=0; shift ;;
      --desktop) DO_DESKTOP=1; shift ;;   # the default; still accepted so commands written before it was one keep working
      --no-desktop) DO_DESKTOP=0; shift ;;
      --dashboard-port) DASH_PORT=$2; DASH_PORT_GIVEN=1; shift 2 ;;
      --dashboard-password) DASH_PASSWORD=$2; shift 2 ;;
      --no-tailscale) DO_TAILSCALE=0; shift ;;
      -y|--yes) ASSUME_YES=1; shift ;;
      --dry-run) DRY_RUN=1; shift ;;
      -h|--help) usage; exit 0 ;;
      *) usage >&2; die "Unknown option: $1" ;;
    esac
  done
  # A re-run (the menu-bar app's Update, or the same command typed again) keeps the port the dashboard already uses.
  if [ "$DASH_PORT_GIVEN" = 0 ]; then kept=$(plist_port); [ -z "$kept" ] || DASH_PORT=$kept; fi
  [[ "$EXPECTED" =~ ^[0-9]+$ ]] || die "--phones needs a number."
  [[ "$DASH_PORT" =~ ^[0-9]+$ ]] && [ "$DASH_PORT" -ge 1 ] && [ "$DASH_PORT" -le 65535 ] || die "--dashboard-port needs a port number."
  [ -z "$DASH_PASSWORD" ] || [ ${#DASH_PASSWORD} -ge 8 ] || die "The dashboard password needs at least 8 characters."
}

preflight() {
  printf '%sPhoneBotFarm host installer for macOS%s\n' "$B" "$N"
  [ "$(uname -s)" = Darwin ] || die "This installer is for macOS. On Ubuntu use install.sh; on Windows use install.ps1."
  [ "$(id -u)" != 0 ] || die "Run this as your normal user, not with sudo. It asks for your password when it needs it."
  PF_USER=$(id -un)
  PF_HOME=$HOME
  PF_DIR="$PF_HOME/pf"
  ARCH=$(uname -m)
  if [ "$DRY_RUN" != 1 ]; then
    info "Asking for your password once for sudo..."
    sudo -v || die "sudo failed."
    ( while kill -0 $$ 2>/dev/null; do sudo -n true 2>/dev/null; sleep 50; done ) >/dev/null 2>&1 &
  fi
  info "Lab user:  $PF_USER ($PF_DIR)"
  info "Phones:    $EXPECTED"
  info "Host:      $(scutil --get ComputerName 2>/dev/null || hostname) · macOS $(sw_vers -productVersion) · $ARCH"
  info "Includes:  adb, Python env, pf-* commands$([ "$DO_DASHBOARD" = 1 ] && echo ", dashboard on port $DASH_PORT with health checks")$([ "$DO_MAESTRO" = 1 ] && echo ", Maestro")$([ "$DO_TAILSCALE" = 1 ] && echo ', Tailscale')"
  [ "$DRY_RUN" = 1 ] && info "Dry run: nothing will be changed."
  ask "Continue?" y || { echo "Cancelled."; exit 0; }
}

# A venv made from this installer's Python (older versions of it used Homebrew's).
venv_ok() { [ -x "$1/bin/python" ] && grep -qx "home = $(dirname "$PY")" "$1/pyvenv.cfg" 2>/dev/null; }

step_python() {
  step "Python $PY_VERSION from python.org"
  # Homebrew isn't used: on many Macs it has no ready-made packages and tries to compile.
  if [ -x "$PY" ] && "$PY" -I -c 'import sys, ssl, venv; assert sys.version_info[:2] == (3, 12)' >/dev/null 2>&1; then
    ok "Python $("$PY" -I -c 'import platform; print(platform.python_version())') already installed"
  else
    local tmp; tmp=$(mktemp -d)
    run curl -fsSL -o "$tmp/python.pkg" "$PY_PKG_URL"
    if [ "$DRY_RUN" != 1 ] && ! echo "$PY_PKG_SHA256  $tmp/python.pkg" | shasum -a 256 -c - >/dev/null 2>&1; then
      rm -rf "$tmp"
      die "The Python download didn't match its checksum. Run the installer again."
    fi
    # Only Python and pip: no IDLE apps, no /usr/local/bin/python3 links, no shell profile edits.
    cat > "$tmp/choices.plist" <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<array>
  <dict><key>choiceIdentifier</key><string>org.python.Python.PythonApplications-3.12</string><key>choiceAttribute</key><string>selected</string><key>attributeSetting</key><integer>0</integer></dict>
  <dict><key>choiceIdentifier</key><string>org.python.Python.PythonUnixTools-3.12</string><key>choiceAttribute</key><string>selected</string><key>attributeSetting</key><integer>0</integer></dict>
  <dict><key>choiceIdentifier</key><string>org.python.Python.PythonDocumentation-3.12</string><key>choiceAttribute</key><string>selected</string><key>attributeSetting</key><integer>0</integer></dict>
  <dict><key>choiceIdentifier</key><string>org.python.Python.PythonProfileChanges-3.12</string><key>choiceAttribute</key><string>selected</string><key>attributeSetting</key><integer>0</integer></dict>
</array>
</plist>
EOF
    quiet sudo installer -pkg "$tmp/python.pkg" -target / -applyChoiceChangesXML "$tmp/choices.plist"
    rm -rf "$tmp"
    [ -x "$PY" ] || [ "$DRY_RUN" = 1 ] || die "Python didn't install: $PY is missing."
    ok "Python $PY_VERSION installed in /Library/Frameworks (your python3 command is unchanged)"
  fi
  # python.org's Python doesn't read the macOS keychain. Give it Mozilla's certificate list,
  # as its own "Install Certificates" command does, so HTTPS alerts and app downloads work.
  quiet sudo -H "$PY" -I -m pip install -q --disable-pip-version-check --root-user-action=ignore --upgrade certifi
  root "$PY" -I -c 'import os, ssl, certifi
f = ssl.get_default_verify_paths().openssl_cafile
os.makedirs(os.path.dirname(f), exist_ok=True)
if os.path.lexists(f): os.remove(f)
os.symlink(os.path.relpath(certifi.where(), os.path.dirname(f)), f)'
  ok "HTTPS certificates for Python"
  if [ -n "$NEW_HOSTNAME" ] && [ "$NEW_HOSTNAME" != "$(scutil --get LocalHostName 2>/dev/null)" ]; then
    root scutil --set ComputerName "$NEW_HOSTNAME"
    root scutil --set LocalHostName "$NEW_HOSTNAME"
    root scutil --set HostName "$NEW_HOSTNAME"
    ok "Computer name set to $NEW_HOSTNAME"
  fi
}

step_source() {
  step "PhoneBotFarm tools"
  local here=""
  if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); fi
  if [ -n "$here" ] && [ -f "$here/host/bin/pf-status" ]; then
    if [ "$here" != "$INSTALL_DIR" ]; then
      root mkdir -p "$INSTALL_DIR"
      root rm -rf "$INSTALL_DIR/host" "$INSTALL_DIR/mac" "$INSTALL_DIR/dashboard/server" "$INSTALL_DIR/dashboard/web"
      root cp -R "$here/host" "$here/mac" "$here/install-mac.sh" "$INSTALL_DIR/"
      root mkdir -p "$INSTALL_DIR/dashboard/web"
      root cp -R "$here/dashboard/server" "$INSTALL_DIR/dashboard/"
      root cp -R "$here/dashboard/web/dist" "$INSTALL_DIR/dashboard/web/"
    fi
    SRC_DIR=$here
    ok "Using the tools from $here"
  elif [ -d "$INSTALL_DIR/.git" ]; then
    root git -C "$INSTALL_DIR" pull --ff-only -q
    ok "Updated $INSTALL_DIR from GitHub"
  else
    root rm -rf "$INSTALL_DIR"
    root git clone -q --depth 1 --branch "$BRANCH" "$REPO_URL" "$INSTALL_DIR"
    ok "Downloaded the tools to $INSTALL_DIR"
  fi
}

step_adb() {
  step "adb from Google's platform-tools"
  [ -x /opt/platform-tools/adb ] && /opt/platform-tools/adb kill-server >/dev/null 2>&1 || true
  local tmp; tmp=$(mktemp -d)
  run curl -fsSL -o "$tmp/pt.zip" "$PT_URL"
  root rm -rf /opt/platform-tools.new
  root mkdir -p /opt/platform-tools.new
  root unzip -q -o "$tmp/pt.zip" -d /opt/platform-tools.new
  root rm -rf /opt/platform-tools
  root mv /opt/platform-tools.new/platform-tools /opt/platform-tools
  root rm -rf /opt/platform-tools.new
  rm -rf "$tmp"
  root mkdir -p /usr/local/bin
  root ln -sf /opt/platform-tools/adb /usr/local/bin/adb
  root ln -sf /opt/platform-tools/fastboot /usr/local/bin/fastboot
  if [ "$DRY_RUN" = 1 ]; then ok "adb would be installed in /opt/platform-tools"
  else ok "adb $(/opt/platform-tools/adb version | awk '/^Version/ { print $2 }') in /opt/platform-tools, linked in /usr/local/bin"; fi
  info "Only this adb is used. Two different adb versions knock every phone offline."
  if [ "$DRY_RUN" != 1 ] && have brew && brew list --cask android-platform-tools >/dev/null 2>&1; then
    warn "Homebrew's android-platform-tools is also installed. Remove it so only one adb runs: brew uninstall --cask android-platform-tools"
  fi
}

step_power() {
  step "Power settings (never sleep, restart after a power cut)"
  # The phones and the dashboard need the Mac awake. The display may still sleep.
  if quiet sudo pmset -a sleep 0 disksleep 0 displaysleep 10 womp 1; then ok "The Mac won't sleep (the display turns off after 10 minutes)"
  else warn "Couldn't change the sleep settings. Set them in System Settings > Energy."; fi
  if quiet sudo pmset -a autorestart 1; then ok "It starts again by itself after a power cut"
  else info "This Mac can't restart by itself after a power cut (laptops can't); plug it into a UPS."; fi
}

# sha256 of example run_all.py files shipped by older versions of the installers, unchanged.
OLD_EXAMPLES="54343d93f72740f587266cf261bab079490b5e317382147c2d29901ea85a592f"
is_old_example() {
  local h; h=$(shasum -a 256 "$1" | cut -d' ' -f1)
  case " $OLD_EXAMPLES " in *" $h "*) return 0 ;; esac
  return 1
}

step_pf_dir() {
  step "Lab folder and Python automation"
  run mkdir -p "$PF_DIR/shots"
  if [ -f "$PF_DIR/phones.csv" ]; then ok "Kept your phones.csv"
  else run sh -c "echo label,serial,hub_port,notes > '$PF_DIR/phones.csv'"; ok "Created $PF_DIR/phones.csv (pf-map fills it in)"; fi
  if [ ! -f "$PF_DIR/run_all.py" ]; then
    run cp "$(src host/pf/run_all.py)" "$PF_DIR/run_all.py"; ok "Added the example job $PF_DIR/run_all.py"
  elif is_old_example "$PF_DIR/run_all.py"; then
    run cp -p "$PF_DIR/run_all.py" "$PF_DIR/run_all.py.old"
    run cp "$(src host/pf/run_all.py)" "$PF_DIR/run_all.py"
    ok "Updated the example run_all.py (it now runs only on the phones you pick; old copy in run_all.py.old)"
  elif grep -q PF_SERIALS "$PF_DIR/run_all.py"; then ok "Kept your run_all.py"
  else
    ok "Kept your run_all.py"
    warn "Your run_all.py doesn't read PF_SERIALS, so the dashboard runs it on every phone. host/pf/run_all.py in the PhoneBotFarm repo shows how to pick phones."
  fi
  if [ ! -d "$PF_DIR/flows" ]; then
    run mkdir -p "$PF_DIR/flows"
    run cp "$(src host/pf/flows/example_settings.yaml)" "$PF_DIR/flows/example_settings.yaml"
    ok "Added an example UI test: $PF_DIR/flows/example_settings.yaml"
  fi
  if ! venv_ok "$PF_DIR/venv"; then run rm -rf "${PF_DIR:?}/venv"; run "$PY" -I -m venv "$PF_DIR/venv"; fi
  quiet "$PF_DIR/venv/bin/pip" install -U pip uiautomator2 adbutils
  ok "Python env $PF_DIR/venv with uiautomator2 and adbutils"
}

step_commands() {
  step "pf-* commands and settings"
  local f name
  root mkdir -p /usr/local/bin
  for f in "$SRC_DIR"/host/bin/pf-*; do
    name=$(basename "$f")
    # A small launcher: the commands are Python and only need the standard library.
    printf '#!/bin/sh\n# PhoneBotFarm %s (see %s/host/bin)\nexec "%s" "%s/host/bin/%s" "$@"\n' \
      "$name" "$INSTALL_DIR" "$PY" "$INSTALL_DIR" "$name" | write_file "/usr/local/bin/$name" 755 root:wheel
  done
  ok "Commands: pf-status, pf-map, pf-configure, pf-health, pf-run, pf-reboot-all, pf-dashboard-passwd"

  root mkdir -p "$DATA_DIR"
  if [ -f "$CONF" ]; then
    ok "Kept your settings in $CONF"
  else
    write_file "$CONF" 644 "$PF_USER:staff" <<EOF
# PhoneBotFarm settings, read by the pf-* commands and the dashboard.
PF_USER=$PF_USER
PF_DIR=$PF_DIR
PF_EXPECTED=$EXPECTED
# Battery temperature limits in °C (guide: check at 40, unplug at 45).
PF_TEMP_WARN=40
PF_TEMP_UNPLUG=45
# Webhook for pf-health alerts (n8n, a Telegram bot relay, ...). It gets a POST
# with a form field "text". Leave empty for no alerts.
ALERT_URL=""
EOF
    ok "Settings saved in $CONF"
  fi
  # The lab user owns it, so the dashboard's Settings page can save it.
  root chown "$PF_USER:staff" "$CONF"
  root chmod 644 "$CONF"
  if [ -n "$ALERT_URL_ARG" ]; then
    root sed -i '' "s|^ALERT_URL=.*|ALERT_URL=\"$ALERT_URL_ARG\"|" "$CONF"; ok "Alert webhook set"
  fi
}

java_home() { echo "$JAVA_DIR/Contents/Home"; }

install_java() {
  if "$(java_home)/bin/java" -version >/dev/null 2>&1; then ok "Java 17 already installed"; return 0; fi
  local arch=aarch64 tmp meta link sum
  [ "$ARCH" = arm64 ] || arch=x64
  if [ "$DRY_RUN" = 1 ]; then run download the latest Eclipse Temurin 17 runtime for "$arch" to "$JAVA_DIR"; return 0; fi
  tmp=$(mktemp -d)
  if ! meta=$(curl -fsSL "$JAVA_API$arch" | "$PY" -I -c 'import json, sys
p = json.load(sys.stdin)[0]["binary"]["package"]
print(p["link"], p["checksum"])'); then
    rm -rf "$tmp"; warn "Couldn't reach Adoptium for Java 17, so Maestro won't run yet. Run the installer again later."; return 1
  fi
  link=${meta% *} sum=${meta#* }
  if ! curl -fsSL -o "$tmp/java.tar.gz" "$link" || ! echo "$sum  $tmp/java.tar.gz" | shasum -a 256 -c - >/dev/null 2>&1; then
    rm -rf "$tmp"; warn "The Java 17 download failed or didn't match its checksum, so Maestro won't run yet. Run the installer again later."; return 1
  fi
  root rm -rf "${JAVA_DIR:?}.new"
  root mkdir -p "$JAVA_DIR.new"
  root tar -xzf "$tmp/java.tar.gz" -C "$JAVA_DIR.new" --strip-components 1
  root rm -rf "${JAVA_DIR:?}"
  root mv "$JAVA_DIR.new" "$JAVA_DIR"
  rm -rf "$tmp"
  "$(java_home)/bin/java" -version >/dev/null 2>&1 || { warn "Java 17 was installed but doesn't run: $(java_home)/bin/java"; return 1; }
  ok "Java 17 (Eclipse Temurin $( { "$(java_home)/bin/java" -version 2>&1 || true; } | awk -F'"' '/version/ { print $2; exit }')) in $JAVA_DIR"
}

step_maestro() {
  step "Maestro (UI test runs on the phones)"
  if [ "$DO_MAESTRO" != 1 ]; then info "Skipped (--no-maestro)"; return; fi
  install_java || return 0
  if [ "$( { cat /opt/maestro/VERSION 2>/dev/null || true; } )" = "$MAESTRO_VERSION" ]; then
    ok "Maestro $MAESTRO_VERSION already installed"
  else
    local tmp; tmp=$(mktemp -d)
    run curl -fsSL -o "$tmp/maestro.zip" "$MAESTRO_URL"
    if [ "$DRY_RUN" != 1 ] && ! echo "$MAESTRO_SHA256  $tmp/maestro.zip" | shasum -a 256 -c - >/dev/null 2>&1; then
      rm -rf "$tmp"
      warn "The Maestro download didn't match its checksum, so it wasn't installed. Run the installer again later."
      return
    fi
    root rm -rf /opt/maestro.new
    root mkdir -p /opt/maestro.new
    root unzip -q -o "$tmp/maestro.zip" -d /opt/maestro.new
    root rm -rf /opt/maestro
    root mv /opt/maestro.new/maestro /opt/maestro
    root rm -rf /opt/maestro.new
    rm -rf "$tmp"
    echo "$MAESTRO_VERSION" | write_file /opt/maestro/VERSION 644 root:wheel
    ok "Maestro $MAESTRO_VERSION in /opt/maestro"
  fi
  # A small launcher, so maestro in a terminal always uses this Java (rm first: older
  # versions put a symlink here, and writing through it would replace Maestro's own script).
  root rm -f /usr/local/bin/maestro
  printf '#!/bin/sh\n# PhoneBotFarm: Maestro with its own Java 17\nexport JAVA_HOME="%s"\nexec /opt/maestro/bin/maestro "$@"\n' \
    "$(java_home)" | write_file /usr/local/bin/maestro 755 root:wheel
  info "Put your test flows in $PF_DIR/flows, or upload them on the dashboard's Tests page."
}

dash_auth() {
  # From the dashboard's own folder: python -m looks in the current folder before PYTHONPATH, and the
  # installer may be started from a folder that has an app.py of its own.
  (
    cd "$INSTALL_DIR/dashboard/server" || exit 1
    env PF_CONF="$CONF" PF_STATE_DIR="$STATE_DIR" PYTHONPATH="$INSTALL_DIR/dashboard/server" \
      "$INSTALL_DIR/dashboard/venv/bin/python" -m app.auth "$@"
  )
}

step_dashboard() {
  step "PhoneBotFarm dashboard (control the lab from a browser)"
  if [ "$DO_DASHBOARD" != 1 ]; then
    info "Skipped (--no-dashboard)"
    warn "Without the dashboard nothing runs the 10-minute health check on macOS. Run pf-health yourself, or from cron."
    return
  fi
  local app="$INSTALL_DIR/dashboard" venv="$INSTALL_DIR/dashboard/venv" pw="" pw2="" real
  [ -f "$app/server/requirements.txt" ] || [ "$DRY_RUN" = 1 ] || die "The dashboard files are missing from $app."
  if ! venv_ok "$venv"; then root rm -rf "${venv:?}"; root "$PY" -I -m venv "$venv"; fi
  quiet sudo "$venv/bin/pip" install -q -U pip
  quiet sudo "$venv/bin/pip" install -q -r "$app/server/requirements.txt"
  ok "Python packages for the dashboard in $venv"

  # Private state (password hash, sessions, job logs) belongs to the lab user only.
  root mkdir -p "$STATE_DIR" "$LOG_DIR"
  root chown "$PF_USER:staff" "$STATE_DIR" "$LOG_DIR"
  root chmod 700 "$STATE_DIR"
  ok "Private data in $STATE_DIR"

  # The only command the dashboard may run as root, without a password.
  if [ "$DRY_RUN" = 1 ]; then run write /etc/sudoers.d/phonebotfarm-dashboard
  else
    printf '# PhoneBotFarm dashboard: reboot the host from the Host page.\n%s ALL=(root) NOPASSWD: /sbin/shutdown -r now\n' "$PF_USER" > "/tmp/pf-sudoers.$$"
    if sudo visudo -cqf "/tmp/pf-sudoers.$$"; then
      write_file /etc/sudoers.d/phonebotfarm-dashboard 440 root:wheel < "/tmp/pf-sudoers.$$"
      ok "The dashboard may reboot the Mac (nothing else as root)"
    else
      warn "Couldn't add the sudo rule, so Reboot host won't work from the dashboard."
    fi
    rm -f "/tmp/pf-sudoers.$$"
  fi

  if [ "$DRY_RUN" = 1 ]; then run set the dashboard password
  elif dash_auth has-password; then
    if [ -n "$DASH_PASSWORD" ]; then printf '%s\n' "$DASH_PASSWORD" | dash_auth set-password >/dev/null; ok "Dashboard password changed"
    else ok "Kept your dashboard password (reset it with: sudo pf-dashboard-passwd)"; fi
  else
    if [ -n "$DASH_PASSWORD" ]; then pw=$DASH_PASSWORD
    elif has_tty && [ "$ASSUME_YES" != 1 ]; then
      while :; do
        read -r -s -p "      Choose a dashboard password (8+ characters): " pw </dev/tty; echo
        read -r -s -p "      Type it again: " pw2 </dev/tty; echo
        if [ ${#pw} -lt 8 ]; then info "Too short, try again."
        elif [ "$pw" != "$pw2" ]; then info "They don't match, try again."
        else break; fi
      done
    else
      pw=$("$PY" -I -c 'import secrets; print(secrets.token_urlsafe(12))')
      DASH_GENERATED=$pw
    fi
    printf '%s\n' "$pw" | dash_auth set-password >/dev/null
    ok "Dashboard password set${DASH_GENERATED:+ (a random one, shown at the end)}"
  fi

  # A LaunchDaemon starts it at boot as the lab user, with nobody logged in.
  write_file "$PLIST" 644 root:wheel <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.phonebotfarm.dashboard</string>
  <key>UserName</key><string>$(xml "$PF_USER")</string>
  <key>ProgramArguments</key>
  <array>
    <string>$venv/bin/python</string><string>-m</string><string>uvicorn</string><string>app.main:app</string>
    <string>--host</string><string>0.0.0.0</string><string>--port</string><string>$DASH_PORT</string>
    <string>--no-server-header</string><string>--log-level</string><string>warning</string>
  </array>
  <key>WorkingDirectory</key><string>$app/server</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>HOME</key><string>$(xml "$PF_HOME")</string>
    <key>PATH</key><string>/opt/platform-tools:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>PF_CONF</key><string>$CONF</string>
    <key>PF_STATE_DIR</key><string>$STATE_DIR</string>
    <key>JAVA_HOME</key><string>$(java_home)</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>5</integer>
  <key>StandardOutPath</key><string>$LOG_DIR/dashboard.log</string>
  <key>StandardErrorPath</key><string>$LOG_DIR/dashboard.log</string>
</dict>
</plist>
PLIST
  if [ "$DRY_RUN" != 1 ]; then
    sudo launchctl bootout system/com.phonebotfarm.dashboard >/dev/null 2>&1 || true
    sleep 1
    sudo launchctl enable system/com.phonebotfarm.dashboard
    sudo launchctl bootstrap system "$PLIST"
  fi
  ok "Dashboard running on port $DASH_PORT; it starts at boot (log: $LOG_DIR/dashboard.log)"

  # If the macOS firewall is on, let the dashboard's Python accept connections.
  local fw=/usr/libexec/ApplicationFirewall/socketfilterfw
  if [ "$DRY_RUN" != 1 ] && [ -x "$fw" ] && "$fw" --getglobalstate 2>/dev/null | grep -qi enabled; then
    real=$("$venv/bin/python" -I -c 'import os, sys; print(os.path.realpath(sys.executable))')
    quiet sudo "$fw" --add "$real" && quiet sudo "$fw" --unblockapp "$real" && ok "Allowed through the macOS firewall"
  fi
  DASH_URL="http://$(lan_ip):$DASH_PORT"
  info "Open it on your LAN or over Tailscale only. Never port-forward it."
}

step_scrcpy() {
  step "Live screens (the scrcpy server the dashboard sends to each phone)"
  if [ "$DO_DASHBOARD" != 1 ]; then info "Skipped (--no-dashboard)"; return; fi
  local jar="$STATE_DIR/scrcpy-server-$SCRCPY_VERSION.jar" tmp
  if [ "$DRY_RUN" != 1 ] && echo "$SCRCPY_SHA256  $jar" | sudo shasum -a 256 -c - >/dev/null 2>&1; then
    ok "scrcpy server $SCRCPY_VERSION already in place"
    return
  fi
  tmp=$(mktemp -d)
  run curl -fsSL -o "$tmp/scrcpy-server.jar" "$SCRCPY_URL"
  if [ "$DRY_RUN" != 1 ] && ! echo "$SCRCPY_SHA256  $tmp/scrcpy-server.jar" | shasum -a 256 -c - >/dev/null 2>&1; then
    rm -rf "$tmp"
    die "The scrcpy server download didn't match its checksum, so it wasn't installed. Run the installer again; if it keeps failing, the pinned file has changed upstream."
  fi
  root install -m 644 -o "$PF_USER" -g staff "$tmp/scrcpy-server.jar" "$jar.new"
  root mv -f "$jar.new" "$jar"
  rm -rf "$tmp"
  ok "scrcpy server $SCRCPY_VERSION in $STATE_DIR"
}

step_app() {
  step "PhoneBotFarm menu-bar app"
  if [ "$DO_APP" != 1 ]; then info "Skipped (--no-app)"; return; fi
  local tmp
  if [ "$DRY_RUN" = 1 ]; then
    run "$SRC_DIR/mac/app/build.sh" /tmp/phonebotfarm-app "$INSTALLER_URL"
    root cp -R /tmp/phonebotfarm-app/PhoneBotFarm.app "$APP_PATH"
    return
  fi
  [ -f "$SRC_DIR/mac/app/build.sh" ] || { warn "The menu-bar app's files are missing from $SRC_DIR/mac/app."; return; }
  # swiftc comes with Apple's command-line tools or with Xcode. `xcode-select -p` only looks; `xcrun` can open an
  # install window when there are no developer tools, so it is only asked once `xcode-select -p` has found some.
  if ! xcode-select -p >/dev/null 2>&1 || ! xcrun --find swiftc >/dev/null 2>&1; then
    warn "The menu-bar app needs Apple's command-line tools to build. Run: xcode-select --install, then run this installer again (or skip the app with --no-app)."
    return
  fi
  tmp=$(mktemp -d /tmp/phonebotfarm-app.XXXXXX)
  if ! quiet "$SRC_DIR/mac/app/build.sh" "$tmp" "$INSTALLER_URL"; then
    warn "The menu-bar app didn't build (the dashboard is not affected). Details: $LOG.detail"
    rm -rf "${tmp:?}"
    return
  fi
  pkill -x PhoneBotFarm >/dev/null 2>&1 || true
  root rm -rf "${APP_PATH:?}"
  root cp -R "$tmp/PhoneBotFarm.app" "$APP_PATH"
  rm -rf "${tmp:?}"
  ok "Installed $APP_PATH: a menu-bar icon showing whether the dashboard is running"
  if [ "$ASSUME_YES" != 1 ] && has_tty; then open "$APP_PATH" >/dev/null 2>&1 || true; fi
}

# A Rust that starts: cargo and rustc both run, from the folder given or, without one, from the PATH. A Homebrew Rust
# whose LLVM was removed has a cargo on the PATH, but its rustc aborts the moment it starts, so "cargo exists" isn't enough.
rust_runs() {
  local d=${1:+$1/}
  "${d}cargo" --version >/dev/null 2>&1 && "${d}rustc" -vV >/dev/null 2>&1
}

# Rust, which the desktop app is built with: rustup's own installer for this Mac's CPU, checked against the checksum Rust
# publishes next to it, installed into ~/.cargo and ~/.rustup. Your shell profile is left alone (build-mac.sh finds
# ~/.cargo/bin by itself). Returns 1, after saying why, when Rust can't be had.
install_rust() {
  local triple base tmp want got
  case "$ARCH" in
    arm64) triple=aarch64-apple-darwin ;;
    x86_64) triple=x86_64-apple-darwin ;;
    *) warn "There is no Rust installer for a $ARCH Mac, so the desktop app can't be built."; return 1 ;;
  esac
  info "Installing Rust (one time, into ~/.cargo): it builds the desktop app."
  if [ "$DRY_RUN" = 1 ]; then info "Dry run: would download rustup-init for $triple, check its checksum and run it."; return 0; fi
  base="https://static.rust-lang.org/rustup/dist/$triple"
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/phonebotfarm-rust.XXXXXX")
  if ! quiet curl -fsSL -o "$tmp/rustup-init" "$base/rustup-init" || ! quiet curl -fsSL -o "$tmp/rustup-init.sha256" "$base/rustup-init.sha256"; then
    warn "Couldn't download Rust's installer, so the desktop app wasn't built. Run this installer again when you're online."
    rm -rf "${tmp:?}"; return 1
  fi
  want=$(awk '{ print $1; exit }' "$tmp/rustup-init.sha256")
  got=$(shasum -a 256 "$tmp/rustup-init" | awk '{ print $1 }')
  if [ -z "$want" ] || [ "$want" != "$got" ]; then
    warn "Rust's installer didn't match the checksum Rust publishes for it, so it was not run and the desktop app wasn't built."
    rm -rf "${tmp:?}"; return 1
  fi
  chmod +x "$tmp/rustup-init"
  if ! quiet "$tmp/rustup-init" -y --profile minimal --no-modify-path; then
    warn "Rust didn't install, so the desktop app wasn't built. Details: $LOG.detail"
    rm -rf "${tmp:?}"; return 1
  fi
  rm -rf "${tmp:?}"
  ok "Installed Rust in ~/.cargo"
}

# PhoneBotFarm Desktop: the Tauri app that opens the dashboard in a window of its own (with a Full screen item), built on
# this Mac from the same sources as the dashboard, so one run of this installer updates both. It goes in /Applications
# next to PhoneBotFarm.app. A failure here is a warning: the dashboard is already updated.
step_desktop() {
  step "PhoneBotFarm Desktop app"
  local script="$SRC_DIR/desktop/build-mac.sh" old="$HOME/Applications/PhoneBotFarm Desktop.app" exe=Contents/MacOS/phonebotfarm-desktop
  local tmp was_running=0 had=0
  if [ "$DO_DESKTOP" != 1 ]; then info "Skipped (--no-desktop)"; return; fi
  if [ ! -f "$script" ]; then warn "The desktop app's build script is missing from $SRC_DIR/desktop."; return; fi
  if ! xcode-select -p >/dev/null 2>&1; then
    warn "The desktop app needs Apple's command-line tools to build. Run: xcode-select --install, then run this installer again (or skip the app with --no-desktop)."
    return
  fi
  if ! rust_runs && ! rust_runs "$HOME/.cargo/bin"; then
    if have cargo; then info "The Rust on this Mac ($(command -v cargo)) doesn't start, so the installer adds its own copy in ~/.cargo and leaves that one alone."; fi
    install_rust || return 0
    if [ "$DRY_RUN" != 1 ] && ! rust_runs "$HOME/.cargo/bin"; then
      warn "The Rust that was just installed doesn't start, so the desktop app wasn't built. Details: $LOG.detail"
      return 0
    fi
  fi
  [ -d "$DESKTOP_APP_PATH" ] && had=1
  pgrep -f "PhoneBotFarm Desktop.app/$exe" >/dev/null 2>&1 && was_running=1
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/phonebotfarm-desktop.XXXXXX")
  info "Building it from this version's sources (the first build takes several minutes, later ones are quick)..."
  # The app's Update item runs the installer it was built with, so give it this installer's address.
  if ! quiet env PF_INSTALLER_URL="${PF_INSTALLER_URL:-$INSTALLER_URL}" "$script" "$tmp"; then
    warn "The desktop app didn't build (the dashboard is not affected). Details: $LOG.detail"
    rm -rf "${tmp:?}"
    return 0
  fi
  if [ "$had" = 1 ]; then run pkill -f "$DESKTOP_APP_PATH/$exe" || true; fi
  root rm -rf "${DESKTOP_APP_PATH:?}"
  root cp -R "$tmp/PhoneBotFarm Desktop.app" "$DESKTOP_APP_PATH"
  rm -rf "${tmp:?}"
  # Building by hand with desktop/build-mac.sh and no folder leaves a copy in ~/Applications. This one replaces it.
  if [ -d "$old" ]; then
    run pkill -f "$old/$exe" || true
    run rm -rf "${old:?}"
    info "Replaced the copy in ~/Applications with the one in Applications."
  fi
  ok "Installed $DESKTOP_APP_PATH: a menu-bar app that opens the dashboard in its own window, with a Full screen item"
  if [ "$was_running" = 1 ] || [ "$had" = 0 ]; then run open "$DESKTOP_APP_PATH" || true; fi
}

step_tailscale() {
  step "Tailscale (remote access without opening ports)"
  if [ "$DO_TAILSCALE" != 1 ]; then info "Skipped (--no-tailscale)"; return; fi
  local ts brew=/opt/homebrew/bin/brew
  ts=$(ts_cli)
  if [ -n "$ts" ]; then ok "Already installed"
  elif [ "$ARCH" = arm64 ] && [ -x "$brew" ]; then
    # Homebrew's command-line version runs as a system service, so it works with nobody logged in.
    if quiet env HOMEBREW_NO_AUTO_UPDATE=1 "$brew" install --quiet tailscale; then
      [ "$DRY_RUN" = 1 ] || quiet sudo "$brew" services start tailscale || true
      ts=/opt/homebrew/bin/tailscale
      ok "Installed with Homebrew"
    else
      warn "Homebrew couldn't install Tailscale. Get it from https://tailscale.com/download/mac instead and sign in."
      return
    fi
  else
    # Only Homebrew in /opt/homebrew on Apple silicon has ready-made packages for it.
    warn "Tailscale isn't installed. Get it from https://tailscale.com/download/mac (the Standalone version), sign in, and turn on 'Launch at login'."
    return
  fi
  [ -n "$ts" ] || ts=tailscale
  if [ -n "$TS_AUTHKEY" ]; then
    root "$ts" up --authkey "$TS_AUTHKEY"; ok "Joined your tailnet"
  elif [ "$DRY_RUN" != 1 ] && "$ts" status >/dev/null 2>&1; then
    ok "Connected as $( { "$ts" ip -4 2>/dev/null || true; } | head -1)"
  else
    info "To connect it, run: sudo $ts up   (then open the link it prints)"
  fi
  tailscale_https "$ts"
}

# Live video is fastest on an https page (plain http works, with a little more delay). Tailscale Serve gives the dashboard one (https://<this Mac>.<your
# tailnet>.ts.net, reachable by your tailnet only). If the tailnet hasn't turned HTTPS on yet the command can wait
# for that, so it gets half a minute (macOS has no timeout command) and a failure is a warning, not an error.
tailscale_https() {
  local ts=$1 pid url
  [ "$DO_DASHBOARD" = 1 ] || return 0
  if [ "$DRY_RUN" = 1 ]; then run "$ts" serve --bg "$DASH_PORT"
  elif "$ts" status >/dev/null 2>&1; then
    # shellcheck disable=SC2024  # the log is this user's own file, so the redirect is meant to run as this user
    sudo "$ts" serve --bg "$DASH_PORT" >>"$LOG.detail" 2>&1 &
    pid=$!
    for _ in $(seq 1 30); do kill -0 "$pid" 2>/dev/null || break; sleep 1; done
    if kill -0 "$pid" 2>/dev/null; then kill "$pid" 2>/dev/null || true; fi
    if wait "$pid" 2>/dev/null; then
      url=$( { sudo "$ts" serve status 2>/dev/null || true; } | awk '/^https:\/\// { print $1; exit }')
      ok "https address for live video: ${url:-see: sudo $ts serve status}"
    else
      warn "Tailscale couldn't set up the https address yet. Turn on HTTPS certificates (see below), then run: sudo $ts serve --bg $DASH_PORT"
    fi
  else
    info "Once Tailscale is connected, run: sudo $ts serve --bg $DASH_PORT   (the https address, for the fastest live video)"
  fi
  info "One time, in your Tailscale admin console (https://login.tailscale.com/admin/dns): turn on HTTPS Certificates."
  info "Without https live video still works, with a little more delay. pf-view gives full speed from a computer next to the farm."
}

# Tailscale's command: Homebrew's, or the one inside the Tailscale app.
ts_cli() {
  if have tailscale; then command -v tailscale
  elif [ -x /Applications/Tailscale.app/Contents/MacOS/Tailscale ]; then echo /Applications/Tailscale.app/Contents/MacOS/Tailscale
  fi
}

step_check() {
  step "Checking the install"
  [ "$DRY_RUN" = 1 ] && { info "Skipped in a dry run"; return; }
  local adbv n mv
  adbv=$( { /usr/local/bin/adb version 2>/dev/null || true; } | awk '/^Version/ { print $2 }')
  [ -n "$adbv" ] && ok "adb $adbv" || warn "adb doesn't run"
  /usr/local/bin/pf-status >/dev/null 2>&1 || true
  /usr/local/bin/pf-status --help >/dev/null 2>&1 && ok "pf-* commands run" || warn "pf-status doesn't run: $PY"
  "$PF_DIR/venv/bin/python" -I -c 'import uiautomator2' 2>/dev/null && ok "Python automation env works" || warn "Python env problem: $PF_DIR/venv"
  if [ "$DO_DASHBOARD" = 1 ]; then
    for _ in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15; do curl -fsS -m 2 "http://127.0.0.1:$DASH_PORT/api/session" >/dev/null 2>&1 && break; sleep 1; done
    if curl -fsS -m 2 "http://127.0.0.1:$DASH_PORT/api/session" >/dev/null 2>&1; then ok "Dashboard answers on port $DASH_PORT"
    else warn "The dashboard isn't answering. See: $LOG_DIR/dashboard.log"; fi
  fi
  if [ "$DO_MAESTRO" = 1 ] && [ -x /usr/local/bin/maestro ]; then
    mv=$( { env JAVA_HOME="$(java_home)" MAESTRO_CLI_NO_ANALYTICS=1 MAESTRO_CLI_ANALYSIS_NOTIFICATION_DISABLED=true \
            /usr/local/bin/maestro --version 2>/dev/null || true; } | tail -1)
    [ -n "$mv" ] && ok "Maestro $mv runs" || warn "Maestro doesn't run. Check Java: java -version"
  fi
  n=$( { /usr/local/bin/adb devices 2>/dev/null || true; } | awk 'NR > 1 && $2 == "device"' | wc -l | tr -d ' ')
  info "Phones connected and authorized right now: $n of $EXPECTED"
}

summary() {
  printf '\n%sDone.%s ' "$B" "$N"
  if [ ${#WARNINGS[@]} -eq 0 ]; then echo "No problems."
  else
    echo "${#WARNINGS[@]} thing(s) to look at:"
    for w in "${WARNINGS[@]}"; do printf '   %s!%s  %s\n' "$Y" "$N" "$w"; done
  fi
  cat <<EOF

${B}Next steps${N}
  1. On each phone, do guide section 7.1 by hand: Battery protection 80%, no
     screen lock, Developer options, USB debugging + "Disable adb authorization
     timeout", auto updates off. Plug it in and tap "Always allow".
  2. pf-map         match serials to hub ports (writes ~/pf/phones.csv)
  3. pf-configure   apply animations off, dark mode, 2-minute timeout to all
  4. pf-status      every phone should say "device"
EOF
  if [ -n "${DASH_URL:-}" ]; then
    echo "  ${B}Dashboard:${N}     $DASH_URL"
    local ts_ip ts; ts=$(ts_cli); ts_ip=$( { [ -n "$ts" ] && "$ts" ip -4 2>/dev/null || true; } | head -1)
    [ -n "$ts_ip" ] && echo "                 http://$ts_ip:$DASH_PORT  (over Tailscale)"
    [ -n "$DASH_GENERATED" ] && echo "  ${B}Password:${N}      $DASH_GENERATED   (change it on the Settings page or with: sudo pf-dashboard-passwd)"
  fi
  echo "  Settings:      $CONF"
  echo "  Logs:          $LOG (summary), $LOG.detail (full command output)"
}

main() {
  parse_args "$@"
  if [ "$DRY_RUN" != 1 ]; then
    : > "$LOG"; : > "$LOG.detail"; chmod 600 "$LOG" "$LOG.detail"
    exec > >(tee -a "$LOG") 2>&1
  fi
  trap 'on_err $LINENO' ERR
  preflight
  step_python
  step_source
  step_adb
  step_power
  step_pf_dir
  step_commands
  step_maestro
  step_dashboard
  step_scrcpy
  step_app
  step_desktop
  step_tailscale
  step_check
  summary
}

main "$@"
