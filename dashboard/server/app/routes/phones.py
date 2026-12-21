"""Phones: list, quick actions, remote screen, port mapping, labels and APK installs."""
from __future__ import annotations

import os
import re
import tempfile
import time

from fastapi import APIRouter, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..config import STATE_DIR
from ..services import gestures, jobs, mapping, phones, stream

router = APIRouter(prefix="/api")
SERIAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
LABEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,31}$")


def serial_ok(serial: str) -> str:
    serial = phones.resolve(serial)
    if not SERIAL_RE.match(serial):
        raise HTTPException(400, "Bad phone serial.")
    return serial


class Bulk(BaseModel):
    action: str
    serials: list[str] = Field(default_factory=list, max_length=100)


class Gesture(BaseModel):
    gesture: str
    serials: list[str] = Field(default_factory=list, max_length=100)


class Input(BaseModel):
    kind: str
    x: float | None = None
    y: float | None = None
    x2: float | None = None
    y2: float | None = None
    ms: int = 250
    key: str | None = None
    text: str | None = None
    landscape: bool | None = None  # orientation of the picture the user clicked on


class Label(BaseModel):
    label: str
    port: str = ""


class MapStart(BaseModel):
    ports: int | None = Field(default=None, ge=1, le=64)
    first: int = Field(default=1, ge=1, le=64)


@router.get("/phones")
async def list_phones():
    data = await phones.status()
    busy = jobs.busy_serials()
    for p in data["phones"]:
        p["busy"] = p["serial"] in busy
    return data


@router.post("/phones/actions")
async def bulk_action(body: Bulk):
    serials = [serial_ok(s) for s in body.serials]
    if not serials:
        raise HTTPException(400, "Pick at least one phone.")
    results = await phones.bulk(body.action, serials)
    ok = sum(r["ok"] for r in results)
    return {"results": results, "message": f"{body.action.capitalize()}: {ok} of {len(results)} phones OK."}


@router.post("/phones/gesture")
async def send_gesture(body: Gesture):
    """Play one gesture (a swipe, a tap, a pinch...) on each named phone at the same time and answer when
    they have all finished. A phone that can't take it is reported by name; the others still get it."""
    if body.gesture not in gestures.GESTURES:
        raise HTTPException(400, "That isn't a gesture the dashboard knows.")
    serials = [serial_ok(s) for s in body.serials]
    if not serials:
        raise HTTPException(400, "Pick at least one phone.")
    results = await stream.broadcast_gesture(body.gesture, serials)
    ok = sum(r["ok"] for r in results)
    n = len(results)
    return {"results": results, "message": f"{gestures.GESTURES[body.gesture].label}: done on {ok} of {n} phone{'' if n == 1 else 's'}."}


@router.get("/phones/{serial}/screen.jpg")
async def screen(serial: str, w: int = Query(480, ge=120, le=1440), q: int = Query(70, ge=30, le=90)):
    data = await phones.screenshot(serial_ok(serial), width=w, quality=q)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/phones/{serial}/thumb.jpg")
async def thumb(serial: str, max_age: float = Query(20, ge=0, le=3600)):
    """Small screen picture for the rack. Reuses one taken in the last max_age seconds."""
    serial = serial_ok(serial)
    cached = phones.thumb(serial)
    if cached and time.time() - cached[0] <= max_age:
        data = cached[1]
    else:
        data = await phones.screenshot(serial, width=240, quality=60)
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/phones/{serial}/input")
async def send_input(serial: str, body: Input):
    serial = serial_ok(serial)
    try:
        await phones.touch(serial, body.kind, body.model_dump())
    except (KeyError, TypeError, ValueError) as e:
        raise HTTPException(400, f"Bad input: {e}") from e
    return {"ok": True}


@router.put("/phones/{serial}/label")
async def set_label(serial: str, body: Label):
    serial = serial_ok(serial)
    label = body.label.strip()
    if not LABEL_RE.match(label):
        raise HTTPException(400, "Use up to 32 letters, numbers, spaces, dots, dashes or underscores.")
    port = body.port.strip()
    if port and not port.isdigit():
        raise HTTPException(400, "The hub port must be a number.")
    rows = phones.read_csv()
    if any(r["label"].lower() == label.lower() and r["serial"] != serial for r in rows):
        raise HTTPException(400, f"Another phone is already called {label}.")
    for r in rows:
        if r["serial"] == serial:
            r.update(label=label, port=port)
            break
    else:
        rows.append({"label": label, "serial": serial, "port": port, "notes": ""})
    phones.write_csv(rows)
    phones.invalidate()
    return {"ok": True}


@router.delete("/phones/{serial}/label")
async def forget(serial: str):
    serial = serial_ok(serial)
    rows = [r for r in phones.read_csv() if r["serial"] != serial]
    phones.write_csv(rows)
    phones.invalidate()
    return {"ok": True}


@router.get("/mapping")
async def mapping_state():
    return mapping.state()


@router.post("/mapping/start")
async def mapping_start(body: MapStart):
    return await mapping.start(body.ports, body.first)


@router.post("/mapping/skip")
async def mapping_skip():
    return mapping.skip()


@router.post("/mapping/save")
async def mapping_save():
    return await mapping.save()


@router.post("/mapping/cancel")
async def mapping_cancel():
    return await mapping.cancel()


MAX_APK = 500 * 1024 * 1024


@router.post("/apk")
async def install_apk(file: UploadFile = File(...), serials: str = Form("")):
    if not (file.filename or "").lower().endswith(".apk"):
        raise HTTPException(400, "Pick an .apk file.")
    chosen = [serial_ok(s) for s in serials.split(",") if s.strip()]
    if not chosen:
        chosen = [p["serial"] for p in (await phones.status())["phones"] if p["state"] == "device"]
    if not chosen:
        raise HTTPException(400, "No phones are ready.")
    tmpdir = STATE_DIR / "uploads"
    tmpdir.mkdir(parents=True, exist_ok=True)
    fd, path = tempfile.mkstemp(suffix=".apk", dir=tmpdir)
    size = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_APK:
                    raise HTTPException(413, "That APK is larger than 500 MB.")
                out.write(chunk)
        results = await phones.install_apk(path, chosen)
    finally:
        os.unlink(path)
    ok = sum(r["ok"] for r in results)
    return {"results": results, "message": f"Installed {file.filename} on {ok} of {len(results)} phones."}

