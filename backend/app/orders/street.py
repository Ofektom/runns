"""The tracking street line: "Aniekan is on Aka Road".

- `maps.tracking_provider = osm` (default): the nearest named road in our own places list
  within `maps.road_snap_m` (150 m), else no line. No external call.
- `google`: Google Geocoding (server key), at most one call per order per
  `maps.street_min_seconds` (2 minutes).

Either way a lookup happens only when the agent leaves shopping, every `maps.street_step_m`
(500 m) out for delivery, and once on arrival (within `maps.street_arrive_m`, 300 m). The
text lives in this process's memory for the order's lifetime only (no Redis, nothing in
the database); after a restart it is simply looked up again. Phase 4 feeds agent positions.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

import httpx
import structlog
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.catalog.maps import GeoPoint, great_circle_m

log = structlog.get_logger(__name__)

Event = Literal["left_shopping", "moving"]
Lookup = Callable[[GeoPoint], Awaitable[str | None]]

_NEAREST_ROAD = text(
    """
    SELECT name FROM places
    WHERE is_active AND kind = 'road'
      AND ST_DWithin(point::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography, :radius)
    ORDER BY ST_Distance(point::geography, ST_SetSRID(ST_MakePoint(:lng, :lat), 4326)::geography)
    LIMIT 1
    """
)


async def nearest_named_road(session: AsyncSession, point: GeoPoint, radius_m: int) -> str | None:
    row = (await session.execute(_NEAREST_ROAD, {"lat": point.lat, "lng": point.lng, "radius": radius_m})).first()
    return str(row[0]) if row else None


class GoogleStreetGeocoder:
    """Reverse geocoding for the road name only. Nothing it returns is stored."""

    def __init__(self, key: str, url: str, timeout: float, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._key, self._url, self._timeout, self._transport = key, url, timeout, transport

    async def road(self, point: GeoPoint) -> str | None:
        params = {"latlng": f"{point.lat},{point.lng}", "result_type": "route", "key": self._key}
        try:
            async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
                response = await client.get(self._url, params=params)
        except httpx.HTTPError:
            log.warning("street_geocode_failed", reason="network")
            return None
        body = response.json() if response.status_code == 200 else {}
        status = body.get("status")
        if status != "OK":
            log.warning("street_geocode_failed", reason=status or response.status_code)
            return None
        for result in body.get("results", []):
            for part in result.get("address_components", []):
                if "route" in part.get("types", []):
                    return str(part.get("long_name"))
        return None


@dataclass
class _State:
    text: str | None = None
    last_point: GeoPoint | None = None
    last_at: datetime | None = None
    arrived: bool = False


class StreetLines:
    """Per-process memory of each active order's street line."""

    def __init__(self) -> None:
        self._orders: dict[uuid.UUID, _State] = {}

    def get(self, order_id: uuid.UUID) -> str | None:
        state = self._orders.get(order_id)
        return state.text if state else None

    def forget(self, order_id: uuid.UUID) -> None:
        self._orders.pop(order_id, None)

    async def observe(
        self,
        order_id: uuid.UUID,
        point: GeoPoint,
        *,
        pin: GeoPoint,
        event: Event,
        now: datetime,
        settings: SettingsView,
        lookup: Lookup,
    ) -> str | None:
        """Record an agent position; look the street up only when a trigger fires and the
        minimum interval has passed. Returns the current line (maybe unchanged)."""
        state = self._orders.setdefault(order_id, _State())
        step = settings.get_int("maps.street_step_m")
        arrive = settings.get_int("maps.street_arrive_m")
        near_pin = great_circle_m(point, pin) <= arrive
        trigger = (
            event == "left_shopping"
            or state.last_point is None
            or great_circle_m(state.last_point, point) >= step
            or (near_pin and not state.arrived)
        )
        if not trigger:
            return state.text
        if state.last_at is not None and (now - state.last_at).total_seconds() < settings.get_int(
            "maps.street_min_seconds"
        ):
            return state.text
        if near_pin:
            state.arrived = True
        state.text = await lookup(point)
        state.last_point, state.last_at = point, now
        return state.text


STREET_LINES = StreetLines()  # one per API process


async def street_lookup(
    session: AsyncSession,
    settings: SettingsView,
    *,
    server_key: str | None,
    geocoding_url: str,
    timeout_seconds: float = 10.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Lookup:
    """The lookup for the configured tracking provider. Google is used only when it's selected,
    a server key is set and today's geocoding cap isn't reached; otherwise our own list."""
    from app.catalog import maps_usage

    snap = settings.get_int("maps.road_snap_m")

    async def from_places(point: GeoPoint) -> str | None:
        return await nearest_named_road(session, point, snap)

    if settings.get_str("maps.tracking_provider") != "google" or not server_key:
        return from_places
    if "geocoding" in await maps_usage.caps_reached(session, settings):
        await maps_usage.record_error(session, "cap_geocoding")
        return from_places
    geocoder = GoogleStreetGeocoder(server_key, geocoding_url, timeout_seconds, transport)

    async def from_google(point: GeoPoint) -> str | None:
        await maps_usage.record_usage(session, "geocoding")
        road = await geocoder.road(point)
        if road is None:
            await maps_usage.record_error(session, "google_geocode")
            return await from_places(point)  # Google failed: our list instead
        return road

    return from_google
