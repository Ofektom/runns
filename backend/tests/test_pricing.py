"""Cost-plus service fee: the system-design §2 samples per channel, tranches and edges."""

from __future__ import annotations

import pytest

from app.catalog.config_store import ActiveRule, FeeRules, default_fee_rules, default_settings
from app.catalog.fee_rules import parse_rule
from app.pricing.service_fee import FeeInputs, plan_tranches, service_fee

SETTINGS = default_settings()
RULES = default_fee_rules()


def _shop(items: int) -> int:
    return RULES.bands("shopping_fee").amount_for(items)


def _delivery(vehicle: str, metres: int | None) -> int:
    """Distance bands from a place the customer named; the flat zone fee when none (4B §3.17)."""
    if metres is None:
        return RULES.flat(f"delivery_fee.{vehicle}.flat").amount_for()
    return RULES.bands(f"delivery_fee.{vehicle}").amount_for(metres)


# Web orders pay by Paystack Checkout (1.5% + ₦100, capped ₦2,000), WhatsApp orders into a
# dedicated account (1%, capped ₦300): spec phase-3 §3.5.
# (sample, basket ₦, items, vehicle, metres, earners, channel,
#  tranches ₦, variable cost kobo, service fee ₦, customer extra ₦, profit kobo)
SAMPLES = [
    ("small", 8_000, 4, "bicycle", 2_600, 1, "whatsapp", (8_000,), 25_480, 80, 2_580, 20_020),
    ("small", 8_000, 4, "bicycle", 2_600, 1, "web", (8_000,), 38_365, 210, 2_710, 20_135),
    ("wireframe", 13_300, 6, "bicycle", 2_600, 1, "whatsapp", (10_000, 3_300), 37_320, 120, 3_120, 19_680),
    ("wireframe", 13_300, 6, "bicycle", 2_600, 1, "web", (10_000, 3_300), 53_170, 280, 3_280, 19_830),
    ("typical", 20_000, 8, "bicycle", 2_600, 1, "whatsapp", (10_000, 10_000), 50_660, 260, 3_260, 20_340),
    ("typical", 20_000, 8, "bicycle", 2_600, 1, "web", (10_000, 10_000), 69_975, 450, 3_450, 20_025),
    ("large", 50_000, 15, "motorbike", 5_000, 1, "whatsapp", (25_000, 25_000), 57_400, 100, 4_600, 20_100),
    ("large", 50_000, 15, "motorbike", 5_000, 1, "web", (25_000, 25_000), 117_600, 700, 5_200, 19_900),
    ("large", 50_000, 15, "walker", 5_000, 2, "whatsapp", (25_000, 25_000), 58_400, 300, 3_550, 20_350),
    ("large", 50_000, 15, "walker", 5_000, 2, "web", (25_000, 25_000), 116_995, 880, 4_130, 19_755),
]


@pytest.mark.parametrize(
    (
        "name",
        "basket",
        "items",
        "vehicle",
        "metres",
        "earners",
        "channel",
        "tranches",
        "variable",
        "fee",
        "extra",
        "profit",
    ),
    SAMPLES,
)
def test_design_samples(
    name: str,
    basket: int,
    items: int,
    vehicle: str,
    metres: int,
    earners: int,
    channel: str,
    tranches: tuple[int, ...],
    variable: int,
    fee: int,
    extra: int,
    profit: int,
) -> None:
    result = service_fee(
        FeeInputs(basket * 100, _shop(items), _delivery(vehicle, metres), channel, earners),  # type: ignore[arg-type]
        SETTINGS,
        RULES,
    )
    assert result.plan.tranches_kobo == tuple(t * 100 for t in tranches)
    assert result.variable_cost_kobo == variable
    assert result.service_fee_kobo == fee * 100
    assert result.customer_extra_kobo == extra * 100
    assert result.profit_kobo == profit
    # CLAUDE.md 17: ₦200 ± ₦10, never below ₦190.
    assert 19_000 <= result.profit_kobo <= 21_000


@pytest.mark.parametrize("channel", ["web", "whatsapp"])
def test_small_basket_long_ride_floors_the_fee_at_zero_and_never_earns_below_190(channel: str) -> None:
    # The 15% commission on a ₦3,000 ride covers every cost: no service fee, profit above ₦200.
    result = service_fee(FeeInputs(500_000, _shop(1), _delivery("motorbike", 9_000), channel), SETTINGS, RULES)
    assert result.service_fee_kobo == 0
    assert result.profit_kobo >= 19_000


