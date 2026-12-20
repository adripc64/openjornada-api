from fastapi import APIRouter, Depends, HTTPException

from ..models.backups import DEFAULT_S3_PREFIX
from ..models.settings import (
    S3PrefixUpdate,
    DEFAULT_CONTACT_EMAIL,
    SettingsResponse,
    SettingsUpdate,
    BackupConfigResponse,
    BackupConfigInput,
    BackupSchedule,
)
from ..models.sms import SmsProviderConfigInput, SmsProviderConfigResponse
from ..models.auth import APIUser
from ..database import db
from ..auth.permissions import PermissionChecker
from ..utils.encryption import credential_encryption
from ..services.scheduler_service import scheduler_service

router = APIRouter()


def _build_backup_config_response(backup_config: dict | None) -> BackupConfigResponse | None:
    """Build backup config response from stored config (hides credentials)."""
    if not backup_config:
        return None

    response = BackupConfigResponse(
        enabled=backup_config.get("enabled", False),
        schedule=BackupSchedule(**backup_config["schedule"]) if backup_config.get("schedule") else None,
        retention_days=backup_config.get("retention_days", 730),
        storage_type=backup_config.get("storage_type", "local")
    )

    # S3 info
    s3_config = backup_config.get("s3_config")
    if s3_config:
        response.s3_configured = True
        response.s3_endpoint = s3_config.get("endpoint_url")
        response.s3_bucket = s3_config.get("bucket_name")
        response.s3_prefix = s3_config.get("prefix", DEFAULT_S3_PREFIX)

    # SFTP info
    sftp_config = backup_config.get("sftp_config")
    if sftp_config:
        response.sftp_configured = True
        response.sftp_host = sftp_config.get("host")
        response.sftp_path = sftp_config.get("remote_path")

    # Local info
    local_config = backup_config.get("local_config")
    if local_config:
        response.local_configured = True
        response.local_path = local_config.get("path")

    return response


def _build_sms_provider_config_response(sms_config: dict | None) -> SmsProviderConfigResponse | None:
    """Build SMS provider config response from stored config (hides credentials)."""
    if not sms_config:
        return None
    return SmsProviderConfigResponse(
        provider=sms_config.get("provider", "labsmobile"),
        sender_id=sms_config.get("sender_id", "OpenJornada"),
        enabled=sms_config.get("enabled", False),
        configured=bool(sms_config.get("api_token_encrypted"))
    )


def _build_settings_response(settings: dict) -> SettingsResponse:
    """Build settings response from database document."""
    backup_config_response = _build_backup_config_response(settings.get("backup_config"))
    sms_provider_response = _build_sms_provider_config_response(settings.get("sms_provider_config"))

    return SettingsResponse(
        id=str(settings["_id"]),
        contact_email=settings.get("contact_email") or DEFAULT_CONTACT_EMAIL,
        backup_config=backup_config_response,
        sms_provider_config=sms_provider_response
    )


@router.get("/settings/", response_model=SettingsResponse)
async def get_settings(current_user: APIUser = Depends(PermissionChecker("view_settings"))):
    """
    Get application settings. Creates default settings if they don't exist.
    Admin only.
    """
    # Find settings document
    settings = await db.Settings.find_one()

    # If no settings exist, create default
    if not settings:
        default_settings = {"contact_email": DEFAULT_CONTACT_EMAIL}
        result = await db.Settings.insert_one(default_settings)
        settings = await db.Settings.find_one({"_id": result.inserted_id})

    return _build_settings_response(settings)


