"""Admin management for shared kiosk devices."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from fastapi import APIRouter, Depends, status

from ..auth.permissions import PermissionChecker
from ..database import db
from ..models.auth import APIUser
from ..models.kiosk import (
    KioskDeviceCreate, KioskDeviceResponse, KioskDeviceCreatedResponse,
    KioskActivationCodeResponse,
)
from ..utils.errors import raise_api_error

router = APIRouter()
_ACTIVATION_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _activation_code() -> str:
    return "".join(secrets.choice(_ACTIVATION_ALPHABET) for _ in range(8))


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


async def _response(device: dict) -> KioskDeviceResponse:
    company = await db.Companies.find_one({"_id": ObjectId(device["company_id"])})
    return KioskDeviceResponse(
        id=str(device["_id"]),
        name=device["name"],
        company_id=str(device["company_id"]),
        company_name=company.get("name") if company else None,
        status=device["status"],
        created_by=device.get("created_by"),
        created_at=device["created_at"],
        activated_at=device.get("activated_at"),
        revoked_by=device.get("revoked_by"),
        revoked_at=device.get("revoked_at"),
        last_seen_at=device.get("last_seen_at"),
    )


@router.get("", response_model=list[KioskDeviceResponse])
async def list_kiosk_devices(
    _user: APIUser = Depends(PermissionChecker("manage_kiosks")),
):
    return [
        await _response(device)
        async for device in db.KioskDevices.find({"deleted_at": None}).sort("created_at", -1)
    ]


@router.post("", response_model=KioskDeviceCreatedResponse, status_code=status.HTTP_201_CREATED)
async def create_kiosk_device(
    body: KioskDeviceCreate,
    current_user: APIUser = Depends(PermissionChecker("manage_kiosks")),
):
    try:
        company_id = ObjectId(body.company_id)
    except Exception:
        company_id = None
    company = await db.Companies.find_one({"_id": company_id, "deleted_at": None}) if company_id else None
    if not company:
        raise_api_error(404, "company.not_found", "Empresa no encontrada")

    now = datetime.now(timezone.utc)
    code = _activation_code()
    device = {
        "name": body.name,
        "company_id": str(company_id),
        "status": "pending_activation",
        "activation_code_hash": _sha256(code),
        "activation_expires_at": now + timedelta(hours=24),
        "device_token_hash": None,
        "created_by": current_user.username,
        "created_at": now,
        "activated_at": None,
        "revoked_by": None,
        "revoked_at": None,
        "last_seen_at": None,
        "deleted_at": None,
        "failed_pin_count": 0,
        "locked_until": None,
        "lock_level": 0,
    }
    result = await db.KioskDevices.insert_one(device)
    device["_id"] = result.inserted_id
    return KioskDeviceCreatedResponse(
        **(await _response(device)).model_dump(),
        activation_code=code,
        activation_expires_at=device["activation_expires_at"],
    )


@router.post("/{device_id}/activation-code", response_model=KioskActivationCodeResponse)
async def regenerate_activation_code(
    device_id: str,
    _user: APIUser = Depends(PermissionChecker("manage_kiosks")),
):
    device = await _active_device(device_id)
    if device["status"] == "revoked":
        raise_api_error(
            400, "kiosk.device_revoked_cannot_regenerate",
            "No se puede regenerar el código de un quiosco revocado",
        )
    code = _activation_code()
    expires = datetime.now(timezone.utc) + timedelta(hours=24)
    await db.KioskDevices.update_one(
        {"_id": device["_id"]},
        {"$set": {
            "status": "pending_activation",
            "activation_code_hash": _sha256(code),
            "activation_expires_at": expires,
            "device_token_hash": None,
        }},
    )
    await db.KioskSessions.delete_many({"device_id": str(device["_id"])})
    return {"activation_code": code, "activation_expires_at": expires}


@router.post("/{device_id}/revoke", response_model=KioskDeviceResponse)
async def revoke_kiosk_device(
    device_id: str,
    current_user: APIUser = Depends(PermissionChecker("manage_kiosks")),
):
    device = await _active_device(device_id)
    now = datetime.now(timezone.utc)
    await db.KioskDevices.update_one(
        {"_id": device["_id"]},
        {"$set": {
            "status": "revoked",
            "device_token_hash": None,
            "revoked_by": current_user.username,
            "revoked_at": now,
        }},
    )
    await db.KioskSessions.delete_many({"device_id": str(device["_id"])})
    device.update(status="revoked", revoked_by=current_user.username, revoked_at=now)
    return await _response(device)


@router.delete("/{device_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_kiosk_device(
    device_id: str,
    _user: APIUser = Depends(PermissionChecker("manage_kiosks")),
):
    device = await _active_device(device_id)
    now = datetime.now(timezone.utc)
    await db.KioskDevices.update_one(
        {"_id": device["_id"]},
        {"$set": {"deleted_at": now, "status": "revoked", "device_token_hash": None}},
    )
    await db.KioskSessions.delete_many({"device_id": str(device["_id"])})


async def _active_device(device_id: str) -> dict:
    try:
        oid = ObjectId(device_id)
    except Exception:
        oid = None
    device = await db.KioskDevices.find_one({"_id": oid, "deleted_at": None}) if oid else None
    if not device:
        raise_api_error(404, "kiosk.device_not_found", "Quiosco no encontrado")
    return device
