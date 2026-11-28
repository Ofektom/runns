"""Seed values from docs/system-design.md section 2 and the PRD fee section.

Money is integer kobo (₦1 = 100 kobo); rates are basis points (1% = 100 bp).
Geofences are placeholders until the real market boundaries are surveyed.
"""

from __future__ import annotations

from typing import Any

SETTINGS: list[tuple[str, Any, str]] = [
    ("pricing.target_margin_kobo", 20_000, "Target Runns profit per order after every cost (₦200)"),
    ("pricing.service_fee_rounding_kobo", 1_000, "Service fee rounds to the nearest ₦10, half up"),
    ("pricing.commission_bp", 1_500, "Runns commission on shopping + delivery fees (15%)"),
    ("pricing.customer_messages_per_order", 6, "Customer WhatsApp messages priced into each order"),
    ("pricing.message_cost_kobo", 1_400, "Cost of one billable WhatsApp message (~₦14)"),
    (
        "pricing.include_message_cost_in_free_tier",
        True,
        "Keep charging message cost while the 1,000 free messages last (builds the float)",
    ),
    ("pricing.ai_cost_kobo", 3_000, "AI list-parsing cost per order (₦30)"),
    ("pricing.payout_share_kobo", 1_000, "Share of the daily batched payout cost per order (~₦10)"),
    ("orders.min_basket_kobo", 500_000, "Minimum basket value (₦5,000)"),
    (
        "escrow.tranche_cap_kobo",
        {"T0": 1_000_000, "T1": 2_500_000, "T2": 6_000_000},
        "Tranche cap per agent tier (₦10,000 / ₦25,000 / ₦60,000)",
    ),
    (
        "escrow.dispatch_cap_multiplier",
        2,
        "A basket larger than this × an agent's tranche cap goes to a higher tier",
    ),
]

# (code, zone_slug or None, rule)
FEE_RULES: list[tuple[str, str | None, dict[str, Any]]] = [
    ("collection_fee", None, {"kind": "percent_cap", "rate_bp": 100, "cap_kobo": 30_000}),
    (
        # Paystack transfer fees: ₦10 up to ₦5,000; ₦25 from ₦5,001 to ₦50,000; ₦50 above ₦50,000.
        "transfer_fee",
        None,
        {
            "kind": "bands",
            "unit": "kobo",
            "bands": [
                {"min": 0, "max": 500_001, "amount_kobo": 1_000},
                {"min": 500_001, "max": 5_000_001, "amount_kobo": 2_500},
                {"min": 5_000_001, "max": None, "amount_kobo": 5_000},
            ],
        },
    ),
    ("stamp_duty", None, {"kind": "threshold", "threshold_kobo": 1_000_000, "amount_kobo": 5_000}),
    (
        "shopping_fee",
        None,
        {
            "kind": "bands",
            "unit": "items",
            "bands": [
                {"min": 1, "max": 6, "amount_kobo": 100_000},
                {"min": 6, "max": 13, "amount_kobo": 150_000},
                {"min": 13, "max": None, "amount_kobo": 200_000},
            ],
        },
    ),
    (
        # Distance cut-offs are approved placeholders; amounts are the PRD ranges.
        "delivery_fee.bicycle",
        "uyo",
        {
            "kind": "bands",
            "unit": "metres",
            "bands": [
                {"min": 0, "max": 2_000, "amount_kobo": 60_000},
                {"min": 2_000, "max": 3_000, "amount_kobo": 80_000},
                {"min": 3_000, "max": None, "amount_kobo": 100_000},
            ],
        },
    ),
    (
        "delivery_fee.motorbike",
        "uyo",
        {
            "kind": "bands",
            "unit": "metres",
            "bands": [
                {"min": 0, "max": 4_000, "amount_kobo": 100_000},
                {"min": 4_000, "max": 7_000, "amount_kobo": 140_000},
                {"min": 7_000, "max": None, "amount_kobo": 180_000},
            ],
        },
    ),
]


def _square(lon: float, lat: float, half: float) -> str:
    pts = [(lon - half, lat - half), (lon + half, lat - half), (lon + half, lat + half), (lon - half, lat + half)]
    pts.append(pts[0])
    return "POLYGON((" + ", ".join(f"{x:.6f} {y:.6f}" for x, y in pts) + "))"


PLACEHOLDER_NOTE = "TODO: placeholder geofence, replace with the surveyed boundary"

# Approximate centres; each geofence is a ~300 m square placeholder.
MARKETS: list[dict[str, Any]] = [
    {"slug": "itam", "name": "Itam Market", "wkt": _square(7.9010, 5.0450, 0.0015)},
    {"slug": "akpan-andem", "name": "Akpan Andem Market", "wkt": _square(7.9225, 5.0285, 0.0015)},
]

ZONES: list[dict[str, Any]] = [
    {
        "slug": "uyo",
        "name": "Uyo",
        "wkt": "MULTIPOLYGON(((7.85 4.97, 8.00 4.97, 8.00 5.10, 7.85 5.10, 7.85 4.97)))",
    },
]
