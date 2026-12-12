# Wall, Focus and full-screen views, with no cap on phones

Date: 2026-12-12. Status: waiting for Miguel's approval. Miguel's answers so far: build the three steps below in order; he expects to watch up to 100 phones on one screen.

## Why

Miguel wants the dashboard to work like a control room. In full screen, the page should use the whole display, he should be able to switch between views of the phones, and the number of phones should never be a reason for the dashboard to say no. The lab starts at 10 phones (3 are attached today), but he wants room for far more.

Today the Phones page is a live rack: every phone is a live tile, with the management tools (select, rename, hub port, install) around it. The Screen page shows one big phone, with a strip of small live phones under "Control all phones". Neither is made to fill a screen or to cope with many phones. The server refuses an 11th live wall tile and a 3rd full-size stream, "Control all" stops at 32 phones, the UI test runner stops at 10 phones at a time, the "expected phones" setting stops at 100, and the browser has no idea how many video decoders it can run. Snapshots have no limit either: 100 phones asking for a picture at once would start 100 screen captures on the host.

## Goals

- **No fixed phone limit anywhere.** No count makes the dashboard refuse to show, control or test a phone. What limits it is measured load, and the dashboard adapts to that instead of stopping. The only counts left are how many full-size streams are open at once (4, a setting) and a sanity ceiling on "Control all" (500). Neither limits how many phones the lab can have.
- **Wall view** on the Screen page: every phone in one grid that sizes its tiles to fill the screen, with no management clutter. The Phones page keeps its rack (labels, hub ports, installs) and gets the same live budget, so it stays smooth with 100 phones too. At 100 phones on a 1920 x 1080 display each tile is about 96 x 208 px (20 across, 5 down), so all 100 fit without scrolling. A 4K display gives about 192 x 416. A click opens the Focus view.
- **Focus view:** what exists today (one big phone, tools, "Control all phones"), plus a filmstrip of the other phones.
- **A view switcher** (Wall | Focus) on the Screen page, and keyboard shortcuts that work while a phone has the keyboard.
- **Full-screen layout:** when the window is full screen, the sidebar, page padding and headers disappear, the view fills the display, and a slim bar (view switcher, counts, exit) hides when idle. It switches on by itself in a browser (F11, the Fullscreen API) and in the Mac and Tauri app (green button), and can be switched on by hand.
- **Tray item "Full screen"** in the desktop app.

## Non-goals

- Several windows or monitors, one window per phone, recording, or changes to stream quality or the scrcpy protocol.
- Groups, tags or pages of phones. A wall that scrolls is enough for now.
- A server that merges all phones into one video. Rejected below.
- Changing what "expected phones" (`PF_EXPECTED`, default 10) means. It is the number the health check alerts on, a setting and not a limit. Only its maximum changes (100 to 1000).

## Anti-goals (a failure even if it technically works)

- Opening 100 live decoders at once and freezing the Mac.
- A count that makes something fail with "too many".
- Phones left hot because the wall streams more than anyone can watch. The "warm phone" protection stays.
- Typing on a phone triggering a view switch, or a view switch eating a key meant for the phone.

## Constraints

- No new dependencies. React 19, Vite and TypeScript on the web side; the stream code, scrcpy v5.0.1 and its wire format stay as they are.
- WebCodecs and the wall need the page to be a secure context; nothing about that changes.
- The sidebar and page frame are in `App.tsx`, which must not be run through prettier. `dist/` is rebuilt and committed with every web change.
- Real decoder limits and real full-screen behaviour can only be measured on Miguel's Mac. CI uses fake phones and Chrome.

## Approaches

1. **Remove the caps and stream everything live.** Simple, but 100 live decoders and 100 H.264 streams (about 70 Mbps) freeze a browser and are no use over Tailscale. Rejected.
2. **A live budget plus snapshots (chosen).** The browser decides how many tiles are live. The rest show a snapshot that refreshes slowly, and become live when you point at them. The budget starts small and grows while the page stays smooth, so it settles at what the machine can really do.
3. **A server-side mosaic.** The host decodes every phone and encodes one picture. The host has two cores, would need a video encoder it doesn't ship, and tiles would lose per-phone control. Rejected.
4. **Paged wall (for example 20 phones per page).** Easy, but hides phones and doesn't use a big screen. Left for later.

## Design

### 1. No cap on phones

**Server.**
- The wall cap (`MAX_SESSIONS["wall"] = 10`) goes. The focus cap goes from 2 to 4, because each full-size stream is about 8 Mbps and works the phone's video encoder hard. Both become settings in `phonebotfarm.conf` (`PF_WALL_MAX`, default 0 = no limit; `PF_FOCUS_MAX`, default 4) so a host that struggles can be capped without a code change.
- "Control all" (`SYNC_MAX = 32`) goes: followers are server-side wall sessions, so the limit was only a guard. A ceiling of 500 stays as a sanity check against a runaway request.
- The queue that starts phone-side servers (3 at a time) stays, raised to 6, so a big wall fills in over seconds. A phone that waits is shown as "Starting", not refused.
- The UI test runner's "1 to 10 phones at a time" becomes "1 or more"; the default stays 4. The "expected phones" setting's maximum goes from 100 to 1000.
- **Snapshots:** screen captures for thumbnails run at most 3 at a time (a queue), and two requests for the same phone at once share one capture. A big wall's pictures arrive over a few seconds and never start 100 captures together.
- The `limit` error and the "The wall can show N phones" text stay for the case where someone sets `PF_WALL_MAX`.

