"""Per-IP limits on the public endpoints that cost money or could be abused (quotes,
parsing, leads). Codes have their own per-phone and per-IP limits (app.customers.otp)."""

from __future__ import annotations

from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.core.errors import ProblemError
from app.core.http import client_ip
from app.customers import rate_limit


async def per_ip_hour(session: AsyncSession, request: Request, kind: str, setting: str) -> None:
    ip = client_ip(request) or "unknown"
    views = await load_settings(session)
    result = await rate_limit.hit(
        session, rate_limit.bucket_key(f"{kind}-ip-hour", ip), limit=views.get_int(setting), window_seconds=3600
    )
    if not result.allowed:
        await session.commit()  # keep the count
        raise ProblemError(
            429,
            "Too many requests",
            "Please wait a little and try again.",
            headers={"Retry-After": str(result.retry_after_seconds)},
            retry_after_seconds=result.retry_after_seconds,
        )
