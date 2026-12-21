import io
import os
import time

import pytest
from PIL import Image

from app.services import scrcpy_proto
from conftest import PASSWORD


def wait_for(fn, timeout=15, step=0.2):
    end = time.time() + timeout
    while time.time() < end:
        val = fn()
        if val:
            return val
        time.sleep(step)
    raise AssertionError("timed out waiting")


# ---------- sign in ----------
def test_requires_login(anon):
    assert anon.get("/api/phones").status_code == 401
    s = anon.get("/api/session").json()
    assert s == {"authenticated": False, "has_password": True, "version": s["version"],
                 "passwd_command": "pf-dashboard-passwd" if os.name == "nt" else "sudo pf-dashboard-passwd"}


def test_wrong_password_then_throttle(anon):
    for _ in range(5):
        assert anon.post("/api/login", json={"password": "nope"}).status_code == 401
    r = anon.post("/api/login", json={"password": PASSWORD})
    assert r.status_code == 429


def test_login_cookie_and_csrf_header(anon):
    r = anon.post("/api/login", json={"password": PASSWORD})
    assert r.status_code == 200
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert anon.get("/api/phones").status_code == 200
    # changes need the dashboard's header
    assert anon.post("/api/phones/actions", json={"action": "wake", "serials": ["PF-01"]}).status_code == 403
    anon.post("/api/logout")
    assert anon.get("/api/phones").status_code == 401


def test_tampered_token_rejected(anon):
    anon.cookies.set("pf_session", "9999999999.abc.def")
    assert anon.get("/api/phones").status_code == 401


# ---------- phones ----------
def test_phone_list(client):
    d = client.get("/api/phones").json()
    by = {p["serial"]: p for p in d["phones"]}
    assert by["R58X0001AAA"]["label"] == "PF-01" and by["R58X0001AAA"]["temp_level"] == "ok"
    assert by["R58X0002BBB"]["temp"] == 41.5 and by["R58X0002BBB"]["temp_level"] == "warm"
    assert by["R58X0004DDD"]["temp_level"] == "hot" and by["R58X0004DDD"]["label"] == ""
    assert by["R58X0003CCC"]["state"] == "unauthorized" and "Allow" in by["R58X0003CCC"]["hint"]
    assert by["R58X0005EEE"]["state"] == "missing"
    assert by["R58X0001AAA"]["model"] == "SM A156U" and by["R58X0001AAA"]["android"] == "15"
    s = d["summary"]
    assert (s["ready"], s["expected"], s["problems"], s["hottest"]) == (3, 4, 2, 46.2)
    # mapped phones first, in port order
    assert [p["label"] for p in d["phones"][:2]] == ["PF-01", "PF-02"]


def test_bulk_configure_and_reboot(client, lab):
    r = client.post("/api/phones/actions", json={"action": "configure", "serials": ["PF-01", "R58X0002BBB"]})
    assert r.status_code == 200 and "2 of 2" in r.json()["message"]
    log = lab["log"].read_text()
    assert "R58X0001AAA shell settings put global window_animation_scale 0" in log
    assert "R58X0002BBB shell cmd uimode night yes" in log
    r = client.post("/api/phones/actions", json={"action": "reboot", "serials": ["R58X0003CCC"]}).json()
    assert r["results"][0]["ok"] is False  # unauthorized phone reports its own error
    assert client.post("/api/phones/actions", json={"action": "explode", "serials": ["PF-01"]}).status_code == 400


def test_bad_serial_rejected(client):
    assert client.get("/api/phones/-H/screen.jpg").status_code == 400


def test_screen_and_input(client, lab):
    r = client.get("/api/phones/PF-01/screen.jpg?w=360")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(r.content)).size == (360, 780)
    assert client.post("/api/phones/PF-01/input", json={"kind": "tap", "x": 0.5, "y": 0.5}).status_code == 200
    client.post("/api/phones/PF-01/input", json={"kind": "swipe", "x": 0.5, "y": 0.8, "x2": 0.5, "y2": 0.2, "ms": 300})
    client.post("/api/phones/PF-01/input", json={"kind": "text", "text": "hi there; rm -rf /"})
    client.post("/api/phones/PF-01/input", json={"kind": "key", "key": "home"})
    log = lab["log"].read_text()
    assert "shell input tap 540 1170" in log
    assert "shell input swipe 540 1871 540 468 300" in log
    assert r"shell input text hi%sthere\;%srm%s-rf%s/" in log
    assert "shell input keyevent KEYCODE_HOME" in log
    assert client.post("/api/phones/PF-01/input", json={"kind": "key", "key": "nuke"}).status_code == 400