**Browser.**
- **Live budget.** A pure state machine (`liveBudget.ts`) holds how many tiles may be live. It starts at 24, or at the tile count if smaller. It drops by a quarter when most live tiles report well under their expected frame rate for 15 seconds. It grows by 4 every 30 seconds while they are healthy. It never goes below 6. A setting on the Settings page can pin it ("Auto" or a number).
- **Who is live.** Tiles that are scrolled into view (IntersectionObserver) come first. Within those: the tile under the pointer or in focus, then ticked tiles ("Control all"), then the rest in grid order. When a tile is promoted and the budget is full, the live tile that was last used is demoted.
- **Snapshots.** A tile that isn't live shows `/api/phones/<serial>/thumb.jpg`, refreshed every 30 seconds, or every half second per phone when there are more than 60 (`snapshotEverySeconds(n)`), so the host's capture queue never falls behind. Offscreen tiles load lazily. A phone that is offline or warm shows why, as today.
- **Where it applies.** One hook, `useLiveTiles(serials, options)`, is used by the Phones page rack, the Wall view and the "Control all" strip, so every grid of live tiles obeys the same budget.
- Tiles keep using the existing `wall` stream profile (360 px, 10 fps, 700 kbps). No new profile, so a phone never runs two servers for the same tile.

### 2. Views

- `/screen` is the Wall. `/screen/<serial>` is the Focus view, as today. The last view used is remembered in this browser, and opening the Screen page from the nav goes to it.
- The page head gets a segmented control: **Wall | Focus**. Focus with no phone picked opens the last one used, or the first ready phone.
- **Wall tile:** the phone's tape label, a battery and temperature chip, the sync tick, and the live picture or snapshot. Click opens Focus. Header: "100 phones, 24 live".
- **Tile size** comes from one pure function, `fitGrid(n, width, height, aspect) -> { cols, rows, tileWidth }`, which tries every column count and keeps the one with the biggest tile. It also gives the minimum size (about 72 px wide) below which the grid scrolls instead.
- **Focus view in the normal layout** is unchanged except for sharing the same switcher. In the full-screen layout the "Control all phones" strip becomes a vertical filmstrip on the left, and the tools (type box, buttons, diagnostics) move into a panel on the right that can be hidden.

### 3. Full-screen layout

- `isFullScreenLayout()` is a pure function of `{ fullscreenElement, displayModeFullscreen, innerWidth, innerHeight, screenWidth, screenHeight, manual }`. It is true when the Fullscreen API is active, `(display-mode: fullscreen)` matches, or the window is within 2 px of the screen's size (that is what the Mac green button and F11 give, even where the Fullscreen API is absent). A hook re-evaluates on `resize` and `fullscreenchange`.
- A manual **Full screen** button on the Screen page requests browser fullscreen and also sets "fill the window" (the layout without OS fullscreen). Where the browser refuses the request, fill-the-window still works.
- When the layout is on, `Shell` in `App.tsx` drops the sidebar, bottom bar and page padding, and the Screen page takes the whole viewport (`100dvh`). The top bar auto-hides after 3 seconds of no pointer movement and returns when the pointer moves or reaches the top edge.
- **Shortcuts** (`e.code`, so Mac option characters don't matter): Ctrl+Alt+1 Wall, Ctrl+Alt+2 Focus, Ctrl+Alt+F full-screen layout, Ctrl+Alt+[ and Ctrl+Alt+] previous and next phone. All need Ctrl and Alt together, which the phone's keyboard capture never sends as typing, and they are handled before keys go to the phone. They are ignored while AltGraph is active, so on a Spanish keyboard on Windows AltGr+1 and AltGr+[ still type their characters on the phone.
- **Desktop app:** a tray item "Full screen" toggles the window's full screen from Rust (no new web-to-app channel, so the page still has no way to call the app). The window keeps the native green button.

## What is left to the builder

Tile and snapshot styling, the exact health thresholds for the live budget (tuned in CI with fake phones and by Miguel on the Mac), wording of the captions, and the shape of the settings control.

## Tests

- Pure functions in Node: `fitGrid`, the live budget, the live-tile chooser, `isFullScreenLayout`, the shortcut matcher.
- Server: more than 10 wall sessions and more than 2 full-size streams attach with the default settings; `PF_WALL_MAX` and `PF_FOCUS_MAX` still refuse past their number with the old message; "Control all" with 40 phones; the test runner accepts more than 10.
- The fake test lab gets a phone-count setting so tests can run 40 and 100 fake phones.
- Chrome end to end: with 40 fake phones, all tiles appear, no more than the budget are live, hovering promotes a tile, the view switcher and shortcuts work, and the full-screen layout switches on and off (by the Fullscreen API and by resizing the window to the screen).
- Not testable here, for Miguel on the Mac: how many live tiles it holds before the budget steps down, and whether the green button switches the layout inside the Tauri window.

## Order of work

Three pull requests, each merged when its checks are green: (1) no cap and the live budget, (2) Wall and Focus views with the switcher, (3) the full-screen layout, shortcuts and tray item.
