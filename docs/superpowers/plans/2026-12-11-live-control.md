# Live Control Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Put a scrcpy-speed live view and control of all 10 phones, control of all of them from one main screen, and the hub smart plug into the PhoneBotFarm dashboard.

**Architecture:** The dashboard runs scrcpy's server jar on a phone through `adb`, reads its H.264 packets over an adb-forwarded socket, and relays them over a cookie-authenticated WebSocket to the browser. The browser decodes with WebCodecs onto a canvas and sends input back as JSON, which the server turns into scrcpy control messages. Sync control makes the server copy the main screen's input to the control sockets of the other phones. A pure protocol module is shared by the session manager and tested against an independent fake phone written from the scrcpy source.

**Tech Stack:** FastAPI/Starlette WebSockets and asyncio subprocesses (server), React 19 / Vite 8 / Tailwind 4 / TypeScript with WebCodecs (web), pytest with a fake `adb` and a fake scrcpy server, `node --test` for web logic, Playwright on the system Chrome in CI only.

**Spec:** `docs/superpowers/specs/2026-12-11-live-control-design.md` (read it first; this plan only records the decisions it leaves open).

**scrcpy source of truth:** tag v5.0.1. A shallow clone is at `/tmp/ref/scrcpy-src` (re-clone with `git clone --depth 1 --branch v5.0.1 https://github.com/Genymobile/scrcpy` if it is gone). Files that define the wire format: `server/src/main/java/com/genymobile/scrcpy/{DesktopConnection,device/Streamer,control/ControlMessage,control/ControlMessageReader,Options}.java`.

## Global Constraints

- scrcpy is pinned to **v5.0.1**. The jar is `https://github.com/Genymobile/scrcpy/releases/download/v5.0.1/scrcpy-server-v5.0.1`, 733930 bytes, SHA-256 `764eb6f79811d5211fe9df341120882ba9994c7a61b897d7bf3fb662e53bc536`. A version mismatch is a plain error, never a silent fallback.
- Wire format: a 4-byte codec id (h264 = `0x68323634`), then 12-byte packets. Packet flags: session `1<<63`, config `1<<62`, key frame `1<<61`. The session packet carries width and height. Scroll values use the range -16 to 16.
- WebCodecs only, which needs a secure context (https or localhost). No fallback decoder: plain `http://` gets a clear message that points to `pf-view`.
- Browser-to-server input is JSON. Profiles: `wall` is small, about 10 fps, about 0.7 Mbit/s, view-only for browsers (its control socket is written only by sync control); `focus` is large, up to 60 fps, about 8 Mbit/s, with control. The two never share a stream.
- Streams run only while someone watches: start on the first viewer, stop 5 seconds after the last. A wall stream does not start on a phone at or above `temp_warn`.
- Sync control is off every time the page opens and is clearly shown while on. It copies input server-side to the phones the person ticked, never copies touch or scroll to a phone rotated differently from the main phone, and reports every phone it skips with the reason.
- The WebSocket checks the same `pf_session` cookie as the API and rejects a wrong Origin.
- The dashboard never kills or restarts the shared adb server for streaming.
- Out of scope: audio, camera, recording, a native window, checking that synced phones end up identical, per-port hub power, the PDF guides and equipment sheet.
- Same behavior on Ubuntu, macOS and Windows. `.ps1` files stay ASCII. Do not run prettier on `App.tsx`, `Host.tsx` or `Login.tsx`. Rebuild and commit `dashboard/web/dist` whenever web source changes.
- Never execute the downloaded jar locally. Never `rm` a path built from an unguarded shell variable.
- Commits keep the repo default author (`Claude <noreply@anthropic.com>`; do not pass `-c user.name`) and end with these two lines:
  `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>` and `Claude-Session: https://claude.ai/code/session_012A9SoSokiPoRzXPiCGr5Jr`.
  The PR body ends with `🤖 Generated with [Claude Code](https://claude.com/claude-code)` and the session link `https://claude.ai/code/session_012A9SoSokiPoRzXPiCGr5Jr`. Open the PR; leave merging to Miguel.

## Review Focus

Failure modes the spec implies but a straight reading of it would not test. Each has a test in the owning task.

1. **A stalled browser tab** (backgrounded, slow link) must not stall the other viewers or grow server memory. Expected: its queue is bounded, it skips to the next key frame, others are unaffected. (Task 3)
2. **A phone rotates mid-stream.** A second session packet with new dimensions arrives; input must scale to the new size, the canvas must resize, and under sync a follower rotated differently from the main phone must not get touches. (Tasks 3, 4, 6)
3. **A tab closes, or sync is switched off, with a finger held down.** The main phone and every follower must get the matching `up`, never a stuck touch. (Tasks 3, 4)
4. **A synced phone silently falls behind.** Offline, reconnecting, too warm, over the limit or rotated: it is skipped, the person is told which phone and why, and the other phones are unaffected. (Task 4)
5. **Opening the wall, or switching sync on for 9 phones, starts them all at once.** Concurrent starts are capped at 3 so the host and adb are not swamped. (Task 3)

---

## File Structure

