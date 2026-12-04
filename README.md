# PhoneBotFarm

A 10-phone Android test lab, built from scratch, for testing the MT Tech Services technician and client apps on real devices. A Linux mini PC controls all ten phones over USB with adb. The phones are on their own Wi-Fi network, which they use for internet access only.

## Documents

| File | What it covers |
|---|---|
| [Phone Farm Quick Start](docs/Phone%20Farm%20Quick%20Start.pdf) | One illustrated page: the wiring diagram and 8 steps from buying the gear to all ten phones answering adb |
| [Phone Farm Setup Guide](docs/Phone%20Farm%20Setup%20Guide.pdf) | The full 21-page illustrated guide: hardware, Ubuntu host, adb, phone settings, STF dashboard, automation, network isolation and monitoring |
| [Public IP per Phone Guide](docs/Public%20IP%20per%20Phone%20Guide.pdf) | 12-page companion guide: giving each phone its own public address (IPv6, or an AT&T static IP block) |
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
4. Install Ubuntu Server 24.04 on the host and name it `pf-host`.
5. Run the [one-command installer](#one-command-host-install).
6. Set up each phone: 80% battery protection, USB debugging, no screen lock, auto updates off.
7. `pf-map` to match serials to ports, then `pf-configure` to apply settings to all ten.
8. `pf-status`: all 10 phones should show as `device`.

Expect about 7 hours in total. **Safety:** keep the 80% charge cap on, the fan running and gaps between phones. Check any battery that goes over 40 °C and unplug it at 45 °C.

## One-command host install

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
| STF dashboard | Docker plus DeviceFarmer STF at `http://HOST-IP:7100` |

You can run it again at any time. It skips steps that are already done, keeps your files and settings, and updates adb to the newest version. Useful options:

```bash
curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.sh | bash -s -- --help
#   --no-stf  --no-tailscale  --phones N  --stf-ip IP  --alert-url URL
#   --hostname pf-host  --yes  --reboot  --dry-run (shows the plan, changes nothing)
```

**What it can't do for you:** the BIOS power-loss setting (guide 6.1), the on-phone settings in guide 7.1 (battery protection, USB debugging, no screen lock, updates off, "Always allow"), and the router and access point VLAN setup (guide 11).

### After the install

1. Reboot so the USB and group changes take effect.
2. Set up each phone by hand (guide 7.1), plug it in and tap **Always allow**.
3. Run `pf-map`. It tells you which cable to unplug and writes `~/pf/phones.csv` from what it sees.
4. Run `pf-configure` to turn animations off, set dark mode and low brightness, and set a 2-minute screen timeout on all of them.
5. Run `pf-status`. Every phone should say `device`.

### Commands

| Command | What it does |
|---|---|
| `pf-status` | One screen for every phone: state, model, Android version, battery, temperature, plus a fix hint for any problem |
| `pf-map` | Guided port mapping: unplug each cable when asked, and it writes `phones.csv` |
| `pf-configure [PF-03 ...]` | Applies the lab settings to every phone (or just the ones you name) |
| `pf-health` | Logs battery and temperature and sends an alert if a phone is offline or hot. Runs every 10 min |
| `pf-run [job.py]` | Runs an automation script with the lab's Python env (default: `run_all.py`) |
| `pf-reboot-all` | Reboots the phones one at a time, one per minute (weekly maintenance) |

Alerts go to `ALERT_URL` in `/etc/phonebotfarm.conf` (an n8n webhook, for example) as a POST with a `text` field.

### Viewing a phone from your Mac

`mac/pf-view.sh` opens the SSH tunnel to the host, runs scrcpy on the phone you pick (`./pf-view.sh PF-03`), and closes the tunnel when you close the window. The first time, it installs scrcpy and adb with Homebrew if they're missing. Set `PF_HOST=you@pf-host` if your SSH login differs.

## Repo layout

```
install.sh         one-command host installer
host/
  bin/             pf-status, pf-map, pf-configure, pf-health, pf-run, pf-reboot-all
  lib/pf-lib.sh    shared helpers for the pf-* commands
  pf/run_all.py    example job (guide 10.1)
  stf/             STF docker-compose template
mac/pf-view.sh     view a phone from your Mac over SSH
docs/              the three PDFs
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
