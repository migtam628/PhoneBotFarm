#!/usr/bin/env bash
# PhoneBotFarm host installer
#
# Sets up the Ubuntu 24.04 host for the 10-phone test lab in one go
# (Phone Farm Setup Guide sections 6, 7.2, 8, 9 and 12):
#   adb from Google, USB autosuspend off, Python automation env, pf-* commands,
#   adb + health-check services, the PhoneBotFarm dashboard (port 8080),
#   Tailscale, Docker and the STF device lab.
#
# Run it on the host as your normal user (it asks for sudo when needed):
#   curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.sh | bash
# or from a clone of the repo:
#   ./install.sh
#
# It's safe to run again: finished steps are skipped and adb is updated to Google's latest.
# Run ./install.sh --help for options.

set -Eeuo pipefail

REPO_URL="https://github.com/migtam628/PhoneBotFarm.git"
BRANCH="${PBF_BRANCH:-main}"
INSTALL_DIR="/opt/phonebotfarm"
PT_URL="https://dl.google.com/android/repository/platform-tools-latest-linux.zip"
# Maestro (UI tests). Pinned and checked: update all three together.
MAESTRO_VERSION=2.13.0
MAESTRO_URL="https://github.com/mobile-dev-inc/Maestro/releases/download/cli-$MAESTRO_VERSION/maestro.zip"
MAESTRO_SHA256=ccc536679ed35e3a84b7e9e5c364f2371204c291fb331fec8c00e3e496dda5ff
# scrcpy server (live screens): the jar the dashboard pushes to each phone. Pinned and checked: update all
# three installers together, and VERSION and JAR_SHA256 in dashboard/server/app/services/scrcpy_proto.py.
SCRCPY_VERSION=5.0.1
SCRCPY_URL="https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-server-v5.0.1"
SCRCPY_SHA256=764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536
CONF="/etc/phonebotfarm.conf"
LOG="/tmp/phonebotfarm-install.log"

DO_UPGRADE=1 DO_TAILSCALE=1 DO_STF=1 DO_DASHBOARD=1 DO_MAESTRO=1 DO_KIOSK=0 ASSUME_YES=0 DRY_RUN=0 REBOOT=ask
DASH_PORT=8080 DASH_PORT_GIVEN=0 DASH_PASSWORD=${PF_DASHBOARD_PASSWORD:-} DASH_GENERATED="" STATE_DIR=/var/lib/phonebotfarm
DASH_UNIT=/etc/systemd/system/pf-dashboard.service
# --kiosk: where the monitor's pieces live
GDM_CONF=/etc/gdm3/custom.conf
DCONF_PROFILE=/etc/dconf/profile/user
DCONF_DEFAULTS=/etc/dconf/db/local.d/50-phonebotfarm-kiosk
KIOSK_BIN=/usr/local/bin/pf-kiosk
KIOSK_KEY=$STATE_DIR/kiosk.key  # the monitor's own sign-in; the dashboard does not offer it when this file is missing
PF_USER="" STF_IP="" NEW_HOSTNAME="" ALERT_URL_ARG="" EXPECTED=10
TS_AUTHKEY=${TS_AUTHKEY:-}
STEP=0 TOTAL=13 NEED_REBOOT=0 NEED_RELOGIN=0 KIOSK_ON=0
WARNINGS=()

