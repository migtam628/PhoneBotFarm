#!/usr/bin/env bash
# pf-view.sh: view and control one lab phone from your Mac (guide 8.3).
# Opens the SSH tunnel to the headless host, runs scrcpy, and closes the tunnel when you're done.
#
#   ./pf-view.sh                 pick a phone from the list
#   ./pf-view.sh PF-03           by label (read from ~/pf/phones.csv on the host)
#   ./pf-view.sh R5CXA1B2C3D     by serial
#   PF_HOST=you@pf-host ./pf-view.sh PF-03
#
# The first run installs scrcpy and adb with Homebrew if they're missing.
set -euo pipefail

HOST=${PF_HOST:-pf-host}
want=${1:-}

if ! command -v scrcpy >/dev/null || ! command -v adb >/dev/null; then
  command -v brew >/dev/null || { echo "Install Homebrew first: https://brew.sh" >&2; exit 1; }
  command -v scrcpy >/dev/null || brew install scrcpy
  command -v adb >/dev/null || brew install --cask android-platform-tools
fi

# Your Mac's own adb server must be stopped so the tunnel can use port 5037.
adb kill-server >/dev/null 2>&1 || true

echo "Opening the tunnel to $HOST..."
ssh -CN -o ExitOnForwardFailure=yes -L5037:localhost:5037 -R27183:localhost:27183 "$HOST" &
TUNNEL=$!
trap 'kill $TUNNEL 2>/dev/null || true' EXIT
for _ in $(seq 1 20); do adb devices >/dev/null 2>&1 && break; sleep 0.5; done
kill -0 "$TUNNEL" 2>/dev/null || { echo "The SSH tunnel failed. Check: ssh $HOST" >&2; exit 1; }

csv=$(ssh "$HOST" 'cat ~/pf/phones.csv 2>/dev/null' || true)
label_of() { awk -F, -v s="$1" 'NR > 1 && $2 == s { print $1; exit }' <<<"$csv"; }

serial=""
if [ -n "$want" ]; then
  serial=$(awk -F, -v l="$want" 'NR > 1 && toupper($1) == toupper(l) { print $2; exit }' <<<"$csv")
  serial=${serial:-$want}
else
  serials=()   # macOS ships bash 3.2, which has no mapfile
  while read -r s; do serials+=("$s"); done < <(adb devices | awk 'NR > 1 && $2 == "device" { print $1 }')
  [ ${#serials[@]} -gt 0 ] || { echo "No phones are ready on $HOST. Run pf-status there." >&2; exit 1; }
  i=1
  for s in "${serials[@]}"; do printf '%2d) %-7s %s\n' "$i" "$(label_of "$s")" "$s"; i=$((i + 1)); done
  read -r -p "Phone number: " n
  serial=${serials[$((n - 1))]:-}
  [ -n "$serial" ] || { echo "No such number." >&2; exit 1; }
fi

echo "Mirroring ${serial}. Close the window to finish."
scrcpy -s "$serial" --turn-screen-off --stay-awake --window-title "$(label_of "$serial") $serial"
