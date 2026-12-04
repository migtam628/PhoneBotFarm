# shellcheck shell=bash
# Shared settings and helpers for the pf-* commands. Sourced, not run.

PF_CONF=${PF_CONF:-/etc/phonebotfarm.conf}
if [ -r "$PF_CONF" ]; then
  # shellcheck disable=SC1090
  . "$PF_CONF"
fi

PF_DIR=${PF_DIR:-$HOME/pf}
PF_EXPECTED=${PF_EXPECTED:-10}
PF_TEMP_WARN=${PF_TEMP_WARN:-40}
PF_TEMP_UNPLUG=${PF_TEMP_UNPLUG:-45}
PHONES_CSV=${PHONES_CSV:-$PF_DIR/phones.csv}

# Always use Google's adb from /opt/platform-tools when it's there (guide 6.3).
if [ -z "${ADB:-}" ]; then
  if [ -x /opt/platform-tools/adb ]; then ADB=/opt/platform-tools/adb; else ADB=adb; fi
fi

pf_die() { echo "error: $*" >&2; exit 1; }

pf_need_adb() {
  command -v "$ADB" >/dev/null 2>&1 || pf_die "adb not found. Run the PhoneBotFarm installer first."
  "$ADB" start-server >/dev/null 2>&1 || true
}

# "serial state" for every phone adb can see, in any state.
pf_all() {
  "$ADB" devices 2>/dev/null | awk '
    NR == 1 || NF < 2 || $1 ~ /^\*/ { next }
    { st = $2; if (st == "no") st = "no-permissions"; print $1, st }'
}

# Serials of phones that are connected and authorized.
pf_ready() { pf_all | awk '$2 == "device" { print $1 }'; }

# Label for a serial from phones.csv, or the serial itself if it isn't mapped yet.
pf_label() {
  local l=""
  [ -r "$PHONES_CSV" ] && l=$(awk -F, -v s="$1" 'NR > 1 && $2 == s { print $1; exit }' "$PHONES_CSV")
  echo "${l:-$1}"
}

# Hub port for a serial from phones.csv, or "-".
pf_port() {
  local p=""
  [ -r "$PHONES_CSV" ] && p=$(awk -F, -v s="$1" 'NR > 1 && $2 == s { print $3; exit }' "$PHONES_CSV")
  echo "${p:--}"
}

# Run a shell command on one phone without letting adb swallow the caller's stdin.
pf_sh() { local s=$1; shift; "$ADB" -s "$s" shell "$@" </dev/null | tr -d '\r'; }

# Battery level and temperature (°C) for one phone: prints "LEVEL TEMP".
pf_battery() {
  pf_sh "$1" dumpsys battery | awk -F': ' '
    /^ *level:/ && lvl == "" { lvl = $2 }
    /^ *temperature:/ && tmp == "" { tmp = $2 / 10 }
    END { print (lvl == "" ? "?" : lvl), (tmp == "" ? "?" : tmp) }'
}

# True if number $1 >= number $2.
pf_ge() { awk -v a="$1" -v b="$2" 'BEGIN { exit !(a + 0 >= b + 0) }'; }
