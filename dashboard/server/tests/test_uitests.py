"""UI test runs with a fake Maestro and fake phones."""
from __future__ import annotations

import io
import json
import time
import urllib.parse
import zipfile

import pytest

from app.services import apps, jobs, uitests
from fakeapk import make_apk

READY = ["R58X0001AAA", "R58X0002BBB", "R58X0004DDD"]  # R58X0003CCC is unauthorized

LOGIN = b"""appId: com.mttech.tech
name: Login
tags:
  - smoke
---
- launchApp
- tapOn: "Sign in"
"""
JOB = b"""appId: com.mttech.tech
name: Open a job
tags: [jobs, nightly]
---
- launchApp
- runFlow: subflows/sign_in.yaml
"""


def upload(client, name, data):
    r = client.post("/api/tests/flows", files={"file": (name, data)})
    assert r.status_code == 200, r.text
    return r.json()["message"]


def wait_run(client, run_id, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        run = client.get(f"/api/tests/runs/{run_id}").json()
        if run["status"] != "running":
            client.portal.call(uitests.wait_idle)
            return client.get(f"/api/tests/runs/{run_id}").json()
        time.sleep(0.1)
    raise AssertionError(f"run still going: {run}")


def calls(lab):
    f = lab["fake"] / "maestro-calls.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def adb_log(lab):
    return lab["log"].read_text().splitlines()


def test_flows_upload_list_and_delete(client, lab):
    assert client.get("/api/tests").json()["flows"] == []
    assert upload(client, "login.yaml", LOGIN) == "Saved login.yaml."
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:  # a zipped folder: everything under one top folder
        z.writestr("flows/open_job.yaml", JOB)
        z.writestr("flows/config.yaml", "flows:\n  - '*'\n")
        z.writestr("flows/subflows/sign_in.yaml", "appId: com.mttech.tech\n---\n- tapOn: Sign in\n")
        z.writestr("__MACOSX/flows/._open_job.yaml", "junk")
    assert upload(client, "flows.zip", buf.getvalue()) == "Unpacked 3 files, 2 of them flows."
    assert (lab["pf"] / "flows" / "subflows" / "sign_in.yaml").exists()
    d = client.get("/api/tests").json()
    assert d["maestro"]["installed"] is True
    flows = {f["file"]: f for f in d["flows"]}
    assert sorted(flows) == ["login.yaml", "open_job.yaml"]  # config.yaml and subflows aren't flows
    assert flows["login.yaml"] | {"size": 0, "modified": 0} == {
        "file": "login.yaml", "name": "Login", "app_id": "com.mttech.tech", "tags": ["smoke"], "size": 0, "modified": 0}
    assert flows["open_job.yaml"]["tags"] == ["jobs", "nightly"]
    assert client.get("/api/tests/flows/login.yaml").text == LOGIN.decode()

    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("ok.yaml", "appId: x\n---\n")
        z.writestr("../evil.yaml", "appId: x\n---\n")
    r = client.post("/api/tests/flows", files={"file": ("bad.zip", bad.getvalue())})
    assert r.status_code == 400 and "unsafe path" in r.json()["detail"]
    assert not (lab["pf"] / "evil.yaml").exists()
    r = client.post("/api/tests/flows", files={"file": ("notes.txt", b"hi")})
    assert r.status_code == 400 and "Upload a flow" in r.json()["detail"]
    r = client.post("/api/tests/flows", files={"file": ("../x.yaml", b"appId: x\n---\n")})
    assert r.status_code == 200  # the name is reduced to x.yaml, inside the flows folder
    assert (lab["pf"] / "flows" / "x.yaml").exists()
    assert client.delete("/api/tests/flows/login.yaml").json()["message"] == "Deleted login.yaml."
    assert client.delete("/api/tests/flows/login.yaml").status_code == 404
    assert client.get("/api/tests/flows/..%2Fphones.csv").status_code in (400, 404)


def test_run_passes_on_every_ready_phone(client, lab):
    upload(client, "login.yaml", LOGIN)
    upload(client, "open_job.yaml", JOB)
    r = client.post("/api/tests/runs", json={"env": {"USER_EMAIL": "qa@mttech.test"}})
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "Running 2 flows on 3 phones."
    run = wait_run(client, r.json()["id"])

    assert run["status"] == "passed"
    assert run["summary"] == {"flows": 6, "passed": 6, "failed": 0, "failures": {}, "errors": 0}
    assert run["message"] == "UI tests passed: 6 flows on 3 phones."
    assert sorted(run["phones"]) == READY
    assert run["phones"]["R58X0001AAA"]["label"] == "PF-01"
    for s, p in run["phones"].items():
        assert p["status"] == "passed"
        assert [f["name"] for f in p["flows"]] == ["Login", "Open a job"]
        assert p["files"]["logcat"] == "logcat.txt" and p["files"]["videos"] == []  # video only kept on failure
        assert "ActivityManager" in (lab["state"] / "tests" / run["id"] / s / "logcat.txt").read_text()
    c = calls(lab)
    assert sorted(x["serial"] for x in c) == READY
    assert len({x["port"] for x in c}) == 3  # each phone has its own Maestro port
    assert all(x["env"] == {"USER_EMAIL": "qa@mttech.test"} and x["no_analytics"] == "1" for x in c)
    assert all(x["flows"] == ["login.yaml", "open_job.yaml"] for x in c)
    assert sum("screenrecord" in x for x in adb_log(lab)) >= 3
    for s in READY:  # a uiautomator2 server left by a job would block Maestro's driver
        assert f"{s} shell pkill -f 'com[.]github[.]uiautomator'" in adb_log(lab)
        assert f"{s} shell am force-stop com.github.uiautomator" in adb_log(lab)
    assert not [f for s in READY for f in (lab["fake"] / "rec" / s).glob("*.mp4")]  # deleted from the phones
    assert jobs.busy_serials() == set()
    listed = client.get("/api/tests").json()
    assert listed["runs"][0]["id"] == run["id"] and listed["runs"][0]["status"] == "passed"
    assert listed["running"] is False


def test_failed_flow_keeps_video_screenshot_and_alerts(client, lab, alerts):
    upload(client, "login.yaml", LOGIN)
    upload(client, "open_job.yaml", JOB)
    (lab["fake"] / "maestro-fail").mkdir()
    (lab["fake"] / "maestro-fail" / "R58X0002BBB").write_text("Login\n")
    r = client.post("/api/tests/runs", json={"serials": ["R58X0001AAA", "R58X0002BBB"]})
    run = wait_run(client, r.json()["id"])
    assert run["status"] == "failed"
    assert run["phones"]["R58X0001AAA"]["status"] == "passed"
    bad = run["phones"]["R58X0002BBB"]
    assert bad["status"] == "failed"
    assert bad["flows"][0] == {"name": "Login", "status": "failed", "time": 0.2,
                               "message": "Element not found: Text matching regex: Sign in"}
    assert bad["flows"][1]["status"] == "passed"
    assert bad["files"]["videos"] == ["video-1.mp4"]
    (shot,) = bad["files"]["shots"]
    assert shot.startswith("debug/screenshot-❌-") and shot.endswith("-(Login).png")
    base = f"/api/tests/runs/{run['id']}/files/R58X0002BBB/"
    r = client.get(base + urllib.parse.quote(shot))
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    r = client.get(base + "video-1.mp4")
    assert r.status_code == 200 and r.content.startswith(b"fake mp4")
    r = client.get(base + "maestro.log")
    assert "Element not found" in r.text and r.headers["content-type"].startswith("text/plain")
    assert client.get(base + "..%2FR58X0001AAA%2Fmaestro.log").status_code == 404  # another phone's folder
    with pytest.raises(uitests.NotFound):
        uitests.file_path(run["id"], "R58X0002BBB", "../run.json")
    assert run["message"] == "UI tests: 1 of 4 flows failed on 2 phones: Login on PF-02."
    assert alerts() == ["Phone farm: " + run["message"]]


def test_tags_pick_flows(client, lab):
    upload(client, "login.yaml", LOGIN)
    upload(client, "open_job.yaml", JOB)
    run = wait_run(client, client.post("/api/tests/runs", json={"tags": "nightly", "serials": ["R58X0001AAA"]})
                   .json()["id"])
    assert run["flows"] == ["open_job.yaml"] and run["status"] == "passed"
    r = client.post("/api/tests/runs", json={"tags": "checkout"})
    assert r.status_code == 400 and "None of those flows has the tag checkout" in r.json()["detail"]


def test_phones_are_reserved_during_a_run(client, lab):
    upload(client, "login.yaml", LOGIN)
    assert jobs.hold("R58X0004DDD", "installing Tech")
    try:
        r = client.post("/api/tests/runs", json={"serials": ["R58X0004DDD"]})
        assert r.status_code == 400
        assert r.json()["detail"] == ("R58X0004DDD is busy with a job or an install. "
                                      "Pick other phones or wait.")
        r = client.post("/api/tests/runs", json={"serials": ["R58X0003CCC"]})
        assert r.status_code == 400 and "isn't ready" in r.json()["detail"]
    finally:
        jobs.release("R58X0004DDD")

    (lab["fake"] / "maestro-hang").touch()
    run_id = client.post("/api/tests/runs", json={"serials": ["R58X0001AAA"]}).json()["id"]
    for _ in range(100):
        if calls(lab):
            break
        time.sleep(0.05)
    assert "R58X0001AAA" in jobs.busy_serials()
    (lab["pf"] / "picky.py").write_text("import os\nprint(os.environ['PF_SERIALS'])\n")
    r = client.post("/api/jobs", json={"script": "picky.py", "serials": ["R58X0001AAA"]})
    assert r.status_code == 400
    assert r.json()["detail"] == "PF-01 is running UI tests. Try again in a minute."
    r = client.post("/api/tests/runs", json={"serials": ["R58X0001AAA"]})
    assert r.status_code == 400 and "busy" in r.json()["detail"]
    assert client.post(f"/api/tests/runs/{run_id}/stop").status_code == 200
    run = wait_run(client, run_id)
    assert run["status"] == "stopped" and run["phones"]["R58X0001AAA"]["status"] == "stopped"
    assert jobs.busy_serials() == set()
    assert client.post(f"/api/tests/runs/{run_id}/stop").status_code == 400


def test_a_phone_done_early_is_free_for_other_work(client, lab):
    upload(client, "login.yaml", LOGIN)
    (lab["fake"] / "maestro-hang").write_text("R58X0002BBB\n")
    run_id = client.post("/api/tests/runs", json={"serials": ["R58X0001AAA", "R58X0002BBB"]}).json()["id"]
    for _ in range(100):
        if client.get(f"/api/tests/runs/{run_id}").json()["phones"]["R58X0001AAA"]["status"] == "passed":
            break
        time.sleep(0.05)
    assert jobs.busy_serials() == {"R58X0002BBB"}
    assert jobs.hold("R58X0001AAA", "installing Tech")  # say an app install picks it up now
    try:
        client.post(f"/api/tests/runs/{run_id}/stop")
        run = wait_run(client, run_id)
        assert run["status"] == "stopped"
        assert run["message"] == "UI tests stopped: 1 of 1 flows passed on 2 phones."
        assert jobs._held == {"R58X0001AAA": "installing Tech"}  # the end of the run didn't free it
    finally:
        jobs.release("R58X0001AAA")


def test_run_installs_the_newest_build_first(client, lab):
    upload(client, "login.yaml", LOGIN)
    for s in READY:
        (lab["fake"] / "pkgs" / s).mkdir(parents=True)
        (lab["fake"] / "pkgs" / s / "com.mttech.tech").write_text("1 1.0.0\n")
    client.post("/api/apps", json={"name": "MT Tech technician", "source": "upload", "auto": False})
    r = client.post("/api/apps/mt-tech-technician/upload",
                    files={"file": ("tech.apk", make_apk("com.mttech.tech", 2, "2.0.0"))})
    assert r.status_code == 200, r.text
    client.portal.call(apps.wait_idle)
    run = wait_run(client, client.post("/api/tests/runs", json={"serials": READY[:2]}).json()["id"])
    assert run["status"] == "passed"
    assert run["app_ids"] == ["com.mttech.tech"]
    for s in READY[:2]:
        assert run["phones"][s]["apps"] == {"com.mttech.tech": "2.0.0 (2)"}
        assert (lab["fake"] / "pkgs" / s / "com.mttech.tech").read_text().split()[0] == "2"
    assert (lab["fake"] / "pkgs" / READY[2] / "com.mttech.tech").read_text().split()[0] == "1"  # not in the run
    assert run["message"] == "UI tests passed: 2 flows on 2 phones on 2.0.0 (2)."

    run = wait_run(client, client.post("/api/tests/runs", json={"serials": [READY[2]], "update_apps": False})
                   .json()["id"])
    assert run["phones"][READY[2]]["apps"] == {"com.mttech.tech": "1.0.0 (1)"}


def test_maestro_problems_are_explained(client, lab, monkeypatch):
    upload(client, "login.yaml", LOGIN)
    (lab["fake"] / "maestro-crash").mkdir()
    (lab["fake"] / "maestro-crash" / "R58X0001AAA").write_text(
        "Starting the driver...\nError: Unable to launch app com.mttech.tech: not installed\n")
    run = wait_run(client, client.post("/api/tests/runs", json={"serials": ["R58X0001AAA", "R58X0002BBB"]})
                   .json()["id"])
    assert run["status"] == "error"
    p = run["phones"]["R58X0001AAA"]
    assert p["status"] == "error" and "Unable to launch app com.mttech.tech" in p["message"]
    assert p["files"]["videos"] == ["video-1.mp4"]
    assert run["phones"]["R58X0002BBB"]["status"] == "passed"
    assert run["message"] == "UI tests: 1 phone couldn't run the tests."

    monkeypatch.setattr(uitests, "maestro", lambda: "")
    r = client.post("/api/tests/runs", json={})
    assert r.status_code == 400 and "Maestro isn't installed" in r.json()["detail"]
    assert client.get("/api/tests").json()["maestro"]["installed"] is False


def test_bad_input(client, lab):
    r = client.post("/api/tests/runs", json={})
    assert r.status_code == 400 and "no flows yet" in r.json()["detail"]
    upload(client, "login.yaml", LOGIN)
    r = client.post("/api/tests/runs", json={"flows": ["nope.yaml"]})
    assert r.status_code == 400 and "No flow called nope.yaml" in r.json()["detail"]
    r = client.post("/api/tests/runs", json={"env": {"BAD KEY": "x"}})
    assert r.status_code == 400 and "Bad variable" in r.json()["detail"]
    assert client.put("/api/tests/settings", json={"parallel": 0, "timeout_minutes": 30}).status_code == 400
    assert client.put("/api/tests/settings", json={"parallel": 3, "timeout_minutes": 2}).status_code == 400
    assert client.put("/api/tests/settings", json={"parallel": 3, "timeout_minutes": 20}).json() == {
        "parallel": 3, "timeout_minutes": 20}
    # No fixed ceiling: a bigger lab runs as many phones at a time as its host has memory for.
    assert client.put("/api/tests/settings", json={"parallel": 25, "timeout_minutes": 20}).json() == {
        "parallel": 25, "timeout_minutes": 20}
    client.put("/api/tests/settings", json={"parallel": 3, "timeout_minutes": 20})
    assert client.get("/api/tests/runs/20260101-000000-abcd").status_code == 404
    assert client.get("/api/tests/runs/../../etc").status_code == 404


def test_restart_marks_running_runs_interrupted(client, lab):
    run = {"id": "20261204-020000-beef", "status": "running", "started": 1.0, "ended": None, "trigger": "nightly",
           "flows": ["login.yaml"], "tags": "", "env_keys": [], "app_ids": [], "options": {},
           "summary": None, "tested": "",
           "phones": {"R58X0001AAA": {"label": "PF-01", "status": "running", "message": "", "apps": {},
                                      "started": 1.0, "ended": None, "flows": [], "files": {}}}}
    uitests._save_run(run)
    uitests.recover()
    got = uitests.get_run(run["id"])
    assert got["status"] == "interrupted" and got["ended"]
    assert got["phones"]["R58X0001AAA"]["status"] == "interrupted"


def test_parse_report_reads_maestro_junit(tmp_path):
    f = tmp_path / "report.xml"
    f.write_text("""<?xml version='1.0' encoding='UTF-8'?>
<testsuites><testsuite name="Test Suite" device="emulator-5554" tests="3" failures="1" time="12">
<testcase id="Login" name="Login" classname="Login" time="4.5" status="SUCCESS"/>
<testcase id="Checkout" name="Checkout" classname="Checkout" time="7" status="ERROR">
  <failure>Assertion is false: "Paid" is visible</failure></testcase>
<testcase id="Later" name="Later" classname="Later"><skipped/></testcase>
</testsuite></testsuites>""")
    assert uitests.parse_report(f) == [
        {"name": "Login", "status": "passed", "time": 4.5, "message": ""},
        {"name": "Checkout", "status": "failed", "time": 7.0, "message": 'Assertion is false: "Paid" is visible'},
        {"name": "Later", "status": "skipped", "time": 0.0, "message": ""}]
    assert uitests.parse_report(tmp_path / "missing.xml") == []
    (tmp_path / "bad.xml").write_text("<testsuites><oops")
    assert uitests.parse_report(tmp_path / "bad.xml") == []


def test_a_freed_driver_port_is_not_handed_straight_back(monkeypatch):
    monkeypatch.setattr(uitests, "_ports", set())
    monkeypatch.setattr(uitests, "_last_port", uitests.BASE_PORT - 1)
    a, b = uitests._take_port(), uitests._take_port()
    uitests._ports.discard(a)  # the first phone finished; its adb forward may still be closing
    assert (a, b, uitests._take_port()) == (7101, 7102, 7103)
    monkeypatch.setattr(uitests, "_last_port", uitests.BASE_PORT + uitests.PORT_SPAN - 1)
    assert uitests._take_port() == 7101  # wraps round, skipping 7102 and 7103 (in use)
    assert uitests._take_port() == 7104
    uitests._ports.update(range(uitests.BASE_PORT, uitests.BASE_PORT + uitests.PORT_SPAN))
    with pytest.raises(RuntimeError, match="in use"):
        uitests._take_port()
