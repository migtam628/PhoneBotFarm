"""Schedules: UI tests or a job at set times, with the result sent to the alert webhook."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..services import schedules
from .phones import serial_ok

router = APIRouter(prefix="/api/schedules")


class ScheduleIn(BaseModel):
    name: str = Field(max_length=60)
    kind: Literal["tests", "job"]
    days: list[int] = Field(max_length=7)
    time: str = Field(max_length=5)
    tz: str = Field(default="UTC", max_length=64)
    enabled: bool = True
    serials: list[str] = Field(default_factory=list, max_length=200)
    # UI tests
    flows: list[str] = Field(default_factory=list, max_length=200)
    tags: str = Field(default="", max_length=200)
    env: dict[str, str] = Field(default_factory=dict)
    update_apps: bool = True
    video: bool = True
    logcat: bool = True
    # job
    script: str = Field(default="", max_length=100)


def _call(fn, *args):
    try:
        return fn(*args)
    except schedules.NotFound:
        raise HTTPException(404, "No such schedule.") from None
    except schedules.ScheduleError as e:
        raise HTTPException(400, str(e)) from None


def _body(b: ScheduleIn) -> dict:
    d = b.model_dump()
    d["serials"] = [serial_ok(s) for s in b.serials]
    return d


@router.get("")
async def list_schedules():
    return await schedules.listing()


@router.post("")
async def create(body: ScheduleIn):
    s = _call(schedules.create, _body(body))
    return {"id": s["id"], "message": f"Added {s['name']}: {schedules.describe(s)}."}


@router.put("/{sid}")
async def update(sid: str, body: ScheduleIn):
    s = _call(schedules.update, sid, _body(body))
    return {"id": sid, "message": f"Saved {s['name']}."}


@router.delete("/{sid}")
async def delete(sid: str):
    _call(schedules.delete, sid)
    return {"message": "Deleted the schedule."}


@router.post("/{sid}/run")
async def run_now(sid: str):
    try:
        last = await schedules.run_now(sid)
    except schedules.NotFound:
        raise HTTPException(404, "No such schedule.") from None
    if last.get("status") == "error":
        raise HTTPException(400, last["message"])
    return {"message": "Started.", "run_id": last.get("run_id"), "job_id": last.get("job_id")}