| File | Responsibility |
|---|---|
| `dashboard/server/app/services/scrcpy_proto.py` (new) | Pure bytes in/out: packet parser, control-message encoders, pinned constants. No I/O. |
| `dashboard/server/app/services/stream.py` (new) | Session manager: start/stop the phone-side server, fan-out, GOP cache, input translation, recovery, sync control. |
| `dashboard/server/app/routes/stream.py` (new) | WebSocket `/api/stream/{serial}` and `GET /api/stream/status`. |
| `dashboard/server/app/config.py`, `app/main.py` (modify) | `Settings.scrcpy_jar`, router wiring, shutdown of sessions. |
| `dashboard/server/tests/fake_scrcpy.py`, `fixtures/clip.h264` (new) | Fake phone-side server written from the v5.0.1 source; a 30-frame Annex B clip. |
| `dashboard/server/tests/fake_adb.py`, `conftest.py` (modify) | `push`, `forward`, `sha256sum`, long-running `app_process`; `stream_lab` and `scrcpy` fixtures. |
| `dashboard/server/tests/test_scrcpy_proto.py`, `test_fake_scrcpy.py`, `test_stream.py` (new) | Server tests. |
| `dashboard/server/tests/e2e_chrome.py` (new) | Real-Chrome check for CI (not collected by pytest). |
| `dashboard/web/src/stream/{annexb,protocol,keymap,touch,sync,player}.ts` (new) | Browser logic; all but `player.ts` are pure and unit-tested. |
| `dashboard/web/src/components/StreamCanvas.tsx`, `HubPlug.tsx`, `src/hubPlug.ts` (new) | Canvas component; plug header and banner. |
| `dashboard/web/src/pages/Screen.tsx`, `Phones.tsx` (modify) | Focus view with sync and the strip; live wall. |
| `dashboard/web/tests/{annexb,protocol,keymap,touch,sync,hubPlug,player}.test.ts` (new) | Web unit tests. |
| `install.sh`, `install-mac.sh`, `install.ps1`, `.github/workflows/checks.yml`, `README.md`, `docs/production-checklist.md` (modify) | Jar fetch and verify, `tailscale serve`, CI steps, docs. |

Run server tests from `dashboard/server` with the interpreter that has `requirements.txt` installed (locally `/tmp/dashvenv/bin/python -m pytest ...`).

---

### Task 1: Protocol module

**Files:**
- Create: `dashboard/server/app/services/scrcpy_proto.py`
- Test: `dashboard/server/tests/test_scrcpy_proto.py`

**Interfaces:**
- Produces (all big-endian, all in `scrcpy_proto`):
  - `VERSION = "5.0.1"`, `JAR_SHA256 = "764eb6f7..."` (full hash from Global Constraints), `CODEC_H264 = 0x68323634`
  - `class Packet(NamedTuple): kind: str  # "session"|"config"|"key"|"delta"`, `pts_us: int`, `data: bytes`, `width: int = 0`, `height: int = 0`
  - `class PacketParser`: `feed(self, chunk: bytes) -> list[Packet]`, buffers partial packets; `session` packets fill `width`/`height`
  - `touch(action: int, pointer_id: int, x: int, y: int, w: int, h: int, pressure: float, buttons: int = 0) -> bytes` (32 bytes; action 0 down, 1 up, 2 move; pressure 0..1 stored as u16, `1.0` = `0xffff`)
  - `scroll(x: int, y: int, w: int, h: int, dx: float, dy: float, buttons: int = 0) -> bytes` (21 bytes; each value clamped to ±16, stored as `round(v/16*32768)` clamped to i16)
  - `keycode(action: int, code: int, repeat: int = 0, meta: int = 0) -> bytes` (14 bytes)
  - `text(s: str) -> bytes` (type 1, u32 length, UTF-8; raises `ValueError` over 300 bytes), `set_clipboard(seq: int, s: str, paste: bool) -> bytes` (type 9), `back_or_screen_on(action: int) -> bytes` (type 4, 2 bytes), `reset_video() -> bytes` (`b"\x11"`)

- [ ] **Step 1: Write the failing tests** in `test_scrcpy_proto.py`. Hand-build expected bytes from the layouts in `ControlMessageReader.java`; do not call the encoder to build them.

```python
def test_touch_layout():
    b = touch(0, 3, 540, 1200, 1080, 2400, 1.0)
    assert len(b) == 32 and b[0] == 2 and b[1] == 0
    assert b[2:10] == (3).to_bytes(8, "big") and b[10:14] == (540).to_bytes(4, "big")
    assert b[22:24] == b"\xff\xff"                       # pressure 1.0
def test_touch_up_pressure_zero(): assert touch(1, 0, 1, 1, 10, 10, 0.0)[22:24] == b"\0\0"
def test_scroll_range():            # dy=1.0 -> 2048, -16 -> -32768, 20 clamps to 32767
def test_keycode_layout():  assert keycode(0, 4) == bytes([0, 0]) + ...   # type, action, keycode, repeat, meta
def test_text_limit():      with pytest.raises(ValueError): text("a" * 301)
def test_parser_session_config_key_delta():   # session 1080x2400, then config, key, delta packets built by hand
def test_parser_split_reads():                # same bytes fed one byte at a time give the same packets
def test_parser_pts_is_low_61_bits():         # flags never leak into pts_us
```

- [ ] **Step 2: Run to confirm failure** — `python -m pytest tests/test_scrcpy_proto.py -v` → FAIL (`ModuleNotFoundError`).
- [ ] **Step 3: Implement the module** as specified above. The parser reads a 12-byte header; if bit 63 is set it is a session packet (u32 flags, u32 width, u32 height) and carries no payload, otherwise u64 `ptsAndFlags` plus u32 size and then `size` bytes. Config beats key if both bits were ever set.
- [ ] **Step 4: Run to confirm pass** — same command → all PASS.
- [ ] **Step 5: Commit** — `git add` both files; message `Live control: scrcpy v5.0.1 wire protocol`.

---

### Task 2: Fake phone

**Files:**
- Create: `dashboard/server/tests/fake_scrcpy.py`, `dashboard/server/tests/fixtures/clip.h264`, `dashboard/server/tests/test_fake_scrcpy.py`
- Modify: `dashboard/server/tests/fake_adb.py`, `dashboard/server/tests/conftest.py`

