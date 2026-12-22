"""The monitor's own sign-in (install.sh --kiosk).

The installer leaves a key in a file only the lab user can read. At login the launcher swaps the key for a ticket that
works once for about a minute, and the browser trades the ticket for a long session. Nothing here is reachable
without that file: a host that never ran --kiosk has no key, so these routes answer as if they did not exist.
"""
import time

import pytest

from app import auth
from app.config import KIOSK_KEY_PATH
from conftest import PASSWORD

KEY = "n3wKioskKey_" + "q" * 31
THIRTY_DAYS = 30 * 24 * 3600


@pytest.fixture()
def key_file():
    KIOSK_KEY_PATH.parent.mkdir(parents=True, exist_ok=True)
    KIOSK_KEY_PATH.write_text(KEY + "\n", encoding="utf-8")
    auth._kiosk_tickets.clear()
    auth._failures.clear()
    yield KIOSK_KEY_PATH
    KIOSK_KEY_PATH.unlink(missing_ok=True)
    auth._kiosk_tickets.clear()
    auth._failures.clear()


def ticket(client, key=KEY):
    return client.post("/api/kiosk/ticket", json={"key": key})


def enter(client, value):
    return client.get(f"/api/kiosk/enter?ticket={value}", follow_redirects=False)


def test_without_a_key_file_the_kiosk_routes_are_not_there(anon):
    KIOSK_KEY_PATH.unlink(missing_ok=True)
    assert ticket(anon).status_code == 404
    r = enter(anon, "anything")
    assert r.status_code == 303 and r.headers["location"] == "/" and "set-cookie" not in r.headers


def test_an_empty_key_file_turns_it_off_even_for_an_empty_key(anon, key_file):
    key_file.write_text("\n", encoding="utf-8")
    assert ticket(anon, key="").status_code == 404
    assert ticket(anon, key="x").status_code == 404


def test_the_right_key_gets_a_ticket_that_signs_the_monitor_in_for_thirty_days(anon, key_file):
    got = ticket(anon)
    assert got.status_code == 200
    t = got.json()["ticket"]
    assert isinstance(t, str) and len(t) >= 32
    r = enter(anon, t)
    assert r.status_code == 303 and r.headers["location"] == "/screen"
    cookie = r.headers["set-cookie"]
    assert cookie.lower().startswith("pf_session=")
    assert "httponly" in cookie.lower() and "samesite=strict" in cookie.lower()
    assert f"max-age={THIRTY_DAYS}" in cookie.lower()
    value = cookie.split(";", 1)[0].split("=", 1)[1]
    expires = int(value.split(".")[0])
    assert abs(expires - (time.time() + THIRTY_DAYS)) < 120, "the session itself, not only the cookie, lasts thirty days"
    assert anon.get("/api/phones").status_code == 200
    assert anon.get("/api/session").json()["authenticated"] is True


def test_a_wrong_key_gets_nothing_and_five_wrong_ones_lock_the_door_for_a_while(anon, key_file):
    for _ in range(5):
        assert ticket(anon, key="not-the-key").status_code == 401
    assert ticket(anon).status_code == 429, "even the right key waits after five wrong ones"


def test_only_the_whole_key_counts(anon, key_file):
    assert ticket(anon, key=KEY[:-1]).status_code == 401
    assert ticket(anon, key=KEY + "x").status_code == 401
    assert ticket(anon, key=KEY.upper()).status_code == 401
    assert ticket(anon, key=f" {KEY} ").status_code == 401


def test_wrong_kiosk_keys_do_not_lock_out_the_password(anon, key_file):
    for _ in range(5):
        ticket(anon, key="not-the-key")
    assert anon.post("/api/login", json={"password": PASSWORD}).status_code == 200


def test_a_ticket_works_once(anon, key_file):
    t = ticket(anon).json()["ticket"]
    assert enter(anon, t).status_code == 303
    anon.cookies.clear()
    again = enter(anon, t)
    assert again.status_code == 303 and again.headers["location"] == "/"
    assert "set-cookie" not in again.headers
    assert anon.get("/api/phones").status_code == 401


def test_taking_the_key_file_away_kills_tickets_already_given(anon, key_file):
    t = ticket(anon).json()["ticket"]
    key_file.unlink()
    r = enter(anon, t)
    assert r.status_code == 303 and r.headers["location"] == "/" and "set-cookie" not in r.headers


