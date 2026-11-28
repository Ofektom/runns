from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.admin.models import AdminRole


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class LoginResponse(BaseModel):
    challenge_token: str
    next: Literal["totp", "enrol"]
    otpauth_uri: str | None = None


class TotpRequest(BaseModel):
    challenge_token: str
    code: str = Field(min_length=6, max_length=8)


class AdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str
    role: AdminRole
    is_active: bool
    totp_enabled: bool
    last_login_at: datetime | None


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"  # noqa: S105
    expires_in: int
    admin: AdminOut
