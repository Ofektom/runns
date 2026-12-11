"""Fixed-window counters in Postgres (no Redis). Rows are pruned after two days.

`hit()` counts the attempt and says whether it is within the limit, in one statement,
so concurrent requests can't both slip under it. Buckets never hold raw personal data:
callers pass phone numbers through `bucket_key()`.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_HIT = text(
    """
    INSERT INTO rate_limits (bucket, window_start, count) VALUES (:bucket, :window_start, 1)
    ON CONFLICT (bucket, window_start) DO UPDATE SET count = rate_limits.count + 1
    RETURNING count
    """
)


@dataclass(frozen=True)
class RateResult:
    allowed: bool
    count: int
    limit: int
    retry_after_seconds: int


def bucket_key(kind: str, value: str) -> str:
    """`otp-phone:3f2a...`: a short hash, so the table holds no phone numbers or addresses."""
    return f"{kind}:{hashlib.sha256(value.encode()).hexdigest()[:32]}"


def window_start(now: datetime, window_seconds: int) -> datetime:
    epoch = int(now.timestamp())
    return datetime.fromtimestamp(epoch - epoch % window_seconds, tz=UTC)


async def hit(
    session: AsyncSession, bucket: str, *, limit: int, window_seconds: int, now: datetime | None = None
) -> RateResult:
    at = now or datetime.now(UTC)
    start = window_start(at, window_seconds)
    count = int((await session.execute(_HIT, {"bucket": bucket, "window_start": start})).scalar_one())
    retry = int((start + timedelta(seconds=window_seconds) - at).total_seconds()) + 1
    return RateResult(allowed=count <= limit, count=count, limit=limit, retry_after_seconds=max(retry, 1))


PHONE_CODE_BUCKETS = ("otp-phone-15m", "otp-phone-day")


async def clear_phone(session: AsyncSession, phone_e164: str) -> int:
    """Forget the sign-in code counters for one phone (an admin's Unblock sign-in)."""
    keys = [bucket_key(kind, phone_e164) for kind in PHONE_CODE_BUCKETS]
    result = await session.execute(text("DELETE FROM rate_limits WHERE bucket = ANY(:keys)"), {"keys": keys})
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
