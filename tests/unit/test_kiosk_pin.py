from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from pymongo.errors import DuplicateKeyError

from api.models.kiosk import KioskDeviceResponse
from api.models.workers import WorkerResponse
from api.services import pin_service


def test_generate_pin_discards_trivial_sequences(monkeypatch):
    choices = iter("111111246810")
    monkeypatch.setattr(pin_service.secrets, "choice", lambda _alphabet: next(choices))

    assert pin_service.generate_pin() == "246810"


@pytest.mark.asyncio
async def test_assign_pin_retries_unique_index_collision_and_persists_only_hash(monkeypatch):
    worker = {"_id": "worker-id"}
    update_one = AsyncMock(side_effect=[
        DuplicateKeyError("collision"),
        SimpleNamespace(matched_count=1),
    ])
    monkeypatch.setattr(pin_service, "db", SimpleNamespace(Workers=SimpleNamespace(update_one=update_one)))
    monkeypatch.setattr(pin_service, "generate_pin", lambda: "246810")

    pin, updated_at = await pin_service.assign_pin(worker)

    assert pin == "246810"
    assert updated_at is not None
    update_one.assert_awaited()
    persisted = update_one.await_args_list[-1].args[1]["$set"]
    assert persisted["pin_hash"] == pin_service.hash_pin(pin)
    assert pin not in persisted.values()


def test_worker_response_exposes_pin_presence_but_not_hash():
    response = WorkerResponse(
        id="worker-id",
        first_name="Ada",
        last_name="Lovelace",
        email="ada@example.com",
        phone_number="123",
        id_number="ID-1",
        pin_hash="secret-hash",
        pin_updated_at=None,
        has_pin=True,
    )

    assert response.has_pin is True
    assert "pin_hash" not in response.model_dump()


def test_kiosk_device_response_has_no_device_or_activation_secret_fields():
    fields = KioskDeviceResponse.model_fields
    assert "activation_code_hash" not in fields
    assert "device_token_hash" not in fields
