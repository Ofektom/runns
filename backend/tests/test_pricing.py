"""Cost-plus service fee: the system-design §2 samples per channel, tranches and edges."""

from __future__ import annotations

import pytest

from app.catalog.config_store import default_fee_rules, default_settings
from app.pricing.service_fee import FeeInputs, plan_tranches, service_fee

SETTINGS = default_settings()
RULES = default_fee_rules()


def _shop(items: int) -> int:
    return RULES.bands("shopping_fee").amount_for(items)


def _delivery(vehicle: str, metres: int) -> int:
    return RULES.bands(f"delivery_fee.{vehicle}").amount_for(metres)


# (sample, basket ₦, items, vehicle, metres, earners, channel,
#  tranches ₦, variable cost kobo, service fee ₦, customer extra ₦, profit kobo)
SAMPLES = [
    ("small", 8_000, 4, "bicycle", 2_600, 1, "whatsapp", (8_000,), 25_480, 80, 2_580, 20_020),
    ("small", 8_000, 4, "bicycle", 2_600, 1, "web", (8_000,), 22_850, 50, 2_550, 19_650),
    ("wireframe", 13_300, 6, "bicycle", 2_600, 1, "whatsapp", (10_000, 3_300), 37_320, 120, 3_120, 19_680),
    ("wireframe", 13_300, 6, "bicycle", 2_600, 1, "web", (10_000, 3_300), 34_700, 100, 3_100, 20_300),
    ("typical", 20_000, 8, "bicycle", 2_600, 1, "whatsapp", (10_000, 10_000), 50_660, 260, 3_260, 20_340),
    ("typical", 20_000, 8, "bicycle", 2_600, 1, "web", (10_000, 10_000), 48_030, 230, 3_230, 19_970),
    ("large", 50_000, 15, "motorbike", 5_000, 1, "whatsapp", (25_000, 25_000), 57_400, 100, 4_600, 20_100),
    ("large", 50_000, 15, "motorbike", 5_000, 1, "web", (25_000, 25_000), 54_800, 70, 4_570, 19_700),
    ("large", 50_000, 15, "walker", 5_000, 2, "whatsapp", (25_000, 25_000), 58_400, 300, 3_550, 20_350),
    ("large", 50_000, 15, "walker", 5_000, 2, "web", (25_000, 25_000), 55_800, 270, 3_520, 19_950),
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


def test_collection_fee_includes_the_service_fee() -> None:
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
    assert huge.cost_lines["collection_fee"] == 30_000  # capped at ₦300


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
