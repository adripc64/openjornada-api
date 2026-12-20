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
"""S3 prefixes apply to new backups only."""

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest
from bson import ObjectId
from fastapi import HTTPException
from pydantic import ValidationError

from api.models.backups import TestConnectionRequest as ConnectionRequest
from api.models.settings import BackupConfigInput
from api.routers import backups, settings
from api.services import backup_service as service

S3 = dict(
    endpoint_url="https://s3.example.com",
    bucket_name="shared",
    access_key_id="key",
    secret_access_key="secret",
    region="eu-west-1",
)


def save(config, existing=None):
    request = BackupConfigInput(storage_type="s3", s3_config=config)
    return settings._process_backup_config(request, existing)


def test_update_prefix_without_replacing_credentials():
    original = save(S3)
    original["s3_config"].pop("prefix", None)  # Legacy settings
    response = settings._build_backup_config_response(original)
    assert response.s3_prefix == "backups"

    updated = save({"prefix": "/apps/jornada/"}, original)
    assert updated["s3_config"] == {
        **original["s3_config"],
        "prefix": "apps/jornada",
    }
    assert settings._build_backup_config_response(updated).s3_prefix == (
        "apps/jornada"
    )
    # Older clients omit the prefix when rotating credentials.
    assert save(S3, updated)["s3_config"]["prefix"] == "apps/jornada"
    assert save({"prefix": ""}, updated)["s3_config"]["prefix"] == "backups"


def test_prefix_only_requires_existing_credentials():
    with pytest.raises(HTTPException) as exc:
        save({"prefix": "app"})
    assert exc.value.status_code == 400
    with pytest.raises(ValidationError):
        save({"prefix": "app", "access_key_id": "incomplete"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "backend, config, base",
    [
        ("s3", {}, "backups/"),
        ("s3", {"prefix": "apps/jornada"}, "apps/jornada/"),
        ("sftp", {}, "backups/"),
        ("local", {}, ""),
    ],
)
async def test_new_backup_key(monkeypatch, tmp_path, backend, config, base):
    db = MagicMock()
    db.Settings.find_one = AsyncMock(
        return_value={
            "backup_config": {"storage_type": backend, "s3_config": config}
        }
    )
    db.Backups.insert_one = AsyncMock()
    db.Backups.update_one = AsyncMock()
    db.Backups.find_one = AsyncMock()
    monkeypatch.setattr(service, "db", db)
    storage = AsyncMock()
    manager = service.BackupService()

    def dump(filename):
        path = tmp_path / filename
        path.write_bytes(b"backup")
        return path, {}

    monkeypatch.setattr(manager, "_run_mongodump", dump)
    monkeypatch.setattr(manager, "_get_storage_backend", lambda _: storage)
    await manager.create_backup()
    record = db.Backups.insert_one.await_args.args[0]
    key = f"{base}{record['created_at']:%Y/%m}/{record['filename']}"
    assert record["storage_path"] == key
    storage.upload.assert_awaited_once_with(tmp_path / record["filename"], key)


@pytest.mark.asyncio
async def test_connection_lists_only_configured_prefix(monkeypatch):
    client = MagicMock()
    monkeypatch.setattr(
        service.S3StoragePlain, "_get_client", lambda _: client
    )
    request = ConnectionRequest(
        storage_type="s3",
        s3_prefix="/apps/jornada/",
        **{f"s3_{k}": v for k, v in S3.items()},
    )
    assert (await backups.test_connection(request)).success
    client.list_objects_v2.assert_called_once_with(
        Bucket="shared", Prefix="apps/jornada/", MaxKeys=1
    )


@pytest.mark.asyncio
async def test_old_backup_uses_saved_key_after_prefix_change(monkeypatch):
    key = "backups/2026/01/old.gz"
    record = dict(filename="old.gz", storage_path=key, status="completed")
    db = MagicMock()
    db.Backups.find_one = AsyncMock(return_value=record)
    db.Backups.delete_one = AsyncMock()
    db.Settings.find_one = AsyncMock(
        return_value={"backup_config": save({**S3, "prefix": "new"})}
    )
    monkeypatch.setattr(service, "db", db)
    client = MagicMock()
    monkeypatch.setattr(service.S3Storage, "_get_client", lambda _: client)
    manager = service.BackupService()
    monkeypatch.setattr(
        manager, "create_backup", AsyncMock(return_value={"_id": 1})
    )
    monkeypatch.setattr(manager, "_run_mongorestore", lambda _: None)
    client.download_file.side_effect = lambda bucket, path, dest: (
        Path(dest).touch()
    )

    backup_id = str(ObjectId())
    await manager.get_download_url(backup_id)
    await manager.restore_backup(backup_id)
    await manager.delete_backup(backup_id)
    assert (
        client.generate_presigned_url.call_args.kwargs["Params"]["Key"] == key
    )
    assert client.download_file.call_args.args[:2] == ("shared", key)
    client.delete_object.assert_called_once_with(Bucket="shared", Key=key)
