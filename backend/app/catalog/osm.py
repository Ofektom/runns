"""OpenStreetMap data through the Overpass API, for the operator import commands only.

Nothing here runs per order: `make import-markets` and `make import-places` fetch once and
store the results; customers then search our own tables. Overpass JSON is parsed by pure
functions so tests use recorded fixtures with no network.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.catalog.maps import GeoPoint


@dataclass(frozen=True)
class Bbox:
    south: float
    west: float
    north: float
    east: float

    def overpass(self) -> str:
        return f"{self.south},{self.west},{self.north},{self.east}"


@dataclass(frozen=True)
class OsmFeature:
    ref: str  # "node/123", "way/456"
    name: str | None
    point: GeoPoint
    tags: dict[str, str]


def markets_query(bbox: Bbox) -> str:
    return f'[out:json][timeout:90];nwr["amenity"="marketplace"]({bbox.overpass()});out center tags;'


def places_queries(bbox: Bbox) -> list[str]:
    """Roads, areas and landmarks as three smaller requests (one big one times out on busy servers)."""
    b = bbox.overpass()
    head = "[out:json][timeout:120];"
    return [
        f'{head}way["highway"]["name"]({b});out center tags;',
        f'{head}nwr["place"~"^(suburb|neighbourhood|quarter|village|hamlet|locality|town)$"]["name"]({b});'
        "out center tags;",
        f"{head}("
        f'nwr["name"]["amenity"]["amenity"!="marketplace"]({b});'
        f'nwr["name"]["shop"]({b});'
        f'nwr["name"]["tourism"]({b});'
        f'nwr["name"]["leisure"]({b});'
        f'nwr["name"]["office"]({b});'
        ");out center tags;",
    ]


def parse_elements(doc: dict[str, Any]) -> list[OsmFeature]:
    """Overpass JSON → features with one point each (the node, or a way's/relation's centre)."""
    out: list[OsmFeature] = []
    for e in doc.get("elements", []):
        kind, ident = e.get("type"), e.get("id")
        if kind not in ("node", "way", "relation") or ident is None:
            continue
        centre = e.get("center") or e
        lat, lon = centre.get("lat"), centre.get("lon")
        if lat is None or lon is None:
            continue
        tags = {str(k): str(v) for k, v in (e.get("tags") or {}).items()}
        name = (tags.get("name") or "").strip() or None
        out.append(OsmFeature(f"{kind}/{ident}", name, GeoPoint(float(lat), float(lon)), tags))
    return out


def place_kind(tags: dict[str, str]) -> str:
    if "highway" in tags:
        return "road"
    if "place" in tags:
        return "area"
    return "landmark"


async def fetch(
    url: str, query: str, *, timeout_seconds: float, transport: httpx.AsyncBaseTransport | None = None
) -> Any:
    headers = {"User-Agent": "runns-import/1.0"}
    async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport, headers=headers) as client:
        response = await client.post(url, data={"data": query})
        response.raise_for_status()
        return response.json()
