"""Kiosk lockout backoff, sliding sessions, forbidden actions and company binding."""

from datetime import datetime, timedelta, timezone
from typing import Dict

import pytest
from bson import ObjectId
from httpx import AsyncClient

from tests.integration.test_kiosk import (
    _cleanup_kiosk_worker,
    _create_and_activate_device,
    _create_kiosk_fixture,
)


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


async def _login(client, headers, pin):
    response = await client.post("/api/kiosk/login", json={"pin": pin}, headers=headers)
    assert response.status_code == 200, response.text
    return {**headers, "X-Worker-Session": response.json()["session_token"]}


@pytest.mark.asyncio
async def test_lock_backoff_doubles_and_resets_on_success(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = worker_id = device_id = None
    try:
        company_id, worker_id, pin = await _create_kiosk_fixture(async_client, admin_headers, test_db)
        device_id, token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Backoff"
        )
        headers = {**admin_headers, "X-Kiosk-Device-Token": token}
        oid = ObjectId(device_id)

        for minutes in (1, 2, 4):
            for _ in range(5):
                response = await async_client.post(
                    "/api/kiosk/login", json={"pin": "000000"}, headers=headers
                )
            assert response.status_code == 429
            detail = response.json()["detail"]
            assert detail["error_code"] == "kiosk.locked"
            assert minutes * 60 - 5 <= detail["retry_after_seconds"] <= minutes * 60
            assert int(response.headers["Retry-After"]) == detail["retry_after_seconds"]

            # A correct PIN is not evaluated while locked.
            locked = await async_client.post("/api/kiosk/login", json={"pin": pin}, headers=headers)
            assert locked.status_code == 429

            # Simulate the wait elapsing.
            await test_db.KioskDevices.update_one(
                {"_id": oid}, {"$set": {"locked_until": datetime.now(timezone.utc) - timedelta(seconds=1)}}
            )

        await _login(async_client, headers, pin)
        device = await test_db.KioskDevices.find_one({"_id": oid})
        assert device["lock_level"] == 0 and device["failed_pin_count"] == 0
        assert device["locked_until"] is None
    finally:
        await _cleanup_kiosk_worker(test_db, worker_id, company_id, [device_id] if device_id else ())


@pytest.mark.asyncio
async def test_session_slides_expires_on_idle_max_and_logout(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = worker_id = device_id = None
    try:
        company_id, worker_id, pin = await _create_kiosk_fixture(async_client, admin_headers, test_db)
        device_id, token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Sessions"
        )
        device_headers = {**admin_headers, "X-Kiosk-Device-Token": token}
        session_headers = await _login(async_client, device_headers, pin)
        key = {"device_id": device_id}

        # Within the idle window: valid, and last_used_at slides forward.
        past = datetime.now(timezone.utc) - timedelta(seconds=50)
        await test_db.KioskSessions.update_one(key, {"$set": {"last_used_at": past}})
        ok = await async_client.post("/api/workers/me", json={}, headers=session_headers)
        assert ok.status_code == 200, ok.text
        slid = await test_db.KioskSessions.find_one(key)
        assert _utc(slid["last_used_at"]) > past + timedelta(seconds=40)
        assert _utc(slid["expires_at"]) - _utc(slid["created_at"]) == timedelta(minutes=15)

        # 61 s without requests: expired.
        await test_db.KioskSessions.update_one(
            key, {"$set": {"last_used_at": datetime.now(timezone.utc) - timedelta(seconds=61)}}
        )
        idle = await async_client.post("/api/workers/me", json={}, headers=session_headers)
        assert idle.status_code == 401
        assert idle.json()["detail"]["error_code"] == "kiosk.session_expired"

        # Absolute maximum, even with recent activity.
        session_headers = await _login(async_client, device_headers, pin)
        await test_db.KioskSessions.update_many(
            {"device_id": device_id},
            {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}},
        )
        maxed = await async_client.post("/api/workers/me", json={}, headers=session_headers)
        assert maxed.status_code == 401
        assert maxed.json()["detail"]["error_code"] == "kiosk.session_expired"

        # Logout invalidates the session.
        session_headers = await _login(async_client, device_headers, pin)
        assert (await async_client.post("/api/kiosk/logout", headers=session_headers)).status_code == 204
        gone = await async_client.post("/api/workers/me", json={}, headers=session_headers)
        assert gone.status_code == 401
    finally:
        await _cleanup_kiosk_worker(test_db, worker_id, company_id, [device_id] if device_id else ())


@pytest.mark.asyncio
async def test_kiosk_forbidden_actions_company_binding_and_personal_compat(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = worker_id = device_id = other_company_id = None
    try:
        company_id, worker_id, pin = await _create_kiosk_fixture(async_client, admin_headers, test_db)
        worker = await test_db.Workers.find_one({"_id": ObjectId(worker_id)})
        other = await async_client.post(
            "/api/companies/", json={"name": "Foreign kiosk co"}, headers=admin_headers
        )
        other_company_id = other.json()["id"]
        device_id, token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Rules"
        )
        device_headers = {**admin_headers, "X-Kiosk-Device-Token": token}
        session_headers = await _login(async_client, device_headers, pin)

        export = await async_client.post(
            "/api/reports/worker/monthly/export",
            json={"company_id": company_id, "year": 2025, "month": 1, "format": "csv"},
            headers=session_headers,
        )
        assert export.status_code == 403
        assert export.json()["detail"]["error_code"] == "kiosk.action_not_allowed"

        # company_id from another company: 403, both for models with and without the field.
        foreign_punch = await async_client.post(
            "/api/time-records/",
            json={"company_id": other_company_id, "action": "entry"},
            headers=session_headers,
        )
        assert foreign_punch.status_code == 403
        foreign_me = await async_client.post(
            "/api/workers/me", json={"company_id": other_company_id}, headers=session_headers
        )
        assert foreign_me.status_code == 403
        own_me = await async_client.post(
            "/api/workers/me", json={"company_id": company_id}, headers=session_headers
        )
        assert own_me.status_code == 200, own_me.text

        # Personal mode (email + password) is unchanged.
        creds = {"email": worker["email"], "password": "WorkerPass123!"}
        personal = await async_client.post("/api/workers/me", json=creds, headers=admin_headers)
        assert personal.status_code == 200, personal.text
        bad = await async_client.post(
            "/api/workers/me", json={**creds, "password": "nope"}, headers=admin_headers
        )
        assert bad.status_code == 401
        assert bad.json()["detail"]["error_code"] == "worker.invalid_credentials"
        status_personal = await async_client.post(
            "/api/time-records/current-status",
            json={**creds, "company_id": company_id},
            headers=admin_headers,
        )
        assert status_personal.status_code == 200, status_personal.text
    finally:
        await _cleanup_kiosk_worker(test_db, worker_id, company_id, [device_id] if device_id else ())
        if other_company_id:
            await test_db.Companies.delete_one({"_id": ObjectId(other_company_id)})