usage() {
  cat <<'EOF'
PhoneBotFarm host installer

Usage: install.sh [options]

  --user NAME          user who runs the lab (default: you, or the user who ran sudo)
  --phones N           number of phones in the lab (default 10)
  --stf-ip IP          address the STF dashboard is opened on (default: this host's LAN IP)
  --alert-url URL      webhook for health alerts (n8n, a Telegram relay, ...)
  --tailscale-authkey K  join Tailscale without the browser login (or set TS_AUTHKEY)
  --hostname NAME      rename this host (the guide uses pf-host)
  --no-stf             skip Docker and the STF device lab
  --no-dashboard       skip the PhoneBotFarm dashboard
  --no-maestro         skip Java and Maestro (UI test runs)
  --dashboard-port N   port for the dashboard (default 8080; a re-run keeps the port it already uses)
  --dashboard-password PW  set the dashboard password without asking (or set PF_DASHBOARD_PASSWORD)
  --kiosk              this host has its own monitor: log in by itself and show the dashboard full screen
                       (needs Ubuntu Desktop; keeps the screen from blanking, locking or sleeping)
  --no-tailscale       skip Tailscale
  --no-upgrade         skip "apt upgrade" (still installs what's needed)
  --reboot / --no-reboot  reboot at the end without asking / don't reboot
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
SUDO=()
run()      { if [ "$DRY_RUN" = 1 ]; then printf '      %s+ %s%s\n' "$D" "$*" "$N"; else "$@"; fi; }
root()     { run "${SUDO[@]}" "$@"; }
as_user()  { if [ "$(id -un)" = "$PF_USER" ]; then run "$@"; else run sudo -u "$PF_USER" -H "$@"; fi; }
# quiet CMD...: run a noisy command with its output going to the log only; show the tail if it fails.
quiet() {
  if [ "$DRY_RUN" = 1 ]; then printf '      %s+ %s%s\n' "$D" "$*" "$N"; return; fi
  local rc=0
  "$@" >>"$LOG.detail" 2>&1 || rc=$?
  if [ "$rc" != 0 ]; then tail -n 25 "$LOG.detail" >&2; return "$rc"; fi
}
apt_get()  { quiet "${SUDO[@]}" env DEBIAN_FRONTEND=noninteractive apt-get -y -q -o Dpkg::Options::=--force-confold "$@"; }
have()     { command -v "$1" >/dev/null 2>&1; }
has_tty()  { { : </dev/tty; } 2>/dev/null; }

# write_file PATH MODE OWNER  (content on stdin)
write_file() {
  local path=$1 mode=$2 owner=$3
  if [ "$DRY_RUN" = 1 ]; then printf '      %s+ write %s%s\n' "$D" "$path" "$N"; cat >/dev/null; return; fi
  "${SUDO[@]}" mkdir -p "$(dirname "$path")"
  "${SUDO[@]}" tee "$path" >/dev/null
  "${SUDO[@]}" chmod "$mode" "$path"
  "${SUDO[@]}" chown "$owner" "$path"
}

# ask "question" default(y|n): returns 0 for yes. Without a terminal, the default wins.
ask() {
  local q=$1 def=$2 ans
  [ "$ASSUME_YES" = 1 ] && return 0
  if ! has_tty; then [ "$def" = y ]; return; fi
  if [ "$def" = y ]; then q="$q [Y/n] "; else q="$q [y/N] "; fi
  read -r -p "$q" ans </dev/tty || ans=""
  ans=${ans:-$def}
  case "$ans" in y|Y|yes|YES) return 0 ;; *) return 1 ;; esac
}

# Path of a file shipped with the installer (from the clone we run from, or $INSTALL_DIR).
src() { if [ -e "$SRC_DIR/$1" ]; then echo "$SRC_DIR/$1"; else echo /dev/null; fi; }
SRC_DIR=$INSTALL_DIR

# Note: functions used inside $(...) must never fail, or the error trap fires.
lan_ip() {
  have ip || return 0
  { ip -4 route get 1.1.1.1 2>/dev/null || true; } | awk '{ for (i = 1; i < NF; i++) if ($i == "src") { print $(i + 1); exit } }'
}

# ------------------------------------------------------------------ steps
# The port the installed dashboard service already listens on (nothing when there is none).
unit_port() {
  [ -r "$DASH_UNIT" ] || return 0
  sed -n 's|^ExecStart=.* --port \([0-9]\{1,5\}\)\([^0-9].*\)\{0,1\}$|\1|p' "$DASH_UNIT" | head -n 1
}

parse_args() {
  while [ $# -gt 0 ]; do
    case "$1" in
      --user) PF_USER=$2; shift 2 ;;
      --phones) EXPECTED=$2; shift 2 ;;
      --stf-ip) STF_IP=$2; shift 2 ;;
      --alert-url) ALERT_URL_ARG=$2; shift 2 ;;
      --tailscale-authkey) TS_AUTHKEY=$2; shift 2 ;;
      --hostname) NEW_HOSTNAME=$2; shift 2 ;;
      --no-stf) DO_STF=0; shift ;;
      --no-dashboard) DO_DASHBOARD=0; shift ;;
      --no-maestro) DO_MAESTRO=0; shift ;;
      --dashboard-port) DASH_PORT=$2; DASH_PORT_GIVEN=1; shift 2 ;;
      --dashboard-password) DASH_PASSWORD=$2; shift 2 ;;
      --kiosk) DO_KIOSK=1; shift ;;
      --no-tailscale) DO_TAILSCALE=0; shift ;;
      --no-upgrade) DO_UPGRADE=0; shift ;;
      --reboot) REBOOT=yes; shift ;;
      --no-reboot) REBOOT=no; shift ;;
      -y|--yes) ASSUME_YES=1; shift ;;
      --dry-run) DRY_RUN=1; shift ;;
      -h|--help) usage; exit 0 ;;
      *) usage >&2; die "Unknown option: $1" ;;
    esac
  done
  # A re-run keeps the port the dashboard already uses, unless --dashboard-port says otherwise.
  if [ "$DASH_PORT_GIVEN" = 0 ]; then kept=$(unit_port); [ -z "$kept" ] || DASH_PORT=$kept; fi
  [[ "$EXPECTED" =~ ^[0-9]+$ ]] || die "--phones needs a number."
  [[ "$DASH_PORT" =~ ^[0-9]+$ ]] && [ "$DASH_PORT" -ge 1 ] && [ "$DASH_PORT" -le 65535 ] || die "--dashboard-port needs a port number."
  [ -z "$DASH_PASSWORD" ] || [ ${#DASH_PASSWORD} -ge 8 ] || die "The dashboard password needs at least 8 characters."
}

preflight() {
  printf '%sPhoneBotFarm host installer%s\n' "$B" "$N"

  [ -r /etc/os-release ] && . /etc/os-release
  have apt-get || die "This installer needs Ubuntu (apt-get not found)."
  if [ "${ID:-}" != ubuntu ]; then warn "This isn't Ubuntu (${PRETTY_NAME:-unknown}). Continuing, but only Ubuntu 24.04 is tested."
  elif [ "${VERSION_ID:-}" != 24.04 ]; then warn "Tested on Ubuntu 24.04; this is ${PRETTY_NAME:-Ubuntu}."; fi

  ARCH=$(uname -m)

  if [ "$(id -u)" = 0 ]; then
    SUDO=()
    PF_USER=${PF_USER:-${SUDO_USER:-}}
    [ -n "$PF_USER" ] && [ "$PF_USER" != root ] ||
      die "Run this as your normal user (it uses sudo when it needs to), or pass --user NAME."
  else
    have sudo || die "sudo is needed."
    SUDO=(sudo)
    PF_USER=${PF_USER:-$(id -un)}
    if [ "$DRY_RUN" != 1 ]; then
      info "Asking for your password once for sudo..."
      sudo -v || die "sudo failed."
      # Keep sudo alive while we run.
      ( while kill -0 $$ 2>/dev/null; do sudo -n true 2>/dev/null; sleep 50; done ) &
    fi
  fi
  getent passwd "$PF_USER" >/dev/null || die "User $PF_USER doesn't exist."
  PF_HOME=$(getent passwd "$PF_USER" | cut -d: -f6)
  PF_DIR="$PF_HOME/pf"
  HAS_SYSTEMD=0; [ -d /run/systemd/system ] && HAS_SYSTEMD=1

  info "Lab user:  $PF_USER ($PF_DIR)"
  info "Phones:    $EXPECTED"
  info "Host:      $(hostname) · ${PRETTY_NAME:-Linux} · $ARCH"
  info "Includes:  adb, USB fixes, Python env, pf-* commands, health checks$([ "$DO_DASHBOARD" = 1 ] && echo ", dashboard on port $DASH_PORT")$([ "$DO_MAESTRO" = 1 ] && echo ", Maestro")$([ "$DO_TAILSCALE" = 1 ] && echo ', Tailscale')$([ "$DO_STF" = 1 ] && echo ', Docker + STF')$([ "$DO_KIOSK" = 1 ] && echo ', full-screen dashboard on this monitor')"
  [ "$DRY_RUN" = 1 ] && info "Dry run: nothing will be changed."
  ask "Continue?" y || { echo "Cancelled."; exit 0; }
}

step_packages() {
  step "Ubuntu packages"
  apt_get update
  if [ "$DO_UPGRADE" = 1 ]; then apt_get upgrade; ok "System updated"; else info "Skipping apt upgrade (--no-upgrade)"; fi
  apt_get install curl unzip git usbutils python3-venv ca-certificates android-sdk-platform-tools-common
  ok "Base packages installed (curl, unzip, git, usbutils, python3-venv, Android udev rules)"
  if [ -n "$NEW_HOSTNAME" ] && [ "$NEW_HOSTNAME" != "$(hostname)" ]; then
    root hostnamectl set-hostname "$NEW_HOSTNAME"; ok "Hostname set to $NEW_HOSTNAME"
  fi
}

step_source() {
  step "PhoneBotFarm tools"
  local here=""
  if [ -n "${BASH_SOURCE[0]:-}" ] && [ -f "${BASH_SOURCE[0]}" ]; then here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd); fi
  if [ -n "$here" ] && [ -x "$here/host/bin/pf-status" ]; then
    if [ "$here" != "$INSTALL_DIR" ]; then
      root mkdir -p "$INSTALL_DIR"
      root rm -rf "$INSTALL_DIR/host" "$INSTALL_DIR/mac" "$INSTALL_DIR/dashboard/server" "$INSTALL_DIR/dashboard/web"
      root cp -a "$here/host" "$here/mac" "$here/install.sh" "$INSTALL_DIR/"
      # The dashboard: the Python server and the pre-built web UI (no Node needed on the host).
      root mkdir -p "$INSTALL_DIR/dashboard/web"
      root cp -a "$here/dashboard/server" "$INSTALL_DIR/dashboard/"
      root cp -a "$here/dashboard/web/dist" "$INSTALL_DIR/dashboard/web/"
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
  if [ "$ARCH" != x86_64 ]; then
    warn "Google's Linux platform-tools are x86_64 only; using Ubuntu's adb package on $ARCH instead."
    apt_get install adb
    return
  fi
  # Stop any running adb server so the binary can be replaced cleanly.
  if [ "$HAS_SYSTEMD" = 1 ] && systemctl is-active -q adb 2>/dev/null; then root systemctl stop adb; fi
  [ -x /opt/platform-tools/adb ] && as_user /opt/platform-tools/adb kill-server >/dev/null 2>&1 || true

  local tmp; tmp=$(mktemp -d)
  run curl -fsSL -o "$tmp/pt.zip" "$PT_URL"
  root rm -rf /opt/platform-tools.new
  root unzip -q -o "$tmp/pt.zip" -d /opt/platform-tools.new
  root rm -rf /opt/platform-tools
  root mv /opt/platform-tools.new/platform-tools /opt/platform-tools
  root rm -rf /opt/platform-tools.new
  rm -rf "$tmp"
  root ln -sf /opt/platform-tools/adb /usr/local/bin/adb
  root ln -sf /opt/platform-tools/fastboot /usr/local/bin/fastboot
  write_file /etc/profile.d/phonebotfarm.sh 644 root:root <<'EOF'
# PhoneBotFarm: use Google's adb everywhere, scrcpy included (guide 6.3)
export PATH=/opt/platform-tools:$PATH
export ADB=/opt/platform-tools/adb
EOF
  root usermod -aG plugdev "$PF_USER"
  NEED_RELOGIN=1
  if [ "$DRY_RUN" = 1 ]; then ok "adb would be installed in /opt/platform-tools"
  else ok "adb $(/opt/platform-tools/adb version | awk '/^Version/ { print $2 }') in /opt/platform-tools, linked in /usr/local/bin"; fi
  info "Only this adb is used. Two different adb versions knock every phone offline."
}

