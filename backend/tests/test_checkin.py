"""Where an agent is at check-in (4B §3.17): GPS refuses only when too far; otherwise a label."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.catalog.maps import GeoPoint, zone_for
from app.catalog.seed import run_seed
from app.core.config import get_settings
from app.orders import checkin
from app.orders.models import Order

DROP = GeoPoint(5.0330, 7.9230)  # a delivery spot in Uyo
ITAM = GeoPoint(5.0450, 7.9010)  # the seeded Itam Market
IKOT_EKPENE = GeoPoint(5.1820, 7.7140)  # another town


def _north(origin: GeoPoint, road_km: float, road_factor_bp: int) -> GeoPoint:
    straight_m = road_km * 1000 * 10_000 / road_factor_bp
    return GeoPoint(origin.lat + straight_m / 111_195, origin.lng)


async def _seeded(session: AsyncSession) -> Any:
    await run_seed(session, get_settings())
    await session.commit()
    return await load_settings(session)


async def _order(
    session: AsyncSession, vehicle: str, *, far_ok: bool = False, buy_from: dict[str, Any] | None = None
) -> Order:
    details: dict[str, Any] = {"delivery": {"lat": DROP.lat, "lng": DROP.lng}}
    if buy_from is not None:
        details["buy_from"] = buy_from
    return Order(
        details=details,
        vehicle_class=vehicle,
        agent_preference={"kind": "best_match", **({"far_ok": True} if far_ok else {})},
        zone_id=await zone_for(session, DROP),
    )


async def test_too_far_is_the_vehicle_limit_plus_slack(session: AsyncSession) -> None:
    settings = await _seeded(session)
    bp = settings.get_int("geo.road_factor_bp")
    walker = await _order(session, "walker")
    assert await checkin.too_far(session, walker, _north(DROP, 6.9, bp), settings) is None  # 5 + 2 km slack
    assert await checkin.too_far(session, walker, _north(DROP, 7.1, bp), settings) is not None
    bicycle = await _order(session, "bicycle")
    assert await checkin.too_far(session, bicycle, _north(DROP, 11.9, bp), settings) is None
    assert await checkin.too_far(session, bicycle, _north(DROP, 12.1, bp), settings) is not None


async def test_a_walker_the_customer_agreed_to_may_be_twelve_km_away(session: AsyncSession) -> None:
    settings = await _seeded(session)
    bp = settings.get_int("geo.road_factor_bp")
    agreed = await _order(session, "walker", far_ok=True)
    assert await checkin.too_far(session, agreed, _north(DROP, 11.9, bp), settings) is None
    assert await checkin.too_far(session, agreed, _north(DROP, 12.1, bp), settings) is not None


async def test_a_motorbike_is_too_far_only_outside_the_delivery_zone(session: AsyncSession) -> None:
    settings = await _seeded(session)
    motorbike = await _order(session, "motorbike")
    assert motorbike.zone_id is not None
    assert await checkin.too_far(session, motorbike, ITAM, settings) is None
    assert await checkin.too_far(session, motorbike, IKOT_EKPENE, settings) is not None


async def test_labels_market_named_place_and_elsewhere(session: AsyncSession) -> None:
    settings = await _seeded(session)
    plain = await _order(session, "bicycle")
    assert (await checkin.where(session, plain, ITAM, settings)).kind == "market"
    shop = GeoPoint(5.0300, 7.9300)
    named = await _order(
        session, "bicycle", buy_from={"label": "Mama Ekaette's shop", "lat": shop.lat, "lng": shop.lng}
    )
    at_shop = await checkin.where(session, named, GeoPoint(shop.lat + 0.001, shop.lng), settings)  # ~110 m
    assert (at_shop.kind, at_shop.name) == ("named_place", "Mama Ekaette's shop")
    assert (await checkin.where(session, named, GeoPoint(5.0100, 7.9500), settings)).kind == "elsewhere"
    assert (await checkin.where(session, plain, shop, settings)).kind == "elsewhere"
