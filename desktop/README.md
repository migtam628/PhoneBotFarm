# PhoneBotFarm Desktop

A tray (menu-bar) app and a window for the lab dashboard, built with [Tauri](https://tauri.app). This is a first
version for the Mac. It sits next to the Swift menu-bar app in `mac/app`, which the installer still builds; nothing
else changes when you try this one.

What it does, the same as the Swift app:

- shows in the menu bar whether the dashboard is running, and on which port (it reads the port from the installer's
  boot-service definition, so a custom `--dashboard-port` works)
- **Open dashboard** shows the dashboard in a window of its own
- **Full screen** puts the dashboard window into full screen (and **Exit full screen** takes it out), opening the window first if it is closed. The page sees the window fill the screen and turns on its full-screen layout by itself; the page cannot call the app, so nothing about full screen goes through the app's commands. The green button on the window does the same thing
- **Restart dashboard…** (asks for your Mac password in macOS's own dialog), **Show log**, and
  **Update PhoneBotFarm…** (runs the one-line installer in Terminal; once this app is built, that installer rebuilds it too and
  reopens it)

The dashboard keeps running as a boot service whether or not this app is open. The app only looks at it.

The window is a plain web view of `http://localhost:PORT/`. It may only show that address, and it has no access to
the app's commands, so the dashboard's web page can't do anything to your Mac that a browser tab couldn't.

## Try it on the Mac that hosts the lab

You need Rust once (`curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`) and Apple's command-line tools
(`xcode-select --install`). Then build from a copy of this repository:

```bash
git clone https://github.com/migtam628/PhoneBotFarm.git && cd PhoneBotFarm     # or `git pull` in a copy you already have
desktop/build-mac.sh            # builds ~/Applications/PhoneBotFarm Desktop.app (first build: several minutes)
open "$HOME/Applications/PhoneBotFarm Desktop.app"
```

**Updating later:** one command updates the dashboard and this app together, with no questions except your Mac password:

```bash
curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install-mac.sh | bash -s -- --yes
```

Once `PhoneBotFarm Desktop.app` is in `~/Applications`, the installer rebuilds it from the same sources as the dashboard and reopens it if it was
running. `--no-desktop` leaves it alone; `--desktop` builds it on a Mac that doesn't have it yet. Rust must be installed (see above); without it the
installer says so and updates everything else.

If you set the Mac up with the one-line installer, it keeps its own copy at `/opt/phonebotfarm`, and
`/opt/phonebotfarm/desktop/build-mac.sh` works too (the script builds in a copy that belongs to you, because that
folder belongs to root). A build made on your own Mac has no download quarantine, so Gatekeeper doesn't get involved.

**What to check:** open the dashboard from the menu-bar icon, go to a phone's Screen page, click **Copy diagnostics**
and look at the "Page:" and "Browser video support:" lines. `Page: secure` and `WebCodecs yes` mean the fast video
engine works inside the app's window; otherwise the page falls back to the compatibility engine on its own.

Then try **Full screen** from the menu-bar icon (or the green button on the window): the sidebar should go away, the Wall should fill the window, and the bar at the top should slide away after 3 seconds. Ctrl+Alt+1, +2, +F, +[ and +] switch views, the full-screen layout and phones (Control, not Command, and Option). If the layout does not turn on by itself when the green button makes the window full screen, say so: the page decides by comparing the window to the screen.

## Layout

| Folder | What is in it |
| --- | --- |
| `core/` | The logic, with no windows in it: reading the port, deciding the state, the menu, the restart and update scripts. Rust tests run on Linux, macOS and Windows. |
| `src-tauri/` | The app: tray icon, menu, window, and the five-second look at the dashboard. |
| `ui/` | A placeholder page the Tauri bundler needs. The app's window shows the dashboard instead. |
| `tools/make_icons.py` | Draws the icons (`src-tauri/icons`). |
| `build-mac.sh` | Builds and signs the `.app` on a Mac. CI runs this same script. |

```bash
cd desktop && cargo test -p phonebotfarm-core      # the logic's tests, on any computer
```

## Not done yet

- Windows and Linux builds (the logic is tested there; the tray, restart and update parts are Mac-only for now)
- Pointing the app at another host (for example the lab computer from your laptop, over Tailscale)
- Launch at login, an auto-updater, and a downloadable build (that would be a published GitHub Release)
