"""Kiosk device PIN lockout (shared by the kiosk and reports routers)."""

from datetime import datetime, timezone

from fastapi import HTTPException
from pymongo import ReturnDocument

from ..database import db


async def record_pin_failure(device: dict, now: datetime) -> bool:
    await db.KioskPinAttempts.insert_one({
        "device_id": str(device["_id"]),
        "created_at": now,
        "success": False,
    })
    failures = {"$add": [{"$ifNull": ["$failed_pin_count", 0]}, 1]}
    level = {"$ifNull": ["$lock_level", 0]}
    reached_limit = {"$gte": [failures, 5]}
    delay_ms = {
        "$multiply": [
            1000,
            {
                "$min": [
                    15 * 60,
                    {"$multiply": [60, {"$pow": [2, {"$min": [4, level]}]}]},
                ]
            },
        ]
    }
    updated = await db.KioskDevices.find_one_and_update(
        {"_id": device["_id"]},
        [{"$set": {
            "failed_pin_count": {"$cond": [reached_limit, 0, failures]},
            "locked_until": {
                "$cond": [reached_limit, {"$add": [now, delay_ms]}, "$locked_until"]
            },
            "lock_level": {"$cond": [reached_limit, {"$add": [level, 1]}, level]},
        }}],
        return_document=ReturnDocument.AFTER,
    )
    return bool(updated and updated.get("locked_until") and updated.get("failed_pin_count") == 0)


async def raise_locked(device: dict) -> None:
    locked_until = device.get("locked_until") if device else None
    now = datetime.now(timezone.utc)
    if locked_until and as_utc(locked_until) > now:
        seconds = max(1, int((as_utc(locked_until) - now).total_seconds()))
        raise HTTPException(
            status_code=429,
            detail={
                "error_code": "kiosk.locked",
                "message": "Quiosco bloqueado temporalmente",
                "retry_after_seconds": seconds,
            },
            headers={"Retry-After": str(seconds)},
        )


def as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
