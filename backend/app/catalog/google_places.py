"""Optional server-side Google lookup that attaches a place_id to an agent-found candidate.

Off unless GOOGLE_PLACES_API_KEY is set. Only the place_id is requested (field mask
`places.id`) and only the place_id is stored: Google's terms let us keep place IDs but not
names or coordinates, so the admin types the name and sets the point when verifying.
Never called for customers; at most one call per agent per
`markets.google_lookup_interval_minutes`.
"""

from __future__ import annotations

from typing import Protocol

import httpx
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.catalog.maps import GeoPoint
from app.core.config import Settings
from app.customers.rate_limit import bucket_key, hit

log = structlog.get_logger(__name__)

SEARCH_RADIUS_M = 120.0  # how close a Google place must be to the agent's stay


class PlaceIdLookup(Protocol):
    async def nearby_place_id(self, point: GeoPoint) -> str | None: ...


class GooglePlacesLookup:
    def __init__(
        self, api_key: str, base_url: str, timeout: float, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._key, self._base, self._timeout, self._transport = api_key, base_url.rstrip("/"), timeout, transport

    async def nearby_place_id(self, point: GeoPoint) -> str | None:
        body = {
            "includedTypes": ["market", "grocery_store", "supermarket"],
            "maxResultCount": 1,
            "rankPreference": "DISTANCE",
            "locationRestriction": {
                "circle": {"center": {"latitude": point.lat, "longitude": point.lng}, "radius": SEARCH_RADIUS_M}
            },
        }
        headers = {"X-Goog-Api-Key": self._key, "X-Goog-FieldMask": "places.id"}
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            response = await client.post(f"{self._base}/places:searchNearby", json=body, headers=headers)
        if response.status_code != 200:
            log.warning("google_places_failed", status=response.status_code)
            return None
        places = response.json().get("places") or []
        place_id = places[0].get("id") if places else None
        return str(place_id) if place_id else None


def lookup_from_settings(settings: Settings) -> PlaceIdLookup | None:
    if settings.google_maps_server_key is None:
        return None
    return GooglePlacesLookup(
        settings.google_maps_server_key.get_secret_value(),
        settings.google_places_base_url,
        settings.maps_timeout_seconds,
    )


async def place_id_for_candidate(
    session: AsyncSession, lookup: PlaceIdLookup | None, point: GeoPoint, *, agent_ref: str, config: SettingsView
) -> str | None:
    """The nearest Google place_id, or None when the lookup is off or the agent's quota is used."""
    if lookup is None:
        return None
    window = config.get_int("markets.google_lookup_interval_minutes") * 60
    allowed = await hit(session, bucket_key("google-place", agent_ref), limit=1, window_seconds=window)
    if not allowed.allowed:
        return None
    return await lookup.nearby_place_id(point)