@pytest.mark.parametrize("cut", ["half", "empty"])
@pytest.mark.parametrize("route", ["thumb.jpg", "screen.jpg"])
def test_a_cut_off_screenshot_is_a_plain_answer_not_a_crash(client, lab, route, cut):
    """A phone that drops off the cable mid-capture hands adb half a PNG, or none. That must come back as a short
    message the page can show, not an exception with a traceback in the log."""
    whole = (lab["fake"] / "screens" / "default.png").read_bytes()
    (lab["fake"] / "screens" / "R58X0001AAA.png").write_bytes(whole[: len(whole) // 2] if cut == "half" else b"")
    r = client.get(f"/api/phones/PF-01/{route}")
    assert r.status_code == 400 and r.json()["detail"]
    if cut == "half":
        assert "cut off" in r.json()["detail"] and "unplugged" in r.json()["detail"]
    assert client.get(f"/api/phones/PF-02/{route}").status_code == 200   # the other phones are not affected


def test_thumb_cached(client):
    assert client.get("/api/phones/PF-02/thumb.jpg").status_code == 200
    assert any(p["has_thumb"] for p in client.get("/api/phones").json()["phones"] if p["label"] == "PF-02")


def test_labels(client, lab):
    assert client.put("/api/phones/R58X0004DDD/label", json={"label": "PF-04", "port": "4"}).status_code == 200
    assert "PF-04,R58X0004DDD,4," in (lab["pf"] / "phones.csv").read_text()
    assert client.put("/api/phones/R58X0004DDD/label", json={"label": "PF-01"}).status_code == 400
    assert client.put("/api/phones/R58X0004DDD/label", json={"label": "bad;label"}).status_code == 400
    assert client.delete("/api/phones/PF-04/label").status_code == 200
    assert "R58X0004DDD" not in (lab["pf"] / "phones.csv").read_text()


def test_port_mapping(client, lab):
    original = (lab["pf"] / "phones.csv").read_text()
    st = client.post("/api/mapping/start", json={"ports": 2}).json()
    assert st["phase"] == "unplug" and st["port"] == 1
    unplug = lab["fake"] / "unplugged"
    # port 1 holds phone BBB
    (unplug / "R58X0002BBB").touch()
    wait_for(lambda: client.get("/api/mapping").json()["phase"] == "replug")
    (unplug / "R58X0002BBB").unlink()
    wait_for(lambda: client.get("/api/mapping").json()["port"] == 2)
    # unplugging an already-mapped phone is caught
    (unplug / "R58X0002BBB").touch()
    wait_for(lambda: "already PF-01" in client.get("/api/mapping").json()["message"])
    (unplug / "R58X0002BBB").unlink()
    (unplug / "R58X0001AAA").touch()
    wait_for(lambda: client.get("/api/mapping").json()["phase"] == "replug")
    (unplug / "R58X0001AAA").unlink()
    st = wait_for(lambda: (s := client.get("/api/mapping").json())["phase"] == "review" and s)
    assert [(a["label"], a["serial"]) for a in st["assignments"]] == [("PF-01", "R58X0002BBB"), ("PF-02", "R58X0001AAA")]
    st = client.post("/api/mapping/save").json()
    assert st["phase"] == "saved"
    csv_text = (lab["pf"] / "phones.csv").read_text()
    assert csv_text.splitlines()[1] == "PF-01,R58X0002BBB,1,SM A156U"
    (lab["pf"] / "phones.csv").write_text(original)
    for b in lab["pf"].glob("phones.csv.*.bak"):
        b.unlink()


def test_apk_install(client, lab):
    r = client.post("/api/apk", files={"file": ("mt-tech.apk", b"PK\x03\x04fake", "application/vnd.android.package-archive")},
                    data={"serials": "PF-01,PF-02"})
    assert r.status_code == 200, r.text
    assert "2 of 2" in r.json()["message"]
    assert lab["log"].read_text().count("install -r -g") == 2
    assert not list((lab["state"] / "uploads").iterdir())  # temp file removed
    bad = client.post("/api/apk", files={"file": ("notes.txt", b"x", "text/plain")})
    assert bad.status_code == 400


# ---------- jobs ----------
def test_jobs_run_log_and_one_job_per_phone(client, lab):
    script = b"import os, time, sys\nprint('phones:', os.environ['PF_SERIALS'])\nsys.stdout.flush()\ntime.sleep(float(os.environ.get('NAP', '0')))\n"
    r = client.post("/api/scripts", files={"file": ("check.py", script, "text/x-python")})
    assert r.status_code == 200
    assert client.post("/api/scripts", files={"file": ("check.py", script, "text/x-python")}).status_code == 400
    assert client.post("/api/scripts", files={"file": ("../evil.py", script, "text/x-python")}).status_code == 400
    names = [s["name"] for s in client.get("/api/jobs").json()["scripts"]]
    assert "check.py" in names

    job = client.post("/api/jobs", json={"script": "check.py", "serials": ["PF-01", "PF-02"]}).json()
    done = wait_for(lambda: (j := client.get(f"/api/jobs/{job['id']}/log").json())["job"]["status"] != "running" and j)
    assert done["job"]["status"] == "ok"
    assert "phones: R58X0001AAA,R58X0002BBB" in done["text"]

    slow = b"import os, time\nprint('working on', os.environ['PF_SERIALS'], flush=True)\ntime.sleep(30)\n"
    client.post("/api/scripts", files={"file": ("slow.py", slow, "text/x-python")})
    j1 = client.post("/api/jobs", json={"script": "slow.py", "serials": ["PF-01"]}).json()
    clash = client.post("/api/jobs", json={"script": "check.py", "serials": ["PF-01", "PF-02"]})
    assert clash.status_code == 400 and "PF-01" in clash.json()["detail"]
    busy = {p["serial"]: p["busy"] for p in client.get("/api/phones").json()["phones"]}
    assert busy["R58X0001AAA"] is True and busy["R58X0002BBB"] is False
    assert client.post(f"/api/jobs/{j1['id']}/stop").status_code == 200
    stopped = wait_for(lambda: (j := client.get(f"/api/jobs/{j1['id']}/log").json())["job"]["status"] != "running" and j)
    assert stopped["job"]["status"] == "stopped"
    assert client.get("/api/scripts/check.py").json()["text"].startswith("import os")


# ---------- health ----------
def test_health_history(client, lab):
    (lab["pf"] / "health.csv").write_text(
        "time,label,serial,battery_pct,temp_c\n"
        f"{time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(time.time() - 1200))},PF-01,R58X0001AAA,90,31.0\n"
        f"{time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(time.time() - 1200))},PF-02,R58X0002BBB,70,39.5\n"
        f"{time.strftime('%Y-%m-%dT%H:%M:%S+00:00', time.gmtime(time.time() - 600))},PF-01,R58X0001AAA,88,31.2\n"
        "2020-01-01T00:00:00+00:00,PF-01,R58X0001AAA,50,30.0\n")
    (lab["pf"] / "alerts.csv").write_text('time,message\n2026-12-04T09:00:00+00:00,"Phone farm: PF-04 battery at 46.2C. Unplug it now."\n')
    d = client.get("/api/health?hours=6").json()
    assert d["phones"] == ["PF-01", "PF-02"]
    assert len(d["temp"]) == 2 and d["temp"][0]["PF-02"] == 39.5 and d["battery"][1]["PF-01"] == 88
    assert d["alerts"][0]["message"].startswith("Phone farm: PF-04")


# ---------- settings ----------
def test_settings_roundtrip(client, lab):
    s = client.get("/api/settings").json()
    assert s["expected"] == 4 and s["user"] == "tester"
    r = client.put("/api/settings", json={"expected": 10, "temp_warn": 39, "temp_unplug": 44.5,
                                          "alert_url": "https://ntfy.sh/my-lab"})
    assert r.status_code == 200
    conf = lab["conf"].read_text()
    assert 'PF_EXPECTED="10"' in conf and 'PF_TEMP_UNPLUG="44.5"' in conf and "# test conf" in conf
    assert client.get("/api/phones").json()["summary"]["expected"] == 10
    assert client.put("/api/settings", json={"expected": 10, "temp_warn": 45, "temp_unplug": 40}).status_code == 400
    assert client.put("/api/settings", json={"expected": 10, "temp_warn": 39, "temp_unplug": 44,
                                             "alert_url": 'https://x/"$(reboot)"'}).status_code == 400
    client.put("/api/settings", json={"expected": 4, "temp_warn": 40, "temp_unplug": 45, "alert_url": ""})


def test_password_change(client):
    assert client.post("/api/settings/password", json={"current": "wrong", "new": "another password"}).status_code == 400
    assert client.post("/api/settings/password", json={"current": PASSWORD, "new": "short"}).status_code == 400
    assert client.post("/api/settings/password", json={"current": PASSWORD, "new": "another password"}).status_code == 200
    # the old session is signed out by the key change
    assert client.get("/api/phones").status_code == 401


# ---------- host and power ----------
def test_host_info(client):
    h = client.get("/api/host").json()
    assert h["adb_version"] == "37.0.3-fake"
    assert h["scrcpy_server"] == scrcpy_proto.VERSION  # the Screen page's diagnostics quote it
    linux = h["platform"] == "linux"
    assert {s["unit"] for s in h["services"]} >= ({"adb", "pf-health.timer"} if linux else {"adb", "pf-health"})
    assert h["stf"].get("supported", True) is linux  # STF is Linux only
    assert h["memory"]["total"] > 0 and h["uptime"] > 0


def test_power_without_plug(client):
    assert client.get("/api/power").json() == {"configured": False}
    r = client.post("/api/power/cycle", json={"seconds": 5})
    assert r.status_code == 400 and "Settings" in r.json()["detail"]
    cfg = client.put("/api/settings/plug", json={"host": "192.168.50.20", "username": "me@example.com", "password": "plug-secret-7Qx"}).json()
    assert cfg == {"host": "192.168.50.20", "username": "me@example.com", "has_password": True}
    assert "plug-secret-7Qx" not in client.get("/api/settings").text
    client.put("/api/settings/plug", json={"host": ""})


def test_ui_fallback_page(client):
    r = client.get("/phones")
    assert r.status_code == 200 and "web UI" in r.text
    assert r.headers["x-frame-options"] == "DENY"
    assert client.get("/api/nope").status_code == 404


def test_power_with_fake_plug(client, monkeypatch):
    """Exercise the plug code with a stand-in for python-kasa's device."""
    from app.services import power
    from kasa import Module

    class Energy:
        current_consumption = 38.4
        consumption_today = 0.61
        voltage = 120.2
        current = 0.32

    class Dev:
        alias, model, is_on = "USB hub", "EP25", True
        modules = {Module.Energy: Energy()}
        calls = []

        async def update(self): pass
        async def disconnect(self): pass

        async def turn_off(self):
            Dev.calls.append("off")
            Dev.is_on = False

        async def turn_on(self):
            Dev.calls.append("on")
            Dev.is_on = True

    async def fake_discover(host, credentials=None):
        assert host == "192.168.50.20" and credentials.username == "me@example.com"
        return Dev()

    monkeypatch.setattr(power.Discover, "discover_single", staticmethod(fake_discover))
    monkeypatch.setattr(power.asyncio, "sleep", lambda s: _noop())
    client.put("/api/settings/plug", json={"host": "192.168.50.20", "username": "me@example.com", "password": "plug-secret-7Qx"})
    st = client.get("/api/power").json()
    assert st["on"] is True and st["model"] == "EP25" and st["energy"]["current_consumption"] == 38.4
    st = client.post("/api/power/cycle", json={"seconds": 5}).json()
    assert Dev.calls == ["off", "on"] and st["on"] is True
    client.put("/api/settings/plug", json={"host": ""})


async def _noop():
    return None


def test_restart_adb_does_not_hang(client, monkeypatch):
    """adb start-server forks a daemon that inherits our pipes; the restart must not wait on it."""
    monkeypatch.setenv("FAKE_FORK", "1")
    t = time.time()
    r = client.post("/api/host/restart-adb")
    assert r.status_code == 200, r.text
    assert time.time() - t < 8


# ---------- review fixes ----------
def test_tap_on_a_landscape_picture(client, lab):
    """Taps are fractions of the picture the user clicked; a landscape picture means landscape pixels."""
    # Our cached size is portrait (1080x2340), but the user clicked a landscape frame.
    client.get("/api/phones/PF-02/thumb.jpg?max_age=0")
    client.post("/api/phones/PF-02/input", json={"kind": "tap", "x": 0.25, "y": 0.5, "landscape": True})
    assert "R58X0002BBB shell input tap 585 540" in lab["log"].read_text()
    # A screenshot that is itself landscape sets the size directly.
    Image.new("RGB", (2340, 1080), (10, 10, 10)).save(lab["fake"] / "screens" / "R58X0002BBB.png")
    r = client.get("/api/phones/PF-02/screen.jpg?w=540")
    assert Image.open(io.BytesIO(r.content)).size == (540, 249)
    client.post("/api/phones/PF-02/input", json={"kind": "tap", "x": 1, "y": 1})
    assert "R58X0002BBB shell input tap 2339 1079" in lab["log"].read_text()
    (lab["fake"] / "screens" / "R58X0002BBB.png").unlink()


def _run(client, name, code, serials):
    client.post("/api/scripts", files={"file": (name, code, "text/x-python")}, data={"overwrite": "true"})
    return client.post("/api/jobs", json={"script": name, "serials": serials})


def _finished(client, job_id):
    return wait_for(lambda: (j := client.get(f"/api/jobs/{job_id}/log").json())["job"]["status"] != "running" and j)


def test_script_without_pf_serials_claims_every_phone(client, lab):
    """An old run_all.py ignores PF_SERIALS, so the dashboard must not pretend it runs on a subset."""
    old = b"import time\nprint('all phones', flush=True)\ntime.sleep(30)\n"
    scripts = {s["name"]: s for s in client.get("/api/jobs").json()["scripts"]}
    r = _run(client, "legacy.py", old, ["PF-01"])
    assert r.status_code == 200, r.text
    job = r.json()
    assert job["all_phones"] is True
    assert {"R58X0001AAA", "R58X0002BBB", "R58X0004DDD", "R58X0005EEE"} <= set(job["serials"])
    scripts = {s["name"]: s for s in client.get("/api/jobs").json()["scripts"]}
    assert scripts["legacy.py"]["picks_phones"] is False
    # Every phone is now busy, so a job on PF-02 alone is refused.
    clash = _run(client, "picky.py", b"import os\nprint(os.environ['PF_SERIALS'])\n", ["PF-02"])
    assert clash.status_code == 400 and "PF-02" in clash.json()["detail"]
    client.post(f"/api/jobs/{job['id']}/stop")
    _finished(client, job["id"])
    # With the phones free, the script that reads PF_SERIALS runs on just PF-02.
    ok = _run(client, "picky.py", b"import os\nprint(os.environ['PF_SERIALS'])\n", ["PF-02"]).json()
    assert ok["all_phones"] is False and ok["serials"] == ["R58X0002BBB"]
    _finished(client, ok["id"])


def _alive(pid: int) -> bool:
    from app.services import procs
    return procs.alive(pid)


def test_stop_ends_processes_the_script_started(client, lab, tmp_path):
    pidfile = tmp_path / "child.pid"
    code = (b"import os, subprocess, sys, time\n"
            b"# PF_SERIALS\n"
            b"child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            b"open(" + repr(str(pidfile)).encode() + b", 'w').write(str(child.pid))\n"
            b"print('started', child.pid, flush=True)\n"
            b"child.wait()\n")
    job = _run(client, "spawner.py", code, ["PF-01"]).json()
    wait_for(lambda: pidfile.exists() and pidfile.read_text())
    child = int(pidfile.read_text())
    assert _alive(child)
    assert client.post(f"/api/jobs/{job['id']}/stop").status_code == 200
    done = _finished(client, job["id"])
    assert done["job"]["status"] == "stopped"
    assert not _alive(child), "the child process outlived Stop"
    assert "[dashboard] Stop requested." in done["text"]


def test_leftover_processes_are_ended_before_phones_are_freed(client, lab, tmp_path):
    pidfile = tmp_path / "orphan.pid"
    code = (b"import subprocess, sys\n# PF_SERIALS\n"
            b"p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
            b"open(" + repr(str(pidfile)).encode() + b", 'w').write(str(p.pid))\n")
    job = _run(client, "orphan.py", code, ["PF-01"]).json()
    done = _finished(client, job["id"])
    assert done["job"]["status"] == "ok"
    assert not _alive(int(pidfile.read_text()))
    assert "left running" in client.get(f"/api/jobs/{job['id']}/log").json()["text"]


def test_long_log_is_readable_to_the_end(client, lab):
    code = b"# PF_SERIALS\nimport sys\nfor i in range(9000):\n    print(f'line {i:05d} ' + 'x' * 60)\nprint('THE END')\n"
    job = _run(client, "chatty.py", code, ["PF-01"]).json()
    _finished(client, job["id"])
    first = client.get(f"/api/jobs/{job['id']}/log?offset=0").json()
    assert first["more"] is True and first["size"] > 256 * 1024
    # Reading on from each offset reaches the end even though the job has finished.
    text, page = first["text"], first
    while page["more"]:
        page = client.get(f"/api/jobs/{job['id']}/log?offset={page['offset']}").json()
        text += page["text"]
    assert text.rstrip().endswith("THE END") and text.count("\n") >= 9000
    # tail= starts near the end, which is what the log viewer opens with.
    tail = client.get(f"/api/jobs/{job['id']}/log?offset=0&tail=1000").json()
    assert tail["skipped"] > 0 and "THE END" in tail["text"] and tail["more"] is False
    full = client.get(f"/api/jobs/{job['id']}/log.txt")
    assert full.status_code == 200 and full.text.rstrip().endswith("THE END")


# ---------- thumbnails of a big wall ----------

def _png() -> bytes:
    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1080, 2340), (30, 60, 90)).save(buf, "PNG")
    return buf.getvalue()


