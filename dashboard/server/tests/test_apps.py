"""Automatic app installs: a fake GitHub and download server, fake APKs, the fake adb."""
from __future__ import annotations

import json
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.services import apk, apps, jobs
from fakeapk import make_apk, manifest

PKG = "com.mttech.tech"
TOKEN = "github_pat_" + "x" * 40


# ---- a fake GitHub and download server --------------------------------------------------------

class FakeGitHub:
    def __init__(self):
        self.releases: list[dict] = []    # newest first
        self.files: dict[str, bytes] = {}
        self.requests: list[tuple[str, str, dict]] = []  # (host, path, headers)
        self.status: dict[str, tuple[int, dict]] = {}    # path -> forced (code, headers)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def publish(self, tag: str, assets: dict[str, bytes]):
        out = []
        for name, data in assets.items():
            aid = len(self.files) + 1
            self.files[str(aid)] = data
            out.append({"id": aid, "name": name, "size": len(data), "updated_at": f"2026-12-0{aid}T00:00:00Z",
                        "url": f"http://127.0.0.1:{self.port}/repos/me/app/releases/assets/{aid}"})
        self.releases.insert(0, {"tag_name": tag, "draft": False, "prerelease": False,
                                 "published_at": "2026-12-04T10:00:00Z", "assets": out})

    def _handler(self):
        gh = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body=b"", headers=None):
                self.send_response(code)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                n = int(self.headers.get("Content-Length") or 0)
                gh.requests.append((self.headers["Host"], self.path, {"body": self.rfile.read(n).decode()}))
                self._send(200, b"ok")

            def do_GET(self):
                gh.requests.append((self.headers["Host"], self.path, dict(self.headers)))
                path = self.path.split("?")[0]
                if path in gh.status:
                    code, headers = gh.status[path]
                    return self._send(code, b'{"message":"no"}', headers)
                if path == "/repos/me/app/releases/latest":
                    if not gh.releases:
                        return self._send(404, b'{"message":"Not Found"}')
                    body = json.dumps(gh.releases[0]).encode()
                    etag = f'"{hash(body) & 0xFFFFFF:x}"'
                    if self.headers.get("If-None-Match") == etag:
                        return self._send(304, headers={"ETag": etag})
                    return self._send(200, body, {"ETag": etag, "Content-Type": "application/json"})
                if path.startswith("/repos/me/app/releases/assets/"):
                    # Like GitHub: send the download to another host.
                    aid = path.rsplit("/", 1)[1]
                    return self._send(302, headers={"Location": f"http://localhost:{gh.port}/blob/{aid}"})
                if path.startswith("/blob/"):
                    return self._send(200, gh.files[path.rsplit("/", 1)[1]])
                if path == "/builds/tech.apk":
                    data = gh.files["link"]
                    etag = f'"{len(data)}-{hash(data) & 0xFFFF:x}"'
                    if self.headers.get("If-None-Match") == etag:
                        return self._send(304, headers={"ETag": etag})
                    return self._send(200, data, {"ETag": etag})
                self._send(404, b"{}")

        return H

    def hits(self, prefix: str) -> list[tuple[str, str, dict]]:
        return [r for r in self.requests if r[1].startswith(prefix)]


@pytest.fixture()
def gh(monkeypatch):
    g = FakeGitHub()
    monkeypatch.setenv("PF_GITHUB_API", f"http://127.0.0.1:{g.port}")
    yield g
    g.server.shutdown()


def wait_apps(client, done, timeout=20.0) -> dict:
    """Poll /api/apps until done(data) is true and nothing is running."""
    end = time.time() + timeout
    while True:
        data = client.get("/api/apps").json()
        if done(data):
            return data
        if time.time() > end:
            raise AssertionError(f"timed out: {json.dumps(data, indent=1)[:3000]}")
        time.sleep(0.1)


def idle():
    return all(t.done() for t in apps._tasks.values())


def states(data, i=0) -> dict[str, str]:
    return {p["serial"]: p["state"] for p in data["apps"][i]["phones"]}


READY = ["R58X0001AAA", "R58X0002BBB", "R58X0004DDD"]