def test_typical_basket_is_260_on_whatsapp() -> None:
    result = service_fee(FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "whatsapp"), SETTINGS, RULES)
    assert result.service_fee_kobo == 26_000


def test_collection_fee_includes_the_service_fee_dva() -> None:
    result = service_fee(FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "whatsapp"), SETTINGS, RULES)
    paid = 2_000_000 + 150_000 + 150_000 + result.service_fee_kobo
    assert result.cost_lines["collection_fee"] == paid // 100


@pytest.mark.parametrize(
    ("basket", "tier", "tranches"),
    [
        (500_000, "T0", (500_000,)),
        (2_000_000, "T0", (1_000_000, 1_000_000)),
        (2_000_100, "T1", (2_000_100,)),
        (5_000_000, "T1", (2_500_000, 2_500_000)),
        (5_000_100, "T2", (5_000_100,)),
        (13_000_000, "T2", (6_000_000, 6_000_000, 1_000_000)),
    ],
)
def test_tranches_use_the_worst_case_tier(basket: int, tier: str, tranches: tuple[int, ...]) -> None:
    plan = plan_tranches(basket, SETTINGS)
    assert (plan.tier, plan.tranches_kobo) == (tier, tranches)


def test_transfer_fees_are_tiered_and_stamp_duty_applies_from_10k() -> None:
    small = service_fee(FeeInputs(500_000, _shop(2), _delivery("bicycle", 1_000), "web"), SETTINGS, RULES)
    assert (small.cost_lines["transfer_fees"], small.cost_lines["stamp_duty"]) == (1_000, 0)  # ₦10, no duty
    huge = service_fee(FeeInputs(13_000_000, _shop(20), _delivery("motorbike", 8_000), "web"), SETTINGS, RULES)
    # T2: ₦60,000 + ₦60,000 + ₦10,000 → ₦50 + ₦50 + ₦25 transfer, ₦50 duty on each.
    assert (huge.cost_lines["transfer_fees"], huge.cost_lines["stamp_duty"]) == (12_500, 15_000)
    assert huge.cost_lines["collection_fee"] == 200_000  # web checkout capped at ₦2,000
    dva = service_fee(FeeInputs(13_000_000, _shop(20), _delivery("motorbike", 8_000), "whatsapp"), SETTINGS, RULES)
    assert dva.cost_lines["collection_fee"] == 30_000  # DVA capped at ₦300


def test_every_rate_comes_from_settings() -> None:
    cheaper = SETTINGS.with_overrides(pricing__target_margin_kobo=10_000, pricing__message_cost_kobo=0)
    base = service_fee(FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "whatsapp"), SETTINGS, RULES)
    lower = service_fee(FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "whatsapp"), cheaper, RULES)
    assert lower.cost_lines["comms"] == 0
    assert lower.service_fee_kobo < base.service_fee_kobo


def test_fee_is_never_negative() -> None:
    generous = SETTINGS.with_overrides(pricing__commission_bp=9_000)
    result = service_fee(FeeInputs(500_000, _shop(15), _delivery("motorbike", 9_000), "web"), generous, RULES)
    assert result.service_fee_kobo == 0


@pytest.mark.parametrize("maps_cost", [0, 4_000, 13_000])
def test_maps_cost_is_passed_on_and_the_margin_holds(maps_cost: int) -> None:
    """Phase 2.2: `pricing.maps_cost_kobo` is a cost line; the customer pays it, Runns keeps ₦200 ± ₦10."""
    settings = SETTINGS.with_overrides(**{"pricing.maps_cost_kobo": maps_cost})
    base = service_fee(FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "web"), SETTINGS, RULES)
    result = service_fee(FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "web"), settings, RULES)
    assert result.cost_lines["maps"] == maps_cost
    assert abs(result.service_fee_kobo - base.service_fee_kobo - maps_cost) <= 1_000  # rounding to ₦10
    assert 19_000 <= result.profit_kobo <= 21_000


def test_web_checkout_fee_is_percent_plus_flat_on_everything_paid() -> None:
    result = service_fee(FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "web"), SETTINGS, RULES)
    paid = 2_000_000 + 150_000 + 150_000 + result.service_fee_kobo
    assert result.cost_lines["collection_fee"] == paid * 150 // 10_000 + 10_000


