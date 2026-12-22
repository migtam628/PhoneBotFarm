"""Password login with signed, expiring session cookies (standard library only).

Also a small command line for the installer and pf-dashboard-passwd:
    python -m app.auth set-password      (reads the new password from stdin, as UTF-8,
                                          or from $PF_NEW_DASHBOARD_PASSWORD if set)
    python -m app.auth has-password      (exit 0 if one is set)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import sys
import time

from fastapi import HTTPException, Request

from .config import KIOSK_KEY_PATH, load_secrets, save_secrets

COOKIE = "pf_session"
SESSION_SECONDS = 12 * 3600
MIN_PASSWORD = 8
_failures: dict[str, list[float]] = {}

# The monitor on the lab host (install.sh --kiosk) signs in with a key from a file only the lab user can read, through a
# ticket that works once. Its session is long because nobody is there to type a password after twelve hours.
KIOSK_SESSION_SECONDS = 30 * 24 * 3600
KIOSK_TICKET_SECONDS = 60
KIOSK_MAX_TICKETS = 20
_kiosk_tickets: dict[str, float] = {}  # ticket -> when it runs out, oldest first


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${_b64(salt)}${_b64(h)}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, _unb64(h))
    except (ValueError, TypeError):
        return False


def has_password() -> bool:
    return bool(load_secrets().get("password_hash"))


def set_password(pw: str) -> None:
    if len(pw) < MIN_PASSWORD:
        raise ValueError(f"Use at least {MIN_PASSWORD} characters.")
    data = load_secrets()
    data["password_hash"] = hash_password(pw)
    data["session_key"] = _b64(secrets.token_bytes(32))  # new key logs everyone out
    save_secrets(data)


def _key() -> bytes:
    data = load_secrets()
    if not data.get("session_key"):
        data["session_key"] = _b64(secrets.token_bytes(32))
        save_secrets(data)
    return _unb64(data["session_key"])


def make_token(seconds: int = SESSION_SECONDS) -> str:
    payload = f"{int(time.time()) + seconds}.{_b64(secrets.token_bytes(9))}"
    sig = _b64(hmac.new(_key(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def token_valid(token: str | None) -> bool:
    if not token or token.count(".") != 2:
        return False
    exp, nonce, sig = token.split(".")
    want = _b64(hmac.new(_key(), f"{exp}.{nonce}".encode(), hashlib.sha256).digest())
    return hmac.compare_digest(sig, want) and exp.isdigit() and int(exp) > time.time()


def kiosk_key() -> str:
    """The monitor's key, or "" when this host has none (then the kiosk sign-in does not exist)."""
    try:
        return KIOSK_KEY_PATH.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def kiosk_key_matches(presented: str) -> bool:
    want = kiosk_key()
    return bool(want) and hmac.compare_digest(presented.encode(), want.encode())


def issue_kiosk_ticket() -> str:
    """A ticket for the browser to trade for a session: random, good for one use within a minute. Expired ones are
    swept out first and the oldest are dropped past the cap, so the list cannot grow without end."""
    now = time.time()
    for old in [t for t, runs_out in _kiosk_tickets.items() if runs_out <= now]:
        del _kiosk_tickets[old]
    while len(_kiosk_tickets) >= KIOSK_MAX_TICKETS:
        del _kiosk_tickets[next(iter(_kiosk_tickets))]
    ticket = _b64(secrets.token_bytes(32))
    _kiosk_tickets[ticket] = now + KIOSK_TICKET_SECONDS
    return ticket


def use_kiosk_ticket(ticket: str) -> bool:
    """True once for a good ticket, then never again. Also false when the key file is gone: no key, no kiosk."""
    runs_out = _kiosk_tickets.pop(ticket, None)
    return runs_out is not None and runs_out > time.time() and bool(kiosk_key())


def throttle(ip: str) -> None:
    """After 5 wrong passwords in 5 minutes, refuse logins from that address for a while."""
    now = time.time()
    recent = [t for t in _failures.get(ip, []) if now - t < 300]
    _failures[ip] = recent
    if len(recent) >= 5:
        raise HTTPException(429, "Too many wrong passwords. Wait a few minutes and try again.")


def record_failure(ip: str) -> None:
    _failures.setdefault(ip, []).append(time.time())


def require_auth(request: Request) -> None:
    """Dependency for every protected route."""
    if not token_valid(request.cookies.get(COOKIE)):
        raise HTTPException(401, "Please sign in.")
    # Basic CSRF guard: the dashboard's own requests always carry this header.
    if request.method not in ("GET", "HEAD") and request.headers.get("x-pf-request") != "1":
        raise HTTPException(403, "Missing request header.")


def _cli() -> int:
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "has-password":
        return 0 if has_password() else 1
    if cmd == "set-password":
        # The Windows installer passes it in the environment: Windows PowerShell re-encodes
        # text it pipes to a program. Stdin is read as UTF-8 bytes so the password is the
        # same on every OS, whatever the console's code page.
        pw = os.environ.get("PF_NEW_DASHBOARD_PASSWORD")
        if pw is None:
            pw = sys.stdin.buffer.readline().decode("utf-8-sig", errors="replace").rstrip("\r\n")
        try:
            set_password(pw)
        except ValueError as e:
            print(e, file=sys.stderr)
            return 1
        print("Dashboard password saved. Everyone has been signed out.")
        return 0
    print("Usage: python -m app.auth set-password | has-password", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(_cli())
