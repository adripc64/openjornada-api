"""Kiosk API flow, device lockout, and worker session invalidation."""

import secrets
from datetime import datetime, timedelta, timezone
from typing import Dict

import pytest
import pytz
from bson import ObjectId
from httpx import AsyncClient


async def _create_kiosk_fixture(client: AsyncClient, headers: Dict[str, str], test_db):
    suffix = secrets.token_hex(4)
    company = await client.post(
        "/api/companies/", json={"name": f"Kiosk {suffix}"}, headers=headers
    )
    assert company.status_code == 201, company.text
    company_id = company.json()["id"]

    worker = await client.post(
        "/api/workers/",
        json={
            "first_name": "Kiosk",
            "last_name": "Worker",
            "email": f"kiosk-{suffix}@example.com",
            "phone_number": "+34600000001",
            "id_number": f"KIOSK-{suffix}",
            "password": "WorkerPass123!",
            "company_ids": [company_id],
        },
        headers=headers,
    )
    assert worker.status_code == 201, worker.text
    worker_id = worker.json()["id"]

    pin_response = await client.post(
        f"/api/workers/{worker_id}/pin",
        json={"send_email": False},
        headers=headers,
    )
    assert pin_response.status_code == 200, pin_response.text
    pin = pin_response.json()["pin"]
    stored_worker = await test_db.Workers.find_one({"_id": ObjectId(worker_id)})
    assert stored_worker["pin_hash"] != pin
    assert "pin" not in stored_worker

    return company_id, worker_id, pin


async def _create_and_activate_device(client, headers, company_id, name):
    created = await client.post(
        "/api/kiosk-devices",
        json={"name": name, "company_id": company_id},
        headers=headers,
    )
    assert created.status_code == 201, created.text
    body = created.json()
    activated = await client.post(
        "/api/kiosk/activate",
        json={"activation_code": body["activation_code"]},
        headers=headers,
    )
    assert activated.status_code == 200, activated.text
    return body["id"], activated.json()["device_token"], body["activation_code"]


async def _cleanup_kiosk_worker(test_db, worker_id, company_id, device_ids=()):
    if worker_id:
        await test_db.KioskSessions.delete_many({"worker_id": worker_id})
    if device_ids:
        await test_db.KioskSessions.delete_many({"device_id": {"$in": list(device_ids)}})
        await test_db.KioskPinAttempts.delete_many({"device_id": {"$in": list(device_ids)}})
        await test_db.KioskDevices.delete_many({"_id": {"$in": [ObjectId(i) for i in device_ids]}})
    if worker_id:
        await test_db.Workers.delete_one({"_id": ObjectId(worker_id)})
    if company_id:
        await test_db.Companies.delete_one({"_id": ObjectId(company_id)})
    await test_db.APIUsers.delete_one({"email": "admin@test.com"})