step_usb() {
  step "USB autosuspend off"
  local param=/sys/module/usbcore/parameters/autosuspend
  if [ -f /etc/default/grub ] && have update-grub; then
    if grep -q 'usbcore.autosuspend=-1' /etc/default/grub; then
      ok "Already off at boot (kernel option is set)"
    else
      root sed -i 's/GRUB_CMDLINE_LINUX_DEFAULT="/&usbcore.autosuspend=-1 /' /etc/default/grub
      if [ "$DRY_RUN" = 1 ] || grep -q 'usbcore.autosuspend=-1' /etc/default/grub; then
        quiet "${SUDO[@]}" update-grub
        NEED_REBOOT=1
        ok "Kernel option added (takes effect after the reboot)"
      else
        warn "Couldn't find GRUB_CMDLINE_LINUX_DEFAULT in /etc/default/grub. Add usbcore.autosuspend=-1 to it by hand."
      fi
    fi
  else
    warn "No GRUB on this machine. Add usbcore.autosuspend=-1 to the kernel command line yourself."
  fi
  if [ -e "$param" ]; then
    if [ "$DRY_RUN" = 1 ]; then run tee "$param"; return; fi
    echo -1 | "${SUDO[@]}" tee "$param" >/dev/null 2>&1 || true
    if [ "$(cat "$param")" = -1 ]; then ok "Off right now too, no need to wait for the reboot"
    else info "Couldn't change it while running; it turns off after the reboot"; fi
  fi
}

# sha256 of example run_all.py files shipped by older versions of this installer, unchanged.
OLD_EXAMPLES="54343d93f72740f587266cf261bab079490b5e317382147c2d29901ea85a592f"
is_old_example() {
  local h; h=$(sha256sum "$1" | cut -d' ' -f1)
  case " $OLD_EXAMPLES " in *" $h "*) return 0 ;; esac
  return 1
}

