"""Schedules: UI tests or a job at set times, with result alerts."""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

import pytest

from app.services import jobs, schedules, uitests

FLOW = b"appId: com.mttech.tech\nname: Login\ntags: [smoke]\n---\n- launchApp\n"
NY = "America/New_York"
# Friday 4 December 2026, 02:05 in New York (EST, UTC-5)
FRI_0205 = datetime(2026, 12, 4, 7, 5, tzinfo=timezone.utc)


def sched(**kw) -> dict:
    s = {"id": "x", "name": "Nightly", "kind": "tests", "days": [0, 1, 2, 3, 4], "time": "02:00", "tz": NY,
         "enabled": True, "serials": [], "last": None}
    return s | kw


def at(day: int, hh: int, mm: int) -> datetime:
    """December 2026 in New York (EST all month) as UTC."""
    return datetime(2026, 12, day, hh + 5, mm, tzinfo=timezone.utc) if hh + 5 < 24 else \
        datetime(2026, 12, day + 1, hh + 5 - 24, mm, tzinfo=timezone.utc)


def test_when_a_schedule_is_due():
    s = sched()
    assert schedules.due(s, FRI_0205) == "2026-12-04 02:00"
    assert schedules.due(s | {"last": {"key": "2026-12-04 02:00"}}, FRI_0205) is None  # once per day
    assert schedules.due(s, at(4, 1, 59)) is None  # not yet
    assert schedules.due(s, at(4, 2, 16)) is None  # missed: the dashboard was off, so skip it
    assert schedules.due(s, at(5, 2, 1)) is None  # Saturday isn't picked
    assert schedules.due(s | {"enabled": False}, FRI_0205) is None
    assert schedules.due(s | {"tz": "UTC"}, FRI_0205) is None  # 02:00 UTC was hours ago
    # Next run from Friday 03:00: Monday 7 December, 02:00 in New York
    assert schedules.next_run(s, at(4, 3, 0)) == at(7, 2, 0).timestamp()
    assert schedules.next_run(s | {"enabled": False}, FRI_0205) is None
    assert schedules.describe(s) == "Weekdays at 2:00 AM (America/New_York)"
    assert schedules.describe(s | {"days": [5, 6], "time": "13:30"}) == "Weekends at 1:30 PM (America/New_York)"
    assert schedules.describe(s | {"days": [0, 2, 4], "time": "00:15"}) == "Mon, Wed, Fri at 12:15 AM (America/New_York)"


def test_bad_schedules_are_refused(client, lab):
    base = {"name": "Nightly", "kind": "tests", "days": [0], "time": "02:00", "tz": NY}
    for change, msg in [({"name": " "}, "Give the schedule a name"), ({"days": []}, "Pick at least one day"),
                        ({"time": "2am"}, "Set a time"), ({"time": "24:00"}, "Set a time"),
                        ({"tz": "Mars/Base"}, "Unknown time zone"), ({"flows": ["nope.yaml"]}, "No flow called nope.yaml"),
                        ({"env": {"A B": "x"}}, "Bad variable"), ({"kind": "job", "script": "nope.py"}, "No script called nope.py")]:
        r = client.post("/api/schedules", json=base | change)
        assert r.status_code == 400 and msg in r.json()["detail"], (change, r.text)
    assert client.post("/api/schedules", json=base | {"days": [7]}).status_code == 400
    assert client.get("/api/schedules").json() == {"schedules": []}


def test_scheduled_tests_run_and_report(client, lab, alerts):
    client.post("/api/tests/flows", files={"file": ("login.yaml", FLOW)})
    r = client.post("/api/schedules", json={"name": "Nightly smoke", "kind": "tests", "days": [4], "time": "02:00",
                                            "tz": NY, "tags": "smoke", "env": {"TEST_EMAIL": "qa@mttech.test"}})
    assert r.status_code == 200, r.text
    assert r.json()["message"] == "Added Nightly smoke: Fri at 2:00 AM (America/New_York)."
    sid = r.json()["id"]
    if os.name != "nt":  # on Windows the installer limits the whole state folder instead
        assert oct((lab["state"] / "schedules.json").stat().st_mode & 0o777) == "0o600"

    assert client.portal.call(schedules.tick, FRI_0205) == [sid]
    assert client.portal.call(schedules.tick, FRI_0205) == []  # not twice
    client.portal.call(uitests.wait_idle)
    (item,) = client.get("/api/schedules").json()["schedules"]
    run = uitests.get_run(item["last"]["run_id"])
    assert run["trigger"] == "Nightly smoke" and run["status"] == "passed" and run["tags"] == "smoke"
    assert sorted(run["phones"]) == ["R58X0001AAA", "R58X0002BBB", "R58X0004DDD"]
    assert run["env_keys"] == ["TEST_EMAIL"]
    assert item["last"]["status"] == "passed" and item["last"]["key"] == "2026-12-04 02:00"
    assert item["when"] == "Fri at 2:00 AM (America/New_York)" and item["next"] > time.time()
    # A scheduled run reports even when everything passed.
    assert alerts() == ["Phone farm: UI tests (Nightly smoke) passed: 3 flows on 3 phones."]


