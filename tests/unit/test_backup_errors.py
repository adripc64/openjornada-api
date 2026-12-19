"""Regression tests for MongoDB credentials in backup errors."""
from datetime import datetime, timezone
from subprocess import CompletedProcess
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from api.routers.backups import _backup_to_response, trigger_backup
from api.services import backup_service as service


ERROR = "failed to connect to mongodb://alice:p%40ss@db:27017: AuthenticationFailed"
SAFE = "failed to connect to mongodb://***:***@db:27017: AuthenticationFailed"


@pytest.mark.parametrize(
    "message, expected",
    [
        (None, None),
        ("disk full", "disk full"),
        (ERROR, SAFE),
        (SAFE, SAFE),
        (
            "mongodb+srv://bob:secret@cluster.example/db?tls=true",
            "mongodb+srv://***:***@cluster.example",
        ),
        ("mongodb://bob:secret@db1,db2:27017", "mongodb://***:***@db1,db2:27017"),
        ("mongodb://bob:secret@ bad host", "[redacted MongoDB URI] bad host"),
        ("mongodb://bob smith:secret@db", "[redacted MongoDB URI]"),
        ("mongodb://bob:top secret@db", "[redacted MongoDB URI]"),
        ("mongodb://bob:secret@[::1]:27017", "mongodb://***:***@[::1]:27017"),
        ("mongodb://bob:secret@db:bad", "[redacted MongoDB URI]"),
        ("mongodb://bob:secret@bad@host", "[redacted MongoDB URI]"),
        ("mongodb://bob:secret", "[redacted MongoDB URI]"),
        (f"{ERROR}\n{ERROR}", f"{SAFE}\n{SAFE}"),
    ],
)
def test_redact_mongo_credentials(message, expected):
    assert service.redact_mongo_credentials(message) == expected


@pytest.fixture
def failed_tool(monkeypatch):
    result = CompletedProcess([], 1, stderr=ERROR)
    monkeypatch.setattr(service.subprocess, "run", MagicMock(return_value=result))


@pytest.mark.asyncio
async def test_failed_backup_redacts_storage_logs_and_response(
    failed_tool, monkeypatch, tmp_path, caplog
):
    db = MagicMock()
    db.Settings.find_one = AsyncMock(
        return_value={"backup_config": {"storage_type": "local"}}
    )
    db.Backups.insert_one = AsyncMock()
    db.Backups.update_one = AsyncMock()
    monkeypatch.setattr(service, "db", db)
    monkeypatch.setattr(service.tempfile, "mkdtemp", lambda: str(tmp_path))

    with pytest.raises(HTTPException) as exc:
        await trigger_backup()

    update = db.Backups.update_one.await_args.args[1]["$set"]
    for message in (update["error_message"], caplog.text, exc.value.detail):
        assert SAFE in message
        assert "alice" not in message and "p%40ss" not in message


def test_restore_redacts_stderr(failed_tool, tmp_path):
    with pytest.raises(RuntimeError) as exc:
        service.backup_service._run_mongorestore(tmp_path / "backup.gz")
    assert str(exc.value) == f"mongorestore failed: {SAFE}"


def test_historical_error_redacted_on_read():
    record = dict(
        _id="123",
        filename="backup.gz",
        storage_path="backup.gz",
        storage_type="local",
        size_bytes=0,
        size_human="0 B",
        created_at=datetime.now(timezone.utc),
        status="failed",
        trigger="manual",
        error_message=ERROR,
    )
    assert _backup_to_response(record).error_message == SAFE
    assert record["error_message"] == ERROR