step_pf_dir() {
  step "Lab folder and Python automation"
  as_user mkdir -p "$PF_DIR/shots"
  if [ -f "$PF_DIR/phones.csv" ]; then ok "Kept your phones.csv"
  else echo "label,serial,hub_port,notes" | write_file "$PF_DIR/phones.csv" 644 "$PF_USER:"; ok "Created $PF_DIR/phones.csv (pf-map fills it in)"; fi
  if [ ! -f "$PF_DIR/run_all.py" ]; then
    write_file "$PF_DIR/run_all.py" 644 "$PF_USER:" < "$(src host/pf/run_all.py)"; ok "Added the example job $PF_DIR/run_all.py"
  elif is_old_example "$PF_DIR/run_all.py"; then
    # An unchanged copy of an older example: update it so the dashboard can run it on chosen phones.
    as_user cp -p "$PF_DIR/run_all.py" "$PF_DIR/run_all.py.old"
    write_file "$PF_DIR/run_all.py" 644 "$PF_USER:" < "$(src host/pf/run_all.py)"
    ok "Updated the example run_all.py (it now runs only on the phones you pick; old copy in run_all.py.old)"
  elif grep -q PF_SERIALS "$PF_DIR/run_all.py"; then ok "Kept your run_all.py"
  else
    ok "Kept your run_all.py"
    warn "Your run_all.py doesn't read PF_SERIALS, so the dashboard runs it on every phone. host/pf/run_all.py in the PhoneBotFarm repo shows how to pick phones."
  fi
  if [ ! -d "$PF_DIR/flows" ]; then
    write_file "$PF_DIR/flows/example_settings.yaml" 644 "$PF_USER:" < "$(src host/pf/flows/example_settings.yaml)"
    root chown "$PF_USER:" "$PF_DIR/flows"
    ok "Added an example UI test: $PF_DIR/flows/example_settings.yaml"
  fi
  if [ ! -x "$PF_DIR/venv/bin/python" ]; then as_user python3 -I -m venv "$PF_DIR/venv"; fi
  if [ "$(id -un)" = "$PF_USER" ]; then quiet "$PF_DIR/venv/bin/pip" install -U pip uiautomator2 adbutils
  else quiet sudo -u "$PF_USER" -H "$PF_DIR/venv/bin/pip" install -U pip uiautomator2 adbutils; fi
  ok "Python env $PF_DIR/venv with uiautomator2 and adbutils"
}

step_commands() {
  step "pf-* commands, settings and services"
  local f
  for f in "$SRC_DIR"/host/bin/pf-*; do f=$(basename "$f"); root ln -sf "$INSTALL_DIR/host/bin/$f" "/usr/local/bin/$f"; done
  ok "Commands: pf-status, pf-map, pf-configure, pf-health, pf-run, pf-reboot-all, pf-dashboard-passwd"

  if [ -f "$CONF" ]; then
    ok "Kept your settings in $CONF"
  else
    write_file "$CONF" 644 root:root <<EOF
# PhoneBotFarm settings, read by the pf-* commands.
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
  if [ -n "$ALERT_URL_ARG" ]; then
    root sed -i "s|^ALERT_URL=.*|ALERT_URL=\"$ALERT_URL_ARG\"|" "$CONF"; ok "Alert webhook set"
  fi

  if [ "$HAS_SYSTEMD" != 1 ]; then
    warn "systemd isn't running here, so the adb service and the 10-minute health check weren't set up."
    return
  fi
  write_file /etc/systemd/system/adb.service 644 root:root <<EOF
[Unit]
Description=adb server for PhoneBotFarm
After=network.target

[Service]
Type=forking
User=$PF_USER
ExecStart=/opt/platform-tools/adb start-server
ExecStop=/opt/platform-tools/adb kill-server
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF
  write_file /etc/systemd/system/pf-health.service 644 root:root <<EOF
[Unit]
Description=PhoneBotFarm health check (battery level and temperature)
After=adb.service

[Service]
Type=oneshot
User=$PF_USER
ExecStart=/usr/local/bin/pf-health
EOF
  write_file /etc/systemd/system/pf-health.timer 644 root:root <<'EOF'
[Unit]
Description=Run the PhoneBotFarm health check every 10 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=10min

[Install]
WantedBy=timers.target
EOF
  root systemctl daemon-reload
  root systemctl enable -q --now adb.service pf-health.timer
  ok "adb starts at boot; health check runs every 10 minutes (log: $PF_DIR/health.csv)"
}

# Run the dashboard's password tool as the lab user (it owns the password file).
dash_auth() {
  local py="$INSTALL_DIR/dashboard/venv/bin/python"
  # From the dashboard's own folder: python -m looks in the current folder before PYTHONPATH, and the
  # installer may be started from a folder that has an app.py of its own.
  (
    cd "$INSTALL_DIR/dashboard/server" || exit 1
    if [ "$(id -un)" = "$PF_USER" ]; then env PF_STATE_DIR="$STATE_DIR" PYTHONPATH="$INSTALL_DIR/dashboard/server" "$py" -m app.auth "$@"
    else sudo -u "$PF_USER" -H env PF_STATE_DIR="$STATE_DIR" PYTHONPATH="$INSTALL_DIR/dashboard/server" "$py" -m app.auth "$@"; fi
  )
}

