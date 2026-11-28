"""Helpers to create admins and sign them in through the real endpoints."""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx
import pyotp
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole, AdminUser
from app.auth import totp as totp_mod
from app.core.security import encrypt_field, hash_password

PASSWORD = "a-long-test-password"


@dataclass
class SignedIn:
    admin_id: str
    access_token: str
    secret: str

    @property
    def headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.access_token}", "X-Requested-With": "test"}


async def make_admin(
    session: AsyncSession,
    email: str = "ops@example.com",
    role: AdminRole = AdminRole.ops,
    *,
    enrolled: bool = True,
    password: str = PASSWORD,
) -> tuple[AdminUser, str]:
    secret = totp_mod.new_secret()
    admin = AdminUser(
        email=email,
        name=email.split("@")[0].title(),
        role=role,
        password_hash=hash_password(password),
        totp_secret_enc=encrypt_field(secret),
    )
    if enrolled:
        from datetime import UTC, datetime

        admin.totp_enabled_at = datetime.now(UTC)
    session.add(admin)
    await session.commit()
    return admin, secret


def code_for(secret: str, offset_steps: int = 0) -> str:
    return pyotp.TOTP(secret).at(time.time() + offset_steps * totp_mod.STEP_SECONDS)


async def sign_in(client: httpx.AsyncClient, email: str, secret: str, password: str = PASSWORD) -> SignedIn:
    r = await client.post("/v1/admin/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    challenge = r.json()["challenge_token"]
    r = await client.post("/v1/admin/auth/totp", json={"challenge_token": challenge, "code": code_for(secret)})
    assert r.status_code == 200, r.text
    body = r.json()
    return SignedIn(admin_id=body["admin"]["id"], access_token=body["access_token"], secret=secret)
