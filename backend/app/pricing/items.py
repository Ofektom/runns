"""Per-item pricing shared by run types and the public list screen."""

from __future__ import annotations

from app.catalog.config_store import SettingsView
from app.pricing.service_fee import round_half_up


def type_b_estimate(unit_price_kobo: int, quantity_milli: int, settings: SettingsView) -> tuple[int, int]:
    """(estimate, buffer): index price × quantity × (1 + pricing.type_b_buffer_bp), rounded to
    pricing.type_b_round_kobo. The buffer is what the estimate adds over the plain price."""
    raw = unit_price_kobo * quantity_milli // 1_000
    buffered = raw * (10_000 + settings.get_int("pricing.type_b_buffer_bp")) // 10_000
    estimate = round_half_up(buffered, settings.get_int("pricing.type_b_round_kobo"))
    return estimate, estimate - raw
