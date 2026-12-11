"""Live phone streams: one WebSocket per tab carries the video out and the person's input back.

    WS  /api/stream/{phone}?profile=wall|focus     video frames (binary), events and input (JSON text)
    GET /api/stream/status                         scrcpy version, whether its jar is installed, open sessions

The WebSocket router is mounted without the sign-in dependency, because `require_auth` takes a `Request`
and a WebSocket has none. The checks it makes itself, in this order, each answered with a close code the
page can read (the socket is accepted first, because a browser only sees "1006" when a handshake is
refused):

    4403  the Origin isn't this dashboard (a page on another site opening the socket with the cookie)
    4401  not signed in
    4404  no such phone
    4429  too many streams of this kind already open (the plain sentence arrives first as a `closed` event)

Anything else that stops a stream (a phone that is off, too warm, or missing its jar) is a `closed`
event followed by a normal close.
"""
from __future__ import annotations

import json
import logging
from urllib.parse import urlsplit

import anyio
from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketState

from .. import auth
from ..config import settings
from ..services import adb, phones, stream
from .phones import SERIAL_RE

log = logging.getLogger("pf.stream")
router = APIRouter(prefix="/api/stream")
ws_router = APIRouter(prefix="/api/stream")

MESSAGE_MAX = 512 * 1024    # bytes of text from the browser; a paste is the biggest thing it sends


@router.get("/status")
async def status():
    return {"version": stream.SERVER_VERSION, "jar": settings().scrcpy_jar.is_file(), "sessions": stream.sessions()}


def _origin_ok(ws: WebSocket) -> bool:
    """The page that opened the socket must be this dashboard: its Origin's host is the Host the request
    arrived on, or the one a proxy such as `tailscale serve` says it received (X-Forwarded-Host)."""
    origin = ws.headers.get("origin")
    if not origin:
        return False
    host = (ws.headers.get("x-forwarded-host") or ws.headers.get("host") or "").split(",")[0].strip().lower()
    return bool(host) and urlsplit(origin).netloc.lower() == host


async def _quit(ws: WebSocket, code: int, reason: str = "") -> None:
    try:
        await ws.close(code, reason[:120])
    except Exception:
        pass    # the browser already left


@ws_router.websocket("/{ident}")
async def watch(ws: WebSocket, ident: str, profile: str = "wall") -> None:
    await ws.accept()
    if not _origin_ok(ws):
        return await _quit(ws, 4403, "Wrong origin.")
    if not auth.token_valid(ws.cookies.get(auth.COOKIE)):
        return await _quit(ws, 4401, "Please sign in.")
    serial = phones.resolve(ident)
    try:
        known = SERIAL_RE.match(serial) and any(p["serial"] == serial for p in (await phones.status())["phones"])
        if not known:
            return await _quit(ws, 4404, "No such phone.")
        viewer = await stream.attach(serial, profile)
    except (stream.StreamError, adb.AdbError) as e:
        if isinstance(e, adb.AdbError):
            e = stream.StreamError("start-failed", str(e))
        await ws.send_json({"t": "closed", "reason": e.reason, "detail": e.detail})
        return await _quit(ws, 4429 if e.reason == "limit" else 1000, e.detail if e.reason == "limit" else "")

    async def send() -> None:
        while True:
            item = await viewer.next()
            if isinstance(item, bytes):
                await ws.send_bytes(item)
            else:
                await ws.send_json(item)
                if item.get("t") == "closed":
                    return

    async def receive() -> None:
        while True:
            m = await ws.receive()
            if m["type"] == "websocket.disconnect":
                return
            text = m.get("text")
            if text is None or len(text) > MESSAGE_MAX:
                continue                            # binary, or too big to be anything we sent
            try:
                msg = json.loads(text)
            except ValueError:
                continue
            if isinstance(msg, dict):
                await viewer.send(msg)

    async def either(fn) -> None:
        """Run one half of the socket; when it ends, for any reason, stop the other half."""
        try:
            await fn()
        except Exception as e:                      # the browser went away mid-send, or sent something we can't read
            log.debug("stream socket for %s ended: %r", serial, e)
        finally:
            group.cancel_scope.cancel()

    try:
        async with anyio.create_task_group() as group:
            group.start_soon(either, send)
            group.start_soon(either, receive)
    finally:
        with anyio.CancelScope(shield=True):        # cleanup must finish even if the server is stopping
            await stream.detach(viewer)             # lifts any finger still down; the last viewer out starts the idle timer
    if ws.client_state != WebSocketState.DISCONNECTED:
        await _quit(ws, 1000)