def test_thumbnails_capture_three_at_a_time(lab, monkeypatch):
    """A wall of 100 phones asks for 100 pictures at once; the host takes a few at a time."""
    import asyncio
    from app.services import adb, phones as phones_svc
    png, busy, peak = _png(), 0, 0

    async def slow(serial):
        nonlocal busy, peak
        busy += 1
        peak = max(peak, busy)
        await asyncio.sleep(0.02)
        busy -= 1
        return png

    monkeypatch.setattr(adb, "screencap", slow)

    async def body():
        out = await asyncio.gather(*(phones_svc.screenshot(f"S{i:03d}", width=240, quality=60) for i in range(30)))
        assert len(out) == 30 and all(o[:2] == b"\xff\xd8" for o in out)
    asyncio.run(body())
    assert 2 <= peak <= phones_svc.THUMB_PARALLEL == 3


def test_two_requests_for_one_phone_share_a_capture(lab, monkeypatch):
    import asyncio
    from app.services import adb, phones as phones_svc
    png, calls = _png(), []

    async def once(serial):
        calls.append(serial)
        await asyncio.sleep(0.05)
        return png

    monkeypatch.setattr(adb, "screencap", once)

    async def body():
        a, b = await asyncio.gather(phones_svc.screenshot("S001", width=240), phones_svc.screenshot("S001", width=240))
        assert a == b
        await phones_svc.screenshot("S001", width=240)          # a later request takes its own
    asyncio.run(body())
    assert calls == ["S001", "S001"]


