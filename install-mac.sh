#!/bin/bash
# PhoneBotFarm host installer for macOS
#
# Sets up a Mac (a Mac mini works well) as the host for the 10-phone test lab:
#   adb from Google, Python automation env, pf-* commands, the PhoneBotFarm dashboard
#   (port 8080, starts at boot without anyone logged in), Maestro for UI tests,
#   no-sleep power settings, and Tailscale.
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
INSTALL_DIR="/opt/phonebotfarm"
PT_URL="https://dl.google.com/android/repository/platform-tools-latest-darwin.zip"
# Maestro (UI tests). Pinned and checked: update all three together, and in install.sh and install.ps1.
MAESTRO_VERSION=2.13.0
MAESTRO_URL="https://github.com/mobile-dev-inc/Maestro/releases/download/cli-$MAESTRO_VERSION/maestro.zip"
MAESTRO_SHA256=ccc536679ed35e3a84b7e9e5c364f2371204c291fb331fec8c00e3e496dda5ff
PY_FORMULA="python@3.12"
JAVA_FORMULA="openjdk@17"
DATA_DIR="/Library/Application Support/PhoneBotFarm"
CONF="$DATA_DIR/phonebotfarm.conf"
STATE_DIR="$DATA_DIR/state"
LOG_DIR="/Library/Logs/PhoneBotFarm"
PLIST="/Library/LaunchDaemons/com.phonebotfarm.dashboard.plist"
LOG="/tmp/phonebotfarm-install.log"

