# Live control: scrcpy-speed view and control in the dashboard

Date: 2026-12-11. Status: approved in chat on 2026-12-11. Miguel added one thing: the Kasa smart plug is part of the project, so it is in scope. Amended the same day at Miguel's request: sync control (one main screen drives many phones) is in scope; it was a non-goal before.

## Why

Miguel is building a 10-phone Galaxy A16 5G lab to test the MT Tech technician and client apps. The build diagram: Bosgame E2 mini PC, 17-port 96 W USB 3.2 hub, four USB fans, Ruckus AP, T-Mobile 5G gateway with VeloCloud, CyberPower UPS, and a Kasa smart plug for the hub. The dashboard already installs apps, runs Maestro UI tests, runs schedules and sends alerts. What is missing is control that feels instant.

Today the Screen page asks for a screenshot every 0.3 to 2.5 seconds and starts a separate `adb shell input` process for every tap, so it cannot feel like scrcpy. The scrcpy README claims about 35 to 70 ms. Miguel wants that feel inside the Device Manager, for all 10 phones, with the rest of the lab controls next to it.

## Goals

- **Focus view:** one phone, live video up to 60 fps, multi-touch, scroll, keys, typed text and paste. Paste is how accents such as é and ñ get through; the current text box strips everything that isn't ASCII.
- **Wall:** all 10 phones live at low resolution and frame rate, view-only. A click opens the focus view.
- **Sync control:** the focus view has a "Control all phones" switch. When on, everything done on the main screen (touch, scroll, keys, typed text, paste) is also done on the other phones the person has ticked, which are shown as a live strip beside it. Off by default, obvious while on, and every phone it skips is listed with the reason. The phones are the same model, so positions carry over as fractions of the screen.
- **Streams run only while someone watches.** The last viewer leaving stops the phone-side server. Wall streams do not start on phones at or above the warm temperature.
- **Hub plug on the Device Manager:** on/off state, watts, and a power-cycle button. After a cycle, the streams come back by themselves once the phones return.
- **Same behavior on Ubuntu, macOS and Windows hosts**, behind the existing sign-in.

## Non-goals

- Audio, camera, recording, file transfer. Maestro runs already record video.
- A native scrcpy window. `pf-view` stays as it is.
- Making the phones end up identical. Sync copies input; it does not check results. Maestro stays the way to run repeatable scripts across phones.
- A slower fallback decoder for plain `http://`. Those visitors get a clear message and `pf-view`.
- Per-port hub power. The plug cycles the whole hub, which is also how phones are hard-reset.
- Updating the PDF guides and the equipment sheet to the new hardware.

## Anti-goals (a failure even if it technically works)

- Streams left running with nobody watching, so the phones run hot.
- Stream endpoints reachable without the dashboard sign-in.
- A scrcpy update that quietly breaks the video. The version is pinned and a mismatch is a plain error.
- Input copied to phones without the person knowing, or copied to a phone that is offline, too warm or rotated without saying so.

## Constraints

- **WebCodecs needs a secure context** (https or localhost). On the mini PC's own monitor that is automatic. From other machines it needs HTTPS, which the installer sets up through `tailscale serve`. Turning on HTTPS certificates in the Tailscale admin console is a one-time step only Miguel can do.
- **scrcpy's wire format is internal and changes between versions.** Pinned to v5.0.1 with the jar's SHA-256 checked. The format was read from the v5.0.1 source, not from memory: a 4-byte codec id, then 12-byte packets. Packet flags: session `1<<63`, config `1<<62`, key frame `1<<61`. The session packet carries width and height. Scroll values use the range -16 to 16.
- **No phones here or in CI.** A fake phone-side server built from the v5.0.1 source stands in. Real latency can only be measured by Miguel on real hardware.
- The dashboard shares one adb server with everything else. It never kills or restarts it for streaming.
- Existing patterns hold: FastAPI with asyncio subprocesses, tests against a fake `adb`, a React app, CI on all three OSs, `.ps1` files stay ASCII.

## Approaches considered

| | Approach | Trade-off |
|---|---|---|
| **A (chosen)** | The dashboard runs scrcpy's server on the phone, relays the H.264 packets over a WebSocket, and the browser decodes with WebCodecs. | Most work, but one page for all 10 phones, no extra window, minimum added latency. Needs HTTPS or localhost. |
| B | Launch native scrcpy windows from the dashboard. | Cheapest, but windows open on the host's screen or need an SSH tunnel, cannot tile into a wall, and `pf-view` already does this. |
| C | A plus a Media Source fallback for plain `http://`. | Works anywhere, but adds roughly 100 ms or more and a muxer library, which defeats the point. |
| D | STF (JPEG screens, Docker). | Ubuntu only, about 1 GB, slower than H.264. Already optional. |

Sync control, approaches considered: **(chosen)** the server copies the main screen's input to the other phones' control sockets. Rejected: the browser sends to ten sockets itself (uneven delay between phones, dies with the tab, leaves fingers stuck on phones when it does); `adb shell input` per phone (the slow path this project exists to replace).

## Design

### Server (`dashboard/server/app/services/stream.py`, `routes/stream.py`)