def installs(lab) -> list[str]:
    return [line.split()[0] for line in lab["log"].read_text().splitlines() if " install " in line]


# ---- tests -------------------------------------------------------------------------------

def test_manifest_reader_handles_both_string_formats(tmp_path):
    for utf8 in (False, True):
        info = apk.parse_manifest(manifest("com.example.app", 4021, "2.3.1-beta", utf8=utf8))
        assert info == {"package": "com.example.app", "version_code": 4021, "version_name": "2.3.1-beta"}
    p = tmp_path / "a.apk"
    p.write_bytes(make_apk(code=7, name="7.0"))
    assert apk.describe(apk.read_manifest(p)) == "7.0 (7)"
    bad = tmp_path / "bad.apk"
    bad.write_bytes(b"PK not really")
    with pytest.raises(apk.ApkError, match="isn't an Android app"):
        apk.read_manifest(bad)


def test_github_release_installs_on_every_ready_phone(client, lab, gh):
    gh.publish("v1.0.0", {"tech-release.apk": make_apk(code=1, name="1.0.0"), "tech-debug.apk": make_apk(name="dbg")})
    r = client.put("/api/apps/settings", json={"token": TOKEN})
    assert r.json() == {"poll_minutes": 5, "has_token": True}
    r = client.post("/api/apps", json={"name": "MT Tech technician", "source": "github",
                                       "repo": "https://github.com/me/app.git", "asset": "*-release.apk"})
    assert r.status_code == 200, r.text
    data = wait_apps(client, lambda d: idle() and all(states(d)[s] == "current" for s in READY))
    a = data["apps"][0]
    assert a["repo"] == "me/app" and a["id"] == "mt-tech-technician"
    assert a["current"]["label"] == "1.0.0 (1)" and a["current"]["release"] == "v1.0.0"
    assert a["current"]["package"] == PKG
    assert a["check"]["ok"] is True and "Downloaded v1.0.0" in a["check"]["message"]
    assert states(data)["R58X0003CCC"] == ""  # unauthorized: left alone
    assert sorted(installs(lab)) == READY
    assert TOKEN not in json.dumps(data)

    api_calls = gh.hits("/repos/me/app/releases")
    assert all(h["Authorization"] == f"Bearer {TOKEN}" for _, _, h in api_calls)
    (blob,) = gh.hits("/blob/")
    assert blob[0].startswith("localhost:") and "Authorization" not in blob[2]  # token stays on the API host

    # Nothing new: no download and no installs.
    lab["log"].write_text("")
    assert client.post("/api/apps/mt-tech-technician/check").status_code == 200
    data = wait_apps(client, lambda d: idle())
    assert data["apps"][0]["check"]["message"].startswith("No new build")
    assert len(gh.hits("/blob/")) == 1 and installs(lab) == []

    # A new release goes to every phone.
    gh.publish("v1.1.0", {"tech-release.apk": make_apk(code=2, name="1.1.0")})
    client.post("/api/apps/mt-tech-technician/check")
    data = wait_apps(client, lambda d: idle() and d["apps"][0]["current"]["label"] == "1.1.0 (2)"
                     and all(p["version"] == "1.1.0 (2)" for p in d["apps"][0]["phones"] if p["serial"] in READY))
    assert sorted(installs(lab)) == READY
    assert (lab["fake"] / "pkgs" / "R58X0002BBB" / PKG).read_text().split() == ["2", "1.1.0"]


def test_busy_phone_gets_the_build_when_free(client, lab):
    client.post("/api/apps", json={"name": "Client app", "source": "upload"})
    assert jobs.hold("R58X0001AAA", "running a test")
    try:
        r = client.post("/api/apps/client-app/upload", files={"file": ("client.apk", make_apk(code=3, name="3.0"))})
        assert r.status_code == 200 and "Installing it on the ready phones" in r.json()["message"], r.text
        data = wait_apps(client, lambda d: idle() and states(d)["R58X0002BBB"] == "current")
        assert states(data)["R58X0001AAA"] == "waiting"
        assert "R58X0001AAA" not in installs(lab)
    finally:
        jobs.release("R58X0001AAA")
    client.portal.call(apps.tick)
    data = wait_apps(client, lambda d: idle() and states(d)["R58X0001AAA"] == "current")
    assert installs(lab).count("R58X0001AAA") == 1
    assert installs(lab).count("R58X0002BBB") == 1  # already current: not installed again