def test_requests_for_different_sizes_do_not_share_a_capture(lab, monkeypatch):
    import asyncio
    from app.services import adb, phones as phones_svc
    png = _png()

    async def slow(serial):
        await asyncio.sleep(0.05)
        return png

    monkeypatch.setattr(adb, "screencap", slow)

    async def body():
        small, big = await asyncio.gather(phones_svc.screenshot("S001", width=240, quality=60), phones_svc.screenshot("S001", width=320, quality=90))
        return Image.open(io.BytesIO(small)).width, Image.open(io.BytesIO(big)).width
    got = asyncio.run(body())
    assert got == (240, min(320, Image.open(io.BytesIO(png)).width)), f"widths were {got}"


def test_a_failed_thumbnail_reaches_every_waiter_and_the_next_try_is_fresh(lab, monkeypatch):
    import asyncio
    from app.services import adb, phones as phones_svc
    tries = []

    async def flaky(serial):
        tries.append(1)
        await asyncio.sleep(0.02)
        if len(tries) == 1:
            raise adb.AdbError("Couldn't capture the screen.")
        return _png()

    monkeypatch.setattr(adb, "screencap", flaky)

    async def body():
        res = await asyncio.gather(phones_svc.screenshot("S002", width=240), phones_svc.screenshot("S002", width=240), return_exceptions=True)
        assert all(isinstance(r, adb.AdbError) for r in res)
        assert (await phones_svc.screenshot("S002", width=240))[:2] == b"\xff\xd8"
    asyncio.run(body())


def test_expected_phones_can_be_above_100(client):
    cfg = client.get("/api/settings").json()
    body = {"expected": 500, "temp_warn": cfg["temp_warn"], "temp_unplug": cfg["temp_unplug"], "alert_url": ""}
    try:
        assert client.put("/api/settings", json=body).json()["expected"] == 500
        assert client.put("/api/settings", json={**body, "expected": 1001}).status_code == 422
    finally:
        client.put("/api/settings", json={**body, "expected": cfg["expected"]})