- **Jar:** `scrcpy-server` v5.0.1 lives in the state folder. The installer downloads it and checks the SHA-256. The dashboard reports a clear error if it is missing.
- **Session:** one phone-side server per phone and profile, so a phone has at most one `wall` and one `focus` session (the wall and the focus page are normally never open in the same tab, so usually only one runs). Start it with `adb push` (only if the jar on the phone differs), `adb forward tcp:0 localabstract:scrcpy_<scid>`, then `adb shell CLASSPATH=... app_process / com.genymobile.scrcpy.Server 5.0.1 scid=... tunnel_forward=true audio=false ...`. Read the dummy byte, the 64-byte device name, the codec id, then packets. Control is a second connection.
- **Two profiles:** `wall` (small, about 10 fps, about 0.7 Mbit/s, view-only for browsers; its control socket is used only by sync control) and `focus` (large, up to 60 fps, about 8 Mbit/s, with control). The two never share a stream: that avoids restarting a running stream whenever a viewer of the other kind arrives.
- **Fan-out:** many browsers can watch one session. A late joiner gets the config packet and a key frame quickly, using scrcpy's reset-video message or a short key-frame interval (the builder picks the one that measures better).
- **Lifecycle:** start on the first viewer, stop 5 seconds after the last one leaves. A session that dies sends the viewers a close reason. Browsers reconnect with backoff.
- **Browser to server messages are JSON.** The server turns them into scrcpy control messages: touch with pointer ids, scroll, key, text, set-clipboard with paste. Coordinates are fractions of the picture; the server scales them to the screen size from the session packet.
- **Auth:** the WebSocket checks the same session cookie as the API and rejects a wrong Origin. Viewing and controlling need the same sign-in.

### Sync control (same server files)

- The main screen's browser sends one extra message, the list of phones to follow. The server attaches an internal viewer to each follower's `wall` session (so the session runs for as long as sync does, and obeys the same start, warm and limit rules) and applies every input message from the main screen to the main phone and to each follower. Positions are fractions, scaled to each follower's own screen size.
- A follower is skipped, and reported to the browser with a reason, when it is too warm, offline or reconnecting, over the session limit, or rotated differently from the main phone (touch and scroll only; keys still go). It rejoins by itself when it recovers.
- Turning sync off, or closing the tab, lifts any finger still held down on every follower. A browser still watching a follower's wall tile keeps that session alive.
- The strip shows the other phones, not the main one, so the main phone never runs a second stream.

### Browser (`dashboard/web/src/stream/`)

- A player: WebSocket, Annex B, WebCodecs `VideoDecoder` with `optimizeForLatency`. Wait for a key frame. If the decode queue backs up, drop frames until the next key frame. Paint only the newest frame to a canvas.
- Pointer events become touch (one pointer id each), wheel becomes scroll, keys become Android key codes, Ctrl+V becomes paste.
- The Screen page becomes the focus view. The old screenshot loop stays as the fallback when WebCodecs is missing or the stream fails.
- The Device Manager wall shows 10 live tiles with the phone name, state, battery and temperature.
- Sync in the focus view: a "Control all phones" switch, off on every visit, with a tick box on each strip tile (all online phones ticked by default) and a banner such as "Controlling 10 phones" or "Controlling 8 phones, 2 skipped". Skipped tiles say why. Clicking a strip tile makes it the main screen and keeps the ticks. The page resends the follower list after every reconnect, because the server forgets it with the connection.
- A small readout shows the link round trip and decoded frames per second. It is labeled as link delay, not glass-to-glass latency.

### Hub plug

The plug code and Settings form already exist (`services/power.py`). The Device Manager header gets the plug's state, watts and a power-cycle button with a confirmation. The recovery flow is: cycle, wait for phones to reappear in `adb devices`, restart the watched streams. If several phones are offline, a banner suggests the cycle. With no plug configured, the header says where to add it.

### Installer and HTTPS

- All three installers fetch and verify the jar.
- The Ubuntu, macOS and Windows installers run `tailscale serve --bg` for the dashboard port when Tailscale is up, and print the one admin-console step if HTTPS certificates aren't enabled yet.
- `README.md` and `docs/production-checklist.md` get a live-control section and a plug entry.

### Tests

- `tests/fake_scrcpy.py` speaks the phone side exactly as the v5.0.1 source does, plays a small real H.264 clip, and records the control bytes it receives. `fake_adb.py` learns `push`, `forward` and the long-running `app_process` command.
- Server tests cover the byte layouts, session start and stop, fan-out, late join, idle stop, the warm-phone pause, auth, the plug cycle recovery, and sync control (input reaching every follower, skipped followers with reasons, fingers released on exit).
- Web tests cover the Annex B and SPS parsing, the touch geometry and the key mapping.
- CI drives a real Chrome on the Ubuntu runner: sign in, open the wall, check that tiles paint, click, and check the fake server got the matching touch bytes.

## Calls I made (Miguel can overrule)

- Pin scrcpy v5.0.1 and check its SHA-256, instead of "latest".
- WebCodecs only, with HTTPS through `tailscale serve`; no fallback decoder.
- JSON for browser-to-server input; switch to binary only if measurement shows it matters.
- Wall tiles skip phones at or above the warm temperature setting.
- The wall defaults to live while the page is visible, with a pause button.
- Sync is copy-and-report, not a guarantee. Phones drift (a slower load, a pop-up on one), so the strip stays visible and skipped phones are named.
- Sync is off every time the page opens, and the choice of phones is remembered only per browser tab.
- The builder check was done by me reading the doc as the builder, because this session has no separate reviewer.

## Left to the builder

Exact encoder options per profile, the key-frame strategy for late joiners, the drop-frames threshold, the key map, the session limits (suggested: 10 wall, 2 focus), and where the jar lives per OS.
