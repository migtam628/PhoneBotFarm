"""UI tests: Maestro flows, run on the phones, with results, logs, screenshots and video."""
from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field

from ..services import uitests
from .phones import serial_ok

router = APIRouter(prefix="/api/tests")


class RunIn(BaseModel):
    flows: list[str] = Field(default_factory=list, max_length=200)
    serials: list[str] = Field(default_factory=list, max_length=200)
    env: dict[str, str] = Field(default_factory=dict)
    tags: str = Field(default="", max_length=200)
    update_apps: bool = True
    video: bool = True
    logcat: bool = True


class SettingsIn(BaseModel):
    parallel: int
    timeout_minutes: int


def _call(fn, *args, **kw):
    try:
        return fn(*args, **kw)
    except uitests.NotFound:
        raise HTTPException(404, "Not found.") from None
    except uitests.TestsError as e:
        raise HTTPException(400, str(e)) from None


@router.get("")
async def overview():
    return {"maestro": uitests.maestro_info(), "settings": uitests.get_settings(),
            "flows": uitests.list_flows(), "flows_dir": str(uitests.flows_dir()),
            "runs": uitests.list_runs(), "running": uitests.busy()}


@router.put("/settings")
async def save_settings(body: SettingsIn):
    return _call(uitests.set_settings, body.parallel, body.timeout_minutes)


@router.post("/flows")
async def upload_flow(file: UploadFile = File(...)):
    data = await file.read(uitests.MAX_ZIP + 1)
    if len(data) > uitests.MAX_ZIP:
        raise HTTPException(413, "That file is larger than 50 MB.")
    return {"message": _call(uitests.save_upload, file.filename or "", data)}


@router.get("/flows/{name}", response_class=PlainTextResponse)
async def view_flow(name: str):
    return _call(uitests.read_flow, name)


@router.delete("/flows/{name}")
async def delete_flow(name: str):
    _call(uitests.delete_flow, name)
    return {"message": f"Deleted {name}."}


@router.post("/runs")
async def start(body: RunIn):
    serials = [serial_ok(s) for s in body.serials]
    try:
        run = await uitests.start(body.flows, serials, body.env, body.tags, body.update_apps, body.video,
                                  body.logcat)
    except uitests.TestsError as e:
        raise HTTPException(400, str(e)) from None
    n = len(run["phones"])
    return {"id": run["id"], "message": f"Running {len(run['flows'])} flow{'s' if len(run['flows']) != 1 else ''} "
                                        f"on {n} phone{'s' if n != 1 else ''}."}


@router.get("/runs/{run_id}")
async def get_run(run_id: str):
    return _call(uitests.get_run, run_id)


@router.post("/runs/{run_id}/stop")
async def stop(run_id: str):
    try:
        await uitests.stop(run_id)
    except uitests.NotFound:
        raise HTTPException(404, "Not found.") from None
    except uitests.TestsError as e:
        raise HTTPException(400, str(e)) from None
    return {"message": "Stopping. Each phone finishes its current step first."}


TEXT = {".txt", ".log", ".xml", ".yaml", ".yml", ".json"}


@router.get("/runs/{run_id}/files/{serial}/{rel:path}")
async def run_file(run_id: str, serial: str, rel: str):
    path = _call(uitests.file_path, run_id, serial_ok(serial), rel)
    if path.suffix.lower() in TEXT:
        return FileResponse(path, media_type="text/plain; charset=utf-8")
    if path.suffix.lower() not in {".png", ".jpg", ".mp4"}:
        raise HTTPException(404, "Not found.")
    return FileResponse(path)
