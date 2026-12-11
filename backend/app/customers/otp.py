"""One-time SMS codes for web checkout and "Find my order".

6 digits from `secrets`, stored only as HMAC-SHA256 (bound to phone and purpose) with
OTP_HMAC_KEY; expiry `otp.ttl_seconds`; `otp.max_attempts` wrong tries, then a new code
is needed. One active code per phone and purpose: a new one replaces the old.
Limits: per phone per 15 minutes and per day, per IP per hour, and a resend wait
(`otp.resend_seconds`) the page shows as a countdown.

`verify()` returns a result instead of raising on a wrong code, so the caller commits
the attempt count either way.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.core.config import Settings
from app.core.logging import mask_tail
from app.customers import rate_limit
from app.customers.models import OtpChallenge
from app.customers.phones import InvalidPhone, to_e164
from app.customers.sms import OtpProvider, OtpPurpose, SmsSendError

log = structlog.get_logger(__name__)

_DEV_KEY = b"runns-dev-only-otp-key-not-for-production"

VerifyFailure = Literal["invalid_phone", "no_code", "expired", "too_many_attempts", "wrong_code"]


class OtpError(Exception):
    def __init__(self, code: str, message: str, retry_after_seconds: int | None = None) -> None:
        super().__init__(message)
        self.code = code  # invalid_phone | resend_too_soon | rate_limited | send_failed
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class OtpSent:
    phone_e164: str
    expires_at: datetime
    resend_after_seconds: int


@dataclass(frozen=True)
class OtpCheck:
    ok: bool
    phone_e164: str | None = None
    failure: VerifyFailure | None = None
    attempts_left: int | None = None


def otp_key(settings: Settings) -> bytes:
    if settings.otp_hmac_key is not None:
        return settings.otp_hmac_key.get_secret_value().encode()
    if settings.is_production_like:
        raise RuntimeError("OTP_HMAC_KEY is not set")
    return _DEV_KEY


def code_hmac(key: bytes, phone_e164: str, purpose: str, code: str) -> str:
    return hmac.new(key, f"{phone_e164}:{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


class OtpService:
    def __init__(
        self,
        session: AsyncSession,
        provider: OtpProvider,
        key: bytes,
        settings: SettingsView,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.session = session
        self.provider = provider
        self.key = key
        self.settings = settings
        self.now = clock or (lambda: datetime.now(UTC))

    async def _active(self, phone: str, purpose: str, *, lock: bool = False) -> OtpChallenge | None:
        stmt = (
            select(OtpChallenge)
            .where(OtpChallenge.phone_e164 == phone, OtpChallenge.purpose == purpose)
            .where(OtpChallenge.consumed_at.is_(None))
            .order_by(OtpChallenge.created_at.desc())
            .limit(1)
        )
        if lock:
            stmt = stmt.with_for_update()
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def send(self, raw_phone: str, purpose: OtpPurpose, ip: str | None) -> OtpSent:
        try:
            phone = to_e164(raw_phone)
        except InvalidPhone as exc:
            raise OtpError("invalid_phone", str(exc)) from None
        now = self.now()
        resend = self.settings.get_int("otp.resend_seconds")
        active = await self._active(phone, purpose)
        if active is not None:
            wait = int((active.created_at + timedelta(seconds=resend) - now).total_seconds())
            if wait > 0:
                raise OtpError("resend_too_soon", "wait before asking for another code", wait)

        checks = [
            (rate_limit.bucket_key(rate_limit.PHONE_CODE_BUCKETS[0], phone), "otp.max_per_phone_15m", 15 * 60),
            (rate_limit.bucket_key(rate_limit.PHONE_CODE_BUCKETS[1], phone), "otp.max_per_phone_day", 24 * 3600),
        ]
        if ip:
            checks.append((rate_limit.bucket_key("otp-ip-hour", ip), "otp.max_per_ip_hour", 3600))
        for bucket, setting, window in checks:
            result = await rate_limit.hit(
                self.session, bucket, limit=self.settings.get_int(setting), window_seconds=window, now=now
            )
            if not result.allowed:
                log.warning("otp_rate_limited", limit=setting, phone=mask_tail(phone))
                raise OtpError("rate_limited", "too many codes requested", result.retry_after_seconds)

        code = f"{secrets.randbelow(10**6):06d}"
        ttl = self.settings.get_int("otp.ttl_seconds")
        await self.session.execute(
            update(OtpChallenge)
            .where(OtpChallenge.phone_e164 == phone, OtpChallenge.purpose == purpose)
            .where(OtpChallenge.consumed_at.is_(None))
            .values(consumed_at=now)
        )
        challenge = OtpChallenge(
            phone_e164=phone,
            purpose=purpose,
            code_hmac=code_hmac(self.key, phone, purpose, code),
            expires_at=now + timedelta(seconds=ttl),
            ip=ip,
            created_at=now,
        )
        self.session.add(challenge)
        await self.session.flush()
        try:
            await self.provider.send(phone, code, purpose, max(1, ttl // 60))
        except SmsSendError as exc:
            raise OtpError("send_failed", "we couldn't send a code just now") from exc
        log.info("otp_sent", purpose=purpose, phone=mask_tail(phone))
        return OtpSent(phone, challenge.expires_at, resend)

    async def verify(self, raw_phone: str, purpose: OtpPurpose, code: str) -> OtpCheck:
        try:
            phone = to_e164(raw_phone)
        except InvalidPhone:
            return OtpCheck(False, failure="invalid_phone")
        challenge = await self._active(phone, purpose, lock=True)
        if challenge is None:
            return OtpCheck(False, phone, "no_code")
        if challenge.expires_at <= self.now():
            return OtpCheck(False, phone, "expired")
        max_attempts = self.settings.get_int("otp.max_attempts")
        if challenge.attempts >= max_attempts:
            return OtpCheck(False, phone, "too_many_attempts", 0)
        given = (code or "").strip()
        if not (given.isdigit() and len(given) == 6) or not hmac.compare_digest(
            challenge.code_hmac, code_hmac(self.key, phone, purpose, given)
        ):
            challenge.attempts += 1
            await self.session.flush()
            left = max_attempts - challenge.attempts
            return OtpCheck(False, phone, "too_many_attempts" if left <= 0 else "wrong_code", left)
        challenge.consumed_at = self.now()
        await self.session.flush()
        return OtpCheck(True, phone)
