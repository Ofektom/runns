"""Market run rules (spec §3.3, §3.5), its WhatsApp intake, and the run-type registry."""

from __future__ import annotations

from typing import Any

import pytest

from app.catalog.config_store import default_fee_rules, default_settings
from app.catalog.maps import GeoPoint, StraightLineMaps, sample_markets
from app.catalog.price_index import sample_index, sample_item_id
from app.conversation.messages import InboundEvent
from app.pricing.quote import price_options
from app.runtypes import registry
from app.runtypes.base import IntakeContext, PricingContext, Quote, RunType
from app.runtypes.market.intake import MarketIntakeV1

from .courier import CourierRunType

SETTINGS = default_settings()
RULES = default_fee_rules()
MARKETS = sample_markets()
ITAM = next(m for m in MARKETS if m.slug == "itam")
MAPS = StraightLineMaps.from_settings(SETTINGS)
CTX = PricingContext(SETTINGS, RULES, sample_index(), MARKETS, MAPS)
MARKET = registry.get("market")


def _point_east_of(origin: GeoPoint, road_m: int) -> dict[str, float]:
    """A delivery pin `road_m` road metres east of `origin` (straight line × 1.3)."""
    lng = origin.lng + (road_m / 1.3) / 110_574  # ~metres per degree of longitude at 5° N
    return {"lat": origin.lat, "lng": lng}


def _quote(items: list[dict[str, Any]], *, road_m: int = 2_600, named: bool = True) -> Quote:
    """The customer names Itam Market (a known market: its prices, distance bands from it), the
    pin `road_m` away; `named=False` names no place (Uyo-wide prices, flat fee; 4B §3.17)."""
    details: dict[str, Any] = {"delivery": _point_east_of(ITAM.point, road_m), "items": items}
    if named:
        details["buy_from"] = {"label": ITAM.name, "lat": ITAM.point.lat, "lng": ITAM.point.lng}
    return MARKET.quote(MarketIntakeV1.model_validate(details), CTX)


def _b(slug: str, qty: int = 1, unit: str | None = None) -> dict[str, Any]:
    return {"text": slug, "item_id": str(sample_item_id(slug)), "quantity_milli": qty * 1_000, "unit": unit}


FILLER = [{"text": "ugwu", "cap_kobo": 500_000}]


def test_type_b_estimates_reproduce_the_wireframe() -> None:
    quote = _quote([_b("garri-white"), _b("crayfish", 2, "heaps"), *FILLER])
    garri, crayfish = quote.lines[0], quote.lines[1]
    assert (garri.kind, garri.unit, garri.unit_price_kobo, garri.est_kobo, garri.buffer_kobo) == (
        "B",
        "custard bucket",
        310_000,
        340_000,
        30_000,
    )
    assert (crayfish.unit, crayfish.est_kobo, crayfish.buffer_kobo) == ("heap", 110_000, 10_000)
    assert quote.basket_kobo == 340_000 + 110_000 + 500_000
    assert quote.is_sample


def test_type_a_uses_the_cap_and_estimates_weight_from_the_index_price() -> None:
    quote = _quote([{"text": "garri 6200", "item_id": str(sample_item_id("garri-white")), "cap_kobo": 620_000}])
    line = quote.lines[0]
    assert (line.kind, line.cap_kobo, line.budget_kobo) == ("A", 620_000, 620_000)
    assert line.est_weight_g == 2 * 2_800  # ₦6,200 ÷ ₦3,100 = 2 custard buckets


def test_each_unit_is_priced_on_its_own_and_never_converted() -> None:
    quote = _quote([_b("garri-white", 10, "cup"), _b("rice-foreign", 2, "mudu"), *FILLER])
    cups, mudu = quote.lines[0], quote.lines[1]
    # 10 cups × ₦300 + 10% = ₦3,300, priced by the cup (not 10/13 of a custard bucket).
    assert (cups.kind, cups.unit, cups.unit_price_kobo, cups.est_kobo) == ("B", "cup", 30_000, 330_000)
    assert cups.est_weight_g == 10 * 220
    # Uyo sells rice by the cup: by the mudu it needs a spend, keeping its unit.
    assert (mudu.kind, mudu.unit) == ("unpriced", "mudu")
    assert "unpriced_items" in quote.blockers


def test_unpriced_item_blocks_checkout_until_it_has_a_cap() -> None:
    quote = _quote([{"text": "stockfish head"}, *FILLER])
    assert quote.lines[0].kind == "unpriced"
    assert "unpriced_items" in quote.blockers
    capped = _quote([{"text": "stockfish head", "cap_kobo": 220_000}, *FILLER])
    assert capped.lines[0].kind == "A"
    assert capped.lines[0].est_weight_g == SETTINGS.get_int("orders.unpriced_item_weight_g")
    assert "unpriced_items" not in capped.blockers


