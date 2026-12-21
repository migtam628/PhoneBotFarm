#!/bin/bash
# Builds "PhoneBotFarm Desktop.app", the Tauri desktop app, on this Mac.
#
#   desktop/build-mac.sh [OUT_DIR]        (default OUT_DIR: ~/Applications)
#
# Needs Rust (https://rustup.rs) and Apple's command-line tools (xcode-select --install). The first build downloads
# and compiles Tauri, which takes several minutes; later builds are quick. The app is built for this Mac, ad-hoc
# signed, and runs on macOS 12 or newer. A build made here has no download quarantine, so Gatekeeper stays out of it.
# Set PF_INSTALLER_URL to build an app whose "Update PhoneBotFarm" runs a different installer.
set -Eeuo pipefail

here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$HOME/Applications}
[ "$(uname -s)" = Darwin ] || { echo "This script is for macOS." >&2; exit 2; }

# rust: begin
# A Rust that starts: cargo and rustc both run. The one on the PATH is used when it does, otherwise rustup's in ~/.cargo/bin.
# (A Homebrew Rust whose LLVM was removed has a cargo on the PATH, but its rustc aborts the moment it starts.)
rust_runs() { local d=${1:+$1/}; "${d}cargo" --version >/dev/null 2>&1 && "${d}rustc" -vV >/dev/null 2>&1; }
if ! rust_runs; then
  if rust_runs "$HOME/.cargo/bin"; then
    export PATH="$HOME/.cargo/bin:$PATH"
  elif command -v cargo >/dev/null 2>&1 || [ -x "$HOME/.cargo/bin/cargo" ]; then
    broken=$(command -v cargo 2>/dev/null || echo "$HOME/.cargo/bin/cargo")
    echo "The Rust at $broken doesn't start ($( { rustc -vV 2>&1 || true; } | head -n 1 ))." >&2
    echo "Reinstall it, or install Rust with rustup, then run this script again:" >&2
    echo "  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh" >&2
    exit 1
  else
    echo "Rust isn't installed. Install it with this command, then run this script again:" >&2
    echo "  curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh" >&2
    exit 1
  fi
fi
# rust: end
if ! xcode-select -p >/dev/null 2>&1; then
  echo "Apple's command-line tools aren't installed. Run: xcode-select --install, then run this script again." >&2
  exit 1
fi
case "${PF_INSTALLER_URL:-https://}" in https://*) ;; *) echo "PF_INSTALLER_URL must start with https://" >&2; exit 2 ;; esac

conf() { plutil -extract "$1" raw -o - "$here/src-tauri/tauri.conf.json"; }
name=$(conf productName); id=$(conf identifier); version=$(conf version)
exe=phonebotfarm-desktop
app="$out/$name.app"

# Build in a copy of this folder that belongs to you. When the installer put it in /opt/phonebotfarm it belongs to
# root, and the build writes files next to the sources (Tauri's generated permission schemas), so building there fails.
# The copy keeps the sources' timestamps, so a later build of unchanged sources doesn't compile them again.
target=${PF_DESKTOP_TARGET:-$HOME/Library/Caches/PhoneBotFarm-desktop-build}
work="$target/src"
mkdir -p "$out" "$target"
rm -rf "${work:?}"
mkdir -p "$work"
rsync -rlpt --exclude /target --exclude /src-tauri/gen "$here/" "$work/"
chmod -R u+w "$work"
cd "$work"
export CARGO_TARGET_DIR="$target" MACOSX_DEPLOYMENT_TARGET=12.0
cargo test --locked -p phonebotfarm-core
cargo build --release --locked -p phonebotfarm-desktop --features custom-protocol

pkill -f "$app/Contents/MacOS/$exe" >/dev/null 2>&1 || true
rm -rf "${app:?}"
mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
cp "$target/release/$exe" "$app/Contents/MacOS/$exe"
cp "$work/src-tauri/icons/icon.icns" "$app/Contents/Resources/icon.icns"

plist="$app/Contents/Info.plist"
cat > "$plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key><string>en</string>
  <key>CFBundleExecutable</key><string>$exe</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundleIdentifier</key><string>$id</string>
  <key>CFBundleInfoDictionaryVersion</key><string>6.0</string>
  <key>CFBundleName</key><string>$name</string>
  <key>CFBundleDisplayName</key><string>$name</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$version</string>
  <key>CFBundleVersion</key><string>$version</string>
  <key>LSMinimumSystemVersion</key><string>12.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
PLIST
# The keys that make it a menu-bar app and let it reach a dashboard on this network live in one place: src-tauri/Info.plist.
/usr/libexec/PlistBuddy -c "Merge $work/src-tauri/Info.plist" "$plist"
plutil -lint "$plist" >/dev/null

# Apple silicon won't run an unsigned binary; an ad-hoc signature is enough for an app built on the Mac that runs it.
codesign --force --sign - "$app" >/dev/null 2>&1
codesign --verify --strict "$app"
echo "Built $app"
