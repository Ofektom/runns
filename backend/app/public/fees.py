"""Fee bands in plain words for the website's pricing page, and a worked example priced
by the same code as a real quote (so the page never drifts from the seed)."""

from __future__ import annotations

from typing import Any

from app.catalog.config_store import FeeRules, SettingsView
from app.catalog.fee_rules import Band
from app.pricing.service_fee import FeeInputs, service_fee

VEHICLES = ("bicycle", "motorbike", "walker")

# The pricing page's example (wireframe website-pricing): 6 items, 2.6 km, by bicycle.
EXAMPLE_ITEMS = 6
EXAMPLE_DISTANCE_M = 2_600
EXAMPLE_VEHICLE = "bicycle"
EXAMPLE_BASKET_KOBO = 1_330_000


def items_label(band: Band) -> str:
    if band.max is None:
        return f"{band.min} items or more"
    last = band.max - 1
    return f"{band.min} item" if last == band.min == 1 else f"{band.min} to {last} items"


def _km(metres: int) -> str:
    km = metres / 1000
    return f"{km:g} km"


def metres_label(band: Band) -> str:
    if band.min == 0 and band.max is not None:
        return f"under {_km(band.max)}"
    if band.max is None:
        return f"over {_km(band.min)}"
    return f"{_km(band.min).removesuffix(' km')} to {_km(band.max)}"


def example(settings: SettingsView, rules: FeeRules) -> dict[str, Any]:
    shopping = rules.bands("shopping_fee").amount_for(EXAMPLE_ITEMS)
    delivery = rules.bands(f"delivery_fee.{EXAMPLE_VEHICLE}").amount_for(EXAMPLE_DISTANCE_M)
    fee = service_fee(
        FeeInputs(
            basket_kobo=EXAMPLE_BASKET_KOBO, shopping_fee_kobo=shopping, delivery_fee_kobo=delivery, channel="web"
        ),
        settings,
        rules,
    )
    return {
        "items": EXAMPLE_ITEMS,
        "distance_m": EXAMPLE_DISTANCE_M,
        "vehicle": EXAMPLE_VEHICLE,
        "basket_kobo": EXAMPLE_BASKET_KOBO,
        "shopping_fee_kobo": shopping,
        "delivery_fee_kobo": delivery,
        "service_fee_kobo": fee.service_fee_kobo,
        "total_kobo": EXAMPLE_BASKET_KOBO + shopping + delivery + fee.service_fee_kobo,
    }