def test_minimum_basket_and_empty_list_are_blockers() -> None:
    assert "min_basket" in _quote([{"text": "ugwu", "cap_kobo": 100_000}]).blockers
    empty = _quote([])
    assert {"no_items", "min_basket"} <= set(empty.blockers)
    assert empty.options == ()


def test_bicycle_is_hidden_beyond_10_km_with_a_note() -> None:
    near = _quote(FILLER, road_m=9_900)
    assert [o.vehicle for o in near.options] == ["bicycle", "walker", "motorbike"]
    far = _quote(FILLER, road_m=10_200)
    assert [o.vehicle for o in far.options] == ["walker", "motorbike"]
    assert far.notes == ("Bicycle isn't offered for 10.2 km.",)


def test_bicycle_is_hidden_for_heavy_lists() -> None:
    heavy = _quote([_b("garri-white", 6)])  # 6 × 2,800 g = 16.8 kg
    assert heavy.measures.weight_g == 16_800
    assert "bicycle" not in [o.vehicle for o in heavy.options]
    assert heavy.notes == ("Bicycle isn't offered for a list this heavy.",)


def test_fees_follow_the_rules_and_walker_is_priced_for_two_earners() -> None:
    quote = _quote([_b("garri-white"), _b("crayfish", 2), *FILLER], road_m=2_600)
    by_vehicle = {o.vehicle: o for o in quote.options}
    assert by_vehicle["motorbike"].delivery_fee_kobo == 200_000
    assert by_vehicle["bicycle"].delivery_fee_kobo == 150_000  # motorbike − 25%
    assert by_vehicle["walker"].delivery_fee_kobo == 100_000  # motorbike − 50%
    assert by_vehicle["walker"].earners == 2
    assert {o.shopping_fee_kobo for o in quote.options} == {100_000}  # 3 items
    priced = {o.vehicle: o for o in price_options(quote, "web", SETTINGS, RULES)}
    assert priced["walker"].best
    assert priced["walker"].costs["payout_share"] == 2 * SETTINGS.get_int("pricing.payout_share_kobo")


@pytest.mark.parametrize("road_m", [500, 1_999, 2_000, 2_600, 3_000, 3_900, 4_500, 6_999, 7_000, 9_900])
@pytest.mark.parametrize("channel", ["web", "whatsapp"])
def test_walker_is_cheapest_then_bicycle_then_motorbike(road_m: int, channel: str) -> None:
    quote = _quote([_b("garri-white"), _b("crayfish", 2), *FILLER], road_m=road_m)
    total = {o.vehicle: o.total_kobo for o in price_options(quote, channel, SETTINGS, RULES)}
    assert total["walker"] < total["bicycle"] < total["motorbike"]


@pytest.mark.parametrize("road_m", [10_200, 15_000])
def test_walker_stays_below_motorbike_beyond_bicycle_range(road_m: int) -> None:
    quote = _quote([_b("garri-white"), _b("crayfish", 2), *FILLER], road_m=road_m)
    total = {o.vehicle: o.total_kobo for o in price_options(quote, "whatsapp", SETTINGS, RULES)}
    assert "bicycle" not in total
    assert total["walker"] < total["motorbike"]


def test_no_place_named_means_uyo_prices_and_the_flat_fee() -> None:
    quote = _quote([_b("garri-white"), *FILLER], road_m=15_000, named=False)
    assert (quote.market_slug, quote.market_id) == (None, None)
    assert quote.lines[0].price_basis == "uyo"
    by_vehicle = {o.vehicle: o.delivery_fee_kobo for o in quote.options}
    # Flat per zone and vehicle, whatever the distance; bicycle is offered (no place, no km limit).
    assert by_vehicle == {"bicycle": 150_000, "walker": 100_000, "motorbike": 200_000}
    assert quote.notes == ()


def test_a_named_known_market_gives_its_prices_and_the_distance_bands() -> None:
    akpan = next(m for m in MARKETS if m.slug == "akpan-andem")
    intake = MarketIntakeV1.model_validate(
        {
            "buy_from": {"label": akpan.name, "lat": akpan.point.lat, "lng": akpan.point.lng},
            "delivery": _point_east_of(akpan.point, 5_000),
            "items": FILLER,
        }
    )
    quote = MARKET.quote(intake, CTX)
    assert (quote.market_slug, quote.market_id) == ("akpan-andem", akpan.id)
    assert {o.vehicle: o.delivery_fee_kobo for o in quote.options}["motorbike"] == 250_000  # 4–7 km band


