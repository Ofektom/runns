"""Admin sign-in: password, then TOTP (enrolling on first sign-in), then tokens."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin import audit
from app.admin.models import AdminUser
from app.auth import totp
from app.auth.schemas import AdminOut
from app.core.config import Settings
from app.core.errors import ProblemError
from app.core.logging import mask_email
from app.core.security import (
    DUMMY_PASSWORD_HASH,
    decode_token,
    decrypt_field,
    encode_token,
    encrypt_field,
    hash_password,
    password_needs_rehash,
    verify_password,
)

INVALID_LOGIN = "Invalid email or password."


@dataclass(frozen=True)
class RequestMeta:
    ip: str | None
    user_agent: str | None


@dataclass(frozen=True)
class IssuedTokens:
    access_token: str
    refresh_token: str
    admin: AdminUser


def to_out(admin: AdminUser) -> AdminOut:
    return AdminOut(
        id=admin.id,
        email=admin.email,
        name=admin.name,
        role=admin.role,
        is_active=admin.is_active,
        totp_enabled=admin.totp_enabled_at is not None,
        last_login_at=admin.last_login_at,
    )


def _now() -> datetime:
    return datetime.now(UTC)


async def get_by_email(session: AsyncSession, email: str) -> AdminUser | None:
    result = await session.execute(select(AdminUser).where(func.lower(AdminUser.email) == email.lower()))
    return result.scalar_one_or_none()


async def _lock_row(session: AsyncSession, admin_id: uuid.UUID) -> AdminUser | None:
    result = await session.execute(
        select(AdminUser).where(AdminUser.id == admin_id).with_for_update().execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def _register_failure(
    session: AsyncSession, admin: AdminUser, settings: Settings, meta: RequestMeta, action: str
) -> None:
    admin.failed_logins += 1
    after: dict[str, object] = {"failed_logins": admin.failed_logins}
    if admin.failed_logins >= settings.login_max_failures:
        admin.locked_until = _now() + timedelta(seconds=settings.login_lockout_seconds)
        admin.failed_logins = 0
        after = {"locked_until": admin.locked_until.isoformat()}
    audit.record(
        session,
        action,
        actor_admin_id=admin.id,
        entity_type="admin_user",
        entity_id=admin.id,
        after=after,
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()


def _check_locked(admin: AdminUser) -> None:
    if admin.locked_until is not None and admin.locked_until > _now():
        raise ProblemError(429, "Too many attempts", "Too many failed attempts. Try again later.")


async def login(
    session: AsyncSession, email: str, password: str, settings: Settings, meta: RequestMeta
) -> tuple[str, Literal["totp", "enrol"], str | None]:
    """Check the password. Returns (challenge_token, next_step, otpauth_uri)."""
    admin = await get_by_email(session, email)
    if admin is None or not admin.is_active:
        verify_password(DUMMY_PASSWORD_HASH, password)  # same work as a real check
        audit.record(
            session,
            "admin.login_failed",
            actor_label="anonymous",
            entity_type="admin_user",
            after={"email": mask_email(email), "reason": "unknown_or_inactive"},
            ip=meta.ip,
            user_agent=meta.user_agent,
        )
        await session.commit()
        raise ProblemError(401, "Unauthorized", INVALID_LOGIN)

    admin = await _lock_row(session, admin.id)
    assert admin is not None
    _check_locked(admin)

    if not verify_password(admin.password_hash, password):
        await _register_failure(session, admin, settings, meta, "admin.login_failed")
        raise ProblemError(401, "Unauthorized", INVALID_LOGIN)

    admin.failed_logins = 0
    if password_needs_rehash(admin.password_hash):
        admin.password_hash = hash_password(password)

    otpauth_uri: str | None = None
    next_step: Literal["totp", "enrol"]
    if admin.totp_enabled_at is None:
        if admin.totp_secret_enc is None:
            admin.totp_secret_enc = encrypt_field(totp.new_secret(), settings)
        otpauth_uri = totp.provisioning_uri(decrypt_field(admin.totp_secret_enc, settings), admin.email)
        next_step = "enrol"
    else:
        next_step = "totp"

    await session.commit()
    challenge = encode_token(
        "challenge", str(admin.id), settings.challenge_token_ttl_seconds, settings, sv=admin.session_version
    )
    return challenge, next_step, otpauth_uri


def _issue(admin: AdminUser, settings: Settings) -> IssuedTokens:
    access = encode_token(
        "access",
        str(admin.id),
        settings.access_token_ttl_seconds,
        settings,
        role=admin.role.value,
        sv=admin.session_version,
    )
    refresh = encode_token(
        "refresh", str(admin.id), settings.refresh_token_ttl_seconds, settings, sv=admin.session_version
    )
    return IssuedTokens(access, refresh, admin)


def _subject(token: str, purpose: str, settings: Settings) -> tuple[uuid.UUID, int]:
    try:
        payload = decode_token(token, purpose, settings)  # type: ignore[arg-type]
        return uuid.UUID(payload["sub"]), int(payload.get("sv", 0))
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise ProblemError(401, "Unauthorized", "Your session has expired. Sign in again.") from exc


async def verify_totp(
    session: AsyncSession, challenge_token: str, code: str, settings: Settings, meta: RequestMeta
) -> IssuedTokens:
    admin_id, sv = _subject(challenge_token, "challenge", settings)
    admin = await _lock_row(session, admin_id)
    if admin is None or not admin.is_active or admin.session_version != sv or admin.totp_secret_enc is None:
        raise ProblemError(401, "Unauthorized", "Your session has expired. Sign in again.")
    _check_locked(admin)

    step = totp.verify(decrypt_field(admin.totp_secret_enc, settings), code, admin.totp_last_step)
    if step is None:
        await _register_failure(session, admin, settings, meta, "admin.totp_failed")
        raise ProblemError(401, "Unauthorized", "That code is not valid. Check your authenticator app.")

    admin.totp_last_step = step
    admin.failed_logins = 0
    admin.last_login_at = _now()
    if admin.totp_enabled_at is None:
        admin.totp_enabled_at = _now()
        audit.record(
            session,
            "admin.totp_enrolled",
            actor_admin_id=admin.id,
            entity_type="admin_user",
            entity_id=admin.id,
            ip=meta.ip,
            user_agent=meta.user_agent,
        )
    audit.record(
        session,
        "admin.login",
        actor_admin_id=admin.id,
        entity_type="admin_user",
        entity_id=admin.id,
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return _issue(admin, settings)


async def refresh(session: AsyncSession, refresh_token: str, settings: Settings) -> IssuedTokens:
    admin_id, sv = _subject(refresh_token, "refresh", settings)
    admin = await session.get(AdminUser, admin_id)
    if admin is None or not admin.is_active or admin.session_version != sv or admin.totp_enabled_at is None:
        raise ProblemError(401, "Unauthorized", "Your session has expired. Sign in again.")
    return _issue(admin, settings)


async def authenticate_access(session: AsyncSession, access_token: str, settings: Settings) -> AdminUser:
    admin_id, sv = _subject(access_token, "access", settings)
    admin = await session.get(AdminUser, admin_id)
    if admin is None or not admin.is_active or admin.session_version != sv:
        raise ProblemError(401, "Unauthorized", "Your session has expired. Sign in again.")
    return admin


async def logout(session: AsyncSession, admin: AdminUser, meta: RequestMeta) -> None:
    admin.session_version += 1
    audit.record(
        session,
        "admin.logout",
        actor_admin_id=admin.id,
        entity_type="admin_user",
        entity_id=admin.id,
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