def test_a_ticket_runs_out(anon, key_file):
    t = ticket(anon).json()["ticket"]
    auth._kiosk_tickets[t] = time.time() - 1
    r = enter(anon, t)
    assert r.status_code == 303 and r.headers["location"] == "/" and "set-cookie" not in r.headers
    assert anon.get("/api/phones").status_code == 401


def test_a_made_up_ticket_signs_nobody_in(anon, key_file):
    ticket(anon)  # a real one exists, so the made-up one is not just "nothing to match"
    for value in ("abc", "", "x" * 500, "../screen"):
        r = enter(anon, value)
        assert r.status_code == 303 and r.headers["location"] == "/" and "set-cookie" not in r.headers
    assert anon.get("/api/phones").status_code == 401


def test_the_ticket_is_not_the_key_and_the_key_is_not_in_any_answer(anon, key_file):
    got = ticket(anon)
    assert KEY not in got.text and got.json()["ticket"] != KEY
    r = enter(anon, got.json()["ticket"])
    assert KEY not in r.headers["set-cookie"]


def test_changing_the_dashboard_password_signs_the_monitor_out_too(anon, key_file):
    enter(anon, ticket(anon).json()["ticket"])
    assert anon.get("/api/phones").status_code == 200
    auth.set_password("another password")
    assert anon.get("/api/phones").status_code == 401


def test_the_normal_sign_in_still_lasts_twelve_hours(anon, key_file):
    r = anon.post("/api/login", json={"password": PASSWORD})
    assert "max-age=43200" in r.headers["set-cookie"].lower()
    expires = int(r.headers["set-cookie"].split(";", 1)[0].split("=", 1)[1].split(".")[0])
    assert abs(expires - (time.time() + 12 * 3600)) < 120


def test_a_flood_of_tickets_cannot_fill_the_memory(anon, key_file):
    first = ticket(anon).json()["ticket"]
    for _ in range(auth.KIOSK_MAX_TICKETS * 3):
        assert ticket(anon).status_code == 200
    assert len(auth._kiosk_tickets) <= auth.KIOSK_MAX_TICKETS
    assert first not in auth._kiosk_tickets, "the oldest are dropped first"


def test_expired_tickets_are_swept_out(anon, key_file):
    old = ticket(anon).json()["ticket"]
    auth._kiosk_tickets[old] = time.time() - 5
    ticket(anon)
    assert old not in auth._kiosk_tickets


# ---- the installer's launcher against the real dashboard -------------------------------------------------------------

def test_the_real_launcher_signs_in_against_the_real_dashboard(lab, key_file, tmp_path):
    """Both halves in one run: the launcher the installer writes, a real curl, and the dashboard served over a real
    socket. What the launcher asks for is what the dashboard accepts, and the page it opens signs the monitor in."""
    import http.client
    import shutil
    import socket
    import sys
    import threading

    import uvicorn

    if sys.platform != "linux" or not shutil.which("bash") or not shutil.which("curl"):
        pytest.skip("the launcher is the Ubuntu installer's: it runs on Linux, with bash and curl")
    from test_kiosk import fake_browsers, run_launcher, write_launcher
    from app.main import app

    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        end = time.time() + 30
        while not server.started and time.time() < end:
            time.sleep(0.1)
        assert server.started, "the dashboard did not start"
        bin_dir, log = fake_browsers(tmp_path, "firefox")
        (bin_dir / "curl").symlink_to(shutil.which("curl"))
        done = run_launcher(write_launcher(tmp_path, port, key_file), bin_dir)
        assert done.returncode == 0, done.stderr
        assert done.stderr == "", done.stderr
        opened = log.read_text().strip().removeprefix("firefox --kiosk ")
        assert opened.startswith(f"http://localhost:{port}/api/kiosk/enter?ticket="), opened

        def get(path, cookie=None):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
            conn.request("GET", path, headers={"Cookie": cookie} if cookie else {})
            reply = conn.getresponse()
            body = reply.read()
            return reply, body

        reply, _ = get(opened.removeprefix(f"http://localhost:{port}"))
        assert reply.status == 303 and reply.getheader("location") == "/screen"
        cookie = reply.getheader("set-cookie").split(";", 1)[0]
        _, body = get("/api/session", cookie)
        assert b'"authenticated":true' in body.replace(b" ", b"")
        assert get(opened.removeprefix(f"http://localhost:{port}"))[0].getheader("location") == "/", "the ticket was good once"
    finally:
        server.should_exit = True
        thread.join(timeout=15)