@pytest.mark.asyncio
async def test_activation_pin_login_session_invalidation_and_revoke(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = worker_id = device_id = None
    try:
        company_id, worker_id, pin = await _create_kiosk_fixture(
            async_client, admin_headers, test_db
        )
        device_id, device_token, activation_code = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Front desk"
        )
        device_headers = {**admin_headers, "X-Kiosk-Device-Token": device_token}

        # Activation codes can only be redeemed once.
        reuse = await async_client.post(
            "/api/kiosk/activate",
            json={"activation_code": activation_code},
            headers=admin_headers,
        )
        assert reuse.status_code == 400
        assert reuse.json()["detail"]["error_code"] == "kiosk.activation_code_invalid"

        state = await async_client.get("/api/kiosk/me", headers=device_headers)
        assert state.status_code == 200
        assert state.json()["company_id"] == company_id

        login = await async_client.post(
            "/api/kiosk/login", json={"pin": pin}, headers=device_headers
        )
        assert login.status_code == 200, login.text
        assert login.json()["worker_display_name"] == "Kiosk W."
        assert login.json()["worker_id"] == str(worker_id)
        worker_headers = {
            **device_headers,
            "X-Worker-Session": login.json()["session_token"],
        }
        profile = await async_client.post(
            "/api/workers/me", json={}, headers=worker_headers
        )
        assert profile.status_code == 200, profile.text
        assert profile.json()["company_ids"] == [company_id]

        # Regenerating a PIN closes all existing worker sessions.
        regenerated = await async_client.post(
            f"/api/workers/{worker_id}/pin",
            json={"send_email": False},
            headers=admin_headers,
        )
        assert regenerated.status_code == 200, regenerated.text
        expired = await async_client.post(
            "/api/workers/me", json={}, headers=worker_headers
        )
        assert expired.status_code == 401
        assert expired.json()["detail"]["error_code"] == "kiosk.session_expired"
        logout = await async_client.post("/api/kiosk/logout", headers=worker_headers)
        assert logout.status_code == 204

        relogin = await async_client.post(
            "/api/kiosk/login",
            json={"pin": regenerated.json()["pin"]},
            headers=device_headers,
        )
        assert relogin.status_code == 200, relogin.text
        worker_headers["X-Worker-Session"] = relogin.json()["session_token"]
        revoke = await async_client.post(
            f"/api/kiosk-devices/{device_id}/revoke", headers=admin_headers
        )
        assert revoke.status_code == 200, revoke.text
        revoked_session = await async_client.post(
            "/api/workers/me", json={}, headers=worker_headers
        )
        assert revoked_session.status_code == 401
        assert revoked_session.json()["detail"]["error_code"] == "kiosk.session_expired"
        revoked = await async_client.get("/api/kiosk/me", headers=device_headers)
        assert revoked.status_code == 401
        assert revoked.json()["detail"]["error_code"] == "kiosk.device_revoked"
        deleted = await async_client.delete(
            f"/api/kiosk-devices/{device_id}", headers=admin_headers
        )
        assert deleted.status_code == 204
        assert (await test_db.KioskDevices.find_one({"_id": ObjectId(device_id)}))["deleted_at"]
    finally:
        if worker_id:
            await test_db.KioskSessions.delete_many({"worker_id": worker_id})
            await test_db.Workers.delete_one({"_id": ObjectId(worker_id)})
        if device_id:
            await test_db.KioskDevices.delete_one({"_id": ObjectId(device_id)})
        if company_id:
            await test_db.Companies.delete_one({"_id": ObjectId(company_id)})


@pytest.mark.asyncio
async def test_pin_lockout_is_per_device_and_caps_at_fifteen_minutes(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = worker_id = first_id = second_id = None
    try:
        company_id, worker_id, pin = await _create_kiosk_fixture(
            async_client, admin_headers, test_db
        )
        first_id, first_token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Kiosk one"
        )
        second_id, second_token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Kiosk two"
        )
        first_headers = {**admin_headers, "X-Kiosk-Device-Token": first_token}
        second_headers = {**admin_headers, "X-Kiosk-Device-Token": second_token}

        for attempt in range(5):
            response = await async_client.post(
                "/api/kiosk/login",
                json={"pin": "000000"},
                headers=first_headers,
            )
            assert response.status_code == (429 if attempt == 4 else 401), response.text

        first_device = await test_db.KioskDevices.find_one({"_id": ObjectId(first_id)})
        assert first_device["lock_level"] == 1
        assert first_device["failed_pin_count"] == 0

        # The second device remains usable despite the first device's lock.
        valid = await async_client.post(
            "/api/kiosk/login", json={"pin": pin}, headers=second_headers
        )
        assert valid.status_code == 200, valid.text

        # Advance the first device to the capped-backoff tier.
        await test_db.KioskDevices.update_one(
            {"_id": ObjectId(first_id)},
            {"$set": {
                "locked_until": datetime.now(timezone.utc) - timedelta(seconds=1),
                "failed_pin_count": 4,
                "lock_level": 4,
            }},
        )
        capped = await async_client.post(
            "/api/kiosk/login",
            json={"pin": "000000"},
            headers=first_headers,
        )
        assert capped.status_code == 429
        refreshed = await test_db.KioskDevices.find_one({"_id": ObjectId(first_id)})
        assert refreshed["lock_level"] == 5
        locked_until = refreshed["locked_until"]
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        assert locked_until >= datetime.now(timezone.utc) + timedelta(minutes=14)
    finally:
        if worker_id:
            await test_db.KioskSessions.delete_many({"worker_id": worker_id})
            await test_db.Workers.delete_one({"_id": ObjectId(worker_id)})
        if first_id or second_id:
            ids = [ObjectId(value) for value in (first_id, second_id) if value]
            device_ids = [str(value) for value in (first_id, second_id) if value]
            await test_db.KioskPinAttempts.delete_many({"device_id": {"$in": device_ids}})
            await test_db.KioskDevices.delete_many({"_id": {"$in": ids}})
        if company_id:
            await test_db.Companies.delete_one({"_id": ObjectId(company_id)})


