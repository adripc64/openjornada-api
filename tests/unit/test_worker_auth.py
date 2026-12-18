from datetime import datetime, timedelta, timezone
import hashlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException

from api.auth import worker_auth
from api.services import kiosk_lockout
from api.services.kiosk_lockout import record_pin_failure


@pytest.mark.asyncio
async def test_personal_worker_auth_keeps_email_password_path(monkeypatch):
    worker = {"_id": "worker", "email": "worker@example.com", "hashed_password": "hash"}
    workers = SimpleNamespace(find_one=AsyncMock(return_value=worker))
    monkeypatch.setattr(worker_auth, "db", SimpleNamespace(Workers=workers))
    monkeypatch.setattr(worker_auth, "verify_password", lambda password, hashed: password == "ok")
    request = SimpleNamespace(headers={})

    context = await worker_auth.resolve_worker(request, "worker@example.com", "ok")

    assert context.worker is worker
    assert context.kiosk_device is None


@pytest.mark.asyncio
async def test_personal_invalid_password_keeps_stable_worker_error(monkeypatch):
    worker = {"_id": "worker", "email": "worker@example.com", "hashed_password": "hash"}
    monkeypatch.setattr(
        worker_auth,
        "db",
        SimpleNamespace(Workers=SimpleNamespace(find_one=AsyncMock(return_value=worker))),
    )
    monkeypatch.setattr(worker_auth, "verify_password", lambda *_: False)

    with pytest.raises(HTTPException) as exc_info:
        await worker_auth.resolve_worker(
            SimpleNamespace(headers={}), "worker@example.com", "wrong"
        )

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail["error_code"] == "worker.invalid_credentials"


@pytest.mark.asyncio
async def test_kiosk_session_is_bound_to_device_company_and_sliding_idle_window(monkeypatch):
    now = datetime.now(timezone.utc)
    device = {"_id": "device", "company_id": "company", "status": "active", "name": "Front desk"}
    worker = {"_id": "worker", "company_ids": ["company"]}
    session = {
        "_id": "session",
        "device_id": "device",
        "worker_id": "worker",
        "expires_at": now + timedelta(minutes=10),
        "last_used_at": now - timedelta(seconds=30),
    }
    devices = SimpleNamespace(find_one=AsyncMock(return_value=device))
    sessions = SimpleNamespace(
        find_one=AsyncMock(return_value=session), update_one=AsyncMock()
    )
    workers = SimpleNamespace(find_one=AsyncMock(return_value=worker))
    monkeypatch.setattr(
        worker_auth, "db",
        SimpleNamespace(KioskDevices=devices, KioskSessions=sessions, Workers=workers),
    )
    device_token = "device-secret"
    session_token = "session-secret"
    request = SimpleNamespace(headers={
        "X-Kiosk-Device-Token": device_token,
        "X-Worker-Session": session_token,
    })

    context = await worker_auth.resolve_worker(request, company_id="company")

    assert context.company_id == "company"
    assert context.kiosk_device is device
    assert devices.find_one.call_args.args[0]["device_token_hash"] == hashlib.sha256(
        device_token.encode()
    ).hexdigest()
    assert sessions.find_one.call_args.args[0]["token_hash"] == hashlib.sha256(
        session_token.encode()
    ).hexdigest()
    sessions.update_one.assert_awaited_once()


@pytest.mark.asyncio
async def test_kiosk_session_rejects_another_company(monkeypatch):
    device = {"_id": "device", "company_id": "company", "status": "active"}
    now = datetime.now(timezone.utc)
    sessions = SimpleNamespace(find_one=AsyncMock(return_value={
        "_id": "session",
        "device_id": "device",
        "worker_id": "worker",
        "expires_at": now + timedelta(minutes=10),
        "last_used_at": now,
    }))
    monkeypatch.setattr(worker_auth, "db", SimpleNamespace(
        KioskDevices=SimpleNamespace(find_one=AsyncMock(return_value=device)),
        KioskSessions=sessions,
        Workers=SimpleNamespace(find_one=AsyncMock()),
    ))
    request = SimpleNamespace(headers={
        "X-Kiosk-Device-Token": "device-token",
        "X-Worker-Session": "session-token",
    })

    with pytest.raises(HTTPException) as exc_info:
        await worker_auth.resolve_worker(request, company_id="other-company")

    assert exc_info.value.status_code == 403


@pytest.mark.parametrize(
    ("expires_delta", "last_used_delta"),
    [
        (timedelta(minutes=1), timedelta(seconds=61)),
        (timedelta(minutes=-1), timedelta(seconds=10)),
    ],
)
@pytest.mark.asyncio
async def test_kiosk_session_rejects_idle_and_maximum_expiry(
    monkeypatch, expires_delta, last_used_delta
):
    now = datetime.now(timezone.utc)
    device = {"_id": "device", "company_id": "company", "status": "active"}
    session = {
        "_id": "session",
        "device_id": "device",
        "worker_id": "worker",
        "expires_at": now + expires_delta,
        "last_used_at": now - last_used_delta,
    }
    monkeypatch.setattr(worker_auth, "db", SimpleNamespace(
        KioskDevices=SimpleNamespace(find_one=AsyncMock(return_value=device)),
        KioskSessions=SimpleNamespace(find_one=AsyncMock(return_value=session)),
        Workers=SimpleNamespace(find_one=AsyncMock()),
    ))
    request = SimpleNamespace(headers={
        "X-Kiosk-Device-Token": "device-token",
        "X-Worker-Session": "session-token",
    })

    with pytest.raises(HTTPException) as exc_info:
        await worker_auth.resolve_worker(request)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail["error_code"] == "kiosk.session_expired"


@pytest.mark.asyncio
async def test_pin_failure_is_audited_without_worker_or_pin_and_locks_at_threshold(monkeypatch):
    now = datetime.now(timezone.utc)
    attempts = SimpleNamespace(insert_one=AsyncMock())
    locked_until = now + timedelta(minutes=1)
    devices = SimpleNamespace(find_one_and_update=AsyncMock(return_value={
        "locked_until": locked_until,
        "failed_pin_count": 0,
    }))
    monkeypatch.setattr(kiosk_lockout, "db", SimpleNamespace(
        KioskPinAttempts=attempts, KioskDevices=devices
    ))

    locked = await record_pin_failure({"_id": "device"}, now)

    assert locked is True
    attempt = attempts.insert_one.call_args.args[0]
    assert attempt == {"device_id": "device", "created_at": now, "success": False}
    assert "worker_id" not in attempt
    assert "pin" not in attempt
