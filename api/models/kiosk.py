from datetime import datetime, timezone
from typing import Annotated, Optional, Literal

from pydantic import AwareDatetime, BaseModel, BeforeValidator, Field


def _as_utc(dt):
    # MongoDB devuelve datetimes naive que se asumen UTC.
    if isinstance(dt, datetime) and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


UtcDatetime = Annotated[AwareDatetime, BeforeValidator(_as_utc)]


class KioskDeviceCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    company_id: str


class KioskDeviceResponse(BaseModel):
    id: str
    name: str
    company_id: str
    company_name: Optional[str] = None
    status: Literal["pending_activation", "active", "revoked"]
    created_by: Optional[str] = None
    created_at: UtcDatetime
    activated_at: Optional[UtcDatetime] = None
    revoked_by: Optional[str] = None
    revoked_at: Optional[UtcDatetime] = None
    last_seen_at: Optional[UtcDatetime] = None


class KioskDeviceCreatedResponse(KioskDeviceResponse):
    activation_code: str
    activation_expires_at: UtcDatetime


class KioskActivationCodeResponse(BaseModel):
    activation_code: str
    activation_expires_at: UtcDatetime


class KioskActivateRequest(BaseModel):
    activation_code: str = Field(min_length=8, max_length=8)


class KioskActivateResponse(BaseModel):
    device_token: str
    device_name: str
    company_id: str
    company_name: str


class KioskMeResponse(BaseModel):
    device_name: str
    company_id: str
    company_name: str
    status: str


class KioskLoginRequest(BaseModel):
    pin: str = Field(max_length=32)


class KioskLoginResponse(BaseModel):
    session_token: str
    worker_id: str
    worker_display_name: str
    company: dict


class WorkerPinRequest(BaseModel):
    send_email: bool = False


class WorkerPinResponse(BaseModel):
    pin: str
    has_pin: bool = True
    pin_updated_at: UtcDatetime


class WorkerPinRegenerateRequest(BaseModel):
    email: Optional[str] = None
    password: Optional[str] = None