**Interfaces:**
- Consumes: `scrcpy_proto.PacketParser`, `CODEC_H264` (only in `test_fake_scrcpy.py`; the fake itself imports nothing from `app`, so it is an independent oracle).
- Produces:
  - Fixture `clip.h264`: 144x256 baseline Annex B, 30 frames, key frame every 10, no B-frames, SPS/PPS repeated. Generate once and commit: `ffmpeg -f lavfi -i testsrc2=size=144x256:rate=30 -frames:v 30 -c:v libx264 -profile:v baseline -level 3.0 -x264-params keyint=10:min-keyint=10:scenecut=0:bframes=0:repeat-headers=1 -f h264 clip.h264`.
  - `fake_adb.py` new commands (all logged to `$FAKE/log` like existing ones): `-s S push LOCAL REMOTE` (marks `$FAKE/pushed/S`), `-s S shell sha256sum PATH` (prints the pinned hash plus path if pushed, else `No such file or directory`, exit 1), `-s S forward tcp:0 localabstract:NAME` (picks a free port, writes it to `$FAKE/scrcpy/S.port`, prints it), `-s S forward --remove tcp:PORT`, and `-s S shell CLASSPATH=... app_process / com.genymobile.scrcpy.Server VERSION k=v ...` which calls `fake_scrcpy.serve(serial, version, options)` and blocks.
  - `fake_scrcpy.serve(serial: str, version: str, options: dict[str, str]) -> int`: if `version != "5.0.1"` print the same style of error scrcpy prints and return 1; else listen on the port in `$FAKE/scrcpy/S.port`; on the first connection send the dummy byte, a 64-byte null-padded device name `fake-S`, the codec id; then, per `max_fps` option (overridable with env `FAKE_SCRCPY_FPS`), send a session packet, a config packet (SPS+PPS from the clip) and the clip's access units in a loop with correct key/delta flags. When `control=true`, accept a second connection, decode its messages with its own reader (written from `ControlMessageReader.java`) and append one JSON object per message to `$FAKE/scrcpy/S.control.jsonl`, e.g. `{"type":"touch","action":0,"pointer":3,"x":540,"y":1200,"w":1080,"h":2400,"pressure":65535}`. Exits when the video socket closes. Files `$FAKE/scrcpy/S.rotate` (touch it to make the fake send a second session packet 256x144; remove it to rotate back) and `$FAKE/unplugged/S` (exit as a dead phone) are the test hooks.
  - conftest: `stream_lab` fixture that overwrites `$FAKE/devices` with four cool, online phones `R58X0101AAA`, `R58X0102BBB`, `R58X0103CCC`, `R58X0104DDD` (31.0 °C, battery 80) and returns `["R58X0101AAA", ...]` as `P1..P4` in tests; the existing `DEVICES` list has warm, hot and unauthorized phones and must not change. A `scrcpy` fixture object with `control(serial) -> list[dict]`, `rotate(serial)`, `unrotate(serial)`, `clear()`, and a stub jar written to the temp state folder so `settings().scrcpy_jar` exists.

- [ ] **Step 1: Write the failing test** `test_fake_scrcpy.py::test_fake_streams_clip_and_records_touch`: start the fake through `fake_adb.py` (`forward`, then `app_process` as a subprocess), connect a raw socket to the printed port, read the dummy byte, 64-byte name and codec id, feed the rest to `PacketParser`, assert the first packets are `session` (144x256), `config`, `key`, then `delta`s with keys at every 10th frame; open the control socket, send `proto.touch(0, 3, 72, 128, 144, 256, 1.0)`, assert `control(P1)[-1] == {"type":"touch","action":0,"pointer":3,"x":72,"y":128,"w":144,"h":256,"pressure":65535}`. Add `test_fake_rejects_wrong_version` (exit code 1, message names the expected version).
- [ ] **Step 2: Run to confirm failure** — `python -m pytest tests/test_fake_scrcpy.py -v` → FAIL.
- [ ] **Step 3: Implement** the fixture, `fake_scrcpy.py`, the `fake_adb.py` commands and the conftest additions as specified. Existing tests must still pass.
- [ ] **Step 4: Run** — `python -m pytest -q` (whole server suite) → all PASS.
- [ ] **Step 5: Commit** — `Live control: fake scrcpy phone for tests`.

---

### Task 3: Session manager

**Files:**
- Create: `dashboard/server/app/services/stream.py`
- Modify: `dashboard/server/app/config.py` (`Settings.scrcpy_jar -> Path`: `<state folder>/scrcpy-server-5.0.1.jar`, using the state-folder constant `config.py` already defines per OS)
- Test: `dashboard/server/tests/test_stream.py`

