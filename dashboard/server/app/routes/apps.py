"""Apps: keep your own app builds installed on every phone."""
from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel, Field

from ..config import STATE_DIR
from ..services import apps
from .phones import serial_ok

router = APIRouter(prefix="/api/apps")


class AppIn(BaseModel):
    name: str = Field(max_length=60)
    source: Literal["github", "url", "upload"]
    repo: str = Field(default="", max_length=300)
    asset: str = Field(default="*.apk", max_length=100)
    prereleases: bool = False
    url: str = Field(default="", max_length=1000)
    auto: bool = True


class OptionsIn(BaseModel):
    poll_minutes: int | None = None
    token: str | None = Field(default=None, max_length=300)  # None keeps it, "" removes it


class InstallIn(BaseModel):
    serials: list[str] = Field(default_factory=list, max_length=200)


def _call(fn, *args):
    try:
        return fn(*args)
    except apps.NotFound:
        raise HTTPException(404, "No such app.") from None
    except apps.AppError as e:
        raise HTTPException(400, str(e)) from None


@router.get("")
async def list_apps():
    return await apps.listing()


@router.put("/settings")
async def options(body: OptionsIn):
    return _call(apps.set_options, body.poll_minutes, body.token)


@router.post("")
async def create(body: AppIn):
    app = _call(apps.create, body.model_dump())
    if app["source"] != "upload":
        apps.kick(app["id"], check_first=True)
    return {"id": app["id"], "message": f"Added {app['name']}."}


@router.put("/{app_id}")
async def update(app_id: str, body: AppIn):
    app = _call(apps.update, app_id, body.model_dump())
    if app["source"] != "upload" and not (app.get("check") or {}).get("at"):
        apps.kick(app_id, check_first=True)
    return {"id": app_id, "message": f"Saved {app['name']}."}


@router.delete("/{app_id}")
async def delete(app_id: str):
    _call(apps.delete, app_id)
    return {"message": "Deleted. The app stays on the phones."}


@router.post("/{app_id}/check")
async def check(app_id: str):
    _call(apps._find, apps._load(), app_id)
    if not apps.kick(app_id, check_first=True):
        return {"message": "Already working on it."}
    return {"message": "Checking for a new build."}


@router.post("/{app_id}/install")
async def install(app_id: str, body: InstallIn):
    a = _call(apps._find, apps._load(), app_id)
    if not a.get("current"):
        raise HTTPException(400, "There's no build yet. Check for one or upload an APK.")
    serials = [serial_ok(s) for s in body.serials] or None
    if not apps.kick(app_id, serials=serials, force=True):
        return {"message": "Already working on it. Try again when it's done."}
    return {"message": f"Installing {a['current']['label']} on the ready phones."}


@router.post("/{app_id}/upload")
async def upload(app_id: str, file: UploadFile = File(...)):
    _call(apps._find, apps._load(), app_id)
    if not (file.filename or "").lower().endswith(".apk"):
        raise HTTPException(400, "Pick an .apk file.")
    tmpdir = STATE_DIR / "uploads"
    tmpdir.mkdir(parents=True, exist_ok=True)
    fd, path = tempfile.mkstemp(suffix=".apk", dir=tmpdir)
    size = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > apps.MAX_APK:
                    raise HTTPException(413, "That APK is larger than 500 MB.")
                out.write(chunk)
        try:
            msg = await apps.add_upload(app_id, Path(path), os.path.basename(file.filename or "app.apk"))
        except apps.AppError as e:
            raise HTTPException(400, str(e)) from None
    finally:
        os.unlink(path)
    return {"message": msg}


@router.post("/{app_id}/phones/{serial}/reinstall")
async def reinstall(app_id: str, serial: str):
    serial = serial_ok(serial)
    _call(apps._find, apps._load(), app_id)
    try:
        return {"message": await apps.reinstall(app_id, serial)}
    except apps.AppError as e:
        raise HTTPException(400, str(e)) from None
