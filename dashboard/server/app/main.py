"""PhoneBotFarm dashboard: a FastAPI app that serves the API and the built web UI.

Run:  uvicorn app.main:app --host 0.0.0.0 --port 8080   (the installer sets this up as
the pf-dashboard service).
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import auth
from .config import PLATFORM, VERSION, WEB_DIST
from .routes import (apps as app_routes, other, phones as phone_routes, repeats as repeat_routes,
                     schedules as schedule_routes, stream as stream_routes, uitests as test_routes)
from .services import adb, apps, host, jobs, mapping, power, repeats, schedules, stream, uitests


@asynccontextmanager
async def lifespan(_app: FastAPI):
    jobs.recover()
    uitests.recover()
    try:
        await adb.start_server()  # so later adb calls never have to start it themselves
    except adb.AdbError:
        pass  # shown on the Phones and Host pages instead
    updates = asyncio.create_task(apps.run_forever())  # automatic app installs
    timer = asyncio.create_task(schedules.run_forever())  # scheduled test runs and jobs
    health = host.start_health_timer()  # macOS and Windows; Linux uses pf-health.timer
    yield
    updates.cancel()
    timer.cancel()
    if health:
        health.cancel()
    for t in list(schedules._tasks):
        t.cancel()
    for t in apps._tasks.values():
        t.cancel()
    uitests.cancel_all()
    await mapping.cancel()
    await repeats.stop_all()  # a repeating gesture must not start a stream on a phone while the dashboard goes down
    await stream.shutdown()  # no scrcpy server may keep running on a phone after the dashboard stops


app = FastAPI(title="PhoneBotFarm dashboard", version=VERSION, lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


# Errors from the services become short, readable messages for the UI.
@app.exception_handler(adb.AdbError)
@app.exception_handler(jobs.JobError)
@app.exception_handler(power.PowerError)
@app.exception_handler(ValueError)
@app.exception_handler(RuntimeError)
async def friendly_error(_req: Request, exc: Exception):
    return JSONResponse({"detail": str(exc) or exc.__class__.__name__}, status_code=400)


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp: Response = await call_next(request)
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; connect-src 'self'; frame-ancestors 'none'")
    if request.url.path.startswith("/api/"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


# ---------- sign in ----------
# How to set the password on the host. Windows has no sudo: an administrator terminal does it.
PASSWD_COMMAND = "pf-dashboard-passwd" if PLATFORM == "windows" else "sudo pf-dashboard-passwd"


class Login(BaseModel):
    password: str


@app.get("/api/session")
async def session(request: Request):
    return {"authenticated": auth.token_valid(request.cookies.get(auth.COOKIE)),
            "has_password": auth.has_password(), "version": VERSION, "passwd_command": PASSWD_COMMAND}


@app.post("/api/login")
async def login(body: Login, request: Request):
    ip = request.client.host if request.client else "?"
    auth.throttle(ip)
    stored = auth.load_secrets().get("password_hash")
    if not stored:
        raise HTTPException(400, f"No dashboard password is set. On the host run: {PASSWD_COMMAND}")
    if not auth.check_password(body.password, stored):
        auth.record_failure(ip)
        raise HTTPException(401, "Wrong password.")
    resp = JSONResponse({"ok": True})
    resp.set_cookie(auth.COOKIE, auth.make_token(), max_age=auth.SESSION_SECONDS, httponly=True,
                    samesite="strict", secure=request.url.scheme == "https", path="/")
    return resp


class KioskKey(BaseModel):
    key: str


@app.post("/api/kiosk/ticket")
async def kiosk_ticket(body: KioskKey, request: Request):
    """The monitor's launcher trades its key for a ticket. With no key file on this host the route does not exist."""
    if not auth.kiosk_key():
        raise HTTPException(404, "Not found.")
    who = "kiosk:" + (request.client.host if request.client else "?")  # its own count: wrong keys don't lock out passwords
    auth.throttle(who)
    if not auth.kiosk_key_matches(body.key):
        auth.record_failure(who)
        raise HTTPException(401, "Wrong key.")
    return {"ticket": auth.issue_kiosk_ticket()}


@app.get("/api/kiosk/enter")
async def kiosk_enter(request: Request, ticket: str = ""):
    """The monitor's browser opens this with a ticket: a good one signs it in and shows the Screen page, anything else
    shows the ordinary front page (and so the sign-in page), telling nothing about why."""
    if not auth.use_kiosk_ticket(ticket):
        return RedirectResponse("/", status_code=303)
    resp = RedirectResponse("/screen", status_code=303)
    resp.set_cookie(auth.COOKIE, auth.make_token(auth.KIOSK_SESSION_SECONDS), max_age=auth.KIOSK_SESSION_SECONDS,
                    httponly=True, samesite="strict", secure=request.url.scheme == "https", path="/")
    return resp


@app.post("/api/logout")
async def logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(auth.COOKIE, path="/")
    return resp


for r in (phone_routes.router, other.router, app_routes.router, test_routes.router, schedule_routes.router,
          repeat_routes.router, stream_routes.router):
    app.include_router(r, dependencies=[Depends(auth.require_auth)])
app.include_router(stream_routes.ws_router)  # no dependency: require_auth takes a Request; the route checks the cookie itself


@app.api_route("/api/{_rest:path}", methods=["GET", "POST", "PUT", "DELETE"])
async def api_not_found(_rest: str):
    raise HTTPException(404, "Not found.")


# ---------- web UI ----------
if (WEB_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")


@app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
async def spa(path: str):
    f = (WEB_DIST / path).resolve()
    if path and f.is_file() and WEB_DIST.resolve() in f.parents:
        return FileResponse(f)
    index = WEB_DIST / "index.html"
    if index.exists():
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
    return HTMLResponse("<h1>PhoneBotFarm dashboard</h1><p>The web UI hasn't been built. "
                        "Run <code>npm run build</code> in dashboard/web.</p>")