@pytest.mark.asyncio
async def test_activation_code_regeneration_and_expiration(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = device_id = None
    try:
        company = await async_client.post(
            "/api/companies/",
            json={"name": f"Kiosk activation {secrets.token_hex(4)}"},
            headers=admin_headers,
        )
        assert company.status_code == 201, company.text
        company_id = company.json()["id"]
        created = await async_client.post(
            "/api/kiosk-devices",
            json={"name": "Activation test", "company_id": company_id},
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        device_id = created.json()["id"]

        activated = await async_client.post(
            "/api/kiosk/activate",
            json={"activation_code": created.json()["activation_code"]},
            headers=admin_headers,
        )
        assert activated.status_code == 200, activated.text

        regenerated = await async_client.post(
            f"/api/kiosk-devices/{device_id}/activation-code", headers=admin_headers
        )
        assert regenerated.status_code == 200, regenerated.text
        old_token = await async_client.get(
            "/api/kiosk/me",
            headers={**admin_headers, "X-Kiosk-Device-Token": activated.json()["device_token"]},
        )
        assert old_token.status_code == 401
        old_code = await async_client.post(
            "/api/kiosk/activate",
            json={"activation_code": created.json()["activation_code"]},
            headers=admin_headers,
        )
        assert old_code.status_code == 400
        assert old_code.json()["detail"]["error_code"] == "kiosk.activation_code_invalid"
        new_activation = await async_client.post(
            "/api/kiosk/activate",
            json={"activation_code": regenerated.json()["activation_code"]},
            headers=admin_headers,
        )
        assert new_activation.status_code == 200, new_activation.text

        expired_device = await async_client.post(
            "/api/kiosk-devices",
            json={"name": "Expired activation test", "company_id": company_id},
            headers=admin_headers,
        )
        assert expired_device.status_code == 201, expired_device.text
        expired_id = expired_device.json()["id"]
        await test_db.KioskDevices.update_one(
            {"_id": ObjectId(expired_id)},
            {"$set": {"activation_expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}},
        )
        expired = await async_client.post(
            "/api/kiosk/activate",
            json={"activation_code": expired_device.json()["activation_code"]},
            headers=admin_headers,
        )
        assert expired.status_code == 400
        assert expired.json()["detail"]["error_code"] == "kiosk.activation_code_invalid"
        await test_db.KioskDevices.delete_one({"_id": ObjectId(expired_id)})
    finally:
        if device_id:
            await test_db.KioskDevices.delete_one({"_id": ObjectId(device_id)})
        if company_id:
            await test_db.Companies.delete_one({"_id": ObjectId(company_id)})
        await test_db.APIUsers.delete_one({"email": "admin@test.com"})


@pytest.mark.asyncio
async def test_kiosk_activation_requires_admin_jwt(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = device_id = None
    try:
        company = await async_client.post(
            "/api/companies/",
            json={"name": f"Kiosk auth {secrets.token_hex(4)}"},
            headers=admin_headers,
        )
        assert company.status_code == 201, company.text
        company_id = company.json()["id"]
        created = await async_client.post(
            "/api/kiosk-devices",
            json={"name": "Auth test", "company_id": company_id},
            headers=admin_headers,
        )
        assert created.status_code == 201, created.text
        device_id = created.json()["id"]
        body = {"activation_code": created.json()["activation_code"]}

        unauthorized = await async_client.post("/api/kiosk/activate", json=body)
        assert unauthorized.status_code == 401

        authorized = await async_client.post(
            "/api/kiosk/activate", json=body, headers=admin_headers
        )
        assert authorized.status_code == 200, authorized.text
    finally:
        if device_id:
            await test_db.KioskDevices.delete_one({"_id": ObjectId(device_id)})
        if company_id:
            await test_db.Companies.delete_one({"_id": ObjectId(company_id)})
        await test_db.APIUsers.delete_one({"email": "admin@test.com"})


@pytest.mark.asyncio
async def test_kiosk_and_worker_pin_management_require_admin_permissions(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    from api.auth.auth_handler import get_password_hash

    company_id = None
    tracker_email = f"tracker-{secrets.token_hex(4)}@example.com"
    try:
        company = await async_client.post(
            "/api/companies/",
            json={"name": f"Kiosk permissions {secrets.token_hex(4)}"},
            headers=admin_headers,
        )
        assert company.status_code == 201, company.text
        company_id = company.json()["id"]
        await test_db.APIUsers.insert_one({
            "username": f"tracker-{secrets.token_hex(4)}",
            "email": tracker_email,
            "hashed_password": get_password_hash("TrackerPass123!"),
            "role": "tracker",
            "is_active": True,
            "created_at": datetime.now(timezone.utc),
        })
        token = await async_client.post(
            "/api/token",
            data={"username": tracker_email, "password": "TrackerPass123!"},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert token.status_code == 200, token.text
        tracker_headers = {"Authorization": f"Bearer {token.json()['access_token']}"}

        device = await async_client.post(
            "/api/kiosk-devices",
            json={"name": "Forbidden kiosk", "company_id": company_id},
            headers=tracker_headers,
        )
        assert device.status_code == 403
        pin = await async_client.post(
            f"/api/workers/{'0' * 24}/pin",
            json={"send_email": False},
            headers=tracker_headers,
        )
        assert pin.status_code == 403
    finally:
        await test_db.APIUsers.delete_one({"email": tracker_email})
        if company_id:
            await test_db.Companies.delete_one({"_id": ObjectId(company_id)})
        await test_db.APIUsers.delete_one({"email": "admin@test.com"})


@pytest.mark.asyncio
async def test_kiosk_login_hides_worker_from_another_company(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = other_company_id = worker_id = other_worker_id = device_id = None
    try:
        company_id, worker_id, _ = await _create_kiosk_fixture(
            async_client, admin_headers, test_db
        )
        other_company = await async_client.post(
            "/api/companies/",
            json={"name": f"Other kiosk company {secrets.token_hex(4)}"},
            headers=admin_headers,
        )
        assert other_company.status_code == 201, other_company.text
        other_company_id = other_company.json()["id"]
        other_worker = await async_client.post(
            "/api/workers/",
            json={
                "first_name": "Private",
                "last_name": "Worker",
                "email": f"private-{secrets.token_hex(4)}@example.com",
                "phone_number": "+34600000004",
                "id_number": f"PRIVATE-{secrets.token_hex(4)}",
                "password": "WorkerPass123!",
                "company_ids": [other_company_id],
            },
            headers=admin_headers,
        )
        assert other_worker.status_code == 201, other_worker.text
        other_worker_id = other_worker.json()["id"]
        other_pin = await async_client.post(
            f"/api/workers/{other_worker_id}/pin",
            json={"send_email": False},
            headers=admin_headers,
        )
        assert other_pin.status_code == 200, other_pin.text
        device_id, device_token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Company-scoped kiosk"
        )
        headers = {**admin_headers, "X-Kiosk-Device-Token": device_token}
        invalid = await async_client.post(
            "/api/kiosk/login", json={"pin": "000000"}, headers=headers
        )
        foreign = await async_client.post(
            "/api/kiosk/login",
            json={"pin": other_pin.json()["pin"]},
            headers=headers,
        )
        assert foreign.status_code == invalid.status_code == 401
        assert (
            foreign.json()["detail"]["error_code"]
            == invalid.json()["detail"]["error_code"]
            == "kiosk.pin_invalid"
        )
    finally:
        if other_worker_id:
            await test_db.Workers.delete_one({"_id": ObjectId(other_worker_id)})
        await _cleanup_kiosk_worker(
            test_db, worker_id, company_id, [device_id] if device_id else ()
        )
        if other_company_id:
            await test_db.Companies.delete_one({"_id": ObjectId(other_company_id)})


@pytest.mark.asyncio
async def test_worker_pin_regeneration_requires_personal_auth_and_closes_kiosk_session(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = worker_id = device_id = None
    try:
        company_id, worker_id, old_pin = await _create_kiosk_fixture(
            async_client, admin_headers, test_db
        )
        worker = await test_db.Workers.find_one({"_id": ObjectId(worker_id)})
        device_id, device_token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "PIN regeneration kiosk"
        )
        device_headers = {**admin_headers, "X-Kiosk-Device-Token": device_token}
        login = await async_client.post(
            "/api/kiosk/login", json={"pin": old_pin}, headers=device_headers
        )
        assert login.status_code == 200, login.text
        session_headers = {
            **device_headers,
            "X-Worker-Session": login.json()["session_token"],
        }
        body = {"email": worker["email"], "password": "WorkerPass123!"}

        forbidden = await async_client.post(
            "/api/workers/pin/regenerate", json=body, headers=session_headers
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["detail"]["error_code"] == "kiosk.action_not_allowed"

        regenerated = await async_client.post(
            "/api/workers/pin/regenerate", json=body, headers=admin_headers
        )
        assert regenerated.status_code == 200, regenerated.text
        new_pin = regenerated.json()["pin"]
        assert new_pin != old_pin
        expired_session = await async_client.post(
            "/api/workers/me", json={}, headers=session_headers
        )
        assert expired_session.status_code == 401
        assert expired_session.json()["detail"]["error_code"] == "kiosk.session_expired"

        old_pin_login = await async_client.post(
            "/api/kiosk/login", json={"pin": old_pin}, headers=device_headers
        )
        assert old_pin_login.status_code == 401
        new_pin_login = await async_client.post(
            "/api/kiosk/login", json={"pin": new_pin}, headers=device_headers
        )
        assert new_pin_login.status_code == 200, new_pin_login.text
    finally:
        await _cleanup_kiosk_worker(test_db, worker_id, company_id, [device_id] if device_id else ())


@pytest.mark.asyncio
async def test_kiosk_record_and_monthly_signature_keep_integrity_with_pin_reentry(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = worker_id = other_worker_id = device_id = None
    try:
        company_id, worker_id, pin = await _create_kiosk_fixture(
            async_client, admin_headers, test_db
        )
        device_id, device_token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Integrity kiosk"
        )
        device_headers = {**admin_headers, "X-Kiosk-Device-Token": device_token}
        login = await async_client.post(
            "/api/kiosk/login", json={"pin": pin}, headers=device_headers
        )
        assert login.status_code == 200, login.text
        assert login.json()["worker_display_name"] == "Kiosk W."
        worker_headers = {
            **device_headers,
            "X-Worker-Session": login.json()["session_token"],
        }

        punch = await async_client.post(
            "/api/time-records/",
            json={"company_id": company_id, "action": "entry"},
            headers=worker_headers,
        )
        assert punch.status_code == 201, punch.text
        record_id = punch.json()["id"]
        record = await async_client.get(
            f"/api/reports/integrity/{record_id}", headers=admin_headers
        )
        assert record.status_code == 200, record.text
        assert record.json()["verified"] is True
        assert punch.json()["kiosk_device_id"] == device_id
        assert punch.json()["kiosk_device_name"] == "Integrity kiosk"

        now_local = datetime.now(timezone.utc).astimezone(pytz.timezone("Europe/Madrid"))
        previous = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0) - timedelta(days=1)
        sign_body = {
            "company_id": company_id,
            "year": previous.year,
            "month": previous.month,
        }
        missing_pin = await async_client.post(
            "/api/reports/worker/monthly/sign", json=sign_body, headers=worker_headers
        )
        assert missing_pin.status_code == 401
        assert missing_pin.json()["detail"]["error_code"] == "kiosk.pin_invalid"
        wrong_pin = await async_client.post(
            "/api/reports/worker/monthly/sign",
            json={**sign_body, "pin": "000000"},
            headers=worker_headers,
        )
        assert wrong_pin.status_code == 401
        assert wrong_pin.json()["detail"]["error_code"] == "kiosk.pin_invalid"

        other_worker = await async_client.post(
            "/api/workers/",
            json={
                "first_name": "Other",
                "last_name": "Worker",
                "email": f"other-{secrets.token_hex(4)}@example.com",
                "phone_number": "+34600000003",
                "id_number": f"OTHER-{secrets.token_hex(4)}",
                "password": "WorkerPass123!",
                "company_ids": [company_id],
            },
            headers=admin_headers,
        )
        assert other_worker.status_code == 201, other_worker.text
        other_worker_id = other_worker.json()["id"]
        other_pin = await async_client.post(
            f"/api/workers/{other_worker_id}/pin",
            json={"send_email": False},
            headers=admin_headers,
        )
        assert other_pin.status_code == 200, other_pin.text
        foreign_pin = await async_client.post(
            "/api/reports/worker/monthly/sign",
            json={**sign_body, "pin": other_pin.json()["pin"]},
            headers=worker_headers,
        )
        assert foreign_pin.status_code == 401
        assert foreign_pin.json()["detail"]["error_code"] == "kiosk.pin_invalid"

        signed = await async_client.post(
            "/api/reports/worker/monthly/sign",
            json={**sign_body, "pin": pin},
            headers=worker_headers,
        )
        assert signed.status_code == 201, signed.text
        assert signed.json()["kiosk_device_id"] == device_id
        stored_signature = await test_db.MonthlySignatures.find_one(
            {"_id": ObjectId(signed.json()["id"])}
        )
        assert stored_signature["content_hash"] == signed.json()["content_hash"]
        assert stored_signature["kiosk_device_name"] == "Integrity kiosk"
        assert stored_signature["kiosk_device_id"] == device_id

        verified = await async_client.get(
            f"/api/reports/integrity/monthly-signature/{signed.json()['id']}",
            headers=admin_headers,
        )
        assert verified.status_code == 200, verified.text
        assert verified.json()["status"] == "verified"
        assert verified.json()["content_hash"] == signed.json()["content_hash"]
    finally:
        if worker_id:
            await test_db.TimeRecords.delete_many({"worker_id": worker_id})
            await test_db.MonthlySignatures.delete_many({"worker_id": worker_id})
        if other_worker_id:
            await test_db.Workers.delete_one({"_id": ObjectId(other_worker_id)})
        await _cleanup_kiosk_worker(test_db, worker_id, company_id, [device_id] if device_id else ())


@pytest.mark.asyncio
async def test_worker_delete_and_anonymization_clear_pin_sessions_but_keep_anonymous_attempts(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    from api.routers.gdpr import AnonymizeRequest, anonymize_worker_data, export_worker_data

    company_id = deleted_worker_id = anonymized_worker_id = device_id = None
    try:
        company_id, deleted_worker_id, pin = await _create_kiosk_fixture(
            async_client, admin_headers, test_db
        )
        # Clone a second worker through the API so both cleanup paths are checked.
        second = await async_client.post(
            "/api/workers/",
            json={
                "first_name": "Kiosk",
                "last_name": "Anonymized",
                "email": f"anonymize-{secrets.token_hex(4)}@example.com",
                "phone_number": "+34600000002",
                "id_number": f"ANON-{secrets.token_hex(4)}",
                "password": "WorkerPass123!",
                "company_ids": [company_id],
            },
            headers=admin_headers,
        )
        assert second.status_code == 201, second.text
        anonymized_worker_id = second.json()["id"]
        anonymized_pin_response = await async_client.post(
            f"/api/workers/{anonymized_worker_id}/pin",
            json={"send_email": False},
            headers=admin_headers,
        )
        assert anonymized_pin_response.status_code == 200, anonymized_pin_response.text
        device_id, device_token, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "GDPR kiosk"
        )
        device_headers = {**admin_headers, "X-Kiosk-Device-Token": device_token}
        for wid, worker_pin in (
            (deleted_worker_id, pin),
            (anonymized_worker_id, anonymized_pin_response.json()["pin"]),
        ):
            login = await async_client.post(
                "/api/kiosk/login", json={"pin": worker_pin}, headers=device_headers
            )
            assert login.status_code == 200, login.text
        await test_db.KioskPinAttempts.insert_one({
            "device_id": device_id, "created_at": datetime.now(timezone.utc), "success": False,
        })

        exported = await export_worker_data(deleted_worker_id, _=None)
        assert exported.worker.has_pin is True
        assert exported.worker.pin_updated_at
        assert not hasattr(exported.worker, "pin_hash")

        deleted = await async_client.delete(
            f"/api/workers/{deleted_worker_id}", headers=admin_headers
        )
        assert deleted.status_code == 204, deleted.text
        deleted_doc = await test_db.Workers.find_one({"_id": ObjectId(deleted_worker_id)})
        assert "pin_hash" not in deleted_doc
        assert "pin_updated_at" not in deleted_doc
        assert await test_db.KioskSessions.count_documents({"worker_id": deleted_worker_id}) == 0

        await anonymize_worker_data(
            anonymized_worker_id,
            AnonymizeRequest(reason="Solicitud de anonimización"),
            _=None,
        )
        anonymized_doc = await test_db.Workers.find_one({"_id": ObjectId(anonymized_worker_id)})
        assert "pin_hash" not in anonymized_doc
        assert "pin_updated_at" not in anonymized_doc
        assert await test_db.KioskSessions.count_documents({"worker_id": anonymized_worker_id}) == 0

        attempt = await test_db.KioskPinAttempts.find_one({"device_id": device_id})
        assert attempt is not None
        assert "worker_id" not in attempt
        assert set(attempt) == {"_id", "device_id", "created_at", "success"}
        ttl_index = (await test_db.KioskPinAttempts.index_information())[
            "kiosk_pin_attempts_ttl"
        ]
        assert ttl_index["key"] == [("created_at", 1)]
        assert ttl_index["expireAfterSeconds"] == 30 * 24 * 60 * 60
    finally:
        await _cleanup_kiosk_worker(
            test_db,
            deleted_worker_id,
            company_id,
            [device_id] if device_id else (),
        )
        if anonymized_worker_id:
            await test_db.KioskSessions.delete_many({"worker_id": anonymized_worker_id})
            await test_db.Workers.delete_one({"_id": ObjectId(anonymized_worker_id)})


@pytest.mark.asyncio
async def test_revoked_or_deleted_device_cannot_regenerate_code_and_dates_are_utc_aware(
    async_client: AsyncClient, admin_headers: Dict[str, str], test_db
):
    company_id = device_id = None
    try:
        company = await async_client.post(
            "/api/companies/",
            json={"name": f"Kiosk revoked {secrets.token_hex(4)}"},
            headers=admin_headers,
        )
        assert company.status_code == 201, company.text
        company_id = company.json()["id"]
        device_id, _, _ = await _create_and_activate_device(
            async_client, admin_headers, company_id, "Revoked regen"
        )
        listed = await async_client.get("/api/kiosk-devices", headers=admin_headers)
        mine = next(d for d in listed.json() if d["id"] == device_id)
        for field in ("created_at", "activated_at"):
            assert mine[field].endswith(("Z", "+00:00")), mine[field]

        revoke = await async_client.post(f"/api/kiosk-devices/{device_id}/revoke", headers=admin_headers)
        assert revoke.status_code == 200, revoke.text
        regen = await async_client.post(
            f"/api/kiosk-devices/{device_id}/activation-code", headers=admin_headers
        )
        assert regen.status_code == 400, regen.text
        assert regen.json()["detail"]["error_code"] == "kiosk.device_revoked_cannot_regenerate"
        stored = await test_db.KioskDevices.find_one({"_id": ObjectId(device_id)})
        assert stored["status"] == "revoked"

        await test_db.KioskDevices.update_one(
            {"_id": ObjectId(device_id)}, {"$set": {"deleted_at": datetime.now(timezone.utc)}}
        )
        deleted = await async_client.post(
            f"/api/kiosk-devices/{device_id}/activation-code", headers=admin_headers
        )
        assert deleted.status_code == 404
        assert deleted.json()["detail"]["error_code"] == "kiosk.device_not_found"
    finally:
        if device_id:
            await test_db.KioskSessions.delete_many({"device_id": device_id})
            await test_db.KioskDevices.delete_one({"_id": ObjectId(device_id)})
        if company_id:
            await test_db.Companies.delete_one({"_id": ObjectId(company_id)})
        await test_db.APIUsers.delete_one({"email": "admin@test.com"})
