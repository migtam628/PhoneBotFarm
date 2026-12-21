"""Repeats: the same gesture on the same phones every so many seconds, until stopped."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..services import repeats
from .phones import serial_ok

router = APIRouter(prefix="/api/repeats")


class RepeatIn(BaseModel):
    gesture: str
    serials: list[str] = Field(default_factory=list, max_length=100)
    every: float = Field(allow_inf_nan=False)


@router.get("")
async def list_repeats():
    return {"repeats": repeats.listing()}


@router.post("")
async def start(body: RepeatIn):
    serials = [serial_ok(s) for s in body.serials]
    try:
        item = await repeats.start(body.gesture, serials, body.every)
    except repeats.RepeatError as e:
        raise HTTPException(400, str(e)) from None
    n = len(item["serials"])
    return {"id": item["id"], "repeat": item,
            "message": f"{repeats.describe(item)} on {n} phone{'' if n == 1 else 's'}."}


@router.delete("/{rid}")
async def stop(rid: str):
    try:
        item = await repeats.stop(rid)
    except repeats.NotFound:
        raise HTTPException(404, "No such repeat.") from None
    return {"message": f"Stopped {repeats.describe(item)}."}
