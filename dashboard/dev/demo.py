"""Run the dashboard against a simulated 10-phone lab. No phones, adb or root needed.

    cd dashboard/server
    python -m venv .venv && .venv/bin/pip install -r requirements.txt
    .venv/bin/python ../dev/demo.py            # then open http://localhost:8080
                                                # password: demo-password

Everything lives in a temp folder. Host services, STF, Tailscale and the smart plug are
simulated too, so every page has something to show. Use it to try the dashboard or to
work on the UI (run `npm run dev` in dashboard/web alongside it for hot reload).
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import random
import shutil
import stat
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
SERVER = HERE.parent / "server"
REPO = HERE.parent.parent
PASSWORD = "demo-password"

# serial, state, battery temperature (tenths of °C), battery level
LAB = [
    ("R58X10A1F2C", "device", 318, 91),
    ("R58X10A1F3D", "device", 334, 87),
    ("R58X10A1F4E", "device", 305, 95),
    ("R58X10A1F5A", "device", 462, 64),
    ("R58X10A1F6B", "device", 327, 78),
    ("R58X10A1F7C", "device", 341, 83),
    ("R58X10A1F8D", "device", 312, 90),
    ("R58X10A1F9E", "device", 412, 72),
    ("R58X10A1FA0", "device", 322, 88),
    ("R58X10A1FB1", "device", 300, 100),
]
MISSING = {"R58X10A1FB1"}
WALLPAPERS = [(36, 83, 200), (24, 110, 120), (120, 60, 150), (180, 90, 40), (30, 120, 80),
              (60, 70, 150), (150, 50, 70), (40, 100, 160), (90, 110, 40), (70, 70, 80)]


def font(size: int, bold: bool = False):
    for path in (f"/usr/share/fonts/truetype/dejavu/DejaVuSans{'-Bold' if bold else ''}.ttf",
                 f"/Library/Fonts/Arial{' Bold' if bold else ''}.ttf",
                 "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    return ImageFont.load_default(size)


def status_bar(d: ImageDraw.ImageDraw, w: int, dark_text: bool) -> None:
    c = (20, 30, 45) if dark_text else (255, 255, 255)
    d.text((48, 28), "10:24", font=font(38, True), fill=c)
    d.rounded_rectangle((w - 120, 36, w - 60, 66), 6, outline=c, width=3)
    d.rectangle((w - 114, 42, w - 76, 60), fill=c)


def home_screen(label: str, color: tuple[int, int, int]) -> Image.Image:
    w, h = 1080, 2340
    img = Image.new("RGB", (w, h))
    d = ImageDraw.Draw(img)
    for y in range(h):  # simple vertical wallpaper gradient
        t = y / h
        d.line([(0, y), (w, y)], fill=tuple(int(c * (1 - t) + 15 * t) for c in color))
    status_bar(d, w, False)
    d.text((w // 2, 360), "10:24", font=font(210, True), fill="white", anchor="mm")
    d.text((w // 2, 520), "Friday, December 4", font=font(48), fill=(235, 240, 245), anchor="mm")
    d.rounded_rectangle((w // 2 - 120, 600, w // 2 + 120, 680), 40, fill=(244, 196, 48))
    d.text((w // 2, 640), label, font=font(46, True), fill=(23, 34, 51), anchor="mm")
    apps = [("MT Tech", (36, 83, 200)), ("MT Client", (35, 132, 90)), ("Settings", (90, 100, 115)), ("Camera", (40, 40, 50)),
            ("Files", (199, 124, 2)), ("Clock", (60, 60, 120)), ("Maps", (30, 130, 140)), ("Browser", (194, 53, 43))]
    for i, (name, c) in enumerate(apps):
        col, row = i % 4, i // 4
        x = 110 + col * 250
        y = 1500 + row * 300
        d.rounded_rectangle((x, y, x + 160, y + 160), 44, fill=c)
        d.text((x + 80, y + 80), name[0], font=font(80, True), fill="white", anchor="mm")
        d.text((x + 80, y + 205), name, font=font(36), fill="white", anchor="mm")
    d.rounded_rectangle((90, 2120, w - 90, 2240), 60, fill=(255, 255, 255))
    d.text((150, 2180), "Search", font=font(44), fill=(110, 120, 135), anchor="lm")
    return img


def work_orders(label: str) -> Image.Image:
    """A screen from an example technician app, for the demo only."""
    w, h = 1080, 2340
    img = Image.new("RGB", (w, h), (245, 247, 250))
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, w, 330), fill=(23, 34, 51))
    status_bar(d, w, False)
    d.text((60, 200), "Work orders", font=font(76, True), fill="white")
    d.text((w - 60, 230), label, font=font(40, True), fill=(244, 196, 48), anchor="rm")
    orders = [("WO-1042", "Camera install", "Hialeah", "Today 1:00 PM", (36, 83, 200)),
              ("WO-1043", "Network drop x4", "Coral Gables", "Today 3:30 PM", (35, 132, 90)),
              ("WO-1044", "POS printer swap", "Homestead", "Tomorrow 9:00 AM", (199, 124, 2)),
              ("WO-1045", "Site survey", "Fort Lauderdale", "Tomorrow 2:00 PM", (90, 100, 115)),
              ("WO-1046", "NVR replacement", "Boca Raton", "Mon 10:00 AM", (194, 53, 43))]
    for i, (wo, job, city, when, c) in enumerate(orders):
        y = 400 + i * 330
        d.rounded_rectangle((50, y, w - 50, y + 290), 28, fill="white", outline=(215, 222, 230), width=3)
        d.rectangle((50, y + 30, 62, y + 260), fill=c)
        d.text((110, y + 50), wo, font=font(40), fill=(91, 102, 118))
        d.text((110, y + 110), job, font=font(58, True), fill=(23, 34, 51))
        d.text((110, y + 200), f"{city}   {when}", font=font(40), fill=(91, 102, 118))
    d.rectangle((0, h - 200, w, h), fill="white")
    for i, name in enumerate(["Orders", "Map", "Photos", "Profile"]):
        d.text((135 + i * 270, h - 100), name, font=font(38, i == 0), fill=(36, 83, 200) if i == 0 else (91, 102, 118), anchor="mm")
    return img


def build_lab(root: Path) -> dict[str, str]:
    fake = root / "fake"
    (fake / "screens").mkdir(parents=True)
    (fake / "unplugged").mkdir()
    with (fake / "devices").open("w") as f:
        for serial, st, temp, lvl in LAB:
            f.write(f"{serial} {st} SM_A156U {temp} {lvl}\n")
    for s in MISSING:
        (fake / "unplugged" / s).touch()
    for i, (serial, *_rest) in enumerate(LAB):
        label = f"PF-{i + 1:02d}"
        img = work_orders(label) if i in (1, 5) else home_screen(label, WALLPAPERS[i])
        img.save(fake / "screens" / f"{serial}.png", optimize=False, compress_level=1)
    home_screen("PF", WALLPAPERS[0]).save(fake / "screens" / "default.png", compress_level=1)
    adb = fake / "adb"
    shutil.copy(SERVER / "tests" / "fake_adb", adb)
    adb.chmod(adb.stat().st_mode | stat.S_IEXEC)

    pf = root / "pf"
    (pf / "venv" / "bin").mkdir(parents=True)
    (pf / "venv" / "bin" / "python").symlink_to(sys.executable)
    with (pf / "phones.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["label", "serial", "hub_port", "notes"])
        for i, (serial, *_rest) in enumerate(LAB):
            w.writerow([f"PF-{i + 1:02d}", serial, i + 1, "SM-A156U"])
    shutil.copy(REPO / "host" / "pf" / "run_all.py", pf / "run_all.py")
    (pf / "smoke_test.py").write_text(
        '"""Open the MT Tech app on each phone and check the login screen appears."""\n'
        "import os, time\n"
        "for s in os.environ.get('PF_SERIALS', '').split(','):\n"
        "    print(f'{s}: launching com.mttech.technician', flush=True)\n"
        "    time.sleep(0.4)\n"
        "    print(f'{s}: login screen OK', flush=True)\n")

    # 24 hours of health checks every 10 minutes
    now = time.time()
    rnd = random.Random(7)
    with (pf / "health.csv").open("w") as f:
        f.write("time,label,serial,battery_pct,temp_c\n")
        for k in range(144, -1, -1):
            t = now - k * 600
            ts = datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")
            for i, (serial, _st, temp, lvl) in enumerate(LAB):
                if serial in MISSING and k < 30:
                    continue
                base = 31 + 2.2 * math.sin((t / 3600 + i) / 3.2) + rnd.uniform(-0.3, 0.3)
                if i == 3:
                    base += max(0, (40 - k)) * 0.33  # PF-04 heating up over the last few hours
                if i == 7:
                    base += 5
                battery = max(20, min(100, lvl + 8 * math.sin((t / 3600 + i * 2) / 4)))
                f.write(f"{ts},PF-{i + 1:02d},{serial},{battery:.0f},{base:.1f}\n")
    with (pf / "alerts.csv").open("w") as f:
        f.write("time,message\n")
        for mins, msg in [(400, "Phone farm: only 9/10 phones online"), (60, "Phone farm: PF-04 battery at 41.3C. Check it."),
                          (20, "Phone farm: PF-04 battery at 45.4C. Unplug it now.")]:
            f.write(f'{datetime.fromtimestamp(now - mins * 60, timezone.utc).isoformat(timespec="seconds")},"{msg}"\n')

    state = root / "state"
    jobs = state / "jobs"
    jobs.mkdir(parents=True)
    serials = [s for s, *_ in LAB if s not in MISSING]
    history = []
    for n, (script, mins, took, status, sel) in enumerate([("run_all.py", 190, 41, "ok", serials), ("smoke_test.py", 75, 4, "ok", serials[:5]),
                                                            ("smoke_test.py", 30, 3, "failed", serials[5:7])]):
        jid = time.strftime("%Y%m%d-%H%M%S-", time.localtime(now - mins * 60)) + f"{n:04x}"
        history.append({"id": jid, "script": script, "serials": sel, "status": status, "started": now - mins * 60,
                        "ended": now - mins * 60 + took, "exit_code": 0 if status == "ok" else 1})
        lines = [f"{s}: launching com.mttech.technician\n{s}: login screen OK\n" for s in sel]
        if status == "failed":
            lines[-1] = f"{sel[-1]}: launching com.mttech.technician\nTraceback (most recent call last):\n  ...\nTimeoutError: login screen not shown after 20 s\n"
        (jobs / f"{jid}.log").write_text("".join(lines))
    (jobs / "index.json").write_text(json.dumps(history, indent=1))

    conf = root / "phonebotfarm.conf"
    conf.write_text(f'PF_USER="labuser"\nPF_DIR="{pf}"\nPF_EXPECTED="10"\nPF_TEMP_WARN="40"\nPF_TEMP_UNPLUG="45"\n'
                    'ALERT_URL="https://ntfy.sh/mt-lab-alerts"\n')
    seed_apps(state, fake)
    maestro, nightly = seed_tests(state, pf, fake)
    seed_schedules(state, nightly, history[1])
    # No automatic app checks: the example repo is made up and the demo stays offline.
    return {"FAKE": str(fake), "ADB": str(adb), "PF_CONF": str(conf), "PF_STATE_DIR": str(state),
            "PF_APPS_TICK": "0", "PF_MAESTRO": str(maestro)}


def seed_apps(state: Path, fake: Path) -> None:
    """Two example apps: one from GitHub releases with a mix of phone states, one uploaded."""
    sys.path.insert(0, str(SERVER / "tests"))
    from fakeapk import make_apk

    now = time.time()
    serials = [s for s, *_ in LAB]
    examples = [
        ("mt-tech-technician", "MT Tech technician", "com.mttech.tech", 240, "2.4.0",
         {"source": "github", "repo": "migtam628/mt-tech-app", "asset": "*-release.apk"},
         {"origin": "GitHub release v2.4.0", "release": "v2.4.0", "asset": "tech-2.4.0-release.apk"},
         {"at": now - 140, "ok": True, "message": "No new build. Newest is v2.4.0, 2.4.0 (240)."}),
        ("mt-tech-client", "MT Tech client", "com.mttech.client", 182, "1.8.2",
         {"source": "upload"}, {"origin": "Uploaded client-1.8.2.apk"}, {}),
    ]
    apps = []
    for i, (app_id, name, pkg, code, ver, src, extra, check) in enumerate(examples):
        folder = state / "apps" / app_id
        folder.mkdir(parents=True)
        data = make_apk(pkg, code, ver)
        sha = __import__("hashlib").sha256(data).hexdigest()
        file = f"{code}-{sha[:12]}.apk"
        (folder / file).write_bytes(data)
        label = f"{ver} ({code})"
        phones = {}
        for n, s in enumerate(serials):
            if s in MISSING:
                continue
            have = label
            rec = {"state": "current", "version": label, "sha": sha, "message": "", "at": now - 3600 - n * 40}
            if i == 0 and n == 3:  # the warm phone is running a job
                have = "2.3.1 (231)"
                rec = {"state": "waiting", "version": have, "message": "Busy with a job. Installs when it's free.", "at": now - 60}
            elif i == 0 and n == 6:
                have = "2.4.0-debug (240)"
                rec = {"state": "failed", "version": have, "fail_sha": sha, "tries": 3, "at": now - 900,
                       "message": "INSTALL_FAILED_UPDATE_INCOMPATIBLE: The phone has this app signed with a "
                                  "different key (a debug build, for example). Use Uninstall and install to replace it."}
            phones[s] = rec
            ver_name, ver_code = have.split(" (")[0], have.split("(")[1].rstrip(")")
            (fake / "pkgs" / s).mkdir(parents=True, exist_ok=True)
            (fake / "pkgs" / s / pkg).write_text(f"{ver_code} {ver_name}\n")
        apps.append({"id": app_id, "name": name, "repo": "", "asset": "", "prereleases": False, "url": "",
                     "auto": True, **src, "check": check, "phones": phones, "created": now - 86400 * 3,
                     "current": {"file": file, "package": pkg, "version_code": code, "version_name": ver,
                                 "label": label, "sha256": sha, "size": len(data) + 18_400_000 * (2 - i),
                                 "fetched": now - 3600 * (5 + 20 * i), **extra}})
    (state / "apps" / "apps.json").write_text(json.dumps({"apps": apps, "poll_minutes": 5}, indent=1))


FLOWS = {
    "login.yaml": ("Login", "smoke", "- launchApp:\n    clearState: true\n- tapOn: Email\n- inputText: ${TEST_EMAIL}\n"
                                     "- tapOn: Sign in\n- assertVisible: Today's work orders\n"),
    "open_job.yaml": ("Open a work order", "jobs, nightly", "- launchApp\n- tapOn: WO-48213\n- assertVisible: Site contact\n"),
    "close_out.yaml": ("Close out a job", "jobs, nightly", "- launchApp\n- tapOn: WO-48213\n- tapOn: Close out\n"
                                                         "- tapOn: Add photo\n- tapOn: Submit\n- assertVisible: Submitted\n"),
}


def seed_tests(state: Path, pf: Path, fake: Path) -> tuple[Path, str]:
    """Three flows for the technician app, the fake Maestro (PF-07 fails "Close out a job",
    as on a real phone with a broken build), and two earlier runs: last night's and this morning's."""
    maestro = fake / "maestro"
    shutil.copy(SERVER / "tests" / "fake_maestro", maestro)
    maestro.chmod(maestro.stat().st_mode | stat.S_IEXEC)
    (pf / "flows").mkdir()
    for file, (name, tags, steps) in FLOWS.items():
        (pf / "flows" / file).write_text(f"appId: com.mttech.tech\nname: {name}\ntags: [{tags}]\n---\n{steps}")
    bad = LAB[6][0]
    (fake / "maestro-fail").mkdir()
    (fake / "maestro-fail" / bad).write_text("Close out a job\n")

    now = time.time()
    serials = [s for s, *_ in LAB if s not in MISSING]
    labels = {s: f"PF-{i + 1:02d}" for i, (s, *_r) in enumerate(LAB)}
    nightly = ""
    for mins, trigger, files, fail in [(8 * 60 + 40, "Nightly", ["open_job.yaml", "close_out.yaml"], True),
                                       (95, "manual", list(FLOWS), False)]:
        started = now - mins * 60
        run_id = time.strftime("%Y%m%d-%H%M%S-", time.localtime(started)) + ("a1f3" if fail else "07c2")
        names = [FLOWS[f][0] for f in files]
        phones = {}
        for n, s in enumerate(serials):
            d = state / "tests" / run_id / s
            d.mkdir(parents=True)
            broken = fail and s == bad
            results = [{"name": x, "status": "failed" if broken and x == "Close out a job" else "passed",
                        "time": round(6 + 3.1 * k + (n % 3) * 0.7, 1),
                        "message": 'Element not found: Text matching regex: Submitted' if broken and x == "Close out a job" else ""}
                       for k, x in enumerate(names)]
            (d / "maestro.log").write_text("".join(f"> Flow {r['name']}\n  {'❌ ' + r['message'] if r['message'] else '✅ passed'}\n"
                                                   for r in results))
            (d / "logcat.txt").write_text("12-04 02:00:01.120  4211  4211 I ActivityManager: Start proc com.mttech.tech\n"
                                          + ("12-04 02:00:09.871  4211  4290 E CloseOut: upload failed: HTTP 500 from /api/closeout\n"
                                             if broken else ""))
            cases = "".join(f'<testcase id="{r["name"]}" name="{r["name"]}" classname="{r["name"]}" time="{r["time"]}" '
                            + ('status="ERROR"><failure>' + r["message"] + "</failure></testcase>" if r["message"] else 'status="SUCCESS"/>')
                            for r in results)
            (d / "report.xml").write_text(f'<testsuites><testsuite name="Test Suite" device="{s}">{cases}</testsuite></testsuites>')
            files_rec = {"log": "maestro.log", "report": "report.xml", "logcat": "logcat.txt", "shots": [], "videos": []}
            if broken:
                (d / "debug").mkdir()
                shot = d / "debug" / f"screenshot-❌-{int(started * 1000)}-(Close out a job).png"
                work_orders(labels[s]).save(shot, compress_level=1)
                files_rec["shots"] = [str(shot.relative_to(d))]
                if shutil.which("ffmpeg"):  # a short clip so the player has something to show
                    os.system(f'ffmpeg -loglevel error -y -loop 1 -t 4 -i "{shot}" -vf "scale=540:-2,format=yuv420p" '
                              f'-c:v libx264 -preset veryfast "{d / "video-1.mp4"}"')
                    if (d / "video-1.mp4").exists():
                        files_rec["videos"] = ["video-1.mp4"]
            took = sum(r["time"] for r in results) + 9
            phones[s] = {"label": labels[s], "status": "failed" if broken else "passed", "message": "",
                         "apps": {"com.mttech.tech": "2.4.0-debug (240)" if s == bad else
                                  ("2.3.1 (231)" if s == LAB[3][0] and not fail else "2.4.0 (240)")},
                         "started": started + 20, "ended": started + 20 + took, "flows": results, "files": files_rec}
        total = len(names) * len(phones)
        failed = 1 if fail else 0
        run = {"id": run_id, "status": "failed" if fail else "passed", "started": started, "ended": started + 140,
               "trigger": trigger, "flows": files, "tags": "nightly" if fail else "", "env_keys": ["TEST_EMAIL"],
               "app_ids": ["com.mttech.tech"], "options": {"update_apps": True, "video": True, "logcat": True},
               "summary": {"flows": total, "passed": total - failed, "failed": failed,
                           "failures": {"Close out a job": [labels[bad]]} if fail else {}, "errors": 0},
               "tested": "2.4.0 (240), 2.4.0-debug (240)" if fail else "2.3.1 (231), 2.4.0 (240)",
               "phones": phones}
        if fail:
            nightly = run_id
        run["message"] = (f"UI tests (Nightly): 1 of {total} flows failed on {len(phones)} phones on {run['tested']}: "
                          f"Close out a job on {labels[bad]}." if fail else
                          f"UI tests passed: {total} flows on {len(phones)} phones on {run['tested']}.")
        (state / "tests" / run_id / "run.json").write_text(json.dumps(run, indent=1))
    return maestro, nightly


def seed_schedules(state: Path, nightly_run: str, smoke_job: dict) -> None:
    """The nightly UI tests (last night's run is the failed one) and a weekday-morning smoke test job."""
    run = json.loads((state / "tests" / nightly_run / "run.json").read_text())
    common = {"enabled": True, "serials": [], "flows": [], "tags": "", "env": {}, "update_apps": True, "video": True,
              "logcat": True, "script": "", "tz": "America/New_York", "created": run["started"] - 7 * 86400}
    items = [common | {"id": "5e1f0a92", "name": "Nightly", "kind": "tests", "days": [0, 1, 2, 3, 4, 5, 6], "time": "02:00",
                       "tags": "nightly", "env": {"TEST_EMAIL": "qa@mttech.test"},
                       "last": {"key": time.strftime("%Y-%m-%d 02:00", time.localtime(run["started"])), "at": run["started"],
                                "status": "running", "message": "", "run_id": nightly_run, "job_id": None}},
             common | {"id": "b3c0d417", "name": "Morning smoke test", "kind": "job", "days": [0, 1, 2, 3, 4], "time": "07:30",
                       "script": "smoke_test.py", "serials": smoke_job["serials"],
                       "last": {"key": time.strftime("%Y-%m-%d 07:30", time.localtime(smoke_job["started"])),
                                "at": smoke_job["started"], "status": "passed", "job_id": smoke_job["id"], "run_id": None,
                                "message": f"Morning smoke test: smoke_test.py finished on {len(smoke_job['serials'])} phones in "
                                           f"{int(smoke_job['ended'] - smoke_job['started'])} s."}}]
    path = state / "schedules.json"
    path.write_text(json.dumps({"schedules": items}, indent=1))
    path.chmod(0o600)


def simulate_host() -> None:
    """Make the Host page and the smart plug look like a real install."""
    from app.services import host, power

    async def service(_unit):
        return "active"

    async def stf():
        return {"installed": True, "compose": True, "url": "http://192.168.50.10:7100", "containers": [
            {"name": "stf-stf-1", "state": "running", "status": "Up 3 days"},
            {"name": "stf-rethinkdb-1", "state": "running", "status": "Up 3 days"}]}

    async def tailscale():
        return {"installed": True, "connected": True, "ip": "100.88.12.40"}

    async def ok(*_a, **_k):
        return "Done (demo)."

    host._service, host._stf, host._tailscale = service, stf, tailscale
    host.restart_stf = host.reboot_host = ok

    class Energy:
        current_consumption, consumption_today, voltage, current = 41.6, 0.73, 120.4, 0.35

    class Plug:
        alias, model, is_on = "USB hub", "EP25", True
        modules = {}

        async def update(self): pass
        async def disconnect(self): pass
        async def turn_on(self): Plug.is_on = True
        async def turn_off(self): Plug.is_on = False

    if power.Discover is not None:
        from kasa import Module
        Plug.modules = {Module.Energy: Energy()}

        async def discover(_host, credentials=None):
            return Plug()

        power.Discover.discover_single = staticmethod(discover)
        power.save_config("192.168.50.20", "lab@example.com", "demo")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()

    root = Path(tempfile.mkdtemp(prefix="pf-demo-"))
    os.environ.update(build_lab(root))
    sys.path.insert(0, str(SERVER))
    from app import auth
    from app.main import app
    import uvicorn

    auth.set_password(PASSWORD)
    simulate_host()
    print(f"Demo lab in {root}\nOpen http://{args.host}:{args.port} and sign in with: {PASSWORD}", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