**Interfaces:**
- Consumes: `scrcpy_proto` (Task 1), `adb.run/check`, `phones.status()/resolve()/temp_level()`, `procs.spawn/end_group`, the fake and `stream_lab` from Task 2.
- Produces in `stream`:
  - `class StreamError(Exception)`: `.reason` one of `"jar-missing" "version" "warm" "offline" "limit" "start-failed" "device-lost"`, `.detail: str`
  - `PROFILES: dict[str, Profile]` with `Profile(max_size, max_fps, bit_rate, control, iframe_s)` — `wall = Profile(360, 10, 700_000, True, 1)`, `focus = Profile(1280, 60, 8_000_000, True, 2)`; `MAX_SESSIONS = {"wall": 10, "focus": 2}`; `IDLE_STOP_SECONDS = 5.0`; `RECOVER_SECONDS = 120.0`; `MAX_CONCURRENT_STARTS = 3`; `VIEWER_QUEUE = 120`
  - `async def attach(serial: str, profile: str, *, internal: bool = False) -> Viewer` — starts the session if none; raises `StreamError`. An `internal` viewer is queued no frames; it exists so sync control can write input to a `wall` session and keep it running.
  - `async def detach(viewer: Viewer) -> None`
  - `class Viewer`: `async next() -> bytes | dict`; `async send(msg: dict) -> None`; `info() -> dict` (`serial, profile, state, width, height`); `on_change(cb: Callable[[], None]) -> None` (called when the session's state or size changes)
  - `def sessions() -> list[dict]` (`serial, profile, viewers, state, width, height`); `async def shutdown() -> None`
  - Messages to browsers (the browser wire format, consumed by Tasks 5–7): binary `kind u8 | pts_us u64 BE | data` with kind 0 config, 1 key, 2 delta; binary `3 | width u32 | height u32` for a session packet; dicts `{"t":"hello","name":str,"profile":str}`, `{"t":"status","state":"starting"|"waiting"|"running"}`, `{"t":"closed","reason":str,"detail":str}`, `{"t":"pong","n":int}`, and (Task 4) `{"t":"sync",...}`.
  - Browser-to-server `Viewer.send` messages: `{"t":"touch","a":"down"|"move"|"up","id":0-9,"x":0..1,"y":0..1}`, `{"t":"scroll","x","y","dx","dy"}`, `{"t":"key","a":"down"|"up","code":int}`, `{"t":"text","s":str}` (ASCII goes to `text()`; anything else to `set_clipboard(paste=True)`), `{"t":"paste","s":str}`, `{"t":"wake"}`, `{"t":"ping","n":int}`, and (Task 4) `{"t":"sync","serials":[str]}`. Fractions are scaled by the latest session packet's size and clamped. On a `wall` session, a browser viewer's `send` is ignored except `ping`; only `internal=True` viewers may write input.

  Late joiners are served from a cache of the config packet plus every frame since the latest key frame (no `reset_video`); the short key-frame interval is passed as `video_codec_options=i-frame-interval=<iframe_s>`.

**Start sequence** (`_start`, under a global `asyncio.Semaphore(MAX_CONCURRENT_STARTS)`): jar missing → `jar-missing`; `adb shell sha256sum` the phone copy and `push` only if it differs; `adb forward tcp:0 localabstract:scrcpy_<scid>`; spawn `adb shell CLASSPATH=... app_process / com.genymobile.scrcpy.Server 5.0.1 scid=<8 hex> log_level=info tunnel_forward=true audio=false control=<bool> video_bit_rate=<n> max_size=<n> max_fps=<n> clipboard_autosync=false video_codec_options=...` through `procs.spawn`; connect to the forwarded port retrying 50 times at 100 ms; read dummy byte, 64-byte name, codec id (must equal `CODEC_H264`). Stop: close sockets, `procs.end_group(pid, grace=1.0)`, `adb forward --remove`. If the process's output mentions a version mismatch, raise reason `"version"`.

- [ ] **Step 1: Write the failing tests** in `test_stream.py` (async tests via `asyncio.run` or the existing pattern; use the `stream_lab` and `scrcpy` fixtures; `P1..P4` are the serials `stream_lab` returns):
  - `test_first_viewer_starts_and_receives_session_config_key`: `v = await attach(P1,"wall")`; first items are `{"t":"hello"}`, session bytes `3|144|256`, config (kind 0), then kind 1 before any kind 2.
  - `test_fanout_two_viewers_one_phone_server`: two attaches, log shows exactly one `app_process` and one `push`; both receive frames.
  - `test_late_joiner_gets_config_and_key_first`.
  - `test_idle_stop_after_last_viewer`: detach both, `monkeypatch IDLE_STOP_SECONDS=0.2`, session list empty after 0.5 s, fake process gone, log has `forward --remove`; a reattach within the delay keeps the same session.
  - `test_second_session_does_not_repush_jar`.
  - `test_warm_phone_refuses_wall_but_not_focus`: rewrite `$FAKE/devices` so P1 is 41.5 °C → `attach(P1, "wall")` raises reason `warm`; `focus` succeeds.
  - `test_missing_jar_is_plain_error` (reason `jar-missing`) and `test_version_mismatch_is_plain_error` (monkeypatch the version argument to `"5.0.0"`; reason `version`).
  - `test_limits`: with `MAX_SESSIONS` monkeypatched to `{"wall": 2, "focus": 1}`, a 3rd wall and a 2nd focus attach on distinct phones raise `limit`.
  - `test_unplug_replug_recovers_viewer`: touch `unplugged/P1`; viewer gets `{"t":"status","state":"waiting"}`; remove the file; within 10 s the viewer gets a new session packet and frames; with `RECOVER_SECONDS=0.5` it ends with `closed` reason `device-lost`.
  - `test_focus_input_bytes`: send touch down, move, up at (0.5, 0.5); `scrcpy.control(P1)` shows touch actions 0, 2, 1 at x=72, y=128 of 144x256, pressure 65535 then 0; scroll, key and wake decode correctly; `text "é"` and `paste "ñandú"` both arrive as `set_clipboard` with paste true; `text "abc"` arrives as `text`; a browser viewer on a `wall` session is ignored.
  - **Review Focus 1** `test_stalled_viewer_does_not_stall_others`: `FAKE_SCRCPY_FPS=500`; viewer A never calls `next()`; viewer B reads 200 frames at full speed without gaps; A's queue length ≤ `VIEWER_QUEUE`; draining A yields a key frame (or session packet) before any delta.
  - **Review Focus 2** `test_rotation_changes_input_scale`: `scrcpy.rotate(P1)`; after the new session packet (`3|256|144`) a touch at (0.5, 0.5) is recorded as `x=128,y=72,w=256,h=144`.
  - **Review Focus 3** `test_detach_with_finger_down_sends_up`: touch down then `detach` without `up`; control log ends with an `up` action for that pointer.
  - `test_two_viewers_use_different_pointer_ids`: both send `down id 0`; recorded pointer ids differ; each viewer's `up` releases its own.
  - **Review Focus 5** `test_start_storm_is_capped`: spy on the start step; four simultaneous attaches with `MAX_CONCURRENT_STARTS` monkeypatched to 2 never run more than 2 starts at once.
- [ ] **Step 2: Run to confirm failure** — `python -m pytest tests/test_stream.py -v` → FAIL (`ModuleNotFoundError: app.services.stream`).
- [ ] **Step 3: Implement `stream.py` and `Settings.scrcpy_jar`.** Per-viewer queue is bounded by `VIEWER_QUEUE`; on overflow clear it, set a flag, and skip deltas until the next key or session packet. Pointer slots are allocated per session from the first free of 0–9 for each `(viewer, id)` pair. Recovery loop: on process exit or socket close while viewers remain, send `status waiting`, poll `adb devices` every 2 s up to `RECOVER_SECONDS`, restart, resend the session packet; a `StreamError` of reason `version` or `jar-missing` is never retried. `shutdown()` stops every session. Detaching any viewer releases the pointers it still holds.
- [ ] **Step 4: Run** — `python -m pytest tests/test_stream.py tests/test_scrcpy_proto.py tests/test_fake_scrcpy.py -v` → all PASS, then `python -m pytest -q` for the full suite.
- [ ] **Step 5: Commit** — `Live control: stream session manager`.

---

### Task 4: Sync control

**Files:**
- Modify: `dashboard/server/app/services/stream.py`
- Test: `dashboard/server/tests/test_stream.py` (add)

**Interfaces:**
- Consumes: Task 3's `attach(..., internal=True)`, `detach`, `Viewer.info()/on_change()`, per-session pointer slots, and the wall session's control socket.
- Produces: a browser-to-server message `{"t":"sync","serials":[str]}`, accepted only from `focus` viewers (an empty list turns sync off; the main phone's own serial in the list is ignored; serials go through `phones.resolve`); and a server-to-browser event `{"t":"sync","active":[serial],"skipped":[{"serial":str,"reason":"warm"|"offline"|"limit"|"waiting"|"rotated"|"start-failed"}]}`, sent after every sync message and again whenever a follower's state or size changes.

**Behavior:** on a sync message, for each listed serial not yet followed, `attach(serial, "wall", internal=True)`; a `StreamError` puts it in `skipped` with its own reason. Followers no longer listed are `detach`ed (which lifts their held fingers). Every `touch`, `scroll`, `key`, `text`, `paste` and `wake` the main viewer sends is applied to the main session and then to each follower, using the same translation code and each follower's own size. A follower whose state is not `running` is skipped as `waiting`. For `touch` and `scroll` only, a follower whose orientation (width < height) differs from the main phone's is skipped as `rotated`; keys still go. When the main viewer detaches, all of its followers are detached. A browser still watching a follower's wall tile keeps that session running after sync ends.

- [ ] **Step 1: Write the failing tests** (`P1` main, `P2`–`P4` followers):
  - `test_sync_copies_input_to_followers`: sync `[P2, P3]`, send touch down/move/up at (0.25, 0.75), a key and a `paste "ñ"`; each of `control(P1)`, `control(P2)`, `control(P3)` shows the same sequence with identical fields; `control(P4)` is empty.
  - `test_sync_event_lists_active_and_skipped`: the first `sync` event has `active == [P2, P3]` and `skipped == []`.
  - **Review Focus 4** `test_sync_reports_skipped_and_recovers`: unplug P3 → event lists `{"serial":P3,"reason":"waiting"}` and P2 still gets input; replug → P3 is active again and gets input. Rewrite devices so P4 is 41.5 °C → `{"serial":P4,"reason":"warm"}`. With `MAX_SESSIONS` wall limit 2 and two followers → the third is `limit`.
  - **Review Focus 2** `test_sync_skips_rotated_follower_for_touch_only`: `scrcpy.rotate(P2)` → event lists P2 `rotated`; touch goes to P1 and P3 only; a key still reaches P2; `unrotate` → P2 active and receives touch.
  - **Review Focus 3** `test_sync_off_lifts_fingers_everywhere`: finger down, send `sync []` → `up` recorded on P2 and P3; and `test_leader_disconnect_with_sync_sends_up_everywhere`: finger down, detach the main viewer → `up` on P1, P2 and P3.
  - `test_followers_get_no_frames_but_share_the_session`: an internal viewer's queue stays empty while a browser wall viewer on P2 receives frames from the same single phone-side server (`app_process` count for P2 is 1); after sync ends the wall viewer keeps the session alive past `IDLE_STOP_SECONDS`.
  - `test_sync_ignored_from_wall_viewer_and_unknown_serial` (a wall viewer's sync message does nothing; an unknown serial is reported `offline`).
  - `test_sync_keeps_order_per_follower`: 50 moves arrive in order on every follower.
  - Switching sync on for three followers at once respects `MAX_CONCURRENT_STARTS` (reuse the Task 3 spy).
- [ ] **Step 2: Run to confirm failure** — `python -m pytest tests/test_stream.py -k sync -v` → FAIL.
- [ ] **Step 3: Implement** as described. Register `on_change` on each follower's viewer so the sync event is re-sent on a state or size change, debounced to at most once per 200 ms.
- [ ] **Step 4: Run** — `python -m pytest -q` and `python -m pyflakes app tests` → clean.
- [ ] **Step 5: Commit** — `Live control: sync one main screen to many phones`.

---

### Task 5: WebSocket route, auth, wiring

**Files:**
- Create: `dashboard/server/app/routes/stream.py`
- Modify: `dashboard/server/app/main.py` (include the routers; call `stream.shutdown()` in the lifespan teardown)
- Test: `dashboard/server/tests/test_stream.py` (add)

**Interfaces:**
- Consumes: `stream.attach/detach/Viewer`, `StreamError`, `auth.token_valid`, `auth.COOKIE`, `phones.resolve`.
- Produces: `routes.stream.router` (HTTP, mounted with `Depends(auth.require_auth)` like the others) with `GET /api/stream/status -> {"version": "5.0.1", "jar": bool, "sessions": [...]}`; and `routes.stream.ws_router` (mounted without the dependency, because `require_auth` takes a `Request`) with `WS /api/stream/{ident}?profile=wall|focus`. Close codes: 4401 not signed in, 4403 bad Origin, 4404 unknown phone, 4429 limit; other `StreamError`s are sent as the `closed` JSON event, then a normal close. Origin rule: the Origin's `netloc` must equal the `Host` header (or `X-Forwarded-Host` when present); a missing Origin is rejected. Browser JSON messages (including `sync`) go to `Viewer.send`; `ping` is answered with `pong` by the manager.

- [ ] **Step 1: Write the failing tests** with `client.websocket_connect(url, headers={"origin": "http://testserver"})`:
  - `test_ws_requires_login` (anon fixture → close 4401), `test_ws_wrong_origin_rejected` (4403, signed-in client, `origin: http://evil.example`), `test_ws_missing_origin_rejected`, `test_ws_unknown_phone_4404`.
  - `test_ws_streams_binary_and_json`: receive `hello` text, a binary session frame, then key frame bytes; send a `ping` and get `pong` with the same `n`; send a touch and see it in `scrcpy.control`.
  - `test_ws_sync_event_roundtrip`: a focus socket sends `{"t":"sync","serials":[P2]}` and receives the `sync` event; a touch then reaches P1 and P2.
  - `test_ws_closes_session_on_disconnect` (idle stop runs after the socket closes).
  - `test_status_endpoint_needs_login_and_lists_sessions`.
  - `test_csp_allows_same_origin_websocket`: assert the response header's `connect-src` still contains `'self'` (Chrome is verified by Task 9; widen to `ws: wss:` only if Task 9 shows it blocked).
- [ ] **Step 2: Run to confirm failure** — `python -m pytest tests/test_stream.py -k "ws or status or csp" -v` → FAIL.
- [ ] **Step 3: Implement the routes and wiring.** One receiver task and one sender task per socket; either ending cancels the other and calls `detach`.
- [ ] **Step 4: Run** — full suite `python -m pytest -q` and `python -m pyflakes app tests` → clean.
- [ ] **Step 5: Commit** — `Live control: authenticated stream WebSocket`.

---

### Task 6: Browser protocol layer

**Files:**
- Create: `dashboard/web/src/stream/{annexb,protocol,keymap,touch,sync}.ts`, `dashboard/web/src/hubPlug.ts`
- Test: `dashboard/web/tests/{annexb,protocol,keymap,touch,sync,hubPlug}.test.ts`
- Modify: `dashboard/web/package.json` (`"test": "node --test --experimental-strip-types tests/*.test.ts"`)

**Interfaces:**
- Produces (pure functions; import the way `tests/screenMath.test.ts` does):
  - `annexb.ts`: `splitNalus(data: Uint8Array): Uint8Array[]` (handles 3- and 4-byte start codes); `codecFromSps(sps: Uint8Array): string` (`"avc1.42c01e"` from SPS bytes 1–3, where `sps[0]` is the NAL header); `withConfig(config: Uint8Array, key: Uint8Array): Uint8Array` (config prepended to a key frame)
  - `protocol.ts`: `parseFrame(buf: ArrayBuffer): {kind:"session",width,height} | {kind:"config"|"key"|"delta", ptsUs: number, data: Uint8Array}` (format from Task 3); `parseEvent(text: string): {t:"hello",...} | {t:"status",state} | {t:"closed",reason,detail} | {t:"pong",n} | {t:"sync",active: string[], skipped: {serial: string, reason: string}[]}`; `touchMsg(a, id, x, y)`, `scrollMsg`, `keyMsg`, `textMsg`, `pasteMsg`, `pingMsg(n)`, `syncMsg(serials: string[])` returning the JSON strings Task 3 and Task 4 expect
  - `touch.ts`: `class PointerSlots { slot(browserId: number): number | null; release(browserId: number): void }` (0–9, null when all ten are down); `pictureFraction(clientX, clientY, canvasRect, videoW, videoH): {x:number,y:number}|null` built on `screenMath.containedRect/toFraction` (null outside the picture)
  - `keymap.ts`: `androidKey(e: {code: string; key: string; ctrlKey: boolean; metaKey: boolean; altKey: boolean}): number | null` — Enter 66, Backspace 67, Tab 61, Escape 4 (back), arrows 19–22, Home 3 via `Home`, Delete 112, Space 62, `PageUp` 92, `PageDown` 93; printable single characters return `null` (they travel as text); anything with ctrl/meta/alt returns `null`, so Ctrl+R, F5 and F12 stay with the browser
  - `sync.ts`: `skipReasonText(reason: string): string` (`warm` "too warm", `offline` "offline", `waiting` "reconnecting", `rotated` "rotated", `limit` "too many streams", `start-failed` "could not start", anything else "skipped"); `syncSummary(followers: number, skipped: number): string` — `"Controlling 10 phones"` for 9 followers and 0 skipped, `"Controlling 8 phones, 2 skipped"` for 9 followers and 2 skipped (the main phone counts, skipped ones do not)
  - `hubPlug.ts`: `bannerFor(offline: number, plugConfigured: boolean): string | null` — null under 3 offline; with a plug, a message that suggests the power cycle; without one, a message that points to Settings

- [ ] **Step 1: Write the failing tests.** Include: `splitNalus` on a mixed 3/4-byte stream; `codecFromSps` on the SPS taken from `server/tests/fixtures/clip.h264` equals the codec string `ffprobe` reports for it (check once, hard-code); `parseFrame` on hand-built buffers for all four kinds; `parseEvent` for each event including a `sync` event; `syncMsg(["a","b"])` is `{"t":"sync","serials":["a","b"]}`; `PointerSlots` hands out 0..9 then `null`, reuses a released slot; `pictureFraction` returns centre `{0.5,0.5}` for the middle of a letterboxed canvas and `null` in the bars, and with swapped video dimensions maps the same click differently (rotation); `androidKey` table above, `Ctrl+R` → null, `Ctrl+V` → null; every `skipReasonText` value above; `syncSummary(9,0)`, `syncSummary(9,2)`, `syncSummary(0,0) === "Controlling 1 phone"`; `bannerFor(2,true) === null`, `bannerFor(3,true)` mentions power, `bannerFor(3,false)` mentions Settings.
- [ ] **Step 2: Run to confirm failure** — `cd dashboard/web && npm test` → FAIL.
- [ ] **Step 3: Implement the six modules** to the signatures above.
- [ ] **Step 4: Run** — `npm test` → all PASS (new and existing).
- [ ] **Step 5: Commit** — `Live control: browser stream protocol, input mapping`.

---

### Task 7: Browser player, focus view with sync, wall, plug header

**Files:**
- Create: `dashboard/web/src/stream/player.ts`, `dashboard/web/src/components/StreamCanvas.tsx`, `dashboard/web/src/components/HubPlug.tsx`
- Modify: `dashboard/web/src/pages/Screen.tsx`, `dashboard/web/src/pages/Phones.tsx`, `dashboard/web/src/api.ts` (types only if needed), rebuilt `dashboard/web/dist/`
- Test: `dashboard/web/tests/player.test.ts`

**Interfaces:**
- Consumes: Task 6 modules, `api()`, `usePoll`, `navigate`, `PowerStatus` (existing in `api.ts`), the existing `/api/power*` routes.
- Produces:
  - `player.ts`: `streamSupport(env: {isSecureContext: boolean; hasVideoDecoder: boolean}): {ok: boolean; message: string}` (message mentions `pf-view` when not ok); `class StreamPlayer(opts: {url: string; canvas: HTMLCanvasElement; onState(s: "connecting"|"live"|"waiting"|"closed"|"unsupported", detail?: string): void; onStats(s: {fps: number; rttMs: number | null}): void; onEvent(e: ParsedEvent): void})` with `start()`, `stop()`, `send(msg: string)`. Decoder: `optimizeForLatency: true`, Annex B (no `description`), wait for a key frame, drop incoming deltas whenever `decodeQueueSize > 3` until the next key frame, paint only the newest `VideoFrame` with `requestAnimationFrame`, resize the canvas on every session packet. Reconnect with backoff 0.5 s doubling to 5 s unless the close code is 4401/4403/4404 or the reason is `warm`/`jar-missing`/`version`. A ping every 2 s feeds `rttMs`. `onEvent` fires for every JSON event so the page can resend its sync list after each `hello`.
  - `StreamCanvas({serial, profile, interactive, onEvent?, playerRef?})`: wraps the player; on `interactive` it maps pointer events (with `setPointerCapture`), wheel, keydown/up (via `androidKey`; printable keys as `text`) and `Ctrl+V` (reads the clipboard and sends `paste`) to messages. Shows the `unsupported` / `warm` / `waiting` states as plain text.
  - `Screen.tsx`: the focus view uses `StreamCanvas profile="focus" interactive`, shows `fps` and `rttMs` labeled "link delay" (not latency), keeps the Back/Home/Recents, power, volume, wake controls (wired to key messages), and falls back to the existing screenshot loop when the player reports `unsupported` or the first connect fails. **Sync:** a "Control all phones" switch, off on every visit; beside the main screen, a strip of the other phones as `StreamCanvas profile="wall"` tiles, each with a tick box (all online phones ticked by default; the tick choice is kept in `sessionStorage` per tab); while on, a banner from `syncSummary`, and each skipped tile shows `skipReasonText`. Switching the switch or a tick sends `syncMsg(ticked serials)`; the page resends it after every `hello` event. Clicking a strip tile navigates to `/screen/<that serial>` and keeps the ticks.
  - `Phones.tsx`: each `PhoneTile` shows `StreamCanvas profile="wall"` in place of `thumb.jpg` (keep the thumb as the fallback image while connecting or when unsupported); a click still navigates to `/screen/<serial>`; a Pause/Resume button for the whole wall; wall streams detach when `document.visibilityState` is hidden.
  - `HubPlug.tsx` in the Phones page header: state, watts, a "Power cycle hub" button that asks for confirmation then `POST /api/power/cycle {seconds: 10}`; `bannerFor(offlineCount, configured)` above the wall; with no plug it says where to add one and links to `/settings`.

- [ ] **Step 1: Write the failing test** `tests/player.test.ts::test_unsupported_when_insecure` for `streamSupport` (there is no component test harness; Task 9's Chrome script covers the pages). Run `npm test` → FAIL.
- [ ] **Step 2: Implement `streamSupport`**, then `player.ts`, `StreamCanvas.tsx`, `HubPlug.tsx` and the page changes. Use the `frontend-design` skill's restraint: no new visual language, match the existing Tailwind tokens and tile geometry.
- [ ] **Step 3: Run** — `cd dashboard/web && npm test && npm run build && npx tsc --noEmit` → all pass; the page behavior is checked in Task 9.
- [ ] **Step 4: Commit** the source together with the rebuilt `dist/` — `Live control: player, wall, focus view with sync, hub plug header`.

---

### Task 8: Installers, HTTPS, CI install checks, docs

**Files:**
- Modify: `install.sh`, `install-mac.sh`, `install.ps1`, `.github/workflows/checks.yml`, `README.md`, `docs/production-checklist.md`
- Test: `dashboard/server/tests/test_stream.py` (add)

**Interfaces:**
- Consumes: the pinned URL, size and SHA-256 from Global Constraints; each installer's existing state-folder variable (`STATE_DIR` / `$StateDir`); `Settings.scrcpy_jar` (Task 3) for the file name `scrcpy-server-5.0.1.jar`.
- Produces: a new `step_scrcpy` (shell) / `Install-ScrcpyStep` (PowerShell) in each installer, run after the Maestro step; a `tailscale serve --bg <DASH_PORT>` call inside each installer's existing Tailscale step that runs only when `tailscale status` succeeds, with a printed note about enabling HTTPS certificates in the admin console.

- [ ] **Step 1: Write the failing test** `test_installers_pin_the_same_jar`: reads the three installers from the repo root and asserts each contains `scrcpy_proto.VERSION`, `scrcpy_proto.JAR_SHA256` and the download URL.
- [ ] **Step 2: Run to confirm failure** — `python -m pytest tests/test_stream.py::test_installers_pin_the_same_jar -v` → FAIL.
- [ ] **Step 3: Implement the steps.** Download to a temp name, verify with `sha256sum` / `shasum -a 256` / `Get-FileHash`, then move into place; skip when the file already exists with the right hash; a bad hash deletes the temp file and fails the install with a one-line message. Keep `.ps1` ASCII. Add a CI step to each of the three install jobs, next to the "Maestro is installed" step: the jar exists in the state folder and its hash matches. Docs: a live-control section in `README.md` (what it does, sync control and its limits, HTTPS via Tailscale, the one-time admin-console step, `pf-view` for plain http, jar pin and how to upgrade it) and a plug entry plus the "wall tiles pause on warm phones" note in `docs/production-checklist.md`.
- [ ] **Step 4: Run** — `python -m pytest -q` (the new test passes), and `shellcheck install.sh install-mac.sh` if available. The PowerShell parse and the real installs run in CI (Task 9).
- [ ] **Step 5: Commit** — `Live control: installers fetch and verify the scrcpy server, serve over HTTPS`.

---

### Task 9: Real-Chrome check, PR, CI

**Files:**
- Create: `dashboard/server/tests/e2e_chrome.py`
- Modify: `.github/workflows/checks.yml` (new job `live-control-chrome`, ubuntu-24.04 only)

**Interfaces:**
- Consumes: everything above. `e2e_chrome.py` builds its own temp lab exactly the way `conftest.py` does (fake adb path in `ADB`, `FAKE`, `PF_DIR`, `STATE`, `CONF`, a stub jar, a password hash, the four cool phones from `stream_lab`), starts `uvicorn app.main:app --port <free>` as a subprocess, drives the system Chrome with Playwright (`channel="chrome"`; `http://127.0.0.1` counts as a secure context so WebCodecs works), and always stops the processes it started.

- [ ] **Step 1: Write the script** with these checks, each printing a one-line PASS/FAIL and exiting non-zero on any failure: sign in; the wall shows 4 canvases; at least 3 canvases have non-blank pixels within 10 s (read with `getImageData`); `GET /api/stream/status` lists wall sessions; click a tile → URL is `/screen/<serial>` and a focus canvas paints; mouse down/move/up on the focus canvas produce matching `touch` records at the expected fractions in `$FAKE/scrcpy/<serial>.control.jsonl`; typing `é` produces a `set_clipboard` with paste; pressing Escape produces the Back key (keycode 4); Ctrl+R is not forwarded; **sync:** the switch is off on load, switching it on shows "Controlling 4 phones", a tap on the main canvas appears in all four control logs, un-ticking one tile stops it receiving input, rotating one phone (`rotate` hook) shows "rotated" on its tile and the banner counts it as skipped; navigating back to the wall and pressing Pause empties `sessions` within 8 s (sync ended, nobody watching); the header says there is no smart plug configured; the page reports no console errors, including no CSP violation.
- [ ] **Step 2: Run locally** — `pip install playwright` (no browser download; use `channel="chrome"` against `/usr/bin/google-chrome`), then `python tests/e2e_chrome.py` → PASS. If the CSP blocks the WebSocket, change `connect-src` in `main.py` to `'self' ws: wss:`, rerun `test_csp_allows_same_origin_websocket`, and say so in the PR.
- [ ] **Step 3: Add the CI job** (checkout, setup-python, install requirements and `playwright`, run the script) and make it a required neighbor of the other jobs in `checks.yml`.
- [ ] **Step 4: Verify everything** — `python -m pytest -q`, `python -m pyflakes app tests`, `cd dashboard/web && npm test && npm run build` with a clean `git status -- dist`, and the e2e script.
- [ ] **Step 5: Push the branch, open the PR (do not merge)** — title `Live control: scrcpy-speed view and control in the dashboard`; body: what it does, the one-time Tailscale HTTPS step, that sync copies input and does not verify results, that real latency is unmeasured until Miguel runs it on the phones, test results, and the attribution lines. Poll CI until Ubuntu, macOS, Windows, web, shell and the Chrome job are green; fix and push until they are.

---

## Self-review notes

- **Spec coverage:** focus view (T3, T6, T7), wall (T3, T7), sync control with skipped reasons, rotation, held fingers and the strip (T4, T6, T7, T9), idle stop and warm pause (T3), plug header, banner, recovery (T3 recovery test, T6 `bannerFor`, T7 `HubPlug`), auth and Origin (T5), installers and HTTPS (T8), docs (T8), fake phone and Chrome CI (T2, T9), pinned jar and mismatch error (T1, T3, T8), non-ASCII paste (T3, T9), link-delay readout labeled correctly (T7).
- **Types:** the browser wire format and JSON input messages are defined once in Task 3 (sync message and event in Task 4) and consumed by Tasks 5–7 under the same names; `Packet.kind` uses `session/config/key/delta` throughout; skip reasons are the same six strings in Task 4 and Task 6.
- **Plan decisions the spec left open:** GOP-cache late join instead of `reset_video`; `wall` opens a control socket but only internal sync viewers write to it; key-frame interval 1 s wall, 2 s focus; limits 10 wall / 2 focus; drop threshold `decodeQueueSize > 3`; jar at `<state folder>/scrcpy-server-5.0.1.jar`; 3 concurrent starts; banner at 3 or more offline phones; recovery window 120 s; sync events debounced to 5 per second; tick choices kept per tab.
- **Test lab:** the shared `DEVICES` list has a warm, a hot and an unauthorized phone, so the stream tests use their own `stream_lab` with four cool phones.
