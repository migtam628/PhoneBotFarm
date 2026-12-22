# PhoneBotFarm

A 10-phone Android test lab, built from scratch, for testing the MT Tech Services technician and client apps on real devices. A Linux mini PC controls all ten phones over USB with adb. The phones are on their own Wi-Fi network, which they use for internet access only.

## Documents

| File | What it covers |
|---|---|
| [Phone Farm Quick Start](docs/Phone%20Farm%20Quick%20Start.pdf) | One illustrated page: the wiring diagram and 8 steps from buying the gear to all ten phones answering adb |
| [Phone Farm Setup Guide](docs/Phone%20Farm%20Setup%20Guide.pdf) | The full 21-page illustrated guide: hardware, Ubuntu host, adb, phone settings, STF dashboard, automation, network isolation and monitoring |
| [Public IP per Phone Guide](docs/Public%20IP%20per%20Phone%20Guide.pdf) | 12-page companion guide: giving each phone its own public address (IPv6, or an AT&T static IP block) |
| [Production checklist](docs/production-checklist.md) | What to check, in order, when the hardware arrives: power, host, phones, apps, UI tests, schedules, alerts and recovery drills |
| [Equipment list](equipment/equipment.csv) | Every item with quantity, December 2026 price, link, priority and notes |

## Cost (December 2026)

| | Total |
|---|---|
| Required | $2,016 |
| Recommended | $89 |
| Optional | $150 |
| **One-time total** | **$2,255** |
| Monthly: AT&T static IP block (only for option B in the IP guide) | $40/mo (estimate, ask AT&T for a quote) |

Prices were checked on December 3, 2026. The "Price check" column in the CSV says which ones are verified and which are estimates.

## The build at a glance

