#!/usr/bin/env python3
"""Real-Chrome check of live control: the dashboard runs against the fake phones and Chrome drives it.

Run from dashboard/server with the dashboard's Python (the one that has fastapi, uvicorn and pillow):

    pip install playwright          # no browser download: it uses the system Google Chrome
    python tests/e2e_chrome.py [--shots DIR]

It builds its own throwaway lab the way conftest.py does (fake adb, a stand-in scrcpy jar, a password,
four cool phones), starts `uvicorn app.main:app` on a free port, signs in with Chrome and checks the wall,
the focus view and sync control against what the fake phones recorded. Every check prints one PASS or
FAIL line; the exit code is 1 if any failed. http://127.0.0.1 counts as a secure context, so WebCodecs
works without https. It stops only the processes it started and removes its temp folder.

PF_CHROME=/path/to/chrome overrides the browser (default: Playwright's "chrome" channel).
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent
WEB_DIST = SERVER.parent / "web" / "dist"
# A real window is smaller than its screen (title bar, browser chrome). Headless Chrome reports screen == window
# unless told otherwise, which would turn the full-screen layout on by itself.
SCREEN = {"width": 1920, "height": 1200}
PASSWORD = "correct horse battery"
PHONES = {"PF-01": "R58X0101AAA", "PF-02": "R58X0102BBB", "PF-03": "R58X0103CCC", "PF-04": "R58X0104DDD"}
P1, P2, P3, P4 = PHONES.values()
LABEL = {serial: label for label, serial in PHONES.items()}
JAR_STAND_IN = b"stand-in for the real scrcpy server jar"
JAR_STAND_IN_SHA256 = hashlib.sha256(JAR_STAND_IN).hexdigest()  # plays the pinned jar for the dashboard and the fake phones


# ---------- the lab: the same pieces conftest.py builds ----------

def build_lab(root: Path) -> dict[str, str]:
    from PIL import Image

    fake, pf, state = root / "fake", root / "pf", root / "state"
    (fake / "screens").mkdir(parents=True)
    (fake / "unplugged").mkdir()
    (fake / "devices").write_text("".join(f"{s} device SM_A156U 310 80\n" for s in PHONES.values()))
    Image.new("RGB", (1080, 2340), (30, 60, 90)).save(fake / "screens" / "default.png")
    shutil.copy(HERE / "fake_adb.py", fake / "adb.py")
    shutil.copy(HERE / "fake_maestro.py", fake / "maestro.py")
    shutil.copy(HERE / "fake_scrcpy.py", fake / "fake_scrcpy.py")
    shutil.copy(HERE / "fixtures" / "clip.h264", fake / "clip.h264")
    pf.mkdir()
    (pf / "phones.csv").write_text("label,serial,hub_port,notes\n" + "".join(
        f"{label},{serial},{n},Galaxy A15\n" for n, (label, serial) in enumerate(PHONES.items(), 1)))
    (pf / "venv" / "bin").mkdir(parents=True)
    (pf / "venv" / "bin" / "python").symlink_to(sys.executable)
    conf = root / "phonebotfarm.conf"
    conf.write_text(f'# e2e conf\nPF_USER=tester\nPF_DIR={pf}\nPF_EXPECTED=4\nPF_TEMP_WARN=40\nPF_TEMP_UNPLUG=45\nALERT_URL=""\n')
    state.mkdir()
    (state / "scrcpy-server-5.0.1.jar").write_bytes(JAR_STAND_IN)
    env = dict(os.environ)
    env.update(FAKE=str(fake), FAKE_JAR_SHA256=JAR_STAND_IN_SHA256, ADB=str(fake / "adb.py"), PF_CONF=str(conf), PF_STATE_DIR=str(state),
               PF_WEB_DIST=str(WEB_DIST), PF_APPS_TICK="0", PF_SCHEDULE_TICK="0", PF_HEALTH_TICK="0",
               PF_MAESTRO=str(fake / "maestro.py"), NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
    r = subprocess.run([sys.executable, "-m", "app.auth", "set-password"], input=PASSWORD.encode(), cwd=SERVER,
                       env=env, capture_output=True)
    if r.returncode:
        raise SystemExit(f"could not set the dashboard password: {r.stderr.decode()}")
    return env


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def until(fn, what: str, timeout: float = 10.0, every: float = 0.1):
    """Poll fn until it returns something truthy; raise AssertionError naming `what` otherwise."""
    end = time.monotonic() + timeout
    while True:
        got = fn()
        if got:
            return got
        if time.monotonic() > end:
            raise AssertionError(f"timed out after {timeout:g}s waiting for {what}")
        time.sleep(every)


class Results:
    def __init__(self, page_ref, shots: Path | None):
        self.failed: list[str] = []
        self.page_ref = page_ref
        self.shots = shots

    def check(self, name: str, fn) -> bool:
        try:
            note = fn()
        except Exception as e:                                           # noqa: BLE001 - any failure is a FAIL line
            msg = str(e).strip().splitlines()[0] if str(e).strip() else e.__class__.__name__
            print(f"FAIL  {name}: {msg}", flush=True)
            self.failed.append(name)
            if self.shots:
                try:
                    self.shots.mkdir(parents=True, exist_ok=True)
                    self.page_ref().screenshot(path=str(self.shots / (name.replace(" ", "-")[:60] + ".png")))
                except Exception:                                        # noqa: BLE001
                    pass
            return False
        print(f"PASS  {name}" + (f" ({note})" if isinstance(note, str) else ""), flush=True)
        return True


# ---------- page helpers ----------

PAINTED_JS = """(sel) => [...document.querySelectorAll(sel)].map(c => {
  try {
    if (!c.width || !c.height) return 0;
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    const seen = new Set();
    for (let i = 0; i < d.length && seen.size < 16; i += 4) if (d[i + 3]) seen.add((d[i] << 16) | (d[i + 1] << 8) | d[i + 2]);
    return seen.size;
  } catch (e) { return -1; }
})"""

FOCUS = 'canvas[aria-label^="Phone screen"]'


def painted(page, sel: str = "canvas") -> list[int]:
    """Distinct colours (capped at 16) in each matching canvas: a painted picture has many, a blank one has none."""
    return page.evaluate(PAINTED_JS, sel)


def picture(page, sel: str = FOCUS):
    """Where the video sits inside the canvas (it is drawn 'contained'): x, y, width, height in CSS pixels."""
    loc = page.locator(sel)
    loc.scroll_into_view_if_needed()
    box = loc.bounding_box()
    iw, ih = page.eval_on_selector(sel, "c => [c.width, c.height]")
    assert iw and ih, "the focus canvas has no picture size yet"
    s = min(box["width"] / iw, box["height"] / ih)
    pw, ph = iw * s, ih * s
    return box["x"] + (box["width"] - pw) / 2, box["y"] + (box["height"] - ph) / 2, pw, ph, iw, ih


def at(page, fx: float, fy: float, sel: str = FOCUS) -> tuple[float, float]:
    x, y, w, h, _, _ = picture(page, sel)
    return x + fx * w, y + fy * h


def tap(page, fx: float = 0.5, fy: float = 0.5) -> None:
    x, y = at(page, fx, fy)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.up()


def switch_state(page) -> str | None:
    return page.get_by_role("switch").get_attribute("aria-checked")


# ---------- the run ----------

def run(base: str, lab: dict[str, str], shots: Path | None) -> list[str]:
    from playwright.sync_api import sync_playwright

    fake = Path(lab["FAKE"])

    def ctl(serial: str) -> list[dict]:
        path = fake / "scrcpy" / f"{serial}.control.jsonl"
        out = []
        for line in path.read_text(encoding="utf-8").splitlines() if path.is_file() else []:
            try:
                out.append(json.loads(line))
            except ValueError:
                pass                                                     # the fake is still writing this line
        return out

    def status() -> dict:
        r = page.request.get(base + "/api/stream/status")
        assert r.ok, f"/api/stream/status answered {r.status}"
        return r.json()

    console_errors: list[str] = []
    csp: list[str] = []

    with sync_playwright() as pw:
        exe = os.environ.get("PF_CHROME")
        # pf-lab.test points at this machine but is not "localhost", so a page opened there is not a secure
        # context, which is what the dashboard looks like over plain http://192.168... on the LAN.
        browser = pw.chromium.launch(**({"executable_path": exe} if exe else {"channel": "chrome"}), headless=True,
                                     args=["--host-resolver-rules=MAP pf-lab.test 127.0.0.1", "--no-proxy-server"])
        try:
            ctx = browser.new_context(viewport={"width": 1400, "height": 1100}, screen=SCREEN)
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            page.on("pageerror", lambda e: console_errors.append(f"pageerror: {e}"))
            page.expose_function("pfCsp", lambda s: csp.append(s))
            page.add_init_script("document.addEventListener('securitypolicyviolation', e => window.pfCsp("
                                 "e.violatedDirective + ' blocked ' + e.blockedURI));")
            res = Results(lambda: page, shots)
            check = res.check

            # ---- sign in and the wall ----
            def sign_in():
                page.goto(base + "/")
                page.locator('input[type="password"]').fill(PASSWORD)
                page.get_by_role("button", name="Sign in").click()
                page.get_by_role("button", name="Pause live wall").wait_for(timeout=15000)
            check("sign in", sign_in)

            check("the wall shows 4 live tiles", lambda: until(lambda: page.locator("canvas").count() == 4, "4 canvases", 15))

            def wall_paints():
                until(lambda: sum(n >= 8 for n in painted(page)) >= 3, "3 tiles with a picture", 10)
                return f"{sum(n >= 8 for n in painted(page))} of {page.locator('canvas').count()} painted"
            check("at least 3 tiles are painted within 10 s", wall_paints)

            def wall_sessions():
                s = until(lambda: (lambda st: st if sum(x["profile"] == "wall" for x in st["sessions"]) >= 3 else None)(status()),
                          "3 wall sessions", 8)
                assert s["jar"] is True, "status says the scrcpy jar is missing"
                return f"{len(s['sessions'])} sessions, version {s['version']}"
            check("/api/stream/status lists the wall sessions", wall_sessions)

            check("the header says there is no smart plug", lambda: page.get_by_text("No smart plug").wait_for(timeout=5000))

            # ---- the focus view ----
            def open_focus():
                page.get_by_title("Open PF-01's screen").click()
                page.wait_for_url(f"**/screen/{P1}", timeout=10000)
                until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint", 15)
                assert page.locator("canvas").count() == 1, "expected the focus canvas to be the only live canvas"
                page.get_by_text("fast video").wait_for(timeout=6000)  # the once-a-second readout names the engine
                assert not page.get_by_text("compatibility video, ").count(), "a secure page should not be on the compatibility engine"
            check("a tile opens /screen/<serial> and the focus canvas paints", open_focus)

            def drag():
                before = len(ctl(P1))
                x0, y0 = at(page, 0.25, 0.75)
                x1, y1 = at(page, 0.5, 0.5)
                x2, y2 = at(page, 0.75, 0.25)
                page.mouse.move(x0, y0)
                page.mouse.down()
                page.mouse.move(x1, y1, steps=6)
                page.mouse.move(x2, y2, steps=6)
                page.mouse.up()
                until(lambda: any(m["type"] == "touch" and m["action"] == 1 for m in ctl(P1)[before:]), "the touch up", 8)
                touches = [m for m in ctl(P1)[before:] if m["type"] == "touch"]
                acts = [m["action"] for m in touches]
                assert acts[0] == 0 and acts[-1] == 1 and 2 in acts, f"touch actions were {acts}, expected down, moves, up"
                assert all(m["pointer"] == touches[0]["pointer"] for m in touches), "the finger changed pointer id mid-drag"
                (iw, ih) = (touches[0]["w"], touches[0]["h"])
                down, up = touches[0], touches[-1]
                assert (iw, ih) == (144, 256), f"touch was sent for a {iw}x{ih} screen"
                for got, want, name in ((down, (0.25, 0.75), "down"), (up, (0.75, 0.25), "up")):
                    ex, ey = want[0] * iw, want[1] * ih
                    assert abs(got["x"] - ex) <= 2 and abs(got["y"] - ey) <= 2, \
                        f"{name} landed at ({got['x']}, {got['y']}), expected about ({ex:g}, {ey:g})"
                mids = [m for m in touches if m["action"] == 2]
                assert any(abs(m["x"] - 72) <= 12 and abs(m["y"] - 128) <= 20 for m in mids), "no move passed near the middle"
                return f"{len(touches)} touch records"
            check("a drag sends touch down, moves and up at the right places", drag)

            def type_e_acute():
                before = len(ctl(P1))
                # Playwright's keyboard only knows US keys, so send the key event a Spanish keyboard would: key "é".
                cdp = ctx.new_cdp_session(page)
                cdp.send("Input.dispatchKeyEvent", {"type": "keyDown", "key": "é", "text": "é", "unmodifiedText": "é"})
                cdp.send("Input.dispatchKeyEvent", {"type": "keyUp", "key": "é"})
                got = until(lambda: [m for m in ctl(P1)[before:] if m["type"] == "clipboard"], "a clipboard message", 8)
                assert got[0]["paste"] is True and got[0]["text"] == "é", f"got {got[0]}"
            check("typing é sets the clipboard and pastes it", type_e_acute)

            def escape_is_back():
                before = len(ctl(P1))
                page.keyboard.press("Escape")
                until(lambda: [(m["action"], m["code"]) for m in ctl(P1)[before:] if m["type"] == "key"] == [(0, 4), (1, 4)],
                      "Back down and up (keycode 4)", 8)
            check("Escape sends the Back key", escape_is_back)

            def ctrl_r_stays_local():
                before = len(ctl(P1))
                page.keyboard.press("Control+r")
                page.keyboard.press("Escape")                            # the sentinel: when Back arrives, anything Ctrl+R sent is already here
                until(lambda: any(m["type"] == "key" and m["code"] == 4 for m in ctl(P1)[before:]), "the sentinel Back key", 8)
                sent = [m for m in ctl(P1)[before:] if not (m["type"] == "key" and m["code"] == 4)]
                assert not sent, f"Ctrl+R sent {sent}"
            check("Ctrl+R is not forwarded to the phone", ctrl_r_stays_local)

            # ---- sync control ----
            def switch_off_on_load():
                page.reload()
                page.get_by_role("switch").wait_for(timeout=15000)
                assert switch_state(page) == "false", f"aria-checked was {switch_state(page)}"
                until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint again", 15)
            check("sync is off when the page loads", switch_off_on_load)

            def sync_on():
                page.get_by_role("switch").click()
                assert switch_state(page) == "true"
                page.get_by_text("Controlling 4 phones").wait_for(timeout=20000)
            check("turning sync on shows Controlling 4 phones", sync_on)

            def tap_everywhere():
                before = {s: len(ctl(s)) for s in PHONES.values()}
                tap(page)
                until(lambda: all([m["type"] for m in ctl(s)[before[s]:]] == ["touch", "touch"] for s in PHONES.values()),
                      "a down and an up on every phone", 10)
            check("a tap on the main screen reaches all four phones", tap_everywhere)

            def untick_one():
                page.get_by_label("Control PF-04 too").uncheck()
                page.get_by_text("Controlling 3 phones").wait_for(timeout=20000)
                before = {s: len(ctl(s)) for s in PHONES.values()}
                tap(page)
                until(lambda: all(len(ctl(s)) >= before[s] + 2 for s in (P1, P2, P3)), "the tap on the three phones still in sync", 10)
                time.sleep(1.5)                                          # time for a stray tap to show up on the fourth
                assert len(ctl(P4)) == before[P4], "the un-ticked phone still received input"
            check("un-ticking a phone stops it receiving input", untick_one)

            def rotate_one():
                (fake / "scrcpy").mkdir(exist_ok=True)
                (fake / "scrcpy" / f"{P3}.rotate").touch()
                page.get_by_text("Controlling 2 phones, 1 skipped").wait_for(timeout=25000)
                page.get_by_text("rotated").first.wait_for(timeout=5000)
                before = {s: len(ctl(s)) for s in PHONES.values()}
                tap(page)
                until(lambda: all(len(ctl(s)) >= before[s] + 2 for s in (P1, P2)), "the tap on the two phones still in sync", 10)
                time.sleep(1.5)
                assert len(ctl(P3)) == before[P3], "the rotated phone received a tap"
                assert len(ctl(P4)) == before[P4], "the un-ticked phone received a tap"
            check("a rotated phone shows rotated, is counted as skipped, and gets no touch", rotate_one)

            # ---- back to the wall ----
            def pause_wall():
                page.get_by_role("navigation", name="Main").get_by_role("link", name="Phones").first.click()
                btn = page.get_by_role("button", name="Pause live wall")
                btn.wait_for(timeout=15000)
                btn.click()
                until(lambda: not status()["sessions"], "no sessions after Pause live wall", 8, 0.25)
            check("leaving the screen and pausing the wall empties the sessions within 8 s", pause_wall)

            # ---- plain http: the experience of opening the dashboard by its LAN address ----
            def plain_http_plays_live():
                lan = base.replace("127.0.0.1", "pf-lab.test")
                p2 = ctx2 = None
                errors: list[str] = []
                try:
                    ctx2 = browser.new_context(viewport={"width": 1400, "height": 1100}, screen=SCREEN)
                    p2 = ctx2.new_page()
                    p2.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
                    p2.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
                    p2.goto(lan + "/")
                    assert p2.evaluate("window.isSecureContext") is False, "the plain-http page counts as a secure context"
                    p2.locator('input[type="password"]').fill(PASSWORD)
                    p2.get_by_role("button", name="Sign in").click()
                    pause = p2.get_by_role("button", name="Pause live wall")
                    pause.wait_for(timeout=15000)
                    assert pause.is_enabled(), "Pause live wall is off: plain http should have live video too"
                    assert p2.get_by_text("still pictures that refresh every 30 seconds").count() == 0, "the wall fell back to stills"
                    try:
                        until(lambda: sum(1 for n in painted(p2) if n >= 8) >= 3, "three wall tiles painted over plain http", 25)
                    except AssertionError as e:
                        seen = p2.evaluate(
                            "[...document.querySelectorAll('video')].map(v => ({rs: v.readyState, err: v.error && v.error.message, "
                            "w: v.videoWidth, t: v.currentTime, paused: v.paused, "
                            "buf: [...Array(v.buffered.length).keys()].map(i => [v.buffered.start(i), v.buffered.end(i)])}))")
                        raise AssertionError(f"{e}; videos={seen}; console={errors[:4]}") from None
                    assert len(status()["sessions"]) >= 4, "the wall did not start a session per phone"
                    p2.get_by_title("Open PF-01's screen").click()
                    p2.wait_for_url(f"**/screen/{P1}", timeout=10000)
                    until(lambda: (painted(p2, FOCUS) or [0])[0] >= 8, "the focus canvas painted over plain http", 25)
                    readout = p2.get_by_text("compatibility video, ")
                    readout.wait_for(timeout=8000)
                    assert "ms buffered" in readout.inner_text(), f"the readout has no buffer figure: {readout.inner_text()!r}"
                    # Keeps moving, and stays near the newest picture instead of drifting behind it.
                    sample = """() => {
                        const c = document.querySelector('canvas[aria-label^="Phone screen"]'), v = document.querySelector('video');
                        const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
                        let h = 0;
                        for (let i = 0; i < d.length; i += 4 * 211) h = (h * 31 + d[i] + 7 * d[i + 1] + 13 * d[i + 2]) | 0;
                        const n = v.buffered.length;
                        return {h, lag: n ? v.buffered.end(n - 1) - v.currentTime : null, rs: v.readyState};
                    }"""
                    seen_h, lags = set(), []
                    end = time.monotonic() + 4
                    while time.monotonic() < end:
                        got = p2.evaluate(sample)
                        seen_h.add(got["h"])
                        if got["lag"] is not None:
                            lags.append(got["lag"])
                        time.sleep(0.1)
                    print(f"      plain-http playback: {len(seen_h)} distinct pictures in 4 s, lag max {max(lags, default=-1):.3f} s, "
                          f"median {sorted(lags)[len(lags) // 2] if lags else -1:.3f} s")
                    assert len(seen_h) >= 8, f"the picture barely moves over plain http ({len(seen_h)} distinct pictures in 4 s)"
                    assert lags and max(lags) < 0.6, f"playback drifts behind the newest picture (max {max(lags, default=-1):.2f} s)"
                    assert not p2.get_by_text("Live video isn't available").count(), "the Screen page still says live video isn't available"
                    assert not p2.get_by_text("sends screenshots over the network").count(), "the Screen page fell back to screenshots"
                    before = len(ctl(P1))
                    x, y = at(p2, 0.25, 0.75, FOCUS)
                    p2.mouse.move(x, y)
                    p2.mouse.down()
                    p2.mouse.up()
                    until(lambda: any(m["type"] == "touch" and m["action"] == 1 for m in ctl(P1)[before:]),
                          "the tap reaching the phone over plain http", 8)
                    # Copy diagnostics on a page with no modern clipboard: the old way copies it, and nothing private is in it.
                    p2.evaluate("""() => {
                        window.__copied = null; window.__copyResult = true;
                        const select = HTMLTextAreaElement.prototype.select;
                        HTMLTextAreaElement.prototype.select = function () { window.__lastSelected = this.value; return select.call(this); };
                        document.execCommand = (cmd) => { if (cmd === 'copy') { window.__copied = window.__lastSelected; return window.__copyResult; } return false; };
                    }""")
                    assert p2.evaluate("navigator.clipboard === undefined"), "this page has a modern clipboard, so the old way is not being exercised"
                    p2.get_by_role("button", name="Copy diagnostics").click()
                    p2.get_by_text("Diagnostics copied").wait_for(timeout=10000)
                    report = p2.evaluate("window.__copied")
                    assert isinstance(report, str), "nothing was copied"
                    scrcpy_version = page.request.get(base + "/api/host").json()["scrcpy_server"]
                    assert scrcpy_version, "the dashboard did not report its scrcpy server version"
                    for want in ("PhoneBotFarm live control diagnostics", "Video: compatibility video, ", "ms buffered", "Speed: ",
                                 "Page: plain http", "Browser: ", "Phone: ", f"scrcpy server {scrcpy_version}", "adb 37.0.3-fake", "dashboard "):
                        assert want in report, f"the copied report is missing {want!r}:\n{report}"
                    for private in (P1, "pf-lab.test", "127.0.0.1", socket.gethostname()):
                        assert private not in report, f"the copied report leaks {private!r}:\n{report}"
                    print("      copied report:\n        " + report.strip().replace("\n", "\n        "))
                    # A browser that refuses to copy shows the text to copy by hand instead.
                    p2.evaluate("window.__copyResult = false")
                    p2.get_by_role("button", name="Copy diagnostics").click()
                    p2.get_by_text("This browser would not copy for you").wait_for(timeout=10000)
                    shown = p2.locator("textarea[readonly]").input_value()
                    assert "PhoneBotFarm live control diagnostics" in shown and "Video: " in shown, f"the by-hand text is wrong:\n{shown}"
                    # Leaving the screen and pausing the wall ends every stream and removes every hidden video.
                    p2.get_by_role("navigation", name="Main").get_by_role("link", name="Phones").first.click()
                    btn = p2.get_by_role("button", name="Pause live wall")
                    btn.wait_for(timeout=15000)
                    btn.click()
                    until(lambda: not status()["sessions"], "no sessions after Pause live wall over plain http", 8, 0.25)
                    assert p2.locator("video").count() == 0, "hidden <video> elements were left on the page"
                    assert not errors, f"console errors on the plain-http page: {errors[:3]}"
                finally:
                    if ctx2 is not None:
                        ctx2.close()
            check("over plain http the wall and the Screen page play live video, and a tap reaches the phone", plain_http_plays_live)

            # ---- the Wall view and the switch between Wall and Focus ----
            def wall_shows_every_phone():
                page.goto(base + "/screen")
                tiles = page.locator("[data-live-serial]")
                until(lambda: tiles.count() == 4, "a tile for each of the 4 phones", 15, 0.3)
                page.get_by_text("4 phones, 4 live").wait_for(timeout=20000)
                until(lambda: sum(n >= 8 for n in painted(page)) >= 3, "3 wall tiles painted", 15)
                assert page.get_by_role("group", name="Screen view").count() == 1, "no Wall | Focus switch"
                assert page.url.rstrip("/").endswith("/screen"), page.url
            check("/screen is the wall: a tile for every phone, live, with the Wall | Focus switch", wall_shows_every_phone)

            def wall_gestures_menu_sends_to_the_ticked_phones():
                page.goto(base + "/screen")
                page.evaluate("sessionStorage.removeItem('pf-sync-unticked')")    # earlier checks left a phone unticked
                page.reload()
                until(lambda: page.locator("[data-live-serial]").count() == 4, "the wall tiles", 15, 0.3)
                page.get_by_role("button", name="Gestures").click()
                menu = page.get_by_role("dialog", name="Gestures")
                menu.wait_for(timeout=5000)
                assert "4 ticked phones" in menu.get_by_role("status").inner_text(), menu.get_by_role("status").inner_text()
                before = {s: len(ctl(s)) for s in PHONES.values()}
                menu.get_by_role("button", name="Swipe left").click()
                until(lambda: all(sum(m["type"] == "touch" and m["action"] == 1 for m in ctl(s)[before[s]:]) == 1 for s in PHONES.values()),
                      "the swipe, finger up, on every phone", 20)
                page.get_by_text("Swipe left: done on 4 of 4 phones.").wait_for(timeout=10000)
                for s in PHONES.values():
                    t = [m for m in ctl(s)[before[s]:] if m["type"] == "touch"]
                    assert t[0]["action"] == 0 and t[0]["x"] > t[-1]["x"], f"{s}: not a swipe left: {t[:2]}"
                page.keyboard.press("Escape")
                until(lambda: menu.count() == 0, "Escape to close the menu", 3, 0.1)
            check("the wall's Gestures menu sends a swipe to every ticked phone and says so", wall_gestures_menu_sends_to_the_ticked_phones)

            def wall_repeat_plays_again_every_few_seconds_until_stopped():
                page.goto(base + "/screen")
                page.evaluate("sessionStorage.removeItem('pf-sync-unticked')")
                page.reload()
                until(lambda: page.locator("[data-live-serial]").count() == 4, "the wall tiles", 15, 0.3)
                page.get_by_role("button", name="Gestures").click()
                menu = page.get_by_role("dialog", name="Gestures")
                menu.wait_for(timeout=5000)
                assert "Repeats on 4 ticked phones." in menu.inner_text(), menu.inner_text()
                menu.get_by_label("Seconds between repeats").fill("4")
                assert menu.get_by_role("button", name="Start repeating").is_disabled(), "4 seconds is under the minimum"
                assert "Pick between 5 and 3600 seconds." in menu.inner_text()
                menu.get_by_label("Seconds between repeats").fill("5")
                menu.get_by_label("Gesture to repeat").select_option(label="Swipe up")
                before = {s: len(ctl(s)) for s in PHONES.values()}
                menu.get_by_role("button", name="Start repeating").click()
                page.get_by_text("Swipe up every 5 seconds on 4 phones.").wait_for(timeout=10000)
                running = menu.get_by_role("list", name="Running repeats")
                running.wait_for(timeout=5000)
                assert "Swipe up every 5 seconds on 4 phones" in running.inner_text(), running.inner_text()
                # the first swipe is at once, the next one about 5 seconds later: two on every phone
                until(lambda: all(sum(m["type"] == "touch" and m["action"] == 1 for m in ctl(s)[before[s]:]) >= 2 for s in PHONES.values()),
                      "two swipes, finger up, on every phone", 40)
                until(lambda: "done on 4 of 4 phones" in running.inner_text(), "the list to say what the last run did", 10, 0.3)
                page.get_by_role("button", name="Gestures (1 repeating)").wait_for(timeout=5000)
                menu.get_by_role("button", name="Stop Swipe up every 5 seconds on 4 phones").click()
                page.get_by_text("Stopped Swipe up every 5 seconds.").wait_for(timeout=10000)
                until(lambda: menu.get_by_role("list", name="Running repeats").count() == 0, "the repeat to leave the list", 5, 0.2)
                time.sleep(1.0)                                                   # a swipe that was playing when Stop was pressed lets go
                after = {s: len(ctl(s)) for s in PHONES.values()}
                time.sleep(6.5)                                                   # longer than one interval
                assert all(len(ctl(s)) == after[s] for s in PHONES.values()), "a phone was swiped after the repeat was stopped"
                page.keyboard.press("Escape")
            check("the wall's Gestures menu repeats a swipe every few seconds on the ticked phones, refuses too short a gap, and Stop ends it", wall_repeat_plays_again_every_few_seconds_until_stopped)

            def wall_tile_opens_focus_and_switch_goes_back():
                page.get_by_role("button", name="Open PF-02's screen").click()
                page.wait_for_url(f"**/screen/{P2}", timeout=10000)
                until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint", 15)
                page.get_by_role("group", name="Screen view").get_by_role("button", name="Wall").click()
                page.wait_for_url("**/screen", timeout=10000)
                until(lambda: page.locator("[data-live-serial]").count() == 4, "the wall tiles again", 15, 0.3)
            check("a wall tile opens that phone in Focus, and the switch goes back to the wall", wall_tile_opens_focus_and_switch_goes_back)

            def last_view_is_remembered():
                # Wall was the last view: after a reload the Screen link opens the wall.
                page.goto(base + "/")
                page.get_by_role("navigation", name="Main").get_by_role("link", name="Screen").click()
                page.wait_for_url("**/screen", timeout=10000)
                # Focus on PF-03 is the last view: after a reload the Screen link opens PF-03.
                page.get_by_role("group", name="Screen view").get_by_role("button", name="Focus").click()
                page.wait_for_url("**/screen/*", timeout=10000)
                page.goto(base + "/")
                page.get_by_role("navigation", name="Main").get_by_role("link", name="Screen").click()
                page.wait_for_url("**/screen/*", timeout=10000)
                return page.url.rsplit("/", 1)[-1]
            check("the last view (wall or focus) is remembered across a reload", last_view_is_remembered)

            # ---- the full-screen layout and the keyboard shortcuts ----
            sidebar = lambda: page.get_by_role("navigation", name="Main").first

            def full_screen_layout_on_and_off():
                page.goto(base + "/screen")
                until(lambda: page.locator("[data-live-serial]").count() == 4, "the wall tiles", 15, 0.3)
                assert sidebar().is_visible(), "the sidebar should show in the normal layout"
                page.get_by_role("button", name="Full screen").click()
                until(lambda: not sidebar().is_visible(), "the sidebar to hide in full screen", 5, 0.1)
                bar = page.get_by_role("toolbar", name="Screen controls")
                assert bar.is_visible(), "no controls bar in the full-screen layout"
                assert until(lambda: page.evaluate("document.fullscreenElement !== null"), "the browser to enter fullscreen", 5, 0.1), "the browser did not go full screen"
                # the pointer is still over the button it just clicked, which keeps the bar up; move it to the page, then keep still
                page.mouse.move(600, 600)
                until(lambda: bar.get_attribute("data-shown") == "false", "the bar to hide after 3 s", 8, 0.2)
                # it slides over 200 ms; a button left focused by a mouse click must not hold it on screen
                until(lambda: (lambda b: b["y"] + b["height"] <= 1)(bar.bounding_box()),
                      "the bar to slide fully off screen after a mouse click left its button focused", 3, 0.1)
                page.mouse.move(300, 300)
                page.mouse.move(320, 330)
                until(lambda: bar.get_attribute("data-shown") == "true", "the bar to come back on pointer movement", 3, 0.1)
                # leaving the browser's full screen (as Esc does) returns the normal layout
                page.evaluate("document.exitFullscreen()")
                until(lambda: sidebar().is_visible(), "the sidebar to return after leaving full screen", 5, 0.1)
            check("Full screen hides the sidebar and slides the bar away when idle; leaving full screen brings the layout back", full_screen_layout_on_and_off)

            def window_that_fills_the_screen_goes_full_screen_by_itself():
                ctx3 = browser.new_context(viewport={"width": 1400, "height": 1100}, screen={"width": 1400, "height": 1100})
                try:
                    p3 = ctx3.new_page()
                    p3.goto(base + "/")
                    p3.locator('input[type="password"]').fill(PASSWORD)
                    p3.get_by_role("button", name="Sign in").click()
                    p3.goto(base + "/screen")
                    p3.get_by_role("toolbar", name="Screen controls").wait_for(timeout=15000)
                    assert not p3.get_by_role("navigation", name="Main").first.is_visible(), "the sidebar stayed with a window as big as the screen"
                    p3.goto(base + "/")
                    p3.get_by_role("navigation", name="Main").first.wait_for(timeout=15000)
                    assert p3.get_by_role("navigation", name="Main").first.is_visible(), "other pages should keep their sidebar"
                finally:
                    ctx3.close()
            check("a window as big as the screen gets the full-screen layout on the Screen page only", window_that_fills_the_screen_goes_full_screen_by_itself)

            def narrow_windows_keep_the_phone_usable():
                def signed_in(width: int):
                    c = browser.new_context(viewport={"width": width, "height": 900}, screen={"width": width, "height": 900})
                    pg = c.new_page()
                    pg.goto(base + "/")
                    pg.locator('input[type="password"]').fill(PASSWORD)
                    pg.get_by_role("button", name="Sign in").click()
                    return c, pg
                c, p4 = signed_in(900)                                   # fills its screen and is wide enough for the layout
                try:
                    p4.goto(f"{base}/screen/{P1}")
                    p4.get_by_role("toolbar", name="Screen controls").wait_for(timeout=15000)
                    canvas = p4.locator('canvas[aria-label^="Phone screen"]')
                    canvas.wait_for(timeout=15000)
                    assert not p4.get_by_text("Control all phones").is_visible(), "the tools panel should start hidden in a 900 px window"
                    assert canvas.bounding_box()["width"] >= 250, f"the phone is only {canvas.bounding_box()['width']:.0f} px wide"
                    p4.mouse.move(400, 400)
                    p4.mouse.move(410, 410)
                    p4.get_by_role("button", name="Show tools").click()
                    until(lambda: p4.get_by_text("Control all phones").is_visible(), "the tools panel to open", 3, 0.1)
                finally:
                    c.close()
                c, p5 = signed_in(700)                                   # too narrow: the normal layout, whatever the size of the screen
                try:
                    p5.goto(base + "/screen")
                    p5.get_by_test_id("wall-box").wait_for(timeout=15000)
                    assert p5.get_by_role("toolbar", name="Screen controls").count() == 0, "a 700 px window got the full-screen layout"
                finally:
                    c.close()
            check("narrow windows: tools start hidden at 900 px, and below 768 px there is no full-screen layout", narrow_windows_keep_the_phone_usable)

            def full_screen_cockpit_lays_out_the_window():
                # The cockpit: the bar is a row of its own above the phone, the phone fills the height under it, the rail and the other
                # phones take the width that is left, and nothing overlaps or makes the page scroll. The box around the phone's
                # picture gets an explicit width (a browser that does not work a width out from the height alone, Safari, squeezed
                # it to a thin bar); Chrome would not show that, so this checks what Chrome can: the shape and the fit.
                def look(width: int, height: int):
                    c = browser.new_context(viewport={"width": width, "height": height}, screen={"width": width, "height": height})
                    try:
                        pg = c.new_page()
                        pg.goto(base + "/")
                        pg.locator('input[type="password"]').fill(PASSWORD)
                        pg.get_by_role("button", name="Sign in").click()
                        pg.goto(f"{base}/screen/{P1}")
                        bar = pg.get_by_role("toolbar", name="Screen controls")
                        bar.wait_for(timeout=15000)
                        canvas = pg.locator(FOCUS)
                        canvas.wait_for(timeout=15000)
                        until(lambda: any(n >= 8 for n in painted(pg, FOCUS)), "the focus canvas to paint", 15)
                        until(lambda: pg.locator('[data-testid="cockpit-wall"] [data-live-serial]').count() == 3, "a tile for each of the 3 other phones", 15, 0.2)
                        until(lambda: canvas.bounding_box() is not None and canvas.bounding_box()["width"] > 1, "the picture box to have a width", 5, 0.1)
                        until(lambda: pg.locator('[data-testid="cockpit-wall"] [data-live-serial] canvas').count() == 3, "the 3 other phones to be live", 15, 0.2)
                        return pg, bar, canvas
                    except Exception:
                        c.close()
                        raise
                def geometry(pg, bar, canvas):
                    return pg.evaluate("""([bar, pic]) => {
                        const r = (e) => { if (!e) return null; const b = e.getBoundingClientRect(); return {l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height}; };
                        const q = (s) => document.querySelector(s);
                        const aspect = q(pic).closest('[style*="aspect-ratio"]').style.aspectRatio.split('/').map(Number);
                        return {bar: r(q(bar)), pic: r(q(pic)), ratio: aspect[0] / aspect[1], rail: r(q('aside[aria-label="Phone controls"]')),
                                wall: r(q('[data-testid="cockpit-wall"]')),
                                tiles: [...document.querySelectorAll('[data-testid="cockpit-wall"] [data-live-serial]')].map(r),
                                pageW: document.documentElement.scrollWidth, pageH: document.documentElement.scrollHeight, w: innerWidth, h: innerHeight};
                    }""", ['[role="toolbar"]', FOCUS])
                pg, bar, canvas = look(1400, 900)                         # room for the phone, the rail and the others
                try:
                    g = geometry(pg, bar, canvas)
                    assert g["bar"]["b"] <= g["pic"]["t"], f"the bar ends at {g['bar']['b']:.0f} px but the phone's picture starts at {g['pic']['t']:.0f}: the bar covers the phone"
                    assert g["pic"]["b"] <= g["h"], f"the phone runs off the bottom: {g['pic']['b']:.0f} px in a {g['h']} px window"
                    got = g["pic"]["w"] / g["pic"]["h"]
                    assert abs(got - g["ratio"]) / g["ratio"] < 0.02, f"the picture is {g['pic']['w']:.0f} x {g['pic']['h']:.0f} px (shape {got:.3f}), the phone's shape is {g['ratio']:.3f}"
                    assert abs(g["pic"]["h"] - (g["h"] - 100)) <= 3, f"the picture is {g['pic']['h']:.0f} px tall in a {g['h']} px window, expected {g['h'] - 100}"
                    assert g["pageW"] <= g["w"] and g["pageH"] <= g["h"] + 1, f"the page scrolls: {g['pageW']} x {g['pageH']} in {g['w']} x {g['h']}"
                    assert g["rail"] and 240 <= g["rail"]["w"] <= 250 and g["rail"]["l"] >= g["pic"]["r"], f"the rail is {g['rail']}"
                    assert len(g["tiles"]) == 3
                    for t in g["tiles"]:
                        assert t["l"] >= g["rail"]["r"] - 1 and t["r"] <= g["w"] and t["b"] <= g["h"] and t["t"] >= g["bar"]["b"], f"a tile is out of its place: {t}"
                        assert t["w"] >= 150, f"a tile is only {t['w']:.0f} px wide"
                    big = g["pic"]["w"]
                    # the bar is not an overlay: it stays after 4 s without the pointer moving
                    pg.mouse.move(700, 500)
                    time.sleep(4.2)
                    assert bar.get_attribute("data-shown") == "true" and bar.bounding_box()["y"] >= 0, "the bar went away"
                finally:
                    pg.context.close()
                pg, bar, canvas = look(900, 1400)                         # a tall, narrow window: the phone is held to 55% of the width, tools start hidden
                try:
                    g = geometry(pg, bar, canvas)
                    got = g["pic"]["w"] / g["pic"]["h"]
                    assert abs(got - g["ratio"]) / g["ratio"] < 0.02, f"the picture is {g['pic']['w']:.0f} x {g['pic']['h']:.0f} px (shape {got:.3f}), the phone's shape is {g['ratio']:.3f}"
                    assert g["pic"]["w"] > 250 and g["pic"]["w"] <= 0.55 * g["w"], f"the picture is {g['pic']['w']:.0f} px wide in a {g['w']} px window"
                    assert g["rail"] is None, "the tools rail should start hidden in a 900 px window"
                    assert all(t["l"] >= g["pic"]["r"] for t in g["tiles"]), "a tile overlaps the phone"
                finally:
                    pg.context.close()
                return f"{big:.0f} px wide picture and 3 live tiles in 1400 x 900"
            check("full screen: the bar sits above the phone, the phone fills the height, the rail and the live tiles fit beside it", full_screen_cockpit_lays_out_the_window)

            def enter_full_screen(pg):
                pg.get_by_role("group", name="Screen view").wait_for(timeout=15000)      # the page is up and listening for keys
                for _ in range(5):              # a very busy page can register its key listener a moment after it first paints
                    pg.keyboard.press("Control+Alt+KeyF")
                    try:
                        until(lambda: not pg.get_by_role("navigation", name="Main").first.is_visible(), "the full-screen layout", 1.5, 0.1)
                        return
                    except AssertionError:
                        continue
                until(lambda: not pg.get_by_role("navigation", name="Main").first.is_visible(), "the full-screen layout", 3, 0.1)

            def tile_order(pg):
                return pg.get_by_test_id("cockpit-wall").evaluate("el => [...el.querySelectorAll('[data-live-serial]')].map(e => e.dataset.liveSerial)")

            def cockpit_tile_opens_that_phone_and_the_one_left_takes_its_place():
                page.goto(f"{base}/screen/{P1}")
                enter_full_screen(page)
                until(lambda: tile_order(page) == [P2, P3, P4], "the other three phones in list order", 15, 0.2)
                until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint", 15)
                page.get_by_role("button", name="Open PF-03's screen").click()
                page.wait_for_url(f"**/screen/{P3}", timeout=10000)
                until(lambda: tile_order(page) == [P2, P1, P4], "PF-01 to take the slot PF-03 had", 10, 0.2)
                until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint PF-03", 15)
                page.get_by_role("button", name="Open PF-01's screen").click()
                page.wait_for_url(f"**/screen/{P1}", timeout=10000)
                until(lambda: tile_order(page) == [P2, P3, P4], "everything back where it was", 10, 0.2)
                page.keyboard.press("Control+Alt+KeyF")
                until(lambda: sidebar().is_visible(), "Ctrl+Alt+F to turn full screen off", 5, 0.1)
            check("full screen: clicking a tile opens that phone and the phone that was open takes its slot, so no other tile moves", cockpit_tile_opens_that_phone_and_the_one_left_takes_its_place)

            def cockpit_rail_controls_the_phone_and_all_the_ticked_ones():
                page.goto(f"{base}/screen/{P1}")
                enter_full_screen(page)
                rail = page.get_by_role("complementary", name="Phone controls")
                rail.wait_for(timeout=10000)
                until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint", 15)
                assert switch_state(page) == "false", "sync should be off when the page opens"
                wall = page.get_by_test_id("cockpit-wall")
                ring = lambda serial: "border-cobalt" in wall.locator(f'[data-live-serial="{serial}"]').get_attribute("class")
                assert not ring(P2), "a tile has the ticked ring while nothing is being repeated"
                try:
                    def says(want: str, timeout: float = 20):
                        line = rail.get_by_role("status")
                        try:
                            until(lambda: line.count() == 1 and line.inner_text().strip() == want, f"the rail to say {want!r}", timeout, 0.2)
                        except AssertionError:
                            raise AssertionError(f"expected the rail to say {want!r}, it says {line.all_inner_texts()!r}") from None
                    rail.get_by_role("button", name="Tick none").click()
                    page.get_by_role("switch").click()
                    says("Controlling 1 phone")
                    assert not ring(P2), "an unticked tile has the ring"
                    before = {s: len(ctl(s)) for s in PHONES.values()}
                    tap(page)
                    until(lambda: len(ctl(P1)) >= before[P1] + 2, "the tap on the open phone", 10)
                    time.sleep(1.0)
                    assert all(len(ctl(s)) == before[s] for s in (P2, P3, P4)), "a tap reached a phone that is not ticked"
                    # PF-03 is still turned sideways from the rotated-phone check above, so it is skipped: 3 phones, not 4
                    rail.get_by_role("button", name="Tick all").click()
                    says("Controlling 3 phones, 1 skipped")
                    assert ring(P2) and ring(P3) and ring(P4), "ticked tiles do not show the ring while phones are controlled together"
                    until(lambda: "rotated" in wall.locator(f'[data-live-serial="{P3}"]').inner_text(), "the sideways phone's tile to say rotated", 5, 0.2)
                    before = {s: len(ctl(s)) for s in PHONES.values()}
                    tap(page)
                    until(lambda: all(len(ctl(s)) >= before[s] + 2 for s in (P1, P2, P4)), "the tap on the three phones that are in sync", 10)
                    time.sleep(1.0)
                    assert len(ctl(P3)) == before[P3], "the sideways phone received a tap"
                    # the buttons on the rail
                    before = len(ctl(P1))
                    rail.get_by_role("button", name="Home").click()
                    until(lambda: [(m["action"], m["code"]) for m in ctl(P1)[before:] if m["type"] == "key"] == [(0, 3), (1, 3)], "Home down and up (keycode 3)", 8)
                    # a gesture from the rail plays on the open phone and on every ticked phone that is not sideways
                    before = {s: len(ctl(s)) for s in PHONES.values()}
                    rail.get_by_role("button", name="Swipe up").click()
                    until(lambda: all(sum(m["type"] == "touch" and m["action"] == 1 for m in ctl(s)[before[s]:]) == 1 for s in (P1, P2, P4)), "the swipe, finger up, on the three phones in sync", 10)
                    for s in (P1, P2, P4):
                        t = [m for m in ctl(s)[before[s]:] if m["type"] == "touch"]
                        assert t[0]["action"] == 0 and len(t) >= 6 and t[0]["y"] > t[-1]["y"], f"{s}: not a swipe up: {t[:2]}"
                    time.sleep(1.0)
                    assert len(ctl(P3)) == before[P3], "the sideways phone received a swipe"
                    # a repeat from the rail goes to the open phone and the ticked ones, each on its own screen, until stopped
                    assert "Repeats on this phone and 3 ticked phones." in rail.inner_text(), rail.inner_text()
                    before = len(ctl(P1))
                    rail.get_by_label("Seconds between repeats").fill("5")
                    rail.get_by_role("button", name="Start repeating").click()
                    page.get_by_text("Swipe up every 5 seconds on 4 phones.").wait_for(timeout=10000)
                    until(lambda: sum(m["type"] == "touch" and m["action"] == 1 for m in ctl(P1)[before:]) >= 1, "the repeat's first swipe on the open phone", 15)
                    rail.get_by_role("button", name="Stop Swipe up every 5 seconds on 4 phones").click()
                    page.get_by_text("Stopped Swipe up every 5 seconds.").wait_for(timeout=10000)
                    until(lambda: rail.get_by_role("list", name="Running repeats").count() == 0, "the repeat to leave the rail's list", 5, 0.2)
                    before = len(ctl(P1))
                    rail.get_by_label("Text to send to the phone").fill("hello")
                    rail.get_by_role("button", name="Send").click()
                    until(lambda: any(m["type"] == "text" and m["text"] == "hello" for m in ctl(P1)[before:]), "the typed text to reach the phone", 8)
                finally:
                    if switch_state(page) == "true":
                        page.get_by_role("switch").click()
                    rail.get_by_role("button", name="Tick all").click()
                    page.keyboard.press("Control+Alt+KeyF")
                    until(lambda: sidebar().is_visible(), "Ctrl+Alt+F to turn full screen off", 5, 0.1)
            check("full screen: the rail's switch repeats taps on the ticked phones only, Tick all and Tick none work, and its buttons reach the phone", cockpit_rail_controls_the_phone_and_all_the_ticked_ones)

            def shortcuts_switch_views():
                page.goto(base + "/screen")
                until(lambda: page.locator("[data-live-serial]").count() == 4, "the wall tiles", 15, 0.3)
                page.keyboard.press("Control+Alt+Digit2")
                page.wait_for_url("**/screen/*", timeout=8000)
                first = page.url.rsplit("/", 1)[-1]
                until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint", 15)
                page.keyboard.press("Control+Alt+BracketRight")
                until(lambda: page.url.rsplit("/", 1)[-1] != first, "next phone", 8, 0.1)
                second = page.url.rsplit("/", 1)[-1]
                page.keyboard.press("Control+Alt+BracketLeft")
                until(lambda: page.url.rsplit("/", 1)[-1] == first, "previous phone", 8, 0.1)
                page.keyboard.press("Control+Alt+KeyF")
                until(lambda: not sidebar().is_visible(), "Ctrl+Alt+F to turn full screen on", 5, 0.1)
                assert page.get_by_test_id("cockpit-wall").is_visible(), "no other phones beside the phone in the full-screen Focus"
                tools = page.get_by_text("Control all phones")
                assert tools.is_visible(), "the tools panel should start open"
                page.get_by_role("button", name="Hide tools").click()
                until(lambda: not tools.is_visible(), "the tools panel to hide", 3, 0.1)
                page.get_by_role("button", name="Show tools").click()
                until(lambda: tools.is_visible(), "the tools panel to come back", 3, 0.1)
                page.keyboard.press("Control+Alt+KeyF")
                until(lambda: sidebar().is_visible(), "Ctrl+Alt+F to turn full screen off", 5, 0.1)
                page.keyboard.press("Control+Alt+Digit1")
                page.wait_for_url("**/screen", timeout=8000)
                return f"focus {first[-3:]}, next {second[-3:]}, back, full screen on and off, wall"
            check("Ctrl+Alt+2 Focus, ] next phone, [ previous, F full screen, 1 Wall", shortcuts_switch_views)

            def typing_reaches_the_phone_and_shortcuts_do_not():
                page.goto(f"{base}/screen/{P1}")
                until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint", 15)
                before = len(ctl(P1))
                x, y = at(page, 0.5, 0.5)
                page.mouse.click(x, y)
                page.keyboard.type("k")
                until(lambda: any(m["type"] == "text" and m["text"] == "k" for m in ctl(P1)[before:]), "the letter k to reach the phone", 8)
                assert page.url.endswith(f"/screen/{P1}"), f"typing changed the page to {page.url}"
                mid = len(ctl(P1))
                page.keyboard.press("Control+Alt+Digit1")                # a shortcut, then a sentinel letter on the wall
                page.wait_for_url("**/screen", timeout=8000)
                time.sleep(0.5)
                assert not [m for m in ctl(P1)[mid:] if m["type"] == "text"], f"a shortcut typed into the phone: {ctl(P1)[mid:]}"
            check("typing in Focus reaches the phone without changing the view, and a shortcut types nothing into it", typing_reaches_the_phone_and_shortcuts_do_not)
            def wall_refits_when_the_window_narrows():
                page.goto(base + "/screen")
                until(lambda: page.locator("[data-live-serial]").count() == 4, "the wall tiles", 15, 0.3)
                try:
                    page.set_viewport_size({"width": 800, "height": 1100})     # the wall was measured at 1400 wide; the page must follow
                    until(lambda: page.evaluate("document.documentElement.scrollWidth <= window.innerWidth"),
                          "the page to fit the narrower window (the wall column could not shrink)", 5, 0.2)
                    box = page.get_by_test_id("wall-box").bounding_box()
                    assert box["x"] + box["width"] <= 800 + 1, f"the wall is {box['x'] + box['width']:.0f} px wide in an 800 px window"
                    assert page.locator("[data-live-serial]").count() == 4
                finally:
                    page.set_viewport_size({"width": 1400, "height": 1100})
            check("the wall refits when the window gets narrower", wall_refits_when_the_window_narrows)

            # ---- a phone whose scrcpy server crashes at startup (like a Galaxy A10e on Android 9) ----
            def a_crashing_phone_is_explained():
                # A focus session an earlier check opened on this phone lingers a few seconds after its page left; wait it out.
                until(lambda: not [s for s in status()["sessions"] if s["serial"] == P3 and s["profile"] == "focus"],
                      "the earlier focus session on this phone to stop", 15, 0.25)
                (fake / "scrcpy").mkdir(exist_ok=True)
                (fake / "logcat").mkdir(exist_ok=True)
                (fake / "scrcpy" / f"{P3}.die").write_text("Aborted")
                (fake / "logcat" / P3).write_text(
                    "I/ActivityManager(  700): Start proc 12001:com.example.chat/u0a99 for service\n"
                    "F/libc    (11999): Fatal signal 6 (SIGABRT), code -1 (SI_QUEUE) in tid 11999 (main), pid 11999 (app_process)\n"
                    f"E/scrcpy  (11999): giving up on {P3} at 192.168.7.20\n")
                starts = lambda: sum(1 for ln in (fake / "log").read_text().splitlines() if ln.startswith(P3) and "com.genymobile.scrcpy.Server" in ln)
                before = starts()                  # earlier checks started this phone's server too
                page.goto(f"{base}/screen/{P3}")
                banner = page.get_by_text("Live video isn't available")
                banner.wait_for(timeout=20000)
                shown = banner.inner_text()
                assert "didn't start: Aborted." in shown and "Fatal signal 6" in shown, f"the page does not say why:\n{shown}"
                assert "Showing screenshots instead" in shown, shown
                assert P3 not in shown and "192.168.7.20" not in shown, f"the page text leaks a serial or an address:\n{shown}"
                assert starts() - before == 3, f"expected exactly 3 tries before giving up, the phone's server was started {starts() - before} times"
                page.evaluate("""() => { window.__copied = null;
                    Object.defineProperty(navigator, 'clipboard', {value: {writeText: async (t) => { window.__copied = t; }}, configurable: true}); }""")
                page.get_by_role("button", name="Copy diagnostics").click()
                page.get_by_text("Diagnostics copied").wait_for(timeout=10000)
                report = page.evaluate("window.__copied")
                assert isinstance(report, str) and "Video: off - The phone's scrcpy server didn't start: Aborted. Phone log: " in report, report
                assert "Fatal signal 6" in report, report
                for private in (P3, "192.168.7.20", "127.0.0.1", socket.gethostname()):
                    assert private not in report, f"the copied report leaks {private!r}:\n{report}"
                print("      crash report:\n        " + report.strip().replace("\n", "\n        "))
                # The screenshot fallback keeps a way to pick another phone in the full-screen layout
                # (the page may already be in it: a window as big as its screen turns the layout on by itself)
                nav = page.get_by_role("navigation", name="Main").first
                pressed = nav.is_visible()
                if pressed:
                    page.keyboard.press("Control+Alt+KeyF")
                until(lambda: not nav.is_visible(), "the full-screen layout", 5, 0.1)
                strip = page.get_by_role("navigation", name="Choose a phone")
                until(lambda: strip.is_visible() and strip.get_by_role("button").count() == 4, "the filmstrip beside the screenshot fallback", 5, 0.1)
                if pressed:
                    page.keyboard.press("Control+Alt+KeyF")
            check("a phone whose server crashes at start is given up on after 3 tries, with the reason on the page and in the report", a_crashing_phone_is_explained)

            # ---- many phones: nothing caps the count, and only some tiles stream live ----
            def many_phones_share_a_live_budget():
                extra = [f"R58X9{i:03d}ZZZ" for i in range(1, 37)]
                devices = fake / "devices"
                original = devices.read_text()
                devices.write_text(original + "".join(f"{s} device SM_A156U 310 80\n" for s in extra))
                try:
                    page.goto(base + "/")
                    tiles = page.locator("[data-live-serial]")
                    until(lambda: tiles.count() == 40, "40 tiles on the Phones page", 40, 0.5)
                    until(lambda: page.locator("canvas").count() >= 6, "some tiles to go live", 20, 0.5)
                    time.sleep(3)                                                # let the budget settle
                    live = page.locator("canvas").count()
                    assert 6 <= live <= 24, f"{live} tiles are live; the budget starts at 24"
                    snaps = page.locator('[data-live-serial] img[src*="thumb.jpg"]').count()
                    assert snaps >= 40 - live - 4, f"{live} live but only {snaps} snapshots of 40 tiles"
                    wall = sum(x["profile"] == "wall" for x in status()["sessions"])
                    assert wall <= 26, f"the server has {wall} wall sessions for {live} live tiles"
                    cold = page.evaluate("() => [...document.querySelectorAll('[data-live-serial]')].filter(e => !e.querySelector('canvas')).map(e => e.dataset.liveSerial)")
                    assert cold, "every tile is live"
                    tile = page.locator(f'[data-live-serial="{cold[-1]}"]')
                    tile.hover()
                    until(lambda: tile.locator("canvas").count() == 1, "the hovered tile to go live", 8, 0.2)
                    until(lambda: page.locator("canvas").count() <= 24, "the live count to stay within the budget", 8, 0.2)
                    page.goto(base + "/screen")
                    wtiles = page.locator("[data-live-serial]")
                    until(lambda: wtiles.count() == 40, "40 wall tiles", 40, 0.5)
                    box = page.get_by_test_id("wall-box")
                    fits = box.evaluate("el => el.scrollHeight <= el.clientHeight + 1")
                    assert fits, "the 40-phone wall needs scrolling at 1400 x 1100; it should fit"
                    until(lambda: page.locator("canvas").count() >= 6, "wall tiles to go live", 20, 0.5)
                    assert page.locator("canvas").count() <= 24, "more than 24 live tiles on the wall at first"
                    # Full-screen Focus on a phone far down the list: the other 39 are beside it, live up to the budget
                    page.goto(f"{base}/screen/{extra[29]}")
                    enter_full_screen(page)
                    others = page.locator('[data-testid="cockpit-wall"] [data-live-serial]')
                    until(lambda: others.count() == 39, "39 tiles beside the open phone", 20, 0.3)
                    until(lambda: page.locator('[data-testid="cockpit-wall"] canvas').count() >= 6, "some of the tiles to go live", 20, 0.5)
                    time.sleep(2)
                    on_wall = page.locator('[data-testid="cockpit-wall"] canvas').count()
                    assert on_wall <= 24, f"{on_wall} tiles are live beside the open phone; the budget starts at 24"
                    until(lambda: any(n >= 8 for n in painted(page, FOCUS)), "the focus canvas to paint", 15)
                    cold39 = page.evaluate("() => [...document.querySelectorAll('[data-testid=\"cockpit-wall\"] [data-live-serial]')].filter(e => !e.querySelector('canvas')).map(e => e.dataset.liveSerial)")
                    assert cold39, "every tile beside the open phone is live"
                    wall_tile = page.locator(f'[data-testid="cockpit-wall"] [data-live-serial="{cold39[0]}"]')
                    wall_tile.scroll_into_view_if_needed()
                    wall_tile.hover()
                    until(lambda: wall_tile.locator("canvas").count() == 1, "the hovered tile beside the open phone to go live", 8, 0.2)
                    page.keyboard.press("Control+Alt+KeyF")
                    until(lambda: sidebar().is_visible(), "Ctrl+Alt+F to turn full screen off", 5, 0.1)
                    return f"{live} live, {snaps} snapshots, {wall} server sessions of 40 phones; {on_wall} live beside the open phone in full screen; the hovered one went live"
                finally:
                    devices.write_text(original)
            check("40 phones: no limit on tiles, at most 24 live at first, pointing at a tile makes it live", many_phones_share_a_live_budget)

            # ---- the whole run ----
            def clean_console():
                assert not csp, f"CSP violations: {csp}"
                assert not console_errors, f"{len(console_errors)} console error(s): {console_errors[:3]}"
            check("the page reports no console errors, including no CSP violation", clean_console)
            return res.failed
        finally:
            browser.close()


def stop(proc: subprocess.Popen) -> None:
    """Stop the dashboard we started and anything it started (the fake phones' servers), nothing else."""
    if proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except OSError:
            pass
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass
            proc.wait(timeout=5)


def main(argv: list[str]) -> int:
    shots = Path(argv[argv.index("--shots") + 1]) if "--shots" in argv else None
    if not (WEB_DIST / "index.html").is_file():
        print("FAIL  the web app is not built: run `npm run build` in dashboard/web first", flush=True)
        return 1
    root = Path(tempfile.mkdtemp(prefix="pf-e2e-"))
    proc: subprocess.Popen | None = None
    log = root / "dashboard.log"
    try:
        lab = build_lab(root)
        port = free_port()
        with open(log, "wb") as out:
            # uvicorn in-process, after telling the dashboard that the stand-in jar is the pinned one
            boot = ("from app.services import scrcpy_proto as p; import uvicorn; "
                    f"p.JAR_SHA256 = {JAR_STAND_IN_SHA256!r}; "
                    f"uvicorn.run('app.main:app', host='127.0.0.1', port={port}, log_level='warning')")
            proc = subprocess.Popen([sys.executable, "-c", boot], cwd=SERVER, env=lab, stdout=out, stderr=subprocess.STDOUT,
                                    start_new_session=True)
        base = f"http://127.0.0.1:{port}"

        def up() -> bool:
            if proc.poll() is not None:
                raise SystemExit(f"the dashboard exited early:\n{log.read_text(errors='replace')[-2000:]}")
            try:
                return urllib.request.urlopen(base + "/api/session", timeout=2).status == 200
            except OSError:
                return False
        until(up, "the dashboard to answer", 30, 0.3)
        failed = run(base, lab, shots)
        if failed:
            print(f"\n{len(failed)} check(s) failed. The dashboard's log:\n{log.read_text(errors='replace')[-3000:]}", flush=True)
            return 1
        print("\nAll checks passed.", flush=True)
        return 0
    finally:
        if proc is not None:
            stop(proc)
        shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))        # a cancelled CI job still stops the dashboard we started
    sys.exit(main(sys.argv[1:]))