@router.patch("/settings/", response_model=SettingsResponse)
async def update_settings(
    settings_update: SettingsUpdate,
    current_user: APIUser = Depends(PermissionChecker("update_settings"))
):
    """
    Update application settings (partial update).
    Admin only.
    """
    # Get current settings (create if not exists)
    settings = await db.Settings.find_one()

    if not settings:
        # Create default settings first
        default_settings = {"contact_email": DEFAULT_CONTACT_EMAIL}
        result = await db.Settings.insert_one(default_settings)
        settings = await db.Settings.find_one({"_id": result.inserted_id})

    # Prepare update data
    update_data = {}

    # Handle contact_email
    if settings_update.contact_email is not None:
        update_data["contact_email"] = settings_update.contact_email

    # Handle backup_config
    if settings_update.backup_config is not None:
        backup_input = settings_update.backup_config
        backup_stored = _process_backup_config(backup_input, settings.get("backup_config"))
        update_data["backup_config"] = backup_stored

    # Handle sms_provider_config
    if settings_update.sms_provider_config is not None:
        sms_stored = _process_sms_provider_config(settings_update.sms_provider_config, settings.get("sms_provider_config"))
        update_data["sms_provider_config"] = sms_stored

    if not update_data:
        # No fields to update
        return _build_settings_response(settings)

    # Update settings
    await db.Settings.update_one(
        {"_id": settings["_id"]},
        {"$set": update_data}
    )

    # Reload scheduler if backup config changed
    if "backup_config" in update_data:
        await scheduler_service.reload_schedule()

    # Reload SMS service if provider config changed
    if "sms_provider_config" in update_data:
        from ..services.sms_service import sms_service
        await sms_service.reload()

    # Return updated settings
    updated_settings = await db.Settings.find_one({"_id": settings["_id"]})
    return _build_settings_response(updated_settings)


def _process_backup_config(backup_input: BackupConfigInput, existing_config: dict | None) -> dict:
    """
    Process backup config input and encrypt credentials.
    Preserves existing encrypted credentials if not provided in input.
    """
    stored = {
        "enabled": backup_input.enabled,
        "retention_days": backup_input.retention_days,
        "storage_type": backup_input.storage_type
    }

    # Schedule
    if backup_input.schedule:
        stored["schedule"] = backup_input.schedule.model_dump()

    # S3 config
    existing_s3 = (existing_config or {}).get("s3_config") or {}
    s3_input = backup_input.s3_config
    if isinstance(s3_input, S3PrefixUpdate):
        if not existing_s3:
            raise HTTPException(status_code=400, detail="Faltan campos requeridos para S3")
        stored["s3_config"] = {**existing_s3, "prefix": s3_input.prefix}
    elif s3_input:
        stored["s3_config"] = {
            "endpoint_url": s3_input.endpoint_url,
            "bucket_name": s3_input.bucket_name,
            "prefix": s3_input.prefix or existing_s3.get("prefix", DEFAULT_S3_PREFIX),
            "access_key_id_encrypted": credential_encryption.encrypt(s3_input.access_key_id),
            "secret_access_key_encrypted": credential_encryption.encrypt(s3_input.secret_access_key),
            "region": s3_input.region
        }
    elif existing_s3:
        stored["s3_config"] = existing_s3

    # SFTP config
    if backup_input.sftp_config:
        sftp_input = backup_input.sftp_config
        stored["sftp_config"] = {
            "host": sftp_input.host,
            "port": sftp_input.port,
            "username": sftp_input.username,
            "password_encrypted": credential_encryption.encrypt(sftp_input.password),
            "remote_path": sftp_input.remote_path
        }
    elif existing_config and existing_config.get("sftp_config"):
        # Preserve existing SFTP config
        stored["sftp_config"] = existing_config["sftp_config"]

    # Local config
    if backup_input.local_config:
        stored["local_config"] = backup_input.local_config.model_dump()
    elif existing_config and existing_config.get("local_config"):
        # Preserve existing local config
        stored["local_config"] = existing_config["local_config"]
    else:
        # Default local config
        stored["local_config"] = {"path": "/app/backups"}

    return stored


def _process_sms_provider_config(sms_input: SmsProviderConfigInput, existing_config: dict | None = None) -> dict:
    """
    Process SMS provider config input and encrypt the API token.
    Preserves existing encrypted credentials if api_token is not provided.
    """
    result = {
        "provider": sms_input.provider,
        "sender_id": sms_input.sender_id,
        "enabled": sms_input.enabled
    }
    if sms_input.api_token:
        result["api_token_encrypted"] = credential_encryption.encrypt(sms_input.api_token)
    elif existing_config and existing_config.get("api_token_encrypted"):
        result["api_token_encrypted"] = existing_config["api_token_encrypted"]
    return result
