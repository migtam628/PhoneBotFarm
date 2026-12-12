# Wall, Focus and full-screen views Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** No phone-count limit anywhere, a Wall and a Focus view with a switcher, and a full-screen layout.

**Architecture:** Server caps become settings and thumbnail captures get a queue. The browser decides how many tiles are live with one pure budget module and one hook used by every grid of tiles. Layout choices (grid fit, full-screen detection, shortcuts) are pure functions with Node tests, wired into React.

**Tech Stack:** FastAPI and pytest (`dashboard/server`), React 19, Vite and TypeScript with Node's built-in test runner (`dashboard/web`), Playwright with system Chrome (`tests/e2e_chrome.py`), Rust and Tauri 2 (`desktop`).

**Spec:** `docs/superpowers/specs/2026-12-12-wall-views-fullscreen-design.md`

## Global Constraints

- Three pull requests in order; each is merged when all checks are green (standing instruction).
- Rebuild and commit `dashboard/web/dist` whenever web source changes; CI fails if it is out of date.
- Do not run prettier on `App.tsx`, `Host.tsx` or `Login.tsx`.
- Web tests use erasable TypeScript only (`node --test --experimental-strip-types tests/*.test.ts`).
- Commits end with the `Co-Authored-By` and `Claude-Session` lines from the system reminder; PR bodies end with the generated-with line and session link. Commit on the right branch (`git branch --show-current` first).
- Server tests: `/tmp/dashvenv/bin/python -m pytest` from `dashboard/server`. Never run the downloaded scrcpy jar.
- Wall stream profile stays `wall` (360 px, 10 fps, 700 kbps). No new profile.

## Review Focus

- 100 phones on the Phones page or the Wall: no more than the budget stream at once, and no burst of 100 screen captures.
- A phone that goes warm, offline or rotated while on the wall: its tile says why and does not use up a live slot.
- A hidden tab streams nothing and, when shown again, comes back without a stampede.
- Typing on a phone, in the type box, or with a Spanish AltGr keyboard never triggers a view shortcut or loses a character.
- One phone, no phones, and a landscape phone: the grid and tiles still look right.
- Resizing the window or leaving full screen mid-view restores the normal layout.

---

## PR 1: no cap on phones and the live budget

### Task 1: Caps become settings

**Files:** Modify `dashboard/server/app/config.py`, `dashboard/server/app/services/stream.py`, `dashboard/server/tests/test_stream.py`.

**Interfaces:**
- Produces: `Settings.wall_max: int` (`PF_WALL_MAX`, default 0), `Settings.focus_max: int` (`PF_FOCUS_MAX`, default 4); `stream.session_cap(profile: str) -> int` (0 means no cap).

- [ ] Write failing tests in `test_stream.py`: `test_wall_has_no_cap_by_default` (6 phones attach as `wall`, 3 as `focus`, none refused), `test_wall_cap_setting` (`write_conf({"PF_WALL_MAX": "2"})`, third wall attach raises `limit`), `test_focus_cap_default_is_four`, and update `test_limits`, `test_sync_over_the_wall_limit_is_reported` and `test_ws_over_the_limit_is_4429_with_the_reason_first` to monkeypatch `stream.session_cap` instead of `MAX_SESSIONS`. `test_sync_follows_more_than_32_phones` (40 fake phones follow without a limit; use the fake-lab helper from Task 3).
- [ ] Run; expect FAIL (no `session_cap`).
- [ ] Implement: read the two settings in `config.settings()`; replace `MAX_SESSIONS` with `session_cap`; `attach` refuses only when the cap is non-zero and reached, with the existing messages; `SYNC_MAX = 500`; `MAX_CONCURRENT_STARTS = 6`.
- [ ] Run the stream tests; expect PASS. Commit.

### Task 2: Thumbnail capture queue

**Files:** Modify `dashboard/server/app/services/phones.py`, `dashboard/server/tests/test_dashboard.py`.

**Interfaces:** Produces: `phones.THUMB_PARALLEL = 3`; `phones.screenshot` for widths up to 320 runs through a gate and shares one capture between simultaneous requests for the same phone.

- [ ] Failing tests: `test_thumbnails_capture_three_at_a_time` (30 fake phones, `FAKE_DELAY` set, count the peak of overlapping `screencap` calls in the fake adb log; peak must be at most 3) and `test_two_requests_for_one_phone_share_a_capture` (one `screencap` logged for two simultaneous `/thumb.jpg` calls).
- [ ] Run; expect FAIL.
- [ ] Implement a semaphore re-created when the running loop changes (the tests start a new loop per run) and a dict of in-flight tasks per serial, removed when done.
- [ ] Run; expect PASS. Commit.

### Task 3: Other maxima and a bigger fake lab

**Files:** Modify `dashboard/server/app/services/uitests.py`, `dashboard/server/app/routes/other.py`, `dashboard/server/tests/conftest.py`, `dashboard/server/tests/test_uitests.py`, `dashboard/server/tests/test_dashboard.py`.

