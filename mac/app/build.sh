#!/bin/bash
# Builds PhoneBotFarm.app, the menu-bar app, from the Swift sources next to this file.
#
#   mac/app/build.sh OUT_DIR INSTALLER_URL
#
# Needs Apple's command-line tools (xcode-select --install). The app is built for the Mac it is built on, runs on
# macOS 12 or newer, and is ad-hoc signed (Apple silicon won't run an unsigned binary). It is meant to be built on
# the Mac that uses it, by install-mac.sh: an app built there has no download quarantine, so Gatekeeper stays out of it.
set -euo pipefail

out=${1:?usage: build.sh OUT_DIR INSTALLER_URL}
installer_url=${2:?usage: build.sh OUT_DIR INSTALLER_URL}
case "$installer_url" in https://*) ;; *) echo "The installer address must start with https://" >&2; exit 2 ;; esac
case "$installer_url" in *\|*) echo "The installer address can't contain a |" >&2; exit 2 ;; esac

here=$(cd "$(dirname "$0")" && pwd)
app="$out/PhoneBotFarm.app"
mkdir -p "$out"
rm -rf "${app:?}"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"

swiftc -O -swift-version 5 -target "$(uname -m)-apple-macos12.0" \
  -o "$app/Contents/MacOS/PhoneBotFarm" "$here/Core.swift" "$here/main.swift" -framework AppKit

sed "s|__INSTALLER_URL__|$installer_url|" "$here/Info.plist" > "$app/Contents/Info.plist"
plutil -lint "$app/Contents/Info.plist" >/dev/null

codesign --force --sign - "$app" >/dev/null 2>&1
codesign --verify --strict "$app"

# The app's own checks run before anyone is given it.
"$app/Contents/MacOS/PhoneBotFarm" --self-test
echo "Built $app"
