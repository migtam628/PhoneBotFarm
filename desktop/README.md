# PhoneBotFarm Desktop

A tray (menu-bar) app and a window for the lab dashboard, built with [Tauri](https://tauri.app). It runs on the Mac
and on Windows. On the Mac it sits next to the Swift menu-bar app in `mac/app`, which the installer still builds;
nothing else changes when you try this one. The Windows version is [described below](#windows).

What it does, the same as the Swift app:

- shows in the menu bar whether the dashboard is running, and on which port (it reads the port from the installer's
  boot-service definition, so a custom `--dashboard-port` works)
- **Open dashboard** shows the dashboard in a window of its own
- **Full screen** puts the dashboard window into full screen (and **Exit full screen** takes it out), opening the window first if it is closed. The page sees the window fill the screen and turns on its full-screen layout by itself; the page cannot call the app, so nothing about full screen goes through the app's commands. The green button on the window does the same thing
- **Restart dashboard…** (asks for your Mac password in macOS's own dialog), **Show log**, and
  **Update PhoneBotFarm…** (runs the one-line installer in Terminal; that installer rebuilds this app too and reopens it)

The dashboard keeps running as a boot service whether or not this app is open. The app only looks at it.

The window is a plain web view of `http://localhost:PORT/`, or of the other computer you name in **Dashboard computer…**
([below](#showing-the-dashboard-of-another-computer)). It may only show that one address, and it has no access to the
app's commands, so the dashboard's web page can't do anything to your Mac that a browser tab couldn't.

If the window opens while the dashboard is restarting (an update does that), its page cannot load and the window stays
blank. The app notices a page that has not finished loading and loads it again: when the dashboard answers again, every
10 seconds after that (5 loads in all), and at once when you choose **Open dashboard** on the blank window. A page that has
loaded is left alone. The rule is `PageLoad` in `core/src/lib.rs`, with tests; the window code that uses it cannot be
tested without a screen, so check it by hand: open the window, run **Restart dashboard…**, and the window should fill in by
itself once the dashboard is back.

## Install it on the Mac that hosts the lab

One command installs (or updates) the dashboard, the menu-bar app and this app, with no questions except your Mac password:

```bash
curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install-mac.sh | bash -s -- --yes
```

The app lands in **Applications** as `PhoneBotFarm Desktop.app` and opens when the installer finishes. It is a menu-bar app, so look for its
phone icon in the menu bar; it has no Dock icon. If the Mac has no Rust, the installer fetches it (Rust's own installer, checked against the
checksum Rust publishes, installed into `~/.cargo` with your shell profile left alone). It also needs Apple's command-line tools
(`xcode-select --install`); without them the installer says so and updates everything else. The first build takes several minutes.
`--no-desktop` skips this app. (`install.sh` is the Ubuntu installer; on a Mac use `install-mac.sh`.)

To build it yourself instead, install Rust once (`curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh`) and build from a copy of this repository:

```bash
git clone https://github.com/migtam628/PhoneBotFarm.git && cd PhoneBotFarm     # or `git pull` in a copy you already have
desktop/build-mac.sh            # builds ~/Applications/PhoneBotFarm Desktop.app (first build: several minutes)
open "$HOME/Applications/PhoneBotFarm Desktop.app"
```

`desktop/build-mac.sh /Applications` builds straight into Applications. If you run the one-line installer afterwards it puts its own copy in
Applications and removes the one in `~/Applications`.

If you set the Mac up with the one-line installer, it keeps its own copy at `/opt/phonebotfarm`, and
`/opt/phonebotfarm/desktop/build-mac.sh` works too (the script builds in a copy that belongs to you, because that
folder belongs to root). A build made on your own Mac has no download quarantine, so Gatekeeper doesn't get involved.

**What to check:** open the dashboard from the menu-bar icon, go to a phone's Screen page, click **Copy diagnostics**
and look at the "Page:" and "Browser video support:" lines. `Page: secure` and `WebCodecs yes` mean the fast video
engine works inside the app's window; otherwise the page falls back to the compatibility engine on its own.

Then try **Full screen** from the menu-bar icon (or the green button on the window): the sidebar should go away, the Wall should fill the window, and the bar at the top should slide away after 3 seconds. Open a phone (click a tile): the Focus view then has a solid bar at the top that stays, the phone at the full height of the window, a narrow column of controls, and every other phone live beside it. Ctrl+Alt+1, +2, +F, +[ and +] switch views, the full-screen layout and phones (Control, not Command, and Option). If the layout does not turn on by itself when the green button makes the window full screen, say so: the page decides by comparing the window to the screen.

## Showing the dashboard of another computer

The app shows this computer's dashboard unless you name another one. Use it when the lab runs on a different computer, such as the Ubuntu host with the wall monitor, and you want its dashboard in this app on your Mac or PC.

1. Choose **Dashboard computer…** in the menu. The app makes a small settings file, `dashboard-address.txt`, and opens it in your text editor (a Mac keeps it in `~/Library/Application Support/com.phonebotfarm.desktop/`, Windows in `%APPDATA%\com.phonebotfarm.desktop\`). At first every line in it is a remark.
2. Type the address on a line of its own and save, for example `192.168.1.50:8080`. The app picks it up within a few seconds, with no restart, and an open window moves to the new address by itself.
3. To go back to this computer's own dashboard, put a `#` in front of the address (or delete the line).

| You type | The app opens |
|---|---|
| `192.168.1.50` | `http://192.168.1.50:8080/`: with nothing in front and no port, http on the dashboard's own port, 8080 (a port you type, even `:80`, is kept) |
| `pf-host.local:9090` | `http://pf-host.local:9090/` |
| `http://192.168.1.50` | `http://192.168.1.50/`: with `http://` typed, a browser's rules (port 80) |
| `https://pf-host.tail1234.ts.net` | that address (the [Tailscale https address](../README.md#the-dashboard) the installers publish) |

- **Plain http is for your own network.** `192.168.x.x`, `10.x.x.x`, `172.16` to `172.31`, Tailscale's `100.64` to `100.127`, names with no dot and names ending in `.local` work over http. Anything else, including a name like `pf-host.lan`, needs `https://`, because the dashboard's password would otherwise cross the internet in the clear. If a name doesn't work, use the computer's numeric address.
- **One address, nothing after the port.** No `user:password@`, no path, and one address only: put `#` in front of the ones to leave out. If the file holds something the app can't use, the menu says so and **Dashboard computer…** shows why. It never falls back to this computer's dashboard without telling you.
- **The window may only show that computer.** The page the other computer serves is as limited as this computer's own: it can't call the app, and it can't send the window anywhere else.
- **The menu follows.** It names the computer ("Dashboard on 192.168.1.50:8080 is running", or "Can't reach the dashboard on…"). **Restart dashboard…** and **Show log** are switched off, since they belong to the computer that runs the dashboard. **Update PhoneBotFarm on this computer…** still runs this computer's installer, which sets this computer up as a lab host too.
- **How it checks.** An http dashboard is asked the same question as one on this computer (`/api/session` answers 200). For an https one the app only checks that the port is open, because checking its certificate would need a TLS library the app doesn't carry.
- **Video.** Over plain http from another computer the dashboard uses its compatibility video mode; over https (the Tailscale address) it uses the fast one. See "https is faster" in the README.

The rules for what an address may be are `parse_remote_address` in `core/src/lib.rs`, with tests. What the tests can't show: the window and the menu on a real Mac or PC. To check by hand, put the lab host's address in the file, choose **Open dashboard**, and watch the title bar name the computer; then put `#` in front of it and watch the window return to this computer.

## Windows

The same app runs on a Windows PC that hosts the lab (the one set up with `install.ps1`, which also builds and installs this app; `-NoDesktop` skips it): a coloured phone icon in the notification area
(green when the dashboard is running, red with a slash when it is not), and the same menu: **Open dashboard**, **Full screen**,
**Restart dashboard…**, **Show log**, **Update PhoneBotFarm…** and **Quit**. It reads the port from the installer's launcher script
(`C:\Program Files\PhoneBotFarm\app\dashboard\run-dashboard.cmd`) and shows the log at `C:\ProgramData\PhoneBotFarm\logs\dashboard.log`.

- **Restart dashboard…** and **Update PhoneBotFarm…** ask Windows for administrator rights in its own prompt (saying no does nothing).
  Restart stops and starts the **PhoneBotFarm Dashboard** scheduled task; Update opens an administrator PowerShell window that runs the one-line installer from the README.
- The window uses Microsoft Edge WebView2, which comes with Windows 11 and with current Windows 10. If it is missing, the app says the window didn't open; get it from
  <https://go.microsoft.com/fwlink/p/?LinkId=2124703>.
- Closing the window leaves the app in the notification area, like the Mac app. If the icon is hidden, it is under the ^ arrow.

The installer fetches Rust and Microsoft's C++ build tools itself when they are missing (Rust's installer is checked against the checksum Rust publishes, Microsoft's against its digital signature), then builds the app with the script below. It does not open the app, because the installer runs as administrator and the app should not; open it from the Start menu. To build it by hand instead, install Rust (`winget install Rustlang.Rustup`) and Microsoft's C++ build tools
(`winget install Microsoft.VisualStudio.2022.BuildTools --override "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"`; several GB),
then from a copy of this repository:

```powershell
powershell -ExecutionPolicy Bypass -File desktop\build-windows.ps1      # first build: several minutes
```

Run as administrator it installs to `C:\Program Files\PhoneBotFarm Desktop` with a Start menu shortcut for everyone; run as an ordinary user it installs to
`%LOCALAPPDATA%\Programs\PhoneBotFarm Desktop` and that user's Start menu. `-Start` opens it when it is done. The build happens in a copy of the sources under
`%LOCALAPPDATA%\PhoneBotFarm-desktop-build`, so it also works from the installer's copy in Program Files (`C:\Program Files\PhoneBotFarm\app\desktop`).

The Windows menu is checked in CI the way the Mac one is: the app is built with this script on a Windows runner, started against a stand-in dashboard, and must stay up and ask it
whether it is running. What CI cannot do is click the menu or answer the Windows permission prompt, so **Restart dashboard…** and **Update PhoneBotFarm…** have only been
checked as far as the scripts they run; try them once on a real PC.

## Layout

| Folder | What is in it |
| --- | --- |
| `core/` | The logic, with no windows in it: reading the port, deciding the state, the menu, the restart and update scripts. Rust tests run on Linux, macOS and Windows. |
| `src-tauri/` | The app: tray icon, menu, window, and the five-second look at the dashboard. |
| `ui/` | A placeholder page the Tauri bundler needs. The app's window shows the dashboard instead. |
| `tools/make_icons.py` | Draws the icons (`src-tauri/icons`): black menu-bar templates for the Mac, coloured ones (`-win`) for the Windows notification area. |
| `build-mac.sh` | Builds and signs the `.app` on a Mac. CI runs this same script. |
| `build-windows.ps1` | Builds the `.exe` on a Windows PC and adds the Start menu shortcut. CI runs this same script. |

```bash
cd desktop && cargo test -p phonebotfarm-core      # the logic's tests, on any computer
```

## Not done yet

- A Linux build (the logic is tested there; the tray, restart and update parts are Mac and Windows only for now)
- Reopening the Windows app by itself after an update (the installer runs as administrator, and an app it started would run as administrator too), and launch at login
- Restarting or updating another computer's dashboard from here (only viewing it is done), and checking an https dashboard's certificate
- Launch at login, an auto-updater, and a downloadable build (that would be a published GitHub Release)