def test_jobs_wait_for_an_install_in_progress(client, lab):
    (lab["pf"] / "picky.py").write_text("import os\nprint(os.environ['PF_SERIALS'])\n")
    assert jobs.hold("R58X0002BBB", "installing MT Tech technician")
    try:
        r = client.post("/api/jobs", json={"script": "picky.py", "serials": ["R58X0002BBB"]})
        assert r.status_code == 400
        assert r.json()["detail"] == "PF-02 is installing MT Tech technician. Try again in a minute."
        phone = next(p for p in client.get("/api/phones").json()["phones"] if p["serial"] == "R58X0002BBB")
        assert phone["busy"] is True
    finally:
        jobs.release("R58X0002BBB")


def test_failed_install_is_explained_and_can_be_replaced(client, lab):
    fail = lab["fake"] / "install-fail"
    fail.mkdir()
    (fail / "R58X0002BBB").write_text(
        f"Failure [INSTALL_FAILED_UPDATE_INCOMPATIBLE: Package {PKG} signatures do not match newer version; ignoring!]")
    (lab["fake"] / "pkgs" / "R58X0002BBB").mkdir(parents=True)
    (lab["fake"] / "pkgs" / "R58X0002BBB" / PKG).write_text("1 1.0-debug\n")
    client.post("/api/apps", json={"name": "Tech", "source": "upload"})
    client.post("/api/apps/tech/upload", files={"file": ("t.apk", make_apk(code=2, name="2.0"))})
    data = wait_apps(client, lambda d: idle() and states(d)["R58X0002BBB"] == "failed")
    row = next(p for p in data["apps"][0]["phones"] if p["serial"] == "R58X0002BBB")
    assert row["message"].startswith("INSTALL_FAILED_UPDATE_INCOMPATIBLE: The phone has this app signed")
    assert row["version"] == "1.0-debug (1)"

    # An automatic pass doesn't hammer it again straight away.
    lab["log"].write_text("")
    client.portal.call(apps.tick)
    wait_apps(client, lambda d: idle())
    assert "R58X0002BBB" not in installs(lab)

    (fail / "R58X0002BBB").unlink()
    r = client.post("/api/apps/tech/phones/R58X0002BBB/reinstall")
    assert r.json() == {"message": "Reinstalled Tech 2.0 (2)."}
    assert f"R58X0002BBB uninstall {PKG}" in lab["log"].read_text()
    assert states(client.get("/api/apps").json())["R58X0002BBB"] == "current"


def test_newer_version_on_a_phone_is_left_alone(client, lab):
    (lab["fake"] / "pkgs" / "R58X0004DDD").mkdir(parents=True)
    (lab["fake"] / "pkgs" / "R58X0004DDD" / PKG).write_text("9 9.0\n")
    client.post("/api/apps", json={"name": "Tech", "source": "upload", "auto": False})
    r = client.post("/api/apps/tech/upload", files={"file": ("t.apk", make_apk(code=2, name="2.0"))})
    assert "Press Install now" in r.json()["message"]
    time.sleep(0.3)
    assert installs(lab) == []  # automatic installs are off
    assert client.post("/api/apps/tech/install", json={}).status_code == 200
    data = wait_apps(client, lambda d: idle() and states(d)["R58X0001AAA"] == "current")
    assert states(data)["R58X0004DDD"] == "newer"
    assert "R58X0004DDD" not in installs(lab)


