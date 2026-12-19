"""Resolve personal-worker credentials or an active kiosk worker session."""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

from fastapi import Request, status

from ..auth.auth_handler import verify_password
from ..database import db
from ..services.pin_service import hash_pin
from ..utils.errors import raise_api_error


@dataclass
class WorkerContext:
    worker: dict
    company_id: Optional[str] = None
    kiosk_device: Optional[dict] = None


def _worker_credentials_error() -> None:
    raise_api_error(
        status_code=status.HTTP_401_UNAUTHORIZED,
        error_code="worker.invalid_credentials",
        message="Credenciales incorrectas",
    )


async def resolve_worker(
    request: Optional[Request],
    email: Optional[str] = None,
    password: Optional[str] = None,
    company_id: Optional[str] = None,
) -> WorkerContext:
    """Authenticate a worker through a kiosk session or legacy credentials."""
    session_token = request.headers.get("X-Worker-Session") if request else None
    if session_token:
        device_token = request.headers.get("X-Kiosk-Device-Token")
        if not device_token:
            _session_expired()
        token_hash = hashlib.sha256(device_token.encode()).hexdigest()
        device = await db.KioskDevices.find_one(
            {"device_token_hash": token_hash, "status": "active", "deleted_at": None}
        )
        session_hash = hashlib.sha256(session_token.encode()).hexdigest()
        now = datetime.now(timezone.utc)
        session = await db.KioskSessions.find_one({"token_hash": session_hash})
        if (
            not device
            or not session
            or session.get("device_id") != str(device["_id"])
            or now >= _as_utc(session.get("expires_at", now))
            or (now - _as_utc(session.get("last_used_at", now))).total_seconds() >= 60
        ):
            _session_expired()
        company_id = company_id or await _requested_company_id(request)
        if company_id is not None and str(company_id) != str(device["company_id"]):
            raise_api_error(
                status_code=status.HTTP_403_FORBIDDEN,
                error_code="worker.company_access_denied",
                message="No tienes permisos para acceder a los datos de esta empresa",
            )
        worker = await db.Workers.find_one(
            {"_id": _object_id(session["worker_id"]), "deleted_at": None}
        )
        if not worker or str(device["company_id"]) not in [
            str(cid) for cid in worker.get("company_ids", [])
        ]:
            _session_expired()
        await db.KioskSessions.update_one(
            {"_id": session["_id"]}, {"$set": {"last_used_at": now}}
        )
        return WorkerContext(worker, str(device["company_id"]), device)

    if not email or not password:
        _worker_credentials_error()
    worker = await db.Workers.find_one({"email": email, "deleted_at": None})
    if not worker or not verify_password(password, worker.get("hashed_password", "")):
        _worker_credentials_error()
    return WorkerContext(worker, company_id)


async def _requested_company_id(request: Request) -> Optional[str]:
    """company_id sent by the client in query or JSON body, for models that lack the field."""
    query = getattr(request, "query_params", None)
    if query and query.get("company_id"):
        return query["company_id"]
    try:
        body = await request.json()
    except Exception:  # no body, form data or non-JSON
        return None
    value = body.get("company_id") if isinstance(body, dict) else None
    return str(value) if value else None


def forbid_in_kiosk(ctx: WorkerContext) -> None:
    if ctx.kiosk_device:
        raise_api_error(
            status_code=status.HTTP_403_FORBIDDEN,
            error_code="kiosk.action_not_allowed",
            message="Esta acción no está permitida desde el quiosco",
        )


def _session_expired() -> None:
    raise_api_error(
        status_code=status.HTTP_401_UNAUTHORIZED,
        error_code="kiosk.session_expired",
        message="La sesión del quiosco ha caducado",
    )


def _object_id(value: str):
    from bson import ObjectId

    try:
        return ObjectId(value)
    except Exception:
        return None


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


async def validate_kiosk_pin(worker: dict, pin: str) -> bool:
    """Constant-time compare the submitted PIN digest with the worker's digest."""
    stored = worker.get("pin_hash")
    return bool(stored and hmac.compare_digest(stored, hash_pin(pin)))