step_dashboard() {
  step "PhoneBotFarm dashboard (control the lab from a browser)"
  if [ "$DO_DASHBOARD" != 1 ]; then info "Skipped (--no-dashboard)"; return; fi
  local app="$INSTALL_DIR/dashboard" venv="$INSTALL_DIR/dashboard/venv" pw="" pw2="" sc
  [ -f "$app/server/requirements.txt" ] || [ "$DRY_RUN" = 1 ] || die "The dashboard files are missing from $app."
  [ -x "$venv/bin/python" ] || root python3 -I -m venv "$venv"
  quiet "${SUDO[@]}" "$venv/bin/pip" install -q -U pip
  quiet "${SUDO[@]}" "$venv/bin/pip" install -q -r "$app/server/requirements.txt"
  ok "Python packages for the dashboard in $venv"

  # Private state (password hash, sessions, job logs) belongs to the lab user only.
  root mkdir -p "$STATE_DIR"
  root chown "$PF_USER:" "$STATE_DIR"
  root chmod 700 "$STATE_DIR"
  # The Settings page saves lab settings, so the lab user may edit the conf.
  # (The pf-* commands read it as plain data and never run it.)
  root chown "root:$(id -gn "$PF_USER")" "$CONF"
  root chmod 664 "$CONF"
  ok "Private data in $STATE_DIR; the Settings page can edit $CONF"

  # Only these two commands may run as root from the dashboard, without a password.
  sc=$(command -v systemctl || echo /usr/bin/systemctl)
  if [ "$DRY_RUN" = 1 ]; then run write /etc/sudoers.d/phonebotfarm-dashboard
  else
    printf '# PhoneBotFarm dashboard: restart adb and reboot the host from the Host page.\n%s ALL=(root) NOPASSWD: %s restart adb, %s reboot\n' "$PF_USER" "$sc" "$sc" > "/tmp/pf-sudoers.$$"
    if "${SUDO[@]}" visudo -cqf "/tmp/pf-sudoers.$$"; then
      write_file /etc/sudoers.d/phonebotfarm-dashboard 440 root:root < "/tmp/pf-sudoers.$$"
      ok "The dashboard may restart adb and reboot the host (nothing else as root)"
    else
      warn "Couldn't add the sudo rule, so Restart adb and Reboot host won't work from the dashboard."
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
      pw=$(python3 -I -c 'import secrets; print(secrets.token_urlsafe(12))')
      DASH_GENERATED=$pw
    fi
    printf '%s\n' "$pw" | dash_auth set-password >/dev/null
    ok "Dashboard password set${DASH_GENERATED:+ (a random one, shown at the end)}"
  fi

  DASH_URL="http://$(lan_ip):$DASH_PORT"
  if [ "$HAS_SYSTEMD" != 1 ]; then
    warn "systemd isn't running here, so the dashboard won't start by itself. Start it with: cd $app/server && PF_STATE_DIR=$STATE_DIR $venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $DASH_PORT"
    return
  fi
  write_file /etc/systemd/system/pf-dashboard.service 644 root:root <<UNIT
[Unit]
Description=PhoneBotFarm dashboard (web control panel)
After=network-online.target adb.service
Wants=network-online.target

[Service]
User=$PF_USER
WorkingDirectory=$app/server
Environment=PF_CONF=$CONF
Environment=PF_STATE_DIR=$STATE_DIR
Environment=PATH=/usr/local/bin:/usr/bin:/bin
ExecStart=$venv/bin/uvicorn app.main:app --host 0.0.0.0 --port $DASH_PORT --no-server-header --log-level warning
Restart=on-failure
RestartSec=3
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
UNIT
  root systemctl daemon-reload
  root systemctl enable -q pf-dashboard.service
  root systemctl restart pf-dashboard.service
  ok "Dashboard running on port $DASH_PORT; it starts at boot"
  info "Open it on your LAN or over Tailscale only. Never port-forward it."
}

