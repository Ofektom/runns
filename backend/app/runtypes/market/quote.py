"""Market run quote: item lines from the price index, measures, and one option per vehicle.

Type B: median index price × quantity × (1 + `pricing.type_b_buffer_bp`), rounded to
`pricing.type_b_round_kobo`. Type A: the customer's cap. An item with no index price and
no cap is "unpriced" and blocks checkout until the customer sets a cap.
"""

from __future__ import annotations

import structlog

from app.catalog.config_store import SettingsView
from app.catalog.maps import GeoPoint, MarketInfo, market_at
from app.catalog.price_index import PriceIndex
from app.pricing.items import type_b_estimate
from app.runtypes.base import Blocker, ItemLine, Measures, PricingContext, Quote, QuoteOption
from app.runtypes.market import rules
from app.runtypes.market.copy import COPY
from app.runtypes.market.intake import ItemRequest, MarketIntakeV1

log = structlog.get_logger(__name__)


def resolve_source(intake: MarketIntakeV1, ctx: PricingContext) -> tuple[MarketInfo | None, int | None]:
    """Where the goods come from (4B §3.17). No place named: the agent's choice, so prices are
    the city-wide median and delivery is the zone's flat fee (no distance). A named place: its
    distance to the customer prices delivery, and a known market there gives its own prices."""
    if intake.buy_from is None:
        return None, None
    place = GeoPoint(intake.buy_from.lat, intake.buy_from.lng)
    drop = GeoPoint(intake.delivery.lat, intake.delivery.lng)
    return market_at(place, ctx.markets), ctx.maps.distance_m(place, drop)


def delivery_fee(vehicle: str, distance: int | None, ctx: PricingContext) -> int | None:
    """The zone's flat fee with no place named, else the distance bands; None if not priced."""
    code = f"delivery_fee.{vehicle}.flat" if distance is None else f"delivery_fee.{vehicle}"
    if not ctx.rules.has(code):
        return None
    return ctx.rules.flat(code).amount_for() if distance is None else ctx.rules.bands(code).amount_for(distance)


def item_line(
    position: int, req: ItemRequest, index: PriceIndex, market: str | None, settings: SettingsView
) -> ItemLine:
    """One line. A matched item is priced in the unit the customer asked for, in the market's
    city's words; an item not sold in that unit there is unpriced (units are never converted)."""
    unpriced_weight = settings.get_int("orders.unpriced_item_weight_g")
    item = index.by_id.get(req.item_id) if req.item_id else None
    unit = item.unit(index.city_of(market, settings.get_str("catalog.default_city")), req.unit) if item else None
    price = unit.price(market, settings.get_int("quote.min_market_observations")) if unit else None
    basis = price.basis if price else None
    name = item.name if item else req.text
    common = {"position": position, "name": name, "raw_text": req.text, "price_index_item_id": item and item.id}
    if req.cap_kobo is not None:
        weight = unpriced_weight
        if unit and price and price.price_kobo > 0:
            weight = req.cap_kobo * unit.est_weight_g // price.price_kobo
        return ItemLine(
            **common,  # type: ignore[arg-type]
            kind="A",
            cap_kobo=req.cap_kobo,
            unit=req.unit or (unit.name if unit else None),
            unit_price_kobo=price.price_kobo if price else None,
            est_weight_g=weight,
            is_sample=bool(price and price.is_sample),
            stale_price=bool(price and price.stale),
            price_basis=basis,
        )
    if unit is None or price is None:
        return ItemLine(**common, kind="unpriced", unit=req.unit, est_weight_g=unpriced_weight)  # type: ignore[arg-type]
    quantity = req.quantity_milli or 1_000
    est, buffer = type_b_estimate(price.price_kobo, quantity, settings)
    return ItemLine(
        **common,  # type: ignore[arg-type]
        kind="B",
        quantity_milli=quantity,
        unit=unit.name,
        unit_price_kobo=price.price_kobo,
        buffer_kobo=buffer,
        est_kobo=est,
        est_weight_g=unit.est_weight_g * quantity // 1_000,
        is_sample=price.is_sample,
        stale_price=price.stale,
        price_basis=basis,
    )


def build_quote(intake: MarketIntakeV1, ctx: PricingContext) -> Quote:
    market, distance = resolve_source(intake, ctx)
    slug = market.slug if market else None
    lines = tuple(item_line(i, req, ctx.index, slug, ctx.settings) for i, req in enumerate(intake.items, start=1))
    # With no place named there is no distance to limit vehicles by (only weight applies).
    measures = Measures(distance_m=distance or 0, weight_g=sum(line.est_weight_g or 0 for line in lines))
    basket = sum(line.budget_kobo for line in lines)

    blockers: list[Blocker] = []
    if not lines:
        blockers.append("no_items")
    if len(lines) > ctx.settings.get_int("orders.max_items"):
        blockers.append("too_many_items")
    if any(line.kind == "unpriced" for line in lines):
        blockers.append("unpriced_items")
    if basket < ctx.settings.get_int("orders.min_basket_kobo"):
        blockers.append("min_basket")

    req = rules.requirements(measures, ctx.settings)
    options: list[QuoteOption] = []
    if lines:
        shopping = ctx.rules.bands("shopping_fee").amount_for(len(lines))
        for vehicle in req.vehicles:
            fee = delivery_fee(vehicle, distance, ctx)
            if fee is None:
                # Not priced for this zone yet: leave the vehicle out rather than fail the order.
                log.warning("vehicle_not_priced", vehicle=vehicle)
                continue
            options.append(
                QuoteOption(
                    vehicle=vehicle,
                    label=COPY.vehicles[vehicle],
                    shopping_fee_kobo=shopping,
                    delivery_fee_kobo=fee,
                    earners=rules.EARNERS[vehicle],
                )
            )
    if lines and not options:
        blockers.append("no_vehicle")
    km = f"{(distance or 0) / 1000:.1f}"
    notes = tuple(
        COPY.web[reason].format(vehicle=COPY.vehicles[vehicle], km=km) for vehicle, reason in req.hidden.items()
    )
    return Quote(
        lines=lines,
        measures=measures,
        options=tuple(options),
        basket_kobo=basket,
        blockers=tuple(blockers),
        notes=notes,
        market_id=market.id if market else None,
        market_slug=slug,
        market_choice=slug,
        is_sample=any(line.is_sample for line in lines),
    )