**Interfaces:** Produces: `conftest.many_phones(n: int) -> list[str]` writes `n` cool online fake phones into the fake adb's device list and returns their serials.

- [ ] Failing tests: `test_runner_accepts_more_than_ten_at_a_time` (`set_settings(25, 30)`), `test_expected_phones_can_be_above_100` (`PUT /api/settings` with `expected: 500`).
- [ ] Run; expect FAIL.
- [ ] Implement: `uitests.set_settings` accepts `parallel >= 1` ("Run at least 1 phone at a time."); `LabSettings.expected` becomes `ge=1, le=1000`; add `many_phones` and use it in Task 1's test.
- [ ] Run the whole server suite; expect PASS. Commit.

### Task 4: The live budget

**Files:** Create `dashboard/web/src/liveBudget.ts`, `dashboard/web/tests/liveBudget.test.ts`.

**Interfaces:**
- Produces: `BUDGET_START = 24`, `BUDGET_MIN = 6`; `interface BudgetState { budget: number; badSince: number | null; goodSince: number | null }`; `startBudget(tiles: number): BudgetState`; `stepBudget(s: BudgetState, health: { live: number; slow: number }, tiles: number, nowMs: number): BudgetState`; `interface TileWant { serial: string; visible: boolean; pinned: boolean; ticked: boolean; wasLive: boolean; lastUsed: number }`; `chooseLive(tiles: TileWant[], budget: number): Set<string>`; `snapshotEverySeconds(tiles: number): number`.

- [ ] Failing tests: start is `min(tiles, 24)` and never more than the tile count; with most live tiles slow for 15 s the budget drops by a quarter (not below 6); healthy for 30 s grows by 4 (not above the tile count); a short bad spell changes nothing; `chooseLive` never picks invisible tiles, puts pinned first (most recently used first), then ticked, then visible in order, prefers tiles that were live, and returns at most `budget`; `snapshotEverySeconds(10)` is 30, `(100)` is 50.
- [ ] Run; expect FAIL. Implement the functions as pure code. Run; expect PASS. Commit.

### Task 5: `useLiveTiles` on every grid

**Files:** Create `dashboard/web/src/components/useLiveTiles.ts`; modify `dashboard/web/src/pages/Phones.tsx`, `dashboard/web/src/pages/Screen.tsx`, `dashboard/web/src/pages/Settings.tsx`, `dashboard/web/src/api.ts` if the settings shape grows.

**Interfaces:** Produces: `useLiveTiles(serials: string[], opts: { enabled: boolean; ticked?: Set<string> }): { live: Set<string>; budget: number; register(serial: string, el: Element | null): void; pin(serial: string, on: boolean): void; report(serial: string, fps: number): void; stampSeconds: number }`.

- [ ] Implement the hook with IntersectionObserver for visibility, the budget from Task 4 (pinned in `localStorage` as `pf-live-budget` when the person picks a number in Settings, "Auto" otherwise; reads wrapped in try/catch), health from `report` (a tile is slow when its fps stays under 60% of 10 for 15 s), and `stampSeconds` from `snapshotEverySeconds`.
- [ ] Use it in `Phones.tsx` (`stream` becomes `live.has(serial)` per tile; the refresh stamp uses `stampSeconds`; tiles under the pointer are pinned on hover or focus) and in the Screen strip; add an "Auto or a number" control to Settings.
- [ ] `npm run build` and `npm test` (from `dashboard/web`); expect PASS. Commit with the rebuilt `dist`.

### Task 6: Real-Chrome check with 40 phones, docs, PR

**Files:** Modify `dashboard/server/tests/e2e_chrome.py`, `README.md`, `docs/production-checklist.md` only if the wall is mentioned.

- [ ] Add a check "40 phones: all tiles exist, at most the budget are live, hovering one makes it live": start a second lab with `many_phones(40)`, open the Phones page, count tiles, canvases and `ws` streams (the fake scrcpy logs connections), hover tile 40 and expect it live within 5 s.
- [ ] Run `python tests/e2e_chrome.py`; expect all PASS.
- [ ] Update the README line about "10 phones at a time" if present. Push, open the PR, wait for CI and the review, fix findings, merge pinned to the tested sha, confirm main CI.

---

## PR 2: Wall and Focus views

### Task 7: Grid fit

**Files:** Create `dashboard/web/src/gridFit.ts`, `dashboard/web/tests/gridFit.test.ts`.

**Interfaces:** Produces: `fitGrid(n: number, width: number, height: number, opts?: { aspect?: number; gap?: number; minTile?: number }): { cols: number; rows: number; tileWidth: number; tileHeight: number; scroll: boolean }` (defaults: aspect 9/19.5, gap 8, minTile 72).

- [ ] Failing tests: 100 phones on 1920 x 1080 gives 20 x 5 and a tile close to 96 x 208 (allow for the gap); 1 phone is as big as the height allows; 0 phones gives 0 columns; 10 phones on a tall narrow window picks fewer columns; when the best tile is under `minTile` wide, `scroll` is true and the tile is `minTile` wide.
- [ ] Run; expect FAIL. Implement by trying every column count. Run; expect PASS. Commit.

