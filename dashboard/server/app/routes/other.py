"""Jobs, health history, host, smart plug and settings."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .. import auth
from ..config import CONF_PATH, read_conf, settings, write_conf
from ..services import health, host, jobs, power
from .phones import serial_ok

router = APIRouter(prefix="/api")


# ---------- jobs ----------
class JobStart(BaseModel):
    script: str
    serials: list[str] = Field(default_factory=list, max_length=100)


@router.get("/jobs")
async def list_jobs():
    return {"scripts": jobs.scripts(), "jobs": jobs.list_jobs(), "pf_dir": str(settings().pf_dir)}


@router.post("/jobs")
async def start_job(body: JobStart):
    return await jobs.start(body.script, [serial_ok(s) for s in body.serials])


@router.post("/jobs/{job_id}/stop")
async def stop_job(job_id: str):
    await jobs.stop(job_id)
    return {"ok": True}


@router.get("/jobs/{job_id}/log")
async def job_log(job_id: str, offset: int = Query(0, ge=0), tail: int = Query(0, ge=0, le=4_000_000)):
    return jobs.read_log(job_id, offset, tail=tail)


@router.get("/jobs/{job_id}/log.txt")
async def job_log_file(job_id: str):
    path = jobs.log_path(job_id)
    if not path.exists():
        raise HTTPException(404, "That job has no log.")
    return FileResponse(path, media_type="text/plain; charset=utf-8", filename=f"{job_id}.log")


@router.post("/scripts")
async def upload_script(file: UploadFile = File(...), overwrite: bool = Form(False)):
    data = await file.read(jobs.MAX_SCRIPT + 1)
    return jobs.save_script(file.filename or "", data, overwrite)


@router.get("/scripts/{name}")
async def view_script(name: str):
    if not jobs.NAME_RE.match(name):
        raise HTTPException(400, "Bad script name.")
    path = settings().pf_dir / name
    if not path.is_file():
        raise HTTPException(404, "No such script.")
    return {"name": name, "text": path.read_text(errors="replace")[: jobs.MAX_SCRIPT]}


# ---------- health ----------
@router.get("/health")
async def health_history(hours: float = Query(24, gt=0, le=24 * 31)):
    return {**health.history(hours), "alerts": health.alerts(), "last_run": health.last_run()}


@router.post("/health/run")
async def health_run():
    return {"message": await host.run_health()}


# ---------- host and power ----------
@router.get("/host")
async def host_info():
    return await host.info()


@router.post("/host/{action}")
async def host_action(action: str):
    fns = {"restart-adb": host.restart_adb, "restart-stf": host.restart_stf, "reboot": host.reboot_host}
    if action not in fns:
        raise HTTPException(404, "Unknown action.")
    return {"message": await fns[action]()}


@router.get("/power")
async def power_status():
    return await power.status()


class Cycle(BaseModel):
    seconds: int = Field(default=10, ge=3, le=60)


@router.post("/power/on")
async def power_on():
    return await power.set_on(True)


@router.post("/power/off")
async def power_off():
    return await power.set_on(False)


@router.post("/power/cycle")
async def power_cycle(body: Cycle):
    return await power.cycle(body.seconds)


# ---------- settings ----------
class LabSettings(BaseModel):
    expected: int = Field(ge=1, le=1000)
    temp_warn: float = Field(ge=20, le=70)
    temp_unplug: float = Field(ge=20, le=80)
    alert_url: str = Field(default="", max_length=500)


class Plug(BaseModel):
    host: str = Field(default="", max_length=253)
    username: str = Field(default="", max_length=200)
    password: str | None = Field(default=None, max_length=200)


class PasswordChange(BaseModel):
    current: str
    new: str


@router.get("/settings")
async def get_settings():
    s = settings()
    c = read_conf()
    return {"expected": s.expected, "temp_warn": s.temp_warn, "temp_unplug": s.temp_unplug,
            "alert_url": s.alert_url, "pf_dir": str(s.pf_dir), "user": c.get("PF_USER", ""),
            "conf_path": str(CONF_PATH),
            "plug": power.config()}


@router.put("/settings")
async def put_settings(body: LabSettings):
    if body.temp_unplug <= body.temp_warn:
        raise HTTPException(400, "The unplug temperature must be higher than the warning temperature.")
    url = body.alert_url.strip()
    if url and not url.startswith(("https://", "http://")):
        raise HTTPException(400, "The alert URL must start with https://")

    def fmt(x: float) -> str:
        return str(int(x)) if float(x).is_integer() else str(x)

    write_conf({"PF_EXPECTED": str(body.expected), "PF_TEMP_WARN": fmt(body.temp_warn),
                "PF_TEMP_UNPLUG": fmt(body.temp_unplug), "ALERT_URL": url})
    return await get_settings()


@router.post("/settings/test-alert")
async def test_alert():
    return {"message": health.send_test_alert()}


@router.put("/settings/plug")
async def put_plug(body: Plug):
    return power.save_config(body.host, body.username, body.password)


@router.post("/settings/password")
async def change_password(body: PasswordChange, request: Request):
    ip = request.client.host if request.client else "?"
    auth.throttle(ip)
    stored = auth.load_secrets().get("password_hash", "")
    if not auth.check_password(body.current, stored):
        auth.record_failure(ip)
        raise HTTPException(400, "The current password is wrong.")
    auth.set_password(body.new)
    return {"message": "Password changed. Sign in again with the new one."}