java_major() {
  # 17 for "17.0.12", 1.8 style versions give 8; 0 when there's no java.
  local v; v=$( { java -version 2>&1 || true; } | awk -F'"' '/version/ { print $2; exit }')
  v=${v#1.}; v=${v%%.*}; v=${v%%[!0-9]*}
  echo "${v:-0}"
}

step_maestro() {
  step "Maestro (UI test runs on the phones)"
  if [ "$DO_MAESTRO" != 1 ]; then info "Skipped (--no-maestro)"; return; fi
  if have java && [ "$(java_major)" -ge 17 ]; then
    ok "Java $(java_major) already installed"
  else
    apt_get install openjdk-17-jre-headless
    ok "Java 17 installed (Maestro needs 17 or newer)"
  fi
  if [ "$( { cat /opt/maestro/VERSION 2>/dev/null || true; } )" = "$MAESTRO_VERSION" ]; then
    ok "Maestro $MAESTRO_VERSION already installed"
  else
    local tmp; tmp=$(mktemp -d)
    run curl -fsSL -o "$tmp/maestro.zip" "$MAESTRO_URL"
    if [ "$DRY_RUN" != 1 ] && ! echo "$MAESTRO_SHA256  $tmp/maestro.zip" | sha256sum -c --quiet - >/dev/null 2>&1; then
      rm -rf "$tmp"
      warn "The Maestro download didn't match its checksum, so it wasn't installed. Run the installer again later."
      return
    fi
    root rm -rf /opt/maestro.new
    root unzip -q -o "$tmp/maestro.zip" -d /opt/maestro.new
    root rm -rf /opt/maestro
    root mv /opt/maestro.new/maestro /opt/maestro
    root rm -rf /opt/maestro.new
    rm -rf "$tmp"
    echo "$MAESTRO_VERSION" | write_file /opt/maestro/VERSION 644 root:root
    ok "Maestro $MAESTRO_VERSION in /opt/maestro"
  fi
  root ln -sf /opt/maestro/bin/maestro /usr/local/bin/maestro
  info "Put your test flows in $PF_DIR/flows, or upload them on the dashboard's Tests page."
}

step_scrcpy() {
  step "Live screens (the scrcpy server the dashboard sends to each phone)"
  if [ "$DO_DASHBOARD" != 1 ]; then info "Skipped (--no-dashboard)"; return; fi
  local jar="$STATE_DIR/scrcpy-server-$SCRCPY_VERSION.jar" tmp
  if [ "$DRY_RUN" != 1 ] && echo "$SCRCPY_SHA256  $jar" | "${SUDO[@]}" sha256sum -c --quiet - >/dev/null 2>&1; then
    ok "scrcpy server $SCRCPY_VERSION already in place"
    return
  fi
  tmp=$(mktemp -d)
  run curl -fsSL -o "$tmp/scrcpy-server.jar" "$SCRCPY_URL"
  if [ "$DRY_RUN" != 1 ] && ! echo "$SCRCPY_SHA256  $tmp/scrcpy-server.jar" | sha256sum -c --quiet - >/dev/null 2>&1; then
    rm -rf "$tmp"
    die "The scrcpy server download didn't match its checksum, so it wasn't installed. Run the installer again; if it keeps failing, the pinned file has changed upstream."
  fi
  root install -m 644 -o "$PF_USER" "$tmp/scrcpy-server.jar" "$jar.new"
  root mv -f "$jar.new" "$jar"
  rm -rf "$tmp"
  ok "scrcpy server $SCRCPY_VERSION in $STATE_DIR"
}

step_tailscale() {
  step "Tailscale (remote access without opening ports)"
  if [ "$DO_TAILSCALE" != 1 ]; then info "Skipped (--no-tailscale)"; return; fi
  if have tailscale; then ok "Already installed"
  elif [ "$DRY_RUN" = 1 ]; then run "curl -fsSL https://tailscale.com/install.sh | sh"
  else quiet bash -o pipefail -c "curl -fsSL https://tailscale.com/install.sh | ${SUDO[*]} sh"; ok "Installed"; fi
  if [ -n "$TS_AUTHKEY" ]; then
    root tailscale up --authkey "$TS_AUTHKEY"; ok "Joined your tailnet"
  elif [ "$DRY_RUN" != 1 ] && tailscale status >/dev/null 2>&1; then
    ok "Connected as $( { tailscale ip -4 2>/dev/null || true; } | head -1)"
  else
    info "To connect it, run: sudo tailscale up   (then open the link it prints)"
  fi
  tailscale_https
}

# Live video is fastest on an https page (plain http works, with a little more delay). Tailscale Serve gives the dashboard one (https://<this host>.<your
# tailnet>.ts.net, reachable by your tailnet only). If the tailnet hasn't turned HTTPS on yet the command can wait
# for that, so it gets half a minute and a failure is a warning, not an error.
tailscale_https() {
  [ "$DO_DASHBOARD" = 1 ] || return 0
  local url
  if [ "$DRY_RUN" = 1 ]; then run tailscale serve --bg "$DASH_PORT"
  elif tailscale status >/dev/null 2>&1; then
    if quiet "${SUDO[@]}" timeout 30 tailscale serve --bg "$DASH_PORT"; then
      url=$( { "${SUDO[@]}" tailscale serve status 2>/dev/null || true; } | awk '/^https:\/\// { print $1; exit }')
      ok "https address for live video: ${url:-see: sudo tailscale serve status}"
    else
      warn "Tailscale couldn't set up the https address yet. Turn on HTTPS certificates (see below), then run: sudo tailscale serve --bg $DASH_PORT"
    fi
  else
    info "Once Tailscale is connected, run: sudo tailscale serve --bg $DASH_PORT   (the https address, for the fastest live video)"
  fi
  info "One time, in your Tailscale admin console (https://login.tailscale.com/admin/dns): turn on HTTPS Certificates."
  info "Without https live video still works, with a little more delay. pf-view gives full speed from a computer next to the farm."
}

step_stf() {
  step "Docker and STF (optional device lab web UI)"
  if [ "$DO_STF" != 1 ]; then info "Skipped (--no-stf)"; return; fi
  if have docker; then ok "Docker already installed"
  elif [ "$DRY_RUN" = 1 ]; then run "curl -fsSL https://get.docker.com | sh"
  else quiet bash -o pipefail -c "curl -fsSL https://get.docker.com | ${SUDO[*]} sh"; ok "Docker installed"; fi
  if [ "$DRY_RUN" != 1 ] && ! docker compose version >/dev/null 2>&1; then
    apt_get install docker-compose-plugin || apt_get install docker-compose-v2
  fi
  root usermod -aG docker "$PF_USER"; NEED_RELOGIN=1

  local ip=${STF_IP:-$(lan_ip)} dir="$PF_HOME/stf"
  [ -n "$ip" ] || { ip=127.0.0.1; warn "Couldn't find this host's LAN IP. Re-run with --stf-ip IP."; }
  if [ -f "$dir/docker-compose.yml" ] && [ -z "$STF_IP" ]; then
    ok "Kept your $dir/docker-compose.yml"
    ip=$(awk '/--public-ip/ { print $NF }' "$dir/docker-compose.yml")
  else
    sed "s/__PUBLIC_IP__/$ip/g" "$(src host/stf/docker-compose.yml)" | write_file "$dir/docker-compose.yml" 644 "$PF_USER:"
    ok "Wrote $dir/docker-compose.yml for $ip"
  fi
  if [ "$DRY_RUN" = 1 ]; then run docker compose up -d; STF_URL="http://$ip:7100"; return; fi
  if ! "${SUDO[@]}" docker info >/dev/null 2>&1; then
    warn "Docker isn't running, so STF wasn't started. Start Docker, then: cd $dir && docker compose up -d"
    return
  fi
  info "Starting STF (the first download is about 1 GB, give it a few minutes)..."
  if (cd "$dir" && "${SUDO[@]}" docker compose up -d --quiet-pull >/dev/null 2>&1); then
    STF_URL="http://$ip:7100"; ok "STF running: $STF_URL (sign in with any name and email)"
  else
    warn "STF didn't start. See: cd $dir && sudo docker compose logs stf"
  fi
  info "Keep port 7100 on your LAN or Tailscale only. Never port-forward it."
}

# ---- --kiosk: this host's own monitor shows the dashboard full screen -------------------------------------------
# GDM's config with automatic login for user $1. The two settings go right under [daemon] (replacing any already set
# there) and every other line stays as it was, so running it on its own output changes nothing. Old file on stdin.
gdm_conf_with_autologin() {
  awk -v user="$1" '
    /^[[:space:]]*\[/ {
      in_daemon = ($0 ~ /^[[:space:]]*\[daemon\][[:space:]]*$/)
      print
      if (in_daemon && !done) { print "AutomaticLoginEnable=true"; print "AutomaticLogin=" user; done = 1 }
      next
    }
    in_daemon && /^[[:space:]]*AutomaticLogin(Enable)?[[:space:]]*=/ { next }
    { print }
    END { if (!done) { if (NR > 0) print ""; print "[daemon]"; print "AutomaticLoginEnable=true"; print "AutomaticLogin=" user } }
  '
}

# dconf's profile for users with the "local" database (where kiosk_dconf_defaults goes) added once. Old file on stdin.
dconf_profile_with_local() {
  awk '
    { print }
    /^user-db:/ { user = 1 }
    /^system-db:local[[:space:]]*$/ { local_db = 1 }
    END { if (!local_db) { if (!user) print "user-db:user"; print "system-db:local" } }
  '
}

# System-wide GNOME defaults for a screen that is always on: no blanking, locking, dimming or suspending, and no pop-ups
# over the dashboard. The lab user can still change them.
kiosk_dconf_defaults() {
  cat <<'DEFAULTS'
[org/gnome/desktop/session]
idle-delay=uint32 0

[org/gnome/desktop/screensaver]
lock-enabled=false
idle-activation-enabled=false

[org/gnome/settings-daemon/plugins/power]
sleep-inactive-ac-type='nothing'
sleep-inactive-battery-type='nothing'
idle-dim=false

[org/gnome/desktop/notifications]
show-banners=false
DEFAULTS
}

# The program the monitor's login runs: wait for the dashboard (it starts at boot and the login can be quicker), sign the
# monitor in with its key, then open its Screen page full screen. It's localhost, not the host's name: only localhost counts as a secure page, which
# the browser's fast video decoder needs. A window that fills the screen turns on the full-screen layout by itself, but
# only on the Screen page (/screen), so that is the page it opens, not the dashboard's front page.
kiosk_launcher() {
  sed "s|__PORT__|$1|g; s|__KEY__|$2|g" <<'LAUNCHER'
#!/bin/bash
# Opens the PhoneBotFarm dashboard full screen on this computer's monitor (written by install.sh --kiosk).
port=__PORT__
key_file=__KEY__
base="http://localhost:$port"
url="$base/screen"
tries=${PF_KIOSK_TRIES:-90} nap=${PF_KIOSK_NAP:-2}
until (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; do
  tries=$((tries - 1))
  if [ "$tries" -le 0 ]; then echo "pf-kiosk: the dashboard isn't answering on port $port; opening the browser anyway" >&2; break; fi
  sleep "$nap"
done
# Sign the monitor in: trade the key for a ticket that works once, and open the page that turns it into a session. The
# key goes in the request body only (a command line can be read by every user of this computer), and only characters
# that are safe in it are kept. When anything fails the sign-in page shows instead, where someone can type the password.
if [ -s "$key_file" ]; then
  key=$(tr -cd 'A-Za-z0-9_-' < "$key_file")
  reply=$(printf '{"key":"%s"}' "$key" | curl -fsS --max-time 10 -H 'Content-Type: application/json' --data-binary @- "http://127.0.0.1:$port/api/kiosk/ticket" 2>/dev/null) || reply=""
  ticket=$(printf '%s' "$reply" | sed -n 's/.*"ticket" *: *"\([A-Za-z0-9_-][A-Za-z0-9_-]*\)".*/\1/p')
  if [ -n "$ticket" ]; then
    url="$base/api/kiosk/enter?ticket=$ticket"
  else
    echo "pf-kiosk: couldn't sign the monitor in with $key_file (is curl installed, and is the dashboard on port $port?); the sign-in page will show" >&2
  fi
fi
for browser in firefox chromium chromium-browser google-chrome-stable google-chrome; do
  command -v "$browser" >/dev/null 2>&1 || continue
  case $browser in
    firefox) exec "$browser" --kiosk "$url" ;;
    *) exec "$browser" --kiosk --noerrdialogs --disable-infobars "$url" ;;
  esac
done
echo "pf-kiosk: no browser found (install Firefox)" >&2
exit 1
LAUNCHER
}

# A new key for the monitor's sign-in: 32 random bytes in characters that are safe in a web request and a file name.
kiosk_new_key() {
  head -c 32 /dev/urandom | base64 | tr '+/' '-_' | tr -d '=\n'
  echo
}

# The entry that starts the launcher when the lab user logs in.
kiosk_autostart_entry() {
  cat <<ENTRY
[Desktop Entry]
Type=Application
Name=PhoneBotFarm dashboard
Comment=Shows the lab dashboard full screen on this monitor
Exec=$KIOSK_BIN
Terminal=false
X-GNOME-Autostart-enabled=true
ENTRY
}

step_kiosk() {
  step "Monitor on this host (full-screen dashboard at login)"
  if [ "$DO_KIOSK" != 1 ]; then info "Skipped (add --kiosk if this host has its own monitor)"; return; fi
  if [ "$DO_DASHBOARD" != 1 ]; then info "Skipped (--no-dashboard: there is no dashboard to show)"; return; fi
  if [ ! -e "$GDM_CONF" ]; then
    warn "--kiosk needs Ubuntu Desktop, and this host has none ($GDM_CONF is missing), so the monitor wasn't set up. Install Ubuntu Desktop, then run the installer again with --kiosk."
    return
  fi
  have dconf || apt_get install dconf-cli
  # Read first, write after: the new file is made from the old one, and writing starts by emptying it.
  local gdm profile
  gdm=$(gdm_conf_with_autologin "$PF_USER" < "$GDM_CONF")
  profile=$( { cat "$DCONF_PROFILE" 2>/dev/null || true; } | dconf_profile_with_local)
  [ -e "$GDM_CONF.phonebotfarm-orig" ] || root cp -p "$GDM_CONF" "$GDM_CONF.phonebotfarm-orig"
  printf '%s\n' "$gdm" | write_file "$GDM_CONF" 644 root:root
  ok "$PF_USER logs in by itself (your original is $GDM_CONF.phonebotfarm-orig)"
  printf '%s\n' "$profile" | write_file "$DCONF_PROFILE" 644 root:root
  kiosk_dconf_defaults | write_file "$DCONF_DEFAULTS" 644 root:root
  root dconf update
  ok "The screen won't blank, lock or sleep"
  # The monitor's own sign-in. The key is only for $PF_USER (who runs the dashboard and the browser), and the file is
  # private from the moment it exists: umask 077 makes it so before write_file sets its mode and owner. Kept as it is when
  # the installer runs again, so a monitor that works keeps working.
  if ! root test -s "$KIOSK_KEY"; then
    (umask 077; kiosk_new_key | write_file "$KIOSK_KEY" 600 "$PF_USER:")
  fi
  ok "The monitor signs itself in with a key only $PF_USER can read ($KIOSK_KEY)"
  kiosk_launcher "$DASH_PORT" "$KIOSK_KEY" | write_file "$KIOSK_BIN" 755 root:root
  as_user mkdir -p "$PF_HOME/.config/autostart"
  kiosk_autostart_entry | write_file "$PF_HOME/.config/autostart/phonebotfarm-kiosk.desktop" 644 "$PF_USER:"
  ok "The dashboard opens full screen on localhost:$DASH_PORT when $PF_USER logs in"
  NEED_REBOOT=1 KIOSK_ON=1
  info "Takes effect after the reboot. To undo it: delete $PF_HOME/.config/autostart/phonebotfarm-kiosk.desktop, $KIOSK_BIN, $KIOSK_KEY (that also turns the monitor's sign-in off) and $DCONF_DEFAULTS, then run 'sudo dconf update' and put $GDM_CONF.phonebotfarm-orig back."
}

step_check() {
  step "Checking the install"
  [ "$DRY_RUN" = 1 ] && { info "Skipped in a dry run"; return; }
  local adbv param=/sys/module/usbcore/parameters/autosuspend n
  adbv=$( { /usr/local/bin/adb version 2>/dev/null || true; } | awk '/^Version/ { print $2 }')
  [ -n "$adbv" ] && ok "adb $adbv" || warn "adb doesn't run"
  if [ -e "$param" ]; then
    [ "$(cat "$param")" = -1 ] && ok "USB autosuspend off" || info "USB autosuspend turns off after the reboot"
  fi
  if [ "$HAS_SYSTEMD" = 1 ]; then
    systemctl is-active -q adb && ok "adb service running" || warn "adb service isn't running: sudo systemctl status adb"
    systemctl is-active -q pf-health.timer && ok "Health check timer on" || warn "Health check timer is off"
  fi
  "$PF_DIR/venv/bin/python" -I -c 'import uiautomator2' 2>/dev/null && ok "Python automation env works" || warn "Python env problem: $PF_DIR/venv"
  if [ "$DO_DASHBOARD" = 1 ] && [ "$HAS_SYSTEMD" = 1 ]; then
    for _ in 1 2 3 4 5 6 7 8 9 10; do curl -fsS -m 2 "http://127.0.0.1:$DASH_PORT/api/session" >/dev/null 2>&1 && break; sleep 1; done
    if curl -fsS -m 2 "http://127.0.0.1:$DASH_PORT/api/session" >/dev/null 2>&1; then ok "Dashboard answers on port $DASH_PORT"
    else warn "The dashboard isn't answering. See: sudo journalctl -u pf-dashboard -n 50"; fi
  fi
  if [ "$DO_MAESTRO" = 1 ] && [ -x /usr/local/bin/maestro ]; then
    local mv
    mv=$( { as_user env MAESTRO_CLI_NO_ANALYTICS=1 MAESTRO_CLI_ANALYSIS_NOTIFICATION_DISABLED=true \
            timeout 120 /usr/local/bin/maestro --version 2>/dev/null || true; } | tail -1)
    [ -n "$mv" ] && ok "Maestro $mv runs" || warn "Maestro doesn't run. Check Java: java -version"
  fi
  n=$( { /usr/local/bin/adb devices 2>/dev/null || true; } | awk 'NR > 1 && $2 == "device"' | wc -l)
  info "Phones connected and authorized right now: $n of $EXPECTED"
}

summary() {
  printf '\n%sDone.%s ' "$B" "$N"
  [ ${#WARNINGS[@]} -eq 0 ] && echo "No problems." || { echo "${#WARNINGS[@]} thing(s) to look at:"; for w in "${WARNINGS[@]}"; do printf '   %s!%s  %s\n' "$Y" "$N" "$w"; done; }
  cat <<EOF

${B}Next steps${N}
  1. Reboot (or log out and back in) so the USB and group changes apply.
  2. On each phone, do guide section 7.1 by hand: Battery protection 80%, no
     screen lock, Developer options, USB debugging + "Disable adb authorization
     timeout", auto updates off. Plug it in and tap "Always allow".
  3. pf-map         match serials to hub ports (writes ~/pf/phones.csv)
  4. pf-configure   apply animations off, dark mode, 2-minute timeout to all
  5. pf-status      every phone should say "device"
EOF
  if [ -n "${DASH_URL:-}" ]; then
    echo "  ${B}Dashboard:${N}     $DASH_URL"
    local ts_ip; ts_ip=$( { tailscale ip -4 2>/dev/null || true; } | head -1)
    [ -n "$ts_ip" ] && echo "                 http://$ts_ip:$DASH_PORT  (over Tailscale)"
    [ -n "$DASH_GENERATED" ] && echo "  ${B}Password:${N}      $DASH_GENERATED   (change it on the Settings page or with: sudo pf-dashboard-passwd)"
  fi
  [ "$KIOSK_ON" = 1 ] && echo "  ${B}Monitor:${N}       after the reboot this host logs in by itself and shows the dashboard full screen"
  [ -n "${STF_URL:-}" ] && echo "  STF:           ${STF_URL}"
  echo "  Settings:      $CONF"
  echo "  Logs:          $LOG (summary), $LOG.detail (full command output)"
}

finish() {
  [ "$DRY_RUN" = 1 ] && return
  if [ "$NEED_REBOOT" = 1 ] || [ "$NEED_RELOGIN" = 1 ]; then
    case "$REBOOT" in
      yes) echo; echo "Rebooting in 5 seconds..."; sleep 5; root systemctl reboot ;;
      ask) if has_tty && [ "$ASSUME_YES" != 1 ] && ask "Reboot now?" y; then root systemctl reboot; fi ;;
    esac
  fi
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
  step_usb
  step_pf_dir
  step_commands
  step_maestro
  step_dashboard
  step_scrcpy
  step_tailscale
  step_stf
  step_kiosk
  step_check
  summary
  finish
}

main "$@"