### Task 8: Wall view, switcher and routes

**Files:** Create `dashboard/web/src/pages/Wall.tsx`, `dashboard/web/src/components/ViewSwitch.tsx`; modify `dashboard/web/src/pages/Screen.tsx`, `dashboard/web/src/App.tsx`.

**Interfaces:** Consumes: `fitGrid`, `useLiveTiles`. Produces: `default function WallView()`; `ViewSwitch({ view: "wall" | "focus"; onChange })`; the last view in `localStorage` key `pf-screen-view` (try/catch).

- [ ] `/screen` renders the Wall; `/screen/<serial>` renders Focus as today. Remove the redirect to the first phone. The Screen nav item goes to the remembered view.
- [ ] Wall: a container measured with ResizeObserver, tiles from `fitGrid`, each tile a button (click opens Focus) with the tape label, battery and temperature chip, the sync tick, and the live or snapshot picture; header text "N phones, M live"; an offline or warm tile shows why.
- [ ] Focus gets the switcher in its page head and otherwise stays the same. `npm run build`, `npm test`; commit with `dist`.

### Task 9: Real-Chrome check, docs, PR

- [ ] Add e2e checks: `/screen` shows a tile for every fake phone; clicking a tile opens Focus; the switcher goes back; the choice is remembered after a reload.
- [ ] Run e2e; expect PASS. Update README. PR, CI, review, merge, confirm main.

---

## PR 3: full-screen layout, shortcuts, tray item

### Task 10: Full-screen and shortcut logic

**Files:** Create `dashboard/web/src/fullScreen.ts`, `dashboard/web/tests/fullScreen.test.ts`.

**Interfaces:** Produces: `interface FullScreenEnv { fullscreenElement: boolean; displayModeFullscreen: boolean; innerWidth: number; innerHeight: number; screenWidth: number; screenHeight: number; manual: boolean }`; `isFullScreenLayout(e: FullScreenEnv): boolean`; `type Shortcut = "wall" | "focus" | "fullscreen" | "prev" | "next"`; `matchShortcut(e: { ctrlKey: boolean; altKey: boolean; metaKey: boolean; altGraph: boolean; code: string }): Shortcut | null`.

- [ ] Failing tests: true for the Fullscreen API, for display mode, for a window within 2 px of the screen, and for `manual`; false for a normal window and for a window 3 px smaller than the screen; `Ctrl+Alt+Digit1/Digit2/KeyF/BracketLeft/BracketRight` map to the five shortcuts; no match without Ctrl or without Alt, with Meta, with AltGraph, or for other codes.
- [ ] Run; expect FAIL. Implement. Run; expect PASS. Commit.

### Task 11: The layout, bar, filmstrip and shortcuts in the page

**Files:** Create `dashboard/web/src/components/useFullScreen.ts`; modify `dashboard/web/src/App.tsx`, `dashboard/web/src/pages/Screen.tsx`, `dashboard/web/src/pages/Wall.tsx`.

- [ ] `useFullScreen(): { on: boolean; toggle(): void }` re-evaluates on `resize` and `fullscreenchange`; the toggle sets the manual flag and also requests browser fullscreen when allowed. `Shell` hides the sidebar, bottom bar and page padding when `on`.
- [ ] Top bar: view switcher, "N phones, M live", a Full screen button; it hides after 3 s without pointer movement and returns on movement or at the top edge. Focus in this layout: vertical filmstrip on the left, tools panel on the right with a hide button. Shortcuts handled in a capture-phase `keydown` listener before keys reach the phone.
- [ ] `npm run build`, `npm test`; commit with `dist`.

### Task 12: Tray item "Full screen"

**Files:** Modify `desktop/core/src/lib.rs`, `desktop/src-tauri/src/lib.rs`, `dashboard/server/tests/test_desktop_app.py` if it lists menu rows.

**Interfaces:** Produces: `MenuModel` gains `full_screen_enabled: bool` (true only while the dashboard is running); the app toggles `window.set_fullscreen(!window.is_fullscreen()?)` for the "dashboard" window, opening it first if needed.

- [ ] Failing core test `full_screen_is_offered_only_when_the_dashboard_runs`. Run; expect FAIL. Implement the model change and the menu item. `cargo test --locked -p phonebotfarm-core` and `cargo build --locked -p phonebotfarm-desktop`; expect PASS. Commit.

### Task 13: Real-Chrome check, docs, PR

- [ ] e2e checks: the full-screen layout turns on with `requestFullscreen` and off on exit; the sidebar is hidden while on; each shortcut switches views; typing a letter in Focus reaches the fake phone and does not change the view.
- [ ] Run e2e; expect PASS. Update `desktop/README.md` and README. PR, CI, review, merge, confirm main. End with a report for Miguel's Mac test (full screen by the green button, live count at 100 phones if he has them).