def test_another_named_place_gives_uyo_prices_and_the_distance_bands() -> None:
    shop = GeoPoint(5.0100, 7.9600)  # not a market
    intake = MarketIntakeV1.model_validate(
        {
            "buy_from": {"label": "Mama Ekaette's shop", "lat": shop.lat, "lng": shop.lng},
            "delivery": _point_east_of(shop, 1_000),
            "items": [_b("garri-white"), *FILLER],
        }
    )
    quote = MARKET.quote(intake, CTX)
    assert (quote.market_slug, quote.lines[0].price_basis) == (None, "uyo")
    assert {o.vehicle: o.delivery_fee_kobo for o in quote.options}["motorbike"] == 150_000  # under 2 km


def test_legs_and_release_plan() -> None:
    # One leg for every vehicle: a split into shop + deliver happens only at dispatch (4B §3.2).
    assert [(leg.kind, leg.vehicle) for leg in MARKET.legs(None, "walker")] == [("shop_deliver", "walker")]
    assert [(leg.kind, leg.vehicle) for leg in MARKET.legs(None, "bicycle")] == [("shop_deliver", "bicycle")]
    quote = _quote([{"text": "ugwu", "cap_kobo": 1_330_000}])
    plan = MARKET.release_plan(None, quote, SETTINGS)
    assert plan.tier == "T0"
    assert [(t.amount_kobo, t.unlocked_by) for t in plan.tranches] == [(1_000_000, "M1"), (330_000, "M2")]


async def test_whatsapp_intake_collects_list_and_pin_and_never_a_market() -> None:
    def ctx(draft: dict[str, Any]) -> IntakeContext:
        return IntakeContext(settings=SETTINGS, draft=draft, markets=MARKETS)

    first = await MARKET.whatsapp_intake(ctx({}), InboundEvent(kind="text", text="2 paint garri\nugwu 1000"))
    assert first.missing == ("pin",)
    more = await MARKET.whatsapp_intake(ctx(first.draft), InboundEvent(kind="transcript", text="tomatoes 2000"))
    assert more.draft["list_text"] == "2 paint garri\nugwu 1000\ntomatoes 2000"
    # Customers never choose a market (Phase 2.1): an old market button does nothing.
    picked = await MARKET.whatsapp_intake(ctx(more.draft), InboundEvent(kind="choice", choice_id="market:itam"))
    assert "market" not in picked.draft
    assert picked.replies == ()
    pinned = await MARKET.whatsapp_intake(
        ctx(picked.draft), InboundEvent(kind="location", lat=5.03, lng=7.92, place_name="Ibom Plaza")
    )
    assert pinned.missing == ()
    assert pinned.draft["delivery"] == {
        "lat": 5.03,
        "lng": 7.92,
        "landmark": "Ibom Plaza",
        "address_text": None,
        "place_id": None,
    }


def test_registry_discovers_market_and_enables_by_setting(courier_settings: Any) -> None:
    assert [t.key for t in registry.enabled(SETTINGS)] == ["market"]
    assert [t.key for t in registry.enabled(courier_settings)] == ["market", "courier"]
    assert registry.is_enabled("courier", courier_settings)
    with pytest.raises(registry.UnknownRunType):
        registry.get("errands")


def test_registry_refuses_a_second_type_with_the_same_key() -> None:
    class Imposter(CourierRunType):
        key = "market"

    with pytest.raises(ValueError, match="already registered"):
        registry.register(Imposter)
    assert type(registry.get("market")).__name__ == "MarketRunType"


def test_details_of_an_unknown_version_are_refused() -> None:
    with pytest.raises(ValueError, match="no upgrade"):
        MARKET.parse_details(MARKET.contract_sample(), version=99)


def test_courier_quotes_through_the_core_pricing(courier: RunType) -> None:
    rules = RULES.with_defaults(dict(courier.fee_rule_defaults))
    intake = courier.parse_details(courier.contract_sample())
    quote = courier.quote(intake, PricingContext(SETTINGS, rules, sample_index(), MARKETS, MAPS))
    priced = price_options(quote, "web", SETTINGS, rules)
    assert [o.vehicle for o in priced] == ["bicycle", "motorbike"]
    # No basket and a ₦2,000 ride: the commission covers the costs, so the service fee floors at ₦0
    # and profit may pass ₦200; it is never below ₦190 (founder, 2026-12-04).
    assert all(o.shopping_fee_kobo == 30_000 and o.costs["profit"] >= 19_000 for o in priced)
