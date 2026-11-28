"""Seed idempotency and the fee-rule shapes."""

from __future__ import annotations

import pyotp
import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.fee_rules import BandsRule, PercentCapRule, ThresholdRule, validate_rule
from app.catalog.seed import run_seed
from app.core.config import get_settings
from tests.conftest import db_exec

COUNTS = {
    "settings": "SELECT count(*) FROM settings",
    "fee_rules": "SELECT count(*) FROM fee_rules",
    "markets": "SELECT count(*) FROM markets",
    "zones": "SELECT count(*) FROM zones",
    "admins": "SELECT count(*) FROM admin_users",
}


def _counts() -> dict[str, object]:
    return {k: db_exec(q)[0][0] for k, q in COUNTS.items()}


async def test_seed_loads_everything_and_is_idempotent(session: AsyncSession) -> None:
    first = await run_seed(session, get_settings())
    assert first.owner_created
    assert first.otpauth_uri
    assert pyotp.parse_uri(first.otpauth_uri).secret == first.totp_secret
    assert _counts() == {"settings": 11, "fee_rules": 6, "markets": 2, "zones": 1, "admins": 1}

    second = await run_seed(session, get_settings())
    assert not second.owner_created
    assert second.otpauth_uri is None  # printed only once
    assert (second.settings_added, second.fee_rules_added, second.markets_added, second.zones_added) == (0, 0, 0, 0)
    assert _counts() == {"settings": 11, "fee_rules": 6, "markets": 2, "zones": 1, "admins": 1}


async def test_seed_keeps_admin_edits(session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    db_exec("UPDATE settings SET value = '25000'::jsonb WHERE key = 'pricing.target_margin_kobo'")
    await run_seed(session, get_settings())
    assert db_exec("SELECT value FROM settings WHERE key = 'pricing.target_margin_kobo'")[0][0] == 25000


async def test_seeded_values_match_the_design(session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    settings = dict(db_exec("SELECT key, value FROM settings"))
    assert settings["pricing.target_margin_kobo"] == 20_000
    assert settings["pricing.message_cost_kobo"] == 1_400
    assert settings["orders.min_basket_kobo"] == 500_000
    assert settings["escrow.tranche_cap_kobo"] == {"T0": 1_000_000, "T1": 2_500_000, "T2": 6_000_000}

    rules = dict(db_exec("SELECT code, rule FROM fee_rules"))
    transfer = BandsRule.model_validate(rules["transfer_fee"])
    assert [transfer.amount_for(k) for k in (500_000, 500_001, 5_000_000, 5_000_001)] == [1_000, 2_500, 2_500, 5_000]
    stamp = ThresholdRule.model_validate(rules["stamp_duty"])
    assert (stamp.amount_for(999_999), stamp.amount_for(1_000_000)) == (0, 5_000)
    collection = PercentCapRule.model_validate(rules["collection_fee"])
    assert (collection.rate_bp, collection.cap_kobo) == (100, 30_000)
    shopping = BandsRule.model_validate(rules["shopping_fee"])
    assert [shopping.amount_for(n) for n in (4, 5, 6, 12, 13, 40)] == [100_000] * 2 + [150_000] * 2 + [200_000] * 2

    # Delivery bands sit inside the PRD ranges (bicycle ₦600–₦1,000, motorbike ₦1,000–₦1,800).
    bicycle = BandsRule.model_validate(rules["delivery_fee.bicycle"])
    motorbike = BandsRule.model_validate(rules["delivery_fee.motorbike"])
    assert [b.amount_kobo for b in bicycle.bands] == [60_000, 80_000, 100_000]
    assert [b.amount_kobo for b in motorbike.bands] == [100_000, 140_000, 180_000]
    assert [bicycle.amount_for(m) for m in (0, 1_999, 2_000, 2_999, 3_000, 9_000)] == [60_000] * 2 + [80_000] * 2 + [
        100_000
    ] * 2
    # The typical §2 basket (8 items, bicycle, 2–3 km) is ₦2,300 of shopping + delivery fees.
    assert shopping.amount_for(8) + bicycle.amount_for(2_500) == 230_000

    zone_rules = db_exec("SELECT f.code FROM fee_rules f JOIN zones z ON z.id = f.zone_id WHERE z.slug = 'uyo'")
    assert {r[0] for r in zone_rules} == {"delivery_fee.bicycle", "delivery_fee.motorbike"}


async def test_markets_are_placeholder_polygons_inside_the_zone(session: AsyncSession) -> None:
    await run_seed(session, get_settings())
    rows = db_exec(
        "SELECT m.slug, ST_Within(m.geofence, z.area), m.notes FROM markets m CROSS JOIN zones z ORDER BY m.slug"
    )
    assert [r[0] for r in rows] == ["akpan-andem", "itam"]
    assert all(r[1] for r in rows)
    assert all("TODO" in r[2] for r in rows)


async def test_seed_without_owner_email(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OWNER_EMAIL")
    get_settings.cache_clear()
    report = await run_seed(session, get_settings())
    assert not report.owner_created
    assert report.notes


def test_bands_must_be_contiguous_and_open_ended() -> None:
    with pytest.raises(ValidationError, match="contiguous"):
        BandsRule.model_validate(
            {
                "unit": "items",
                "bands": [{"min": 0, "max": 5, "amount_kobo": 1}, {"min": 6, "max": None, "amount_kobo": 2}],
            }
        )
    with pytest.raises(ValidationError, match="open-ended"):
        BandsRule.model_validate({"unit": "items", "bands": [{"min": 0, "max": 5, "amount_kobo": 1}]})


def test_validate_rule_rejects_unknown_codes_and_floats() -> None:
    with pytest.raises(ValueError, match="unknown"):
        validate_rule("mystery_fee", {})
    with pytest.raises(ValidationError):
        validate_rule("stamp_duty", {"kind": "threshold", "threshold_kobo": 1_000_000, "amount_kobo": 50.5})