DO_TAILSCALE=1 DO_DASHBOARD=1 DO_MAESTRO=1 ASSUME_YES=0 DRY_RUN=0
DASH_PORT=8080 DASH_PASSWORD=${PF_DASHBOARD_PASSWORD:-} DASH_GENERATED=""
PF_USER="" NEW_HOSTNAME="" ALERT_URL_ARG="" EXPECTED=10
TS_AUTHKEY=${TS_AUTHKEY:-}
STEP=0 TOTAL=10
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
  --dashboard-port N   port for the dashboard (default 8080)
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
parse_args() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --phones) EXPECTED=$2; shift 2 ;;
      --alert-url) ALERT_URL_ARG=$2; shift 2 ;;
      --tailscale-authkey) TS_AUTHKEY=$2; shift 2 ;;
      --hostname) NEW_HOSTNAME=$2; shift 2 ;;
      --no-dashboard) DO_DASHBOARD=0; shift ;;
      --no-maestro) DO_MAESTRO=0; shift ;;
      --dashboard-port) DASH_PORT=$2; shift 2 ;;
      --dashboard-password) DASH_PASSWORD=$2; shift 2 ;;
      --no-tailscale) DO_TAILSCALE=0; shift ;;
      -y|--yes) ASSUME_YES=1; shift ;;
      --dry-run) DRY_RUN=1; shift ;;
      -h|--help) usage; exit 0 ;;
      *) usage >&2; die "Unknown option: $1" ;;
    esac
  done
  [[ "$EXPECTED" =~ ^[0-9]+$ ]] || die "--phones needs a number."
  [[ "$DASH_PORT" =~ ^[0-9]+$ ]] && [ "$DASH_PORT" -ge 1 ] && [ "$DASH_PORT" -le 65535 ] || die "--dashboard-port needs a port number."
  [ -z "$DASH_PASSWORD" ] || [ ${#DASH_PASSWORD} -ge 8 ] || die "The dashboard password needs at least 8 characters."
}

preflight() {
  printf '%sPhoneBotFarm host installer for macOS%s\n' "$B" "$N"
  [ "$(uname -s)" = Darwin ] || die "This installer is for macOS. On Ubuntu use install.sh; on Windows use install.ps1."
  [ "$(id -u)" != 0 ] || die "Run this as your normal user, not with sudo (Homebrew refuses to run as root). It asks for your password when it needs it."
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

step_packages() {
  step "Homebrew packages"
  if ! have brew; then
    for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)" && break; done
  fi
  if ! have brew; then
    if [ "$DRY_RUN" = 1 ]; then run install Homebrew
    else
      info "Installing Homebrew (a few minutes)..."
      quiet env NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
      for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)" && break; done
      have brew || die "Homebrew didn't install. See https://brew.sh"
      ok "Homebrew installed"
    fi
  fi
  BREW_PREFIX=$(brew --prefix 2>/dev/null || echo /opt/homebrew)
  local pkgs="$PY_FORMULA"
  [ "$DO_MAESTRO" = 1 ] && pkgs="$pkgs $JAVA_FORMULA"
  # shellcheck disable=SC2086
  quiet env HOMEBREW_NO_AUTO_UPDATE=1 HOMEBREW_NO_INSTALL_CLEANUP=1 brew install --quiet $pkgs
  PY="$BREW_PREFIX/opt/$PY_FORMULA/bin/python3.12"
  [ -x "$PY" ] || [ "$DRY_RUN" = 1 ] || die "Python didn't install: $PY is missing."
  ok "Installed with Homebrew: $pkgs"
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
  if [ "$DRY_RUN" != 1 ] && brew list --cask android-platform-tools >/dev/null 2>&1; then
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
  [ -x "$PF_DIR/venv/bin/python" ] || run "$PY" -m venv "$PF_DIR/venv"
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

java_home() { echo "$BREW_PREFIX/opt/$JAVA_FORMULA/libexec/openjdk.jdk/Contents/Home"; }

step_maestro() {
  step "Maestro (UI test runs on the phones)"
  if [ "$DO_MAESTRO" != 1 ]; then info "Skipped (--no-maestro)"; return; fi
  # Let macOS's own java command find Homebrew's Java 17 (as Homebrew suggests).
  root ln -sfn "$BREW_PREFIX/opt/$JAVA_FORMULA/libexec/openjdk.jdk" /Library/Java/JavaVirtualMachines/openjdk-17.jdk
  ok "Java 17 from Homebrew"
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
  root ln -sf /opt/maestro/bin/maestro /usr/local/bin/maestro
  info "Put your test flows in $PF_DIR/flows, or upload them on the dashboard's Tests page."
}

dash_auth() {
  env PF_CONF="$CONF" PF_STATE_DIR="$STATE_DIR" PYTHONPATH="$INSTALL_DIR/dashboard/server" \
    "$INSTALL_DIR/dashboard/venv/bin/python" -m app.auth "$@"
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
  [ -x "$venv/bin/python" ] || root "$PY" -m venv "$venv"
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
      pw=$("$PY" -c 'import secrets; print(secrets.token_urlsafe(12))')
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
    <key>PATH</key><string>/opt/platform-tools:/usr/local/bin:$BREW_PREFIX/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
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
    real=$("$venv/bin/python" -c 'import os, sys; print(os.path.realpath(sys.executable))')
    quiet sudo "$fw" --add "$real" && quiet sudo "$fw" --unblockapp "$real" && ok "Allowed through the macOS firewall"
  fi
  DASH_URL="http://$(lan_ip):$DASH_PORT"
  info "Open it on your LAN or over Tailscale only. Never port-forward it."
}

step_tailscale() {
  step "Tailscale (remote access without opening ports)"
  if [ "$DO_TAILSCALE" != 1 ]; then info "Skipped (--no-tailscale)"; return; fi
  if have tailscale; then ok "Already installed"
  else
    # The command-line version runs as a system service, so it works with nobody logged in.
    quiet env HOMEBREW_NO_AUTO_UPDATE=1 brew install --quiet tailscale
    ok "Installed"
  fi
  if [ "$DRY_RUN" != 1 ] && ! pgrep -q tailscaled; then quiet sudo brew services start tailscale || true; fi
  if [ -n "$TS_AUTHKEY" ]; then
    root tailscale up --authkey "$TS_AUTHKEY"; ok "Joined your tailnet"
  elif [ "$DRY_RUN" != 1 ] && tailscale status >/dev/null 2>&1; then
    ok "Connected as $( { tailscale ip -4 2>/dev/null || true; } | head -1)"
  else
    info "To connect it, run: sudo tailscale up   (then open the link it prints)"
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
  "$PF_DIR/venv/bin/python" -c 'import uiautomator2' 2>/dev/null && ok "Python automation env works" || warn "Python env problem: $PF_DIR/venv"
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
    local ts_ip; ts_ip=$( { tailscale ip -4 2>/dev/null || true; } | head -1)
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
  step_packages
  step_source
  step_adb
  step_power
  step_pf_dir
  step_commands
  step_maestro
  step_dashboard
  step_tailscale
  step_check
  summary
}

main "$@"