def test_scheduled_job_reports_how_it_ended(client, lab, alerts, monkeypatch):
    monkeypatch.setattr(schedules, "JOB_POLL", 0.1)
    (lab["pf"] / "picky.py").write_text("import os\nprint(os.environ['PF_SERIALS'])\n")
    (lab["pf"] / "broken.py").write_text("import os, sys\nos.environ['PF_SERIALS']\nsys.exit(3)\n")
    ok = client.post("/api/schedules", json={"name": "Morning check", "kind": "job", "script": "picky.py", "days": [4],
                                             "time": "02:00", "tz": NY, "serials": ["R58X0001AAA"]}).json()["id"]
    bad = client.post("/api/schedules", json={"name": "Cleanup", "kind": "job", "script": "broken.py", "days": [4],
                                              "time": "02:00", "tz": NY, "serials": ["R58X0002BBB"]}).json()["id"]
    assert client.portal.call(schedules.tick, FRI_0205) == [ok, bad]
    texts = alerts(2)
    client.portal.call(schedules.wait_idle)
    assert sorted(texts) == [
        "Phone farm: Cleanup: broken.py failed on 1 phone (exit code 3) after 1 s. The log is on the Jobs page.",
        "Phone farm: Morning check: picky.py finished on 1 phone in 1 s."]
    last = {s["id"]: s["last"] for s in client.get("/api/schedules").json()["schedules"]}
    assert last[ok]["status"] == "passed" and last[bad]["status"] == "failed"
    job = next(j for j in jobs.list_jobs() if j["id"] == last[ok]["job_id"])
    assert job["serials"] == ["R58X0001AAA"]


def test_no_free_phones_is_reported(client, lab, alerts):
    client.post("/api/tests/flows", files={"file": ("login.yaml", FLOW)})
    sid = client.post("/api/schedules", json={"name": "Nightly", "kind": "tests", "days": [4], "time": "02:00",
                                              "tz": NY, "serials": ["R58X0004DDD"]}).json()["id"]
    assert jobs.hold("R58X0004DDD", "installing Tech")
    try:
        client.portal.call(schedules.tick, FRI_0205)
    finally:
        jobs.release("R58X0004DDD")
    assert alerts() == ["Phone farm: Nightly didn't run: None of its phones were ready and free."]
    (item,) = client.get("/api/schedules").json()["schedules"]
    assert item["last"]["status"] == "error" and item["id"] == sid
    # Run now works once the phone is free.
    r = client.post(f"/api/schedules/{sid}/run")
    assert r.status_code == 200 and r.json()["run_id"]
    client.portal.call(uitests.wait_idle)
    assert uitests.get_run(r.json()["run_id"])["status"] == "passed"


def test_edit_pause_and_delete(client, lab):
    client.post("/api/tests/flows", files={"file": ("login.yaml", FLOW)})
    sid = client.post("/api/schedules", json={"name": "Nightly", "kind": "tests", "days": [4], "time": "02:00",
                                              "tz": NY}).json()["id"]
    r = client.put(f"/api/schedules/{sid}", json={"name": "Nightly", "kind": "tests", "days": [4], "time": "02:00",
                                                  "tz": NY, "enabled": False})
    assert r.json()["message"] == "Saved Nightly."
    assert client.portal.call(schedules.tick, FRI_0205) == []
    (item,) = client.get("/api/schedules").json()["schedules"]
    assert item["enabled"] is False and item["next"] is None
    assert client.delete(f"/api/schedules/{sid}").json()["message"] == "Deleted the schedule."
    assert client.delete(f"/api/schedules/{sid}").status_code == 404
    assert client.post(f"/api/schedules/{sid}/run").status_code == 404


@pytest.mark.parametrize("hh,mm,expect", [(2, 0, True), (2, 15, True), (2, 16, False)])
def test_grace_window(hh, mm, expect):
    assert (schedules.due(sched(), at(4, hh, mm)) is not None) is expect


def test_finished_job_shows_before_its_alert(client, lab, monkeypatch):
    monkeypatch.setattr(schedules, "JOB_POLL", 60)  # the watcher won't look again during this test
    (lab["pf"] / "picky.py").write_text("import os\nprint(os.environ['PF_SERIALS'])\n")
    client.post("/api/schedules", json={"name": "Morning check", "kind": "job", "script": "picky.py", "days": [4],
                                        "time": "02:00", "tz": NY, "serials": ["R58X0001AAA"]})
    client.portal.call(schedules.tick, FRI_0205)
    for _ in range(100):
        if all(j["status"] != "running" for j in jobs.list_jobs()):
            break
        time.sleep(0.1)
    (item,) = client.get("/api/schedules").json()["schedules"]
    assert item["last"]["status"] == "passed"
    client.portal.call(lambda: [t.cancel() for t in list(schedules._tasks)])


def test_a_damaged_schedules_file_is_survived(client, lab):
    path = lab["state"] / "schedules.json"
    for text in ["not json", "[]", '{"schedules": 5}', '[{"name": "no id"}, 3]', "null"]:
        path.write_text(text)
        assert client.get("/api/schedules").json() == {"schedules": []}, text
        assert client.portal.call(schedules.tick, FRI_0205) == []