1. Buy the gear (see the equipment list).
2. Check and label each phone, PF-01 to PF-10, plus both cable ends and the hub port.
3. Assemble and wire: hub port N goes to phone PF-N, and the hub, host and network gear all run off the UPS.
4. Install Ubuntu Server 24.04 on the host and name it `pf-host` (or use a [Mac](#macos-host) or a [Windows PC](#windows-host)).
5. Run the [one-command installer](#one-command-host-install).
6. Set up each phone: 80% battery protection, USB debugging, no screen lock, auto updates off.
7. `pf-map` to match serials to ports, then `pf-configure` to apply settings to all ten.
8. `pf-status`: all 10 phones should show as `device`.

Expect about 7 hours in total. **Safety:** keep the 80% charge cap on, the fan running and gaps between phones. Check any battery that goes over 40 °C and unplug it at 45 °C.

## One-command host install

The host can run Ubuntu, macOS or Windows. **Ubuntu Server 24.04 on the Beelink mini PC is the recommended setup** and the one the guide describes: it's the cheapest, it runs headless, and it's the only one that also gets the STF device lab. A Mac mini or a Windows PC you already have works too; see [macOS host](#macos-host) and [Windows host](#windows-host) below. Everything else (the dashboard, the `pf-*` commands, app installs, UI tests, schedules and alerts) works the same on all three.

Install Ubuntu Server 24.04 on the mini PC first (guide 6.1). Then SSH in as your normal user and run:

```bash
curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.sh | bash
```

It asks for your sudo password once, takes a few minutes, and does guide sections 6.2 to 6.6, 7.2, 9 and 12 for you:

| Step | What it sets up |
|---|---|
| Packages | Ubuntu updates, git, usbutils, Python venv, and the Android udev rules that let your user reach the phones |
| adb | Google's latest platform-tools in `/opt/platform-tools`, used everywhere (scrcpy and STF included) |
| USB | Autosuspend off at boot (GRUB) and right away, so idle phones don't drop |
| `~/pf` | `phones.csv`, the example job `run_all.py`, and a Python env with uiautomator2 and adbutils |
| Commands | The `pf-*` commands below, plus settings in `/etc/phonebotfarm.conf` |
| Services | adb server at boot, and a health check every 10 minutes that logs to `~/pf/health.csv` |
| Tailscale | Installed; run `sudo tailscale up` once to log in (or pass `--tailscale-authkey`) |
| Maestro | Java 17 and Maestro 2.13.0 (pinned and checksum-checked) for UI test runs, plus an example flow in `~/pf/flows` (skip with `--no-maestro`) |
| Dashboard | The PhoneBotFarm control panel at `http://HOST-IP:8080`, behind a password ([details below](#the-dashboard)) |
| STF device lab | Docker plus DeviceFarmer STF at `http://HOST-IP:7100` (optional, skip with `--no-stf`) |
| Monitor on this host | Only with `--kiosk`: the host logs in by itself and shows the dashboard full screen on its own monitor ([details below](#a-monitor-on-the-ubuntu-host)) |

You can run it again at any time. It skips steps that are already done, keeps your files and settings (including the dashboard port it already uses, unless you pass `--dashboard-port`), and updates adb to the newest version. Useful options:

```bash
curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.sh | bash -s -- --help
#   --no-stf  --no-tailscale  --phones N  --stf-ip IP  --alert-url URL
#   --no-dashboard  --dashboard-port N  --dashboard-password PW  --no-maestro  --kiosk
#   --hostname pf-host  --yes  --reboot  --dry-run (shows the plan, changes nothing)
```

**What it can't do for you:** the BIOS power-loss setting (guide 6.1), the on-phone settings in guide 7.1 (battery protection, USB debugging, no screen lock, updates off, "Always allow"), and the router and access point VLAN setup (guide 11).

### A monitor on the Ubuntu host

If the lab computer has its own monitor (a wall screen, say), add `--kiosk` and the host shows the dashboard on it by itself, in the full-screen layout, every time it starts. Nobody has to log in or open anything.

Install **Ubuntu 24.04 Desktop** on the host (not Server), pick the lab user's name during setup, then run the installer with `--kiosk`:

```bash
curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.sh | bash -s -- --kiosk
```

Then restart (the installer offers). What `--kiosk` sets up:

| What | How |
|---|---|
| Logs in by itself | `AutomaticLoginEnable` and `AutomaticLogin` for the lab user in `/etc/gdm3/custom.conf`. Your original file is kept next to it as `custom.conf.phonebotfarm-orig` |
| Screen stays on | System-wide GNOME defaults in `/etc/dconf/db/local.d/50-phonebotfarm-kiosk`: no screen blanking, no lock screen, no dimming, no suspend, no pop-up banners |
| Opens the dashboard | `/usr/local/bin/pf-kiosk` waits for the dashboard to answer, signs the monitor in (below), then opens it full screen in Firefox (or Chromium or Chrome if that's what is installed). A startup entry in the lab user's `~/.config/autostart` runs it at login |
| Signs the monitor in | A key in `/var/lib/phonebotfarm/kiosk.key`, readable only by the lab user. Without it the dashboard has no monitor sign-in at all |

It opens the Screen page, `http://localhost:8080/screen` (your port), not the host's address: the browser only uses its fast video path on `localhost`. A browser window that fills the screen turns the dashboard's full-screen layout on by itself, but only on the Screen page, which is why that page is the one it opens. From other computers, use `http://HOST-IP:8080` as before.

**How the monitor signs in.** The dashboard asks for its password, and a normal sign-in lasts 12 hours, so a monitor nobody types on would show the sign-in page after every restart. Instead, at login `pf-kiosk` sends the key to the dashboard (in the request body, never on a command line) and gets back a ticket that works once and runs out after a minute. The browser opens the page for that ticket, and the dashboard signs the monitor in for **30 days**. Your password and its 12-hour sign-in are unchanged, and a wrong key counts against its own limit of 5 tries in 5 minutes, so it can't lock you out. A reboot, or logging out and in, gives a fresh 30 days.

The trade-off: anyone sitting at that computer, or running as the lab user, gets into the dashboard without the password. That was already true of someone at its keyboard, but it's the one thing this adds. Changing the dashboard password signs the monitor out too, so restart the host (or log out and in) to sign it in again.

Only the Ubuntu installer has it. If the host has no desktop (`/etc/gdm3/custom.conf` is missing), the installer says so and changes nothing; install Ubuntu Desktop and run it again. It's safe to run again.

**Undo it:** delete `~/.config/autostart/phonebotfarm-kiosk.desktop`, `/usr/local/bin/pf-kiosk`, `/var/lib/phonebotfarm/kiosk.key` (that alone turns the monitor sign-in off, even for a ticket already given) and `/etc/dconf/db/local.d/50-phonebotfarm-kiosk`, run `sudo dconf update`, and copy `/etc/gdm3/custom.conf.phonebotfarm-orig` back over `/etc/gdm3/custom.conf`.

**The BIOS setting still matters.** For the monitor to come back after a power cut, set "power on after AC loss" in the BIOS (guide 6.1). The installer can't do that.

### macOS host

On a Mac (a Mac mini is ideal; a laptop works but can't restart by itself after a power cut), open Terminal as your normal user and run:

```bash
curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install-mac.sh | bash
```

It asks for your password when it needs sudo and sets up the same lab as on Ubuntu, minus STF. It doesn't need Homebrew:

| Step | What it sets up |
|---|---|
| Python | Python 3.12 from python.org in `/Library/Frameworks` (checksum-checked). Only Python itself: your `python3` command and shell profile stay as they are |
| adb | Google's latest platform-tools in `/opt/platform-tools`, linked in `/usr/local/bin` |
| Power | Never sleeps (the display still turns off), and starts again after a power cut |
| `~/pf`, commands, Maestro | The same as on Ubuntu. Maestro gets its own Java 17 (Eclipse Temurin, checksum-checked) in `/Library/Java/JavaVirtualMachines/phonebotfarm-temurin-17.jre` |
| Dashboard | Port 8080, started at boot by a LaunchDaemon (`com.phonebotfarm.dashboard`) as your user, with nobody logged in. It also runs the 10-minute health check |
| Menu-bar app | **PhoneBotFarm.app** in Applications, built on your Mac from the Swift files in `mac/app` (needs Apple's command-line tools: `xcode-select --install`; without them the installer says so and carries on). A small phone icon in the menu bar shows whether the dashboard is running, and its menu has **Open dashboard**, **Restart dashboard** (asks for your Mac password), **Show log**, and **Update PhoneBotFarm**, which runs this same installer in Terminal. Because it's built on the Mac it's on, macOS doesn't block it as a download. The dashboard keeps running at boot whether or not the app is open. Skip it with `--no-app` |
| Tailscale | On Apple silicon with Homebrew in `/opt/homebrew`: the command-line version, which runs as a system service; run `sudo tailscale up` once. Otherwise it tells you to install the [Tailscale app](https://tailscale.com/download/mac) yourself and keeps going |

Options: `--phones N  --alert-url URL  --hostname pf-host  --no-dashboard  --dashboard-port N  --dashboard-password PW  --no-maestro  --no-app  --no-desktop  --no-tailscale  --yes  --dry-run`. Its log is `/tmp/phonebotfarm-install.log`. Running it again keeps the dashboard port it already uses unless you pass `--dashboard-port`.

**Installing or updating everything with one command.** The same command does both. With `--yes` it asks for your Mac password once and nothing else:

```bash
curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install-mac.sh | bash -s -- --yes
```

That brings the dashboard, the commands and the menu-bar app up to date, keeps your password, port and settings, and restarts the dashboard. It also builds [PhoneBotFarm Desktop](desktop/README.md) (the Tauri app, the dashboard in a window of its own with a **Full screen** item) from the same sources and puts it in **Applications** as `PhoneBotFarm Desktop.app`, where Launchpad and Spotlight find it; an update replaces it and reopens it if it was running. If the Mac has no Rust, or a Rust that doesn't start (a Homebrew Rust whose LLVM was removed, say, where `rustc` aborts), the installer downloads Rust's own installer, checks it against the checksum Rust publishes, and installs Rust into `~/.cargo` without touching your shell profile (this and the first build take several minutes; later builds take a minute or two). `PhoneBotFarm Desktop` lives in the menu bar like `PhoneBotFarm` does and has no Dock icon, so you'll see two phone icons up there; quit the first one or install with `--no-app` if you only want the desktop app. `--no-desktop` skips the desktop app (`--desktop` is still accepted, and does nothing extra). It needs Apple's command-line tools (`xcode-select --install`); without them the installer says so and updates everything else. The old command-line installer `install.sh` is for Ubuntu only. The menu-bar icon's **Update PhoneBotFarm…** runs the same installer (it asks "Continue?" first).

Turn on **Screen Sharing** or **Remote Login** in System Settings > General > Sharing if you want to reach the Mac without a screen attached.

### Windows host

On Windows 10 or 11, open **PowerShell** with **Run as administrator**, signed in as the account that will own the lab, and run:

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.ps1)))
```

Nothing needs WSL. It sets up:

| Step | What it sets up |
|---|---|
| Python | Python 3.12 for all users, from python.org (or the one you already have) |
| adb | Google's latest platform-tools in `C:\Program Files\PhoneBotFarm\platform-tools`, added to PATH |
| Power | No sleep on mains power, and USB selective suspend off so idle phones don't drop |
| `~/pf`, commands | The same as on Ubuntu, in `%USERPROFILE%\pf`. The `pf-*` commands work in any new PowerShell or Command Prompt window |
| Maestro | Java 17 (Eclipse Temurin) and Maestro 2.13.0, pinned and checksum-checked, in `C:\Program Files\PhoneBotFarm` |
| Dashboard | Port 8080, started at boot by the **PhoneBotFarm Dashboard** scheduled task as your account, with nobody logged in. It also runs the 10-minute health check. Windows Firewall allows it on private networks and from Tailscale |
| Desktop app | [PhoneBotFarm Desktop](desktop/README.md#windows): a tray icon and a window for the dashboard, built on this PC from the same sources and installed in `C:\Program Files\PhoneBotFarm Desktop` with a Start menu entry for everyone. If the PC has no Rust or no Microsoft C++ build tools, the installer fetches them first (Rust's own installer, checked against the checksum Rust publishes; Microsoft's installer, which must carry Microsoft's digital signature; the C++ tools are a few GB and take 10 to 20 minutes, and the first app build takes several minutes more). A failure here is a warning and leaves the dashboard alone |
| Tailscale | Installed with winget; run `tailscale up --unattended` once |

Options go after the command, for example `-Phones 10 -Yes`: `-Phones N  -AlertUrl URL  -ComputerName pf-host  -NoDashboard  -DashboardPort N  -DashboardPassword PW  -NoMaestro  -NoDesktop  -NoTailscale  -Yes  -DryRun  -Help`. From a copy of the repo, run `powershell -ExecutionPolicy Bypass -File .\install.ps1`.

Running the installer again updates the dashboard and the desktop app together (the app is closed while it is replaced; open it again from the Start menu). `-NoDesktop` skips the desktop app, and so does `-NoDashboard`, since the app only shows the dashboard. The app is built for 64-bit Intel/AMD PCs. To build only the app, see [desktop/README.md](desktop/README.md#windows).

Two Windows extras: Samsung phones need [Samsung's USB driver](https://developer.samsung.com/android-usb-driver), and Windows Update can restart the PC in the middle of a nightly run, so set **Active hours** (or pause updates) in Settings > Windows Update. If your network is set to **Public**, other computers on the LAN can't open the dashboard until you set it to **Private**.

### Where files go

| | Ubuntu | macOS | Windows |
|---|---|---|---|
| Settings | `/etc/phonebotfarm.conf` | `/Library/Application Support/PhoneBotFarm/phonebotfarm.conf` | `C:\ProgramData\PhoneBotFarm\phonebotfarm.conf` |
| Private data (password hash, builds, results) | `/var/lib/phonebotfarm` | `/Library/Application Support/PhoneBotFarm/state` | `C:\ProgramData\PhoneBotFarm\state` |
| Programs | `/opt/phonebotfarm` | `/opt/phonebotfarm` | `C:\Program Files\PhoneBotFarm` |
| Dashboard log | `journalctl -u pf-dashboard` | `/Library/Logs/PhoneBotFarm/dashboard.log` | `C:\ProgramData\PhoneBotFarm\logs\dashboard.log` |

The rest of this page uses the Ubuntu paths.

### After the install

1. Reboot so the USB and group changes take effect.
2. Open the dashboard address the installer printed and sign in with the password it showed you (or the one you typed).
3. Set up each phone by hand (guide 7.1), plug it in and tap **Always allow**.
4. On the **Phones** page, press **Map hub ports** and follow it (or run `pf-map` over SSH). It tells you which cable to unplug and writes `~/pf/phones.csv`.
5. Select all ready phones and press **Apply lab settings** (or run `pf-configure`) to turn animations off, set dark mode and low brightness, and set a 2-minute screen timeout.
6. Every phone should show **Ready** (or `device` in `pf-status`).

Before you rely on the lab, work through the [production checklist](docs/production-checklist.md): it checks the host, the phones, app installs, test runs, schedules and alerts, and walks through a few failures on purpose.

### Commands

The commands are small Python programs, so they work the same on Ubuntu, macOS and Windows.

| Command | What it does |
|---|---|
| `pf-status` | One screen for every phone: state, model, Android version, battery, temperature, plus a fix hint for any problem |
| `pf-map` | Guided port mapping: unplug each cable when asked, and it writes `phones.csv` |
| `pf-configure [PF-03 ...]` | Applies the lab settings to every phone (or just the ones you name) |
| `pf-health` | Logs battery and temperature and sends an alert if a phone is offline or hot. Runs every 10 min (a systemd timer on Ubuntu; the dashboard runs it on macOS and Windows) |
| `pf-run [job.py]` | Runs an automation script with the lab's Python env (default: `run_all.py`) |
| `pf-reboot-all` | Reboots the phones one at a time, one per minute (weekly maintenance) |
| `pf-dashboard-passwd` | Sets a new dashboard password and signs everyone out. Use it if you forget the password |

Alerts go to `ALERT_URL` in the settings file (an n8n webhook, for example) as a POST with a `text` field.

## The dashboard

The installer sets up a web control panel on the host, so after the install you can run the lab from a browser on your Mac, phone or tablet instead of SSH. It runs as the lab user, starts at boot (`pf-dashboard.service` on Ubuntu, a LaunchDaemon on macOS, a scheduled task on Windows), and listens on port 8080.

![Phones page](docs/dashboard/phones.png)

| Page | What you can do there |
|---|---|
| **Phones** | Every phone as live video (still pictures where live video can't run), battery, temperature, state and hub port, and a sentence at the top that says what needs attention. Select phones to wake them, send them Home, apply the lab settings, reboot them or start a job. Rename a phone, map the hub ports step by step, and install an APK on many phones at once. The hub's smart plug sits in the header (state, power draw, **Power cycle hub**), and a banner appears when three or more phones drop at once, which is usually the hub |
| **Screen** | Control one phone in live video: click to tap, drag to swipe, scroll, type, paste, and press Home, Back, Recents, Power and the volume keys. **Control all phones** repeats what you do on the phones you tick ([Live control](#live-control)) |
| **Apps** | Keep your own apps on every phone. Point each app at its GitHub releases or a download link, or upload APKs. New builds install by themselves on every phone that's ready and not running a job, and the page shows which version each phone has and why an install failed |
| **Tests** | Run your Maestro UI tests on the phones you pick, all at once, now or on a schedule (every night at 2 AM, say). Each phone gets the newest build of your app first, its screen is recorded and its log saved, and the results show which flow failed on which phone, with the screenshot, video and logs |
| **Jobs** | Run `run_all.py` or any script you upload on the phones you pick, watch the log live, stop it (along with anything it started), and see past runs. Schedule a script to run by itself on set days and times. A phone runs one job at a time. A script that doesn't read `PF_SERIALS` runs on every phone, and the page says so |
| **Health** | Battery temperature and level charts for the last 6 hours, 24 hours or 7 days, with the warn and unplug lines, plus the alert history |
| **Host** | The mini PC's address, Tailscale, load, memory, disk and services. Restart adb or STF (Ubuntu only), or reboot the host. If the hub is on a TP-Link Kasa EP25 smart plug, see its power draw and power-cycle the hub |
| **Settings** | Phone count, temperature limits and alert webhook (written to the settings file), the smart plug, and the password |

| Screen control | Health history | On a phone |
|---|---|---|
| ![Screen page](docs/dashboard/screen.png) | ![Health page](docs/dashboard/health.png) | ![Phones page on a phone](docs/dashboard/mobile.png) |

### Keeping your apps on the phones

![Apps page](docs/dashboard/apps.png)

Add each app on the **Apps** page and say where its builds come from:

- **GitHub releases.** Give the repo (`owner/name`) and a pattern for the APK file in each release, such as `*-release.apk`. The pattern has to match exactly one file. The dashboard checks every 5 minutes (you can change this) and downloads a release only when it's new.
- **Download link.** A link that always serves the newest APK, such as your build server's latest artifact. The dashboard downloads it again only when the server says it changed.
- **Upload only.** Press **Upload APK** on the app's card for each build.

The dashboard reads the package name and version from each APK, so there's nothing else to fill in. Then, about once a minute, it checks each ready phone and installs the build where the phone has an older one or doesn't have the app. Phones running a job get it when their job ends, and no job can start on a phone while an install is running on it. If a phone already has a newer version, the dashboard leaves it alone and says so.

When an install fails, the phone's row explains it in plain words. The usual cause is a phone that has the same app signed with a different key, such as a debug build; **Uninstall and install** fixes that but clears the app's data on that phone. Automatic passes try a failing phone at most 3 times, 10 minutes apart; **Install now** tries every ready phone straight away. If you set an alert webhook in Settings, each automatic install sends a one-line summary, such as `Phone farm: MT Tech technician 2.4.0 (240): installed on 9, failed on 1.`

For a private repo, paste a GitHub token under **GitHub access and checks**: a fine-grained token with read-only **Contents** access to your app repos. It also raises GitHub's limit from 60 checks an hour to 5,000. The token stays on the host in `/var/lib/phonebotfarm/dashboard.json` and is never shown again. Downloaded builds are in `/var/lib/phonebotfarm/apps` (the last 3 per app). Deleting an app from the page leaves it installed on the phones.

### Running UI tests on every phone

![Tests page](docs/dashboard/tests.png)

The **Tests** page runs [Maestro](https://docs.maestro.dev) flows, the YAML files that describe taps, typing and checks in your app. Write and try a flow against one phone on your Mac with Maestro Studio or `maestro test`, then upload it here (a `.yaml`, or a `.zip` of your flows folder with its subflows), or copy it to `~/pf/flows` on the host. The installer adds an example flow that opens Android Settings; delete it once you have your own.

Pick the flows (or a tag such as `smoke`) and the phones, then press **Run**. For each run, the dashboard:

1. Installs the newest build from the Apps page on each phone, for every app whose package a flow names in `appId` (you can turn this off).
2. Runs a separate Maestro on each phone, several phones at a time (4 by default, set under **Run settings**; each Maestro takes about 0.5 GB of memory), with a time limit per phone (30 minutes by default).
3. Records each phone's screen and saves its log (logcat). Videos are kept only for phones where a flow failed, so storage stays small.
4. Shows a grid of flows by phones, and for each phone the version it tested, every flow's result and time, Maestro's error, its failure screenshots, the video and the logs.

While a phone is in a run, jobs and app installs wait for it. Values your flows read as `${NAME}` (a test account's email, say) go under **Variables for the flows**; they're used for that run only and never saved. If you set an alert webhook in Settings, a run that fails sends a summary, such as `Phone farm: UI tests: 1 of 27 flows failed on 9 phones on 2.4.0 (240): Close out a job on PF-07.` Results are kept for the last 50 runs in `/var/lib/phonebotfarm/tests`.

### Running tests and jobs on a schedule

Both the **Tests** and **Jobs** pages have a **Schedules** panel. Press **Add schedule**, name it, and pick the days, the time and the time zone (your browser's, to start with). A test schedule runs the flows you pick (none picked means every flow in the folder at the time, so new flows are included), with the same options as a run you start by hand. A job schedule runs one script.

- **Phones.** Pick some, or none for every phone that's ready and free when it starts. Phones that are busy or offline at that moment are left out, not waited for. If none of its phones are free, the schedule doesn't run and says so.
- **Alerts.** If you set an alert webhook in Settings, a scheduled run always reports how it ended, passed or not, such as `Phone farm: UI tests (Nightly) passed: 27 flows on 9 phones on 2.4.0 (240).` or `Phone farm: Morning check: smoke_test.py failed on 2 phones (exit code 1) after 3 s. The log is on the Jobs page.`
- **Missed runs.** The dashboard checks every 20 seconds. If it was off or restarting at the scheduled time, it still starts the run up to 15 minutes late; after that it skips that day rather than running at an odd hour.
- **Run now** starts a schedule straight away with its own settings, which is a quick way to check one. **Turn off** pauses it and keeps its settings.
- **Variables.** Unlike a run started by hand, a test schedule saves its variables, in `/var/lib/phonebotfarm/schedules.json`, readable only by the lab user. Use a test account, not a real one.

**Signing in.** There's one password. The installer asks for it, takes `--dashboard-password` (or `PF_DASHBOARD_PASSWORD`), or makes a random one and prints it at the end. Run `sudo pf-dashboard-passwd` on the host to change it (on Windows, `pf-dashboard-passwd` in an administrator PowerShell). Sessions last 12 hours, and after five wrong passwords in five minutes, that device has to wait a few minutes before trying again.

**Keep it private.** Open it on your LAN or over Tailscale (`http://pf-host:8080` from any device on your tailnet). Never port-forward it on the router: anyone who gets in can control the phones and reboot the host.

**What it can do as root.** Only two things, through `/etc/sudoers.d/phonebotfarm-dashboard`: restart the adb service and reboot the host. On macOS the only root action is the reboot; on Windows the dashboard runs as a standard (not elevated) task and reboots with `shutdown /r`. Everything else runs as the lab user. The Settings page can edit `/etc/phonebotfarm.conf`, so the `pf-*` commands read that file as plain `KEY=value` lines and never run it as a script.

Its private data (password hash, session key, smart plug login, GitHub token, job logs, app builds, test results, schedules) is in `/var/lib/phonebotfarm`, readable only by the lab user. On Windows the installer limits the state folder to the lab user, SYSTEM and administrators.

### Trying it or changing it

To see the dashboard without phones, run the demo. It fakes 10 phones, 24 hours of health readings, jobs, two apps, UI test flows with two past runs (and a fake Maestro, so **Run** works), a nightly test schedule and a morning job schedule, and a smart plug:

```bash
cd dashboard/server
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python ../dev/demo.py          # http://127.0.0.1:8080, password: demo-password
```

The server is FastAPI (`dashboard/server`). The web app is React, TypeScript, Tailwind and Vite (`dashboard/web`). The built web app in `dashboard/web/dist` is committed, so the host never needs Node. After changing the web app:

```bash
cd dashboard/web && npm install
npm run dev        # hot reload on :5173, talks to the server on :8080
npm run build      # rebuild dist/ before you commit
```

Server tests use a fake `adb` and a fake Maestro (both Python), so they run on Linux, macOS and Windows: `cd dashboard/server && .venv/bin/pip install pytest httpx && .venv/bin/python -m pytest tests`. The web app's tests run with `npm test`.

Every pull request runs the checks in `.github/workflows/checks.yml`: the server tests on Ubuntu, macOS and Windows, the web tests, a check that `dist/` matches the source, a real Chrome that opens the live wall, the focus view and sync control against fake phones (`dashboard/server/tests/e2e_chrome.py`), `shellcheck` and a PowerShell parse check, and real installs on fresh Ubuntu 24.04, macOS and Windows machines. Each install check installs twice, makes sure the dashboard is running as a boot service and Maestro works, then signs in, saves a setting, uploads an app build and resets the password. Merge only when the checks are green.

### Live control

The Phones page, the Screen wall and the Focus view show live video from the phones, not screenshots. The dashboard sends [scrcpy](https://github.com/Genymobile/scrcpy)'s small server program to a phone over adb when someone starts watching it, relays the phone's H.264 video to the browser over a WebSocket, and your browser plays it (decoding it with WebCodecs on a secure page, or with its own video player over plain http; see below). Clicks, drags, the mouse wheel and the keyboard go straight back. A stream stops 5 seconds after the last person leaves it, so idle phones aren't encoding.

- **Wall tiles** are small (360 px wide, 10 frames a second) so ten of them are light on the host and the network. They pause while the tab is hidden, or when you press **Pause live wall**, and show the still thumbnail until the video starts.
- **Screen has two views, with a Wall | Focus switch at the top.** **Wall** (`/screen`) fits every phone on one screen at once, as big as they can be, so 100 phones on a 1080p screen are about 75 pixels wide each (about 88 in full screen, where the sidebar goes away). Click a tile to open that phone in **Focus** (`/screen/<serial>`): one phone large, with the keyboard, the Android buttons and Control all phones. The tick in a tile's corner chooses which phones Control all phones includes. The Screen link in the sidebar opens whichever view you used last.
- **Full screen.** When the dashboard's window fills the screen (the Mac's green button, F11, a browser's full screen, or the **Full screen** button on the Screen page), the Screen pages drop the sidebar and use every pixel. The Wall packs the tiles into the whole window; a bar with the Wall | Focus switch and the Full screen button floats at the top and slides away after 3 seconds without pointer movement (move the pointer, or Tab to it, to bring it back). **Focus becomes a cockpit**: a solid bar across the top that never hides or covers anything (the open phone's name, model, battery and temperature, the Wall | Focus switch, **Hide tools** and **Exit full screen**), the open phone at the full height the window gives it, a narrow rail of controls beside it (Control all phones with Tick all and Tick none, Back, Home and Recents, the side buttons, the text box, and the video figures with Copy diagnostics), and every other phone live in the room that is left, as big as they fit. Click a tile to open that phone in the big slot; the phone that was open takes the tile's place, so no other tile moves. The circle in a tile's corner ticks it for Control all phones, and the blue ring on a tile shows that taps are being repeated there. With more phones than fit at a usable size the tiles scroll, and no more than the live budget stream at once. **Hide tools** folds the rail away to give the others more room. Keyboard shortcuts, on any Screen page: **Ctrl+Alt+1** Wall, **Ctrl+Alt+2** Focus, **Ctrl+Alt+F** the full-screen layout on or off, **Ctrl+Alt+[** and **Ctrl+Alt+]** the previous and next phone. They use the physical key, so they work on any keyboard layout, and they are not sent to the phone. Typing anything else in Focus still goes to the phone.
- **There is no fixed limit on phones.** The wall can show as many as you plug in. Your browser decides how many tiles stream live: only tiles on screen can be live, no more than a budget that starts at 24 and goes up or down to keep them smooth. Every other tile shows a picture that refreshes every 30 seconds (spread out when there are many phones), and pointing at a tile makes it live. In **Settings**, "Live screens at once" fixes that number for this browser. On the host, `PF_WALL_MAX` and `PF_FOCUS_MAX` in `phonebotfarm.conf` cap the live wall streams (0, the default, means no cap) and the full-size Screen streams (default 4); the first thing a very large lab runs out of is the host's USB and CPU, not a counter.
- **The Screen page** is sharp (up to 1280 px, 60 frames a second). Click to tap, drag to swipe, scroll with the wheel, type to send keys (letters go as text, so any keyboard layout works), and press **Ctrl+V** (or Cmd+V) to paste your clipboard into the phone. It shows the frame rate, the **link delay** (the round trip between your browser and the dashboard) and which video mode is running: **fast video**, or **compatibility video** over plain http with how many milliseconds it is holding back. That is not the delay from the phone to the picture, which depends on the phone's encoder; for the lowest delay use `pf-view` below. **Copy diagnostics**, under the phone, copies those numbers plus the versions on the dashboard computer as plain text to paste into a bug report. It leaves out phone serials, labels, host names and addresses; if the browser will not copy, the text is shown in a box to copy by hand. If a phone's video server cannot start, the page tries three times, then says why and shows screenshots instead; when the server crashed without a message, the newest crash lines from that phone's own log (serial and addresses removed) are added to the reason, the dashboard log and the report.
- **Control all phones** (on the Screen page, off every time you open it) repeats everything you do on this phone on the other phones you tick, so you can drive a whole row of identical phones from one screen. Positions are sent as fractions of the screen, so it assumes the phones are the same model and shape. A phone that is turned sideways is skipped for taps and swipes (keys still go). A phone that is too warm, offline, still reconnecting or can't be started is skipped too, and its tile says why. The ticks are remembered for the tab; the switch is not.
- **Gestures** (a **Gestures** card in Focus and in the full-screen rail, and a **Gestures** button on the Wall): swipe up, down, left and right, tap, double tap, long press, and pinch in and out. Each one is played the same way every time (the same places on the screen, the same speed), as a short run of finger moves, so a swipe is a real drag and not a jump. In Focus it plays on the open phone and, while Control all phones is on, on the ticked phones (a sideways phone is skipped, as for taps and swipes). The Wall has no main phone: its button plays the gesture on every ticked phone at once, each on its own screen, and answers with how many phones it reached and why any were left out. Pinch needs an app that handles two fingers.
- **Repeat a gesture** (under the gesture buttons, in the same three places): pick a gesture and a number of seconds (30 to start with, from 5 to 3600) and press **Start repeating**. The dashboard plays that gesture at once and then every N seconds, counted from the start of the last run, on the phones it was started for: the open phone and the ticked ones from Focus, or the ticked ones from the Wall. Each phone plays it on its own screen. A run never starts while the one before is still playing, and the gap is fixed, never varied. The list under the button shows what each repeat did last and when the next is due, and **Stop** ends it. Repeats are kept by the dashboard, so they go on with the page closed, but they are not saved: stopping or restarting the dashboard ends them all, so no phone starts swiping by itself after a reboot. Up to 10 can run at once.
- **A phone that is too warm** (at or above the warn temperature in Settings, 40 °C by default) is left off the wall, so its tile stays a still picture until it cools down, and sync skips it. Streaming makes a phone work harder, so the wall never starts it on a phone that is already warm. Opening that phone on the Screen page still works, so you can look at it and find out why it is hot.

**https is faster, plain http works too.** On a secure page (https, or `localhost`) the browser decodes the video with WebCodecs, which is the lowest-delay path. Over plain `http://192.168...:8080` WebCodecs isn't available, so the dashboard switches to a compatibility mode by itself: it repackages the same video as small MP4 pieces and plays them in a hidden video player, drawn onto the same canvas. Looking, tapping, swiping, typing and **Control all phones** all work the same. The cost is some extra delay, because a video player keeps a small buffer. In our automated test in Chrome, with simulated phones, the picture was about 0.13 seconds behind the newest one received (never more than about 0.25), on top of the network and encoder delay; it has not been measured on real phones. A browser that can't play H.264 this way falls back to still pictures (the Screen page to its screenshot view) and says why.

To get the faster path, publish the dashboard over https. The installers do this with Tailscale: when Tailscale is connected they run `tailscale serve --bg 8080`, which publishes the dashboard at `https://<host>.<your-tailnet>.ts.net` for devices on your tailnet only (nothing is opened to the internet). One step is yours, once: in the [Tailscale admin console](https://login.tailscale.com/admin/dns), turn on **HTTPS Certificates**. If the installer ran before you did that, or before Tailscale was connected, run `sudo tailscale serve --bg 8080` afterwards (on Windows, `tailscale serve --bg 8080` in an administrator PowerShell). `tailscale serve status` shows the address. That command makes the dashboard the https page at the root of this computer's Tailscale address. If you already serve something else there, look at `tailscale serve status` first; Tailscale's documentation doesn't say what happens to an existing handler, so don't assume it is kept. `tailscale serve --bg --https=8443 8080` puts the dashboard on port 8443 instead, and `tailscale serve reset` clears every serve setting.

**What listens on the host while a phone streams.** To start a stream, adb opens a random port on the host's own loopback address (other computers can't reach it), and the scrcpy server on the phone takes the connections it is given, with no password. The dashboard connects within a fraction of a second, so the window is small, but a program already running on the host and watching for that port could connect first. Run the dashboard on a computer where you trust what runs on it, as you would for adb itself. Separately, the dashboard checks the scrcpy server file against its pinned SHA-256 each time it is about to copy it to a phone, and refuses to copy a file that doesn't match.

**The scrcpy server file.** The installer downloads one pinned version, scrcpy 5.0.1, to the dashboard's state folder as `scrcpy-server-5.0.1.jar`, checks its SHA-256 and refuses to keep a file that doesn't match. The dashboard only talks to that exact version (it reads scrcpy's binary video and control messages directly), and says so on the page if the file is missing or wrong. To upgrade it: change `VERSION` and `JAR_SHA256` in `dashboard/server/app/services/scrcpy_proto.py`, the version, URL and hash in all three installers, and the file name in `Settings.scrcpy_jar` (`dashboard/server/app/config.py`); `test_installers_pin_the_same_jar` fails until they agree. Then check the new version's packet and control layouts against its source, since a major version can change them, and run the installer again.

### Viewing a phone from your Mac or PC

For the lowest delay, use scrcpy itself instead of the dashboard's Screen page. `mac/pf-view.sh` opens the SSH tunnel to the host, runs scrcpy on the phone you pick (`./pf-view.sh PF-03`), and closes the tunnel when you close the window. The first time, it installs scrcpy and adb with Homebrew if they're missing. Set `PF_HOST=you@pf-host` if your SSH login differs.

On a Windows PC, `windows\pf-view.ps1` does the same (`.\pf-view.ps1 PF-03`, or `-HostName you@pf-host`) and installs scrcpy and Google's adb with winget. A Windows host needs **OpenSSH Server** turned on (Settings > System > Optional features) for either script to reach it.

## Repo layout

```
install.sh         one-command host installer (Ubuntu)
install-mac.sh     the same for macOS
install.ps1        the same for Windows (PowerShell)
host/
  bin/             pf-status, pf-map, pf-configure, pf-health, pf-run, pf-reboot-all, pf-dashboard-passwd (Python)
  lib/pflib.py     shared helpers for the pf-* commands: settings, adb, paths on each OS
  pf/run_all.py    example job (guide 10.1)
  pf/flows/        example Maestro UI test
  stf/             STF docker-compose template
dashboard/
  server/          FastAPI app (app/), tests with a fake adb and Maestro (tests/)
  web/             React app (src/) and the built copy the host serves (dist/)
  dev/demo.py      the dashboard with a simulated 10-phone lab
mac/pf-view.sh     view a phone from your Mac over SSH
mac/app/          PhoneBotFarm.app, the menu-bar app install-mac.sh builds (Swift)
desktop/          PhoneBotFarm Desktop, a Tauri tray app and window for the dashboard (Mac first; see desktop/README.md)
windows/pf-view.ps1  the same from a Windows PC
docs/              the three PDFs, and dashboard screenshots
equipment/         equipment.csv
source/
  setup-guide/     build.py, diagrams.py, render.py
  ip-guide/        build_ip.py, ipdiagrams.py, render_ip.py
  quick-start/     build_one.py, onediagrams.py, render_one.py
  build_all.sh     rebuilds all three PDFs into docs/
```

## Rebuilding the PDFs

The guides are written in Python as HTML with SVG diagrams, then printed to PDF with headless Chromium. The IP guide and the quick start reuse the setup guide's stylesheet and diagram helpers, so keep the three folders together.

```bash
pip install -r source/requirements.txt
python3 -m playwright install chromium
./source/build_all.sh
```

To match the original layout, install the Inter and DejaVu fonts. On Ubuntu that's `sudo apt install fonts-inter fonts-dejavu`. Without them the text falls back to other fonts and pages can break differently.