def test_github_problems_read_plainly(client, lab, gh):
    client.put("/api/apps/settings", json={"token": ""})  # no token, as on a fresh install
    client.post("/api/apps", json={"name": "Tech", "source": "github", "repo": "me/app"})
    data = wait_apps(client, lambda d: idle() and d["apps"][0]["check"]["at"])
    assert data["apps"][0]["check"] == {"at": data["apps"][0]["check"]["at"], "ok": False, "message":
                                        "GitHub found no published release in me/app. "
                                        "If the repo is private, add a GitHub token that can read it."}

    gh.publish("v2", {"tech-release.apk": make_apk(), "tech-debug.apk": make_apk(), "notes.txt": b"hi"})
    client.post("/api/apps/tech/check")
    data = wait_apps(client, lambda d: idle() and "match" in d["apps"][0]["check"]["message"])
    assert data["apps"][0]["check"]["message"] == (
        "2 files in release v2 match *.apk (tech-release.apk, tech-debug.apk). "
        "Make the file pattern match one, for example tech-release.apk.")

    gh.status["/repos/me/app/releases/latest"] = (403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1893456000"})
    client.post("/api/apps/tech/check")
    data = wait_apps(client, lambda d: idle() and "limit" in d["apps"][0]["check"]["message"])
    assert data["apps"][0]["check"]["message"].startswith("GitHub's hourly limit for checks was reached. It resets at ")
    assert data["apps"][0]["check"]["message"].endswith("A GitHub token raises the limit.")
    assert data["apps"][0]["current"] is None and installs(lab) == []


def test_download_link_uses_the_etag(client, lab, gh):
    gh.files["link"] = make_apk(code=5, name="5.0")
    client.post("/api/apps", json={"name": "Nightly", "source": "url",
                                   "url": f"http://127.0.0.1:{gh.port}/builds/tech.apk"})
    data = wait_apps(client, lambda d: idle() and all(states(d)[s] == "current" for s in READY))
    assert data["apps"][0]["current"]["origin"] == "Download link (tech.apk)"
    client.post("/api/apps/nightly/check")
    data = wait_apps(client, lambda d: idle())
    assert data["apps"][0]["check"]["message"] == "No new build. Still 5.0 (5)."
    second = gh.hits("/builds/")[-1][2]
    assert second.get("If-None-Match")
    assert len(installs(lab)) == 3


def test_bad_input_is_refused(client, lab):
    r = client.post("/api/apps", json={"name": "X", "source": "github", "repo": "not a repo"})
    assert r.status_code == 400 and "owner/name" in r.json()["detail"]
    r = client.post("/api/apps", json={"name": "X", "source": "url", "url": "ftp://x/y.apk"})
    assert r.status_code == 400
    assert client.put("/api/apps/settings", json={"token": "hunter2"}).status_code == 400
    assert client.put("/api/apps/settings", json={"poll_minutes": 0}).status_code == 400
    client.post("/api/apps", json={"name": "Up", "source": "upload"})
    r = client.post("/api/apps/up/upload", files={"file": ("x.apk", b"PK\x03\x04 nope")})
    assert r.status_code == 400 and "isn't an Android app" in r.json()["detail"]
    r = client.post("/api/apps/up/install", json={})
    assert r.status_code == 400 and "no build yet" in r.json()["detail"]
    assert client.post("/api/apps/nope/check").status_code == 404
    assert client.delete("/api/apps/up").json()["message"].startswith("Deleted")
    assert client.get("/api/apps").json()["apps"] == []


def test_automatic_pass_sends_an_alert(client, lab, gh):
    conf = lab["conf"].read_text()
    lab["conf"].write_text(conf.replace('ALERT_URL=""', f'ALERT_URL="http://127.0.0.1:{gh.port}/hook"'))
    try:
        client.post("/api/apps", json={"name": "Tech", "source": "upload"})
        apps._use_build("tech", apps._store("tech", _tmp_apk(make_apk(code=4, name="4.0")), "ab" * 32, 10,
                                            origin="test"))
        client.portal.call(apps.tick)
        wait_apps(client, lambda d: idle() and all(states(d)[s] == "current" for s in READY))
        (hook,) = gh.hits("/hook")
        assert urllib.parse.parse_qs(hook[2]["body"]) == {"text": ["Phone farm: Tech 4.0 (4): installed on 3."]}
    finally:
        lab["conf"].write_text(conf)


def _tmp_apk(data: bytes) -> Path:
    folder = apps.APPS_DIR / "tech"
    folder.mkdir(parents=True, exist_ok=True)
    p = folder / "incoming.part"
    p.write_bytes(data)
    return p