def test_a_card_link_on_whatsapp_is_priced_as_web_checkout() -> None:
    inputs = FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "whatsapp", collection_channel="web_checkout")
    web = service_fee(FeeInputs(2_000_000, _shop(8), _delivery("bicycle", 2_600), "web"), SETTINGS, RULES)
    card = service_fee(inputs, SETTINGS, RULES)
    assert card.cost_lines["collection_fee"] > web.cost_lines["collection_fee"] // 2
    assert 19_000 <= card.profit_kobo <= 21_000


def _with_vat(vat_bp: int) -> FeeRules:
    rules = dict(RULES._rules)
    for code in ("collection_fee.web_checkout", "collection_fee.dva"):
        rule = {**rules[code].rule.model_dump(), "vat_bp": vat_bp}
        rules[code] = ActiveRule(code, 1, parse_rule(code, rule))
    return FeeRules(rules)


# Every order type the app sells: (basket ₦, items, vehicle, metres, earners). Every order is
# priced for 2 earners from 4B: any order can be split between a shopper and a rider (§3.8).
# metres None: no place named, the flat zone fee; otherwise bands from the named place (§3.17).
ORDER_TYPES: list[tuple[int, int, str, int | None, int]] = [
    (5_000, 1, "walker", None, 2),
    (5_000, 1, "bicycle", None, 2),
    (5_000, 1, "motorbike", None, 2),
    (20_000, 8, "walker", None, 2),
    (20_000, 8, "bicycle", None, 2),
    (50_000, 15, "motorbike", None, 2),
    (120_000, 25, "motorbike", None, 2),
    (5_000, 1, "walker", 1_000, 2),
    (8_000, 4, "bicycle", 2_600, 2),
    (13_300, 6, "bicycle", 2_600, 2),
    (20_000, 8, "bicycle", 2_600, 2),
    (20_000, 8, "walker", 2_600, 2),
    (20_000, 8, "motorbike", 6_000, 2),
    (35_000, 12, "bicycle", 8_000, 2),
    (50_000, 15, "motorbike", 5_000, 2),
    (50_000, 15, "walker", 5_000, 2),
    (120_000, 25, "motorbike", 9_000, 2),
]


@pytest.mark.parametrize("vat_bp", [0, 750])
@pytest.mark.parametrize("collection", ["web_checkout", "dva"])
@pytest.mark.parametrize(("basket", "items", "vehicle", "metres", "earners"), ORDER_TYPES)
def test_unit_economics_every_order_type_on_both_collection_channels(
    basket: int, items: int, vehicle: str, metres: int | None, earners: int, collection: str, vat_bp: int
) -> None:
    """CLAUDE.md rule 17: ₦200 ± ₦10 and never below ₦190; when the commission alone covers
    every cost the service fee floors at ₦0 and the order may earn more."""
    channel = "web" if collection == "web_checkout" else "whatsapp"
    result = service_fee(
        FeeInputs(basket * 100, _shop(items), _delivery(vehicle, metres), channel, earners),  # type: ignore[arg-type]
        SETTINGS,
        _with_vat(vat_bp),
    )
    assert result.profit_kobo >= 19_000
    if result.service_fee_kobo > 0:
        assert result.profit_kobo <= 21_000


@pytest.mark.parametrize(("basket", "items", "vehicle", "metres", "earners"), ORDER_TYPES)
def test_web_worst_case_notices_keep_profit_at_190(
    basket: int, items: int, vehicle: str, metres: int | None, earners: int
) -> None:
    """The worst case is 2 customer SMS (offers never go by SMS since 4B). The price covers 1 SMS
    fallback plus 2 WhatsApp relays that aren't sent yet, so profit stays ≥ ₦190."""
    result = service_fee(
        FeeInputs(basket * 100, _shop(items), _delivery(vehicle, metres), "web", earners),  # type: ignore[arg-type]
        SETTINGS,
        RULES,
    )
    sms = SETTINGS.get_int("pricing.sms_cost_kobo")
    priced = SETTINGS.get_int("pricing.web.sms_fallbacks_per_order") * sms + SETTINGS.get_int(
        "pricing.web.agent_relays_per_order"
    ) * SETTINGS.get_int("pricing.message_cost_kobo")
    worst = SETTINGS.get_int("notify.max_sms_per_order") * sms
    assert result.profit_kobo - max(0, worst - priced) >= 19_000
