"""Kiosk activation, PIN login, and worker session endpoints."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, Request, status
from pymongo import ReturnDocument

from ..auth.auth_handler import get_current_active_user
from ..auth.worker_auth import validate_kiosk_pin
from ..database import db
from ..models.kiosk import (
    KioskActivateRequest, KioskLoginRequest, KioskLoginResponse,
    KioskMeResponse, KioskActivateResponse,
)
from ..services.kiosk_lockout import as_utc, raise_locked, record_pin_failure
from ..services.pin_service import hash_pin
from ..auth.subscription_guard import require_active_subscription
from ..utils.errors import raise_api_error
from ..utils.rate_limit import limiter, get_client_ip

router = APIRouter()


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _device_rate_key(request: Request) -> str:
    token = request.headers.get("X-Kiosk-Device-Token")
    return _sha256(token) if token else get_client_ip(request)


def _device_error() -> None:
    raise_api_error(
        status_code=status.HTTP_401_UNAUTHORIZED,
        error_code="kiosk.device_revoked",
        message="El dispositivo del quiosco no está activo",
    )


def _invalid_pin() -> None:
    raise_api_error(
        status_code=status.HTTP_401_UNAUTHORIZED,
        error_code="kiosk.pin_invalid",
        message="PIN incorrecto",
    )


@router.post("/activate", response_model=KioskActivateResponse)
@limiter.limit("5/minute", key_func=get_client_ip)
async def activate_kiosk(
    request: Request,
    body: KioskActivateRequest,
    _user=Depends(get_current_active_user),
    _subscription=Depends(require_active_subscription),
):
    now = datetime.now(timezone.utc)
    device = await db.KioskDevices.find_one({
        "activation_code_hash": _sha256(body.activation_code),
        "status": "pending_activation",
        "deleted_at": None,
        "activation_expires_at": {"$gt": now},
    })
    if not device:
        raise_api_error(400, "kiosk.activation_code_invalid", "Código de activación inválido o caducado")
    token = secrets.token_urlsafe(32)
    company = await db.Companies.find_one({"_id": ObjectId(device["company_id"]), "deleted_at": None})
    if not company:
        _device_error()
    activated = await db.KioskDevices.find_one_and_update(
        {
            "_id": device["_id"],
            "status": "pending_activation",
            "activation_code_hash": _sha256(body.activation_code),
            "activation_expires_at": {"$gt": now},
        },
        {"$set": {
            "status": "active",
            "activation_code_hash": None,
            "device_token_hash": _sha256(token),
            "activated_at": now,
            "last_seen_at": now,
        }},
        return_document=ReturnDocument.AFTER,
    )
    if not activated:
        raise_api_error(400, "kiosk.activation_code_invalid", "Código de activación inválido o caducado")
    return {
        "device_token": token,
        "device_name": device["name"],
        "company_id": str(device["company_id"]),
        "company_name": company["name"],
    }


@router.get("/me", response_model=KioskMeResponse)
async def kiosk_me(
    request: Request,
    _user=Depends(get_current_active_user),
    _subscription=Depends(require_active_subscription),
):
    device = await _get_device(request)
    now = datetime.now(timezone.utc)
    last_seen = device.get("last_seen_at")
    if not last_seen or as_utc(last_seen) < now - timedelta(minutes=1):
        await db.KioskDevices.update_one({"_id": device["_id"]}, {"$set": {"last_seen_at": now}})
    company = await db.Companies.find_one({"_id": ObjectId(device["company_id"])})
    return {
        "device_name": device["name"],
        "company_id": str(device["company_id"]),
        "company_name": company.get("name", "") if company else "",
        "status": device["status"],
    }


@router.post("/login", response_model=KioskLoginResponse)
@limiter.limit("30/minute", key_func=_device_rate_key)
async def kiosk_login(
    request: Request,
    body: KioskLoginRequest,
    _user=Depends(get_current_active_user),
    _subscription=Depends(require_active_subscription),
):
    device = await _get_device(request)
    now = datetime.now(timezone.utc)
    await raise_locked(device)

    worker = await db.Workers.find_one({
        "company_ids": str(device["company_id"]),
        "pin_hash": hash_pin(body.pin),
        "deleted_at": None,
    })
    if not worker or not await validate_kiosk_pin(worker, body.pin):
        if await record_pin_failure(device, now):
            await raise_locked(await db.KioskDevices.find_one({"_id": device["_id"]}))
        _invalid_pin()

    await db.KioskDevices.update_one(
        {"_id": device["_id"]},
        {"$set": {"failed_pin_count": 0, "locked_until": None, "lock_level": 0}},
    )
    session_token = secrets.token_urlsafe(32)
    await db.KioskSessions.insert_one({
        "token_hash": _sha256(session_token),
        "worker_id": str(worker["_id"]),
        "device_id": str(device["_id"]),
        "company_id": str(device["company_id"]),
        "created_at": now,
        "last_used_at": now,
        "expires_at": now + timedelta(minutes=15),
    })
    company = await db.Companies.find_one({"_id": ObjectId(device["company_id"])})
    first_name = worker.get("first_name", "").strip()
    last_name = worker.get("last_name", "").strip()
    return {
        "session_token": session_token,
        "worker_id": str(worker["_id"]),
        "worker_display_name": f"{first_name} {last_name[0]}." if last_name else first_name,
        "company": {
            "id": str(device["company_id"]),
            "name": company.get("name", "") if company else "",
        },
    }


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def kiosk_logout(
    request: Request,
    _user=Depends(get_current_active_user),
    _subscription=Depends(require_active_subscription),
):
    token = request.headers.get("X-Worker-Session")
    if token:
        await db.KioskSessions.delete_one({"token_hash": _sha256(token)})


async def _get_device(request: Request) -> dict:
    token = request.headers.get("X-Kiosk-Device-Token")
    if not token:
        _device_error()
    device = await db.KioskDevices.find_one({
        "device_token_hash": _sha256(token),
        "status": "active",
        "deleted_at": None,
    })
    if not device:
        _device_error()
    return device
