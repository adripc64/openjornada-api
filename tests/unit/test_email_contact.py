# OpenJornada - Sistema de Registro de Jornada Laboral
# Copyright (C) 2024 HappyAndroids (https://happyandroids.com)
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU Affero General Public License for more details.

"""Support addresses in notification emails, without MongoDB or SMTP."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from bson import ObjectId

from api import manage_api_users
from api.database import resolve_contact_email
from api.models.change_requests import ChangeRequestStatus, ChangeRequestUpdate
from api.models.settings import DEFAULT_CONTACT_EMAIL
from api.models.workers import WorkerBulkImportRequest, WorkerImportRow
from api.routers import change_requests, shift_plans, workers
from api.routers.settings import _build_settings_response

CONTACT = "help@example.com"


@pytest.fixture
def database(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Keep the SMTP sender distinct from the support mailbox."""
    monkeypatch.setenv("SMTP_FROM_EMAIL", "noreply@example.com")
    db = MagicMock()
    db.Settings.find_one = AsyncMock(return_value={"contact_email": CONTACT})
    return db


@pytest.mark.parametrize("create", [True, False])
async def test_admin_welcome(
    database: MagicMock, monkeypatch: pytest.MonkeyPatch, create: bool
) -> None:
    """Both CLI commands must pass the saved contact to the template."""
    monkeypatch.setenv("ADMIN_URL", "https://admin.example.com")
    email = "admin@example.com"
    user = {"_id": ObjectId(), "username": "admin", "role": "admin"}
    database.APIUsers.find_one = AsyncMock(
        return_value=None if create else user
    )
    database.APIUsers.insert_one = AsyncMock()
    database.APIUsers.update_one = AsyncMock()
    args = ["welcome", email]
    if create:
        args = ["create", "admin", email, "admin", "-p", "example", "-w"]
    with (
        patch("sys.argv", ["manage_api_users", *args]),
        patch.object(manage_api_users, "db", database),
        patch.object(manage_api_users, "client"),
        patch.object(manage_api_users, "get_password_hash"),
        patch.object(
            manage_api_users.EmailService, "send_admin_welcome_email"
        ) as send,
    ):
        await manage_api_users.main()
    send.assert_awaited_once()
    assert send.await_args.kwargs["contact_email"] == CONTACT


async def test_roster_reads_contact_once_per_publication(
    database: MagicMock,
) -> None:
    """All recipients share one settings lookup for the published roster."""
    database.PlannedShifts.find.return_value.sort.return_value.to_list = (
        AsyncMock(return_value=[])
    )
    with (
        patch.object(shift_plans, "db", database),
        patch.object(
            shift_plans,
            "ensure_shift_planning_module_enabled",
            return_value={},
        ),
        patch.object(shift_plans, "resolve_company_locale", return_value="es"),
        patch.object(
            shift_plans.shift_planning,
            "find_worker",
            side_effect=[
                {"email": "a@example.com"},
                {"email": "b@example.com"},
            ],
        ),
        patch.object(
            shift_plans.EmailService, "send_shift_plan_published_email"
        ) as send,
    ):
        await shift_plans._send_publication_emails(
            "company", ["a", "b"], "2026-01-01", "2026-01-07"
        )
    assert [c.kwargs["contact_email"] for c in send.await_args_list] == [
        CONTACT,
        CONTACT,
    ]
    database.Settings.find_one.assert_awaited_once()


async def test_change_request_decision(database: MagicMock) -> None:
    """A rejected time correction directs the worker to local support."""
    database.ChangeRequests.find_one_and_update = AsyncMock(
        return_value={
            "worker_id": str(ObjectId()),
            "time_record_id": str(ObjectId()),
        }
    )
    database.TimeRecords.find_one = AsyncMock(return_value={"type": "entry"})
    database.Workers.find_one = AsyncMock(
        return_value={"email": "a@example.com"}
    )
    database.ChangeRequests.find_one = AsyncMock()
    with (
        patch.object(change_requests, "db", database),
        patch.object(
            change_requests, "resolve_company_locale", return_value="es"
        ),
        patch.object(
            change_requests, "prepare_change_request_response", return_value={}
        ),
        patch.object(change_requests, "ChangeRequestResponse"),
        patch.object(
            change_requests.EmailService, "send_change_request_rejected_email"
        ) as send,
    ):
        await change_requests.update_change_request(
            str(ObjectId()),
            ChangeRequestUpdate(status=ChangeRequestStatus.REJECTED),
            current_user=SimpleNamespace(
                id="admin", email="admin@example.com"
            ),
        )
    send.assert_awaited_once()
    assert send.await_args.kwargs["contact_email"] == CONTACT


@pytest.mark.parametrize("settings", [None, {}, {"contact_email": ""}])
async def test_missing_contact_uses_settings_default(
    database: MagicMock, settings: dict | None
) -> None:
    """New installations and incomplete settings use the same default."""
    database.Settings.find_one.return_value = settings
    assert await resolve_contact_email(database) == DEFAULT_CONTACT_EMAIL


@pytest.mark.parametrize(
    "fields,expected",
    [
        ({"sms_reminder_templates": {}}, DEFAULT_CONTACT_EMAIL),
        ({"contact_email": ""}, DEFAULT_CONTACT_EMAIL),
        ({"contact_email": CONTACT}, CONTACT),
    ],
)
def test_settings_response_contact(fields: dict, expected: str) -> None:
    response = _build_settings_response({"_id": ObjectId(), **fields})
    assert response.contact_email == expected


@pytest.mark.parametrize(
    "dry_run,welcome", [(False, True), (True, True), (False, False)]
)
async def test_bulk_import_contact_lookup(
    database: MagicMock, dry_run: bool, welcome: bool
) -> None:
    request = WorkerBulkImportRequest(
        rows=[
            WorkerImportRow(
                first_name="Test",
                last_name="Worker",
                email=f"worker{i}@example.com",
                id_number=str(i),
                company_names=["Example"],
            )
            for i in range(2)
        ],
        dry_run=dry_run,
        send_welcome_email=welcome,
    )
    database.Workers.find_one = AsyncMock(return_value=None)
    database.Workers.insert_one = AsyncMock(
        return_value=SimpleNamespace(inserted_id=ObjectId())
    )
    database.Workers.update_one = AsyncMock()
    with (
        patch.object(workers, "db", database),
        patch.object(
            workers, "_build_company_name_cache", return_value={"example": ["1"]}
        ),
        patch.object(workers, "get_password_hash", return_value="hash"),
        patch.object(workers, "resolve_company_locale", return_value="es"),
        patch.object(workers.email_service, "send_welcome_email") as send,
    ):
        result = await workers.bulk_import_workers(
            request, current_user=SimpleNamespace(username="admin")
        )
    assert result.created == 2
    if welcome and not dry_run:
        database.Settings.find_one.assert_awaited_once()
        assert [c.kwargs["contact_email"] for c in send.await_args_list] == [
            CONTACT,
            CONTACT,
        ]
    else:
        database.Settings.find_one.assert_not_awaited()
        send.assert_not_awaited()
