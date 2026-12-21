# Production checklist: the mini PC and 10 phones

Work through this once when the hardware arrives, in order. Each step says what you should see. If a step doesn't match, stop and fix it before going on; the later steps build on it. GitHub shows the boxes as a checklist you can tick in a copy of this file or an issue.

You need: the Beelink mini PC with Ubuntu Server 24.04 installed (guide 6.1), the powered hub on the Kasa plug, the UPS, the phones set up by hand (guide 7.1), and your Mac on the same network.

**On a Mac or Windows host** the steps are the same except for these swaps. Steps that say "over SSH" mean Terminal on the Mac or PowerShell on the PC.

| Step | macOS host | Windows host |
|---|---|---|
| 1. Power after a power cut | The installer sets it; `pmset -g` shows `autorestart 1` (a laptop can't do this, so keep it on the UPS) | The BIOS setting, the same as on the mini PC |
| 2. Install | `install-mac.sh` in Terminal ([README](../README.md#macos-host)) | `install.ps1` in an administrator PowerShell ([README](../README.md#windows-host)). Open a new window afterwards so the `pf-*` commands are found |
| 3. Services | `sudo launchctl print system/com.phonebotfarm.dashboard \| grep state` says `running`. There's no separate adb or health service: the dashboard starts adb and runs the health check every 10 minutes | `Get-ScheduledTask "PhoneBotFarm Dashboard"` says `Running` (same note) |
| 3. Clock | System Settings > General > Date & Time: set automatically | Settings > Time & language: set automatically |
| 3. STF | Skip: STF is Ubuntu only. Use the dashboard's Screen page | Skip, the same |
| 3. Memory and disk | Activity Monitor and Finder instead of `free` and `df` | Task Manager and File Explorer instead |
| 9. Restart the dashboard | `sudo launchctl kickstart -k system/com.phonebotfarm.dashboard` | `Stop-ScheduledTask "PhoneBotFarm Dashboard"`, then `Start-ScheduledTask "PhoneBotFarm Dashboard"` |
| 10. Weekly phone reboot | `crontab -e`, the same line as on Ubuntu | A weekly task in Task Scheduler that runs `pf-reboot-all.cmd --yes` from `C:\Program Files\PhoneBotFarm\bin` |

## 1. Power and the BIOS

- [ ] The mini PC, hub and access point are plugged into the UPS's **battery** outlets, not the surge-only ones.
- [ ] The hub's power brick is plugged into the Kasa EP25, and the plug is in the UPS.
- [ ] In the mini PC's BIOS, **power on after power loss** is set to **On** (guide 6.1). Test it: pull the mini PC's power, put it back, and it should boot by itself.
- [ ] The fan blows across the backs of the phones, and every phone, cable and hub port has a matching label.

## 2. Install the host

- [ ] SSH in as your normal user and run the installer, with your alert webhook so alerts work from the start:

  ```bash
  curl -fsSL https://raw.githubusercontent.com/migtam628/PhoneBotFarm/main/install.sh | bash -s -- --hostname pf-host --alert-url https://ntfy.sh/YOUR-TOPIC
  ```

  It ends with a list of checks, all marked OK, and prints the dashboard address and password. Save the password in your password manager.
- [ ] Reboot (`sudo reboot`), then SSH in again.
- [ ] Log in to Tailscale once: `sudo tailscale up`, and open the link it prints.
- [ ] In the Tailscale admin console (login.tailscale.com/admin/dns), turn on **HTTPS Certificates** (once, for the whole tailnet). Then `sudo tailscale serve --bg 8080` on the host, and `sudo tailscale serve status` shows the `https://pf-host.<tailnet>.ts.net` address. Live video is fastest on that https address; the plain `http://HOST-IP:8080` address works too, with a little more delay.

## 3. Check the host

Run these over SSH. Each line says what to expect.

- [ ] `systemctl is-active adb pf-health.timer pf-dashboard` prints `active` three times.
- [ ] `timedatectl` shows `System clock synchronized: yes`. Schedules and logs depend on the clock. (The host time zone doesn't matter; each schedule has its own.)
- [ ] `maestro --version` prints `2.13.0`, and `java -version` shows 17 or newer.
- [ ] `adb version` works, and `adb devices` lists nothing yet, without errors.
- [ ] `cd ~/stf && docker compose ps` shows the STF containers running (skip if you installed with `--no-stf`).
- [ ] `free -h` shows about 15 GB total and over 12 GB available with nothing running. `df -h /` shows most of the 500 GB free.

## 4. Sign in from your Mac

- [ ] Open `http://HOST-IP:8080` on the LAN and sign in with the password from the install.
- [ ] With your Mac on Tailscale, open `http://pf-host:8080`. It should work the same, even off your home network.
- [ ] Check the router has **no** port forward to 8080, 7100 or 22. The dashboard is only for the LAN and Tailscale.
- [ ] **Settings**: phones in the lab is 10, the temperature limits are 40 °C (warn) and 45 °C (unplug), and the alert webhook is set. Press **Send a test alert**, and the message arrives on your phone.
- [ ] **Host**: add the Kasa plug. You see the hub's power draw. Don't power-cycle it yet.
- [ ] The **Phones** page header now shows the plug too: **Hub on** and the watts. With no plug set up it says so and links to Settings. If three or more phones ever show as offline at once, a banner above the wall points at the hub, and **Power cycle hub** is the cure.

## 5. Phones: one first, then all ten

- [ ] Plug in **one** phone, unlock it and tap **Always allow** on the USB debugging prompt.
- [ ] On the **Phones** page it shows **Ready** within a minute, with battery and temperature. `pf-status` over SSH agrees.
- [ ] Open it on the **Screen** page on the https address: the picture is live, tap, swipe, scroll and type work, Home and Back respond, and the page shows a frame rate and a link delay (a few tens of milliseconds on the LAN is normal; note yours).
- [ ] On the **Phones** page the tile is live video too. **Pause live wall** returns it to the still picture.
- [ ] Plug in the other nine, one at a time, tapping **Always allow** on each.
- [ ] Press **Map hub ports** and follow it, so each phone's name (PF-01 to PF-10) matches its label and port.
- [ ] Select all and press **Apply lab settings**. Every phone shows **Ready**, and the sentence at the top of the page says nothing needs attention.
- [ ] On the **Screen** page switch on **Control all phones** with two or three phones ticked: a tap on the main phone lands on each of them, and a phone you unplug is shown as skipped (offline) instead of stopping the rest.
- [ ] On the **Wall**, tick two or three real phones, open **Gestures** and send **Swipe up**: each phone's feed or list moves up once, and the page says how many phones it reached. Try **Pinch out** in a maps or photos app too, which is the one gesture that needs an app that handles two fingers.
- [ ] In the same menu, pick **Swipe up**, set the gap to **30** and press **Start repeating**: every ticked phone swipes at once and again every 30 seconds, the list says what the last run did and when the next is due, and **Stop** ends it (watch for 40 seconds to be sure no swipe follows). Close the page while one is running and check the phones keep swiping, then open it and stop it. Restart the dashboard and check no repeat comes back.
- [ ] Wall tiles pause on warm phones: a phone at or above the warn temperature (40 °C) isn't streamed on the wall, so its tile stays a still picture until it cools (the Screen page can still open it). Don't treat that as a fault, but do find out why it is warm.
- [ ] Leave them an hour. On the **Health** page, every phone's temperature stays under 40 °C and the battery holds at or below 80% (Battery protection on).

## 6. Your apps

- [ ] On **Apps**, add the MT Tech technician app and the client app from their GitHub releases, with a pattern that matches one APK per release. For private repos, paste a read-only token under **GitHub access and checks**.
- [ ] Within a few minutes, every phone shows the newest version of both apps. If a phone says the app is signed with a different key, use **Uninstall and install** on that phone.
- [ ] Publish a new test release. Within the check interval (5 minutes by default) it installs on every phone by itself, and the alert webhook gets a one-line summary.

## 7. UI tests

- [ ] On **Tests**, run the example flow (`example_settings.yaml`) on **one** phone. It passes, and the run page shows the result, the log and the logcat.
- [ ] Upload your own login flow and run it on that one phone. Give the test account under **Variables for the flows**. It passes.
- [ ] Run your flows on **all ten** phones with **Phones at a time** at 4. While it runs, keep the **Host** page open and note the highest memory use. It passes on every phone, or the failures are real app bugs (check the screenshot and video).
- [ ] If memory stayed under about 11 GB used, try 6 at a time and run again. If it went over, or phones hit the time limit, go back to 4. The N100 has 4 cores, so more than 6 rarely makes a run faster.
- [ ] Make one flow fail on purpose (change a text it checks). The run shows **Failed**, that phone's video and screenshot are kept, and the alert arrives.
- [ ] Run a job (`run_all.py`) on PF-01, and when it finishes, a test run that includes PF-01. Both should pass. Android lets one automation tool drive a phone at a time, so a test run first stops any uiautomator2 server a job left behind. If PF-01 still fails straight after a job with an error about UI automation or the Maestro driver, note the error, since that check needs a real phone to confirm.

## 8. Schedules

- [ ] On **Tests**, add a schedule called Nightly, every day at a quiet hour (2:00 AM), in your time zone, with your flows. Press **Run now** once. It runs, and the alert says `UI tests (Nightly) …`.
- [ ] If you have a script to run regularly, add a job schedule for it on **Jobs** the same way and press **Run now**.
- [ ] The next morning, the Nightly row shows how it went, and the alert came overnight.

## 9. Recovery drills

Do each once now, so a real failure isn't the first time.

- [ ] Unplug one phone's cable. Within 10 minutes (the health check) the alert says only 9 of 10 phones are online, and the Phones page says which one. Plug it back in.
- [ ] On **Host** (or **Power cycle hub** in the Phones header), press **Power-cycle the hub**. All phones come back as **Ready** in about a minute, and the live tiles reconnect by themselves.
- [ ] Start a test run, then restart the dashboard (`sudo systemctl restart pf-dashboard`). The run shows **Cut off by a restart**, and the phones are free again.
- [ ] Reboot the host from the **Host** page. The dashboard, adb and STF come back by themselves, and schedules carry on.
- [ ] Unplug the UPS from the wall for 30 seconds. Nothing restarts, and the phones stay connected.

## 10. Weekly upkeep

- [ ] Run `pf-reboot-all` once a week (it restarts the phones one per minute). A Jobs schedule can't do it, since it's a host command; add it to the lab user's crontab instead: `crontab -e`, then `0 4 * * 0 /usr/local/bin/pf-reboot-all --yes` (without `--yes` it waits for a yes that cron can't give, and cancels).
- [ ] Glance at the **Health** charts for a phone that runs hotter than the rest, or a battery that drains.
- [ ] Run the installer again about once a month to update adb and the dashboard. It keeps your files and settings.
- [ ] Check `df -h /`. Test results keep the last 50 runs and builds keep the last 3 per app, so disk use should stay flat.
