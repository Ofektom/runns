"""Daily Google Maps usage and map-provider errors, counted in Postgres (no Redis).

The browser reports each Google call batch (map loads, autocomplete, details, geocoding)
and each fallback to OpenStreetMap. When today's count for a product reaches its cap in
`maps.daily_caps`, `/v1/public/config` lists it in `caps_reached` and the app uses
OpenStreetMap until the next day (UTC), before Google itself starts refusing.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.customers.rate_limit import window_start

Sku = Literal["dynamic_maps", "geocoding", "autocomplete", "place_details"]
SKUS: tuple[Sku, ...] = ("dynamic_maps", "geocoding", "autocomplete", "place_details")
DAY = 86_400

_ADD = text(
    """
    INSERT INTO rate_limits (bucket, window_start, count) VALUES (:bucket, :window_start, :n)
    ON CONFLICT (bucket, window_start) DO UPDATE SET count = rate_limits.count + :n
    """
)
_TODAY = text("SELECT bucket, count FROM rate_limits WHERE window_start = :window_start AND bucket LIKE 'maps-%'")


def _today(now: datetime | None = None) -> datetime:
    return window_start(now or datetime.now(UTC), DAY)


async def record_usage(session: AsyncSession, sku: Sku, n: int = 1, now: datetime | None = None) -> None:
    await session.execute(_ADD, {"bucket": f"maps-usage:{sku}", "window_start": _today(now), "n": max(0, min(n, 50))})


async def record_error(session: AsyncSession, reason: str, now: datetime | None = None) -> None:
    await session.execute(_ADD, {"bucket": f"maps-error:{reason[:40]}", "window_start": _today(now), "n": 1})


async def today(session: AsyncSession, now: datetime | None = None) -> tuple[dict[str, int], dict[str, int]]:
    """(usage per product, errors per reason) so far today."""
    usage: dict[str, int] = {}
    errors: dict[str, int] = {}
    for bucket, count in (await session.execute(_TODAY, {"window_start": _today(now)})).all():
        kind, _, key = str(bucket).partition(":")
        (usage if kind == "maps-usage" else errors)[key] = int(count)
    return usage, errors


async def caps_reached(session: AsyncSession, settings: SettingsView, now: datetime | None = None) -> list[str]:
    caps = settings.get("maps.daily_caps")
    usage, _ = await today(session, now)
    return [sku for sku in SKUS if usage.get(sku, 0) >= int(caps.get(sku, 0) or 0)]
