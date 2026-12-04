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
5. Install Google's adb (platform-tools).
6. Set up each phone: 80% battery protection, USB debugging, no screen lock, auto updates off.
7. Apply settings to all ten and map serials to ports in `~/pf/phones.csv`.
8. Check all ten: `adb devices -l` should list 10 phones as `device`.

Expect about 7 hours in total. **Safety:** keep the 80% charge cap on, the fan running and gaps between phones. Check any battery that goes over 40 °C and unplug it at 45 °C.

## Repo layout

```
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
