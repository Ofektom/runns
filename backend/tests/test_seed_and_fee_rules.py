"""Seed idempotency and the fee-rule shapes."""

from __future__ import annotations

import pyotp
import pytest
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import seed_data
from app.catalog.fee_rules import BandsRule, PercentCapRule, PercentFlatCapRule, ThresholdRule, validate_rule
from app.catalog.seed import run_seed
from app.core.config import get_settings
from tests.conftest import db_exec

COUNTS = {
    "settings": "SELECT count(*) FROM settings",
    "fee_rules": "SELECT count(*) FROM fee_rules",
    "markets": "SELECT count(*) FROM markets",
    "zones": "SELECT count(*) FROM zones",
    "admins": "SELECT count(*) FROM admin_users",
    "items": "SELECT count(*) FROM price_index_items WHERE is_sample",
}


def _counts() -> dict[str, object]:
    return {k: db_exec(q)[0][0] for k, q in COUNTS.items()}


async def test_seed_loads_everything_and_is_idempotent(session: AsyncSession) -> None:
    first = await run_seed(session, get_settings())
    assert first.owner_created
    assert first.otpauth_uri
    assert pyotp.parse_uri(first.otpauth_uri).secret == first.totp_secret
    assert _counts() == {
        "settings": len(seed_data.SETTINGS),
        "fee_rules": 12,
        "markets": 2,
        "zones": 1,
        "admins": 1,
        "items": 42,
    }

    second = await run_seed(session, get_settings())
    assert not second.owner_created
    assert second.otpauth_uri is None  # printed only once
    assert (second.settings_added, second.fee_rules_added, second.markets_added, second.zones_added) == (0, 0, 0, 0)
    assert second.sample_items_added == 0
    assert (first.sample_agents_added, second.sample_agents_added) == (2, 0)
    assert db_exec("SELECT tier FROM agents WHERE is_sample ORDER BY tier") == [("T0",), ("T1",)]
    assert _counts() == {
        "settings": len(seed_data.SETTINGS),
        "fee_rules": 12,
        "markets": 2,
        "zones": 1,
        "admins": 1,
        "items": 42,
    }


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
    web = PercentFlatCapRule.model_validate(rules["collection_fee.web_checkout"])
    assert [web.amount_for(k) for k in (249_999, 250_000, 2_000_000, 20_000_000)] == [3_749, 13_750, 40_000, 200_000]
    dva = PercentCapRule.model_validate(rules["collection_fee.dva"])
    assert [dva.amount_for(k) for k in (1_000_000, 5_000_000)] == [10_000, 30_000]
    assert PercentCapRule(rate_bp=100, cap_kobo=30_000, vat_bp=750).amount_for(5_000_000) == 32_250
    shopping = BandsRule.model_validate(rules["shopping_fee"])
    assert [shopping.amount_for(n) for n in (4, 5, 6, 12, 13, 40)] == [100_000] * 2 + [150_000] * 2 + [200_000] * 2

    # Delivery bands start from Uyo dispatch-rider prices (founder, 2026-12-04): motorbike is the base,
    # bicycle 25% less and walker 50% less at every distance, rounded to ₦50.
    bicycle = BandsRule.model_validate(rules["delivery_fee.bicycle"])
    motorbike = BandsRule.model_validate(rules["delivery_fee.motorbike"])
    walker = BandsRule.model_validate(rules["delivery_fee.walker"])
    assert [b.amount_kobo for b in motorbike.bands] == [150_000, 200_000, 250_000, 300_000]
    assert [b.amount_kobo for b in bicycle.bands] == [115_000, 150_000, 190_000, 225_000]
    assert [b.amount_kobo for b in walker.bands] == [75_000, 100_000, 125_000, 150_000]
    edges = (0, 1_999, 2_000, 3_999, 4_000, 6_999, 7_000, 10_000)
    assert [walker.amount_for(m) for m in edges] == [75_000] * 2 + [100_000] * 2 + [125_000] * 2 + [150_000] * 2
    # The typical §2 basket (8 items, bicycle, 2–4 km) is ₦3,000 of shopping + delivery fees.
    assert shopping.amount_for(8) + bicycle.amount_for(2_500) == 300_000

    zone_rules = db_exec("SELECT f.code FROM fee_rules f JOIN zones z ON z.id = f.zone_id WHERE z.slug = 'uyo'")
    assert {r[0] for r in zone_rules} == {
        "delivery_fee.bicycle",
        "delivery_fee.motorbike",
        "delivery_fee.walker",
        # No place named: one flat fee per vehicle (4B §3.17).
        "delivery_fee.bicycle.flat",
        "delivery_fee.motorbike.flat",
        "delivery_fee.walker.flat",
    }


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


def _square(lon: float, lat: float, half: float) -> list[list[list[float]]]:
    return [
        [
            [lon - half, lat - half],
            [lon + half, lat - half],
            [lon + half, lat + half],
            [lon - half, lat + half],
            [lon - half, lat - half],
        ]
    ]


def _geojson(features: list[dict[str, object]]) -> dict[str, object]:
    return {"type": "FeatureCollection", "features": features}


def _feature(kind: str, slug: str, name: str, coords: object, geom: str = "Polygon") -> dict[str, object]:
    return {
        "type": "Feature",
        "properties": {"kind": kind, "slug": slug, "name": name},
        "geometry": {"type": geom, "coordinates": coords},
    }


async def test_import_geo_replaces_placeholders_and_is_idempotent(session: AsyncSession) -> None:
    from app.catalog.import_geo import import_geojson

    await run_seed(session, get_settings())
    doc = _geojson(
        [
            _feature("market", "itam", "Itam Market", _square(7.9012, 5.0452, 0.002)),
            _feature("zone", "uyo", "Uyo", _square(7.92, 5.03, 0.07)),
            _feature("zone", "eket", "Eket", [_square(7.93, 4.64, 0.03)], "MultiPolygon"),
        ],
    )
    first = await import_geojson(session, doc)
    assert (first.markets_updated, first.zones_updated, first.zones_added) == (1, 1, 1)
    assert db_exec("SELECT notes FROM markets WHERE slug = 'itam'") == [(None,)]
    assert db_exec("SELECT notes IS NOT NULL FROM markets WHERE slug = 'akpan-andem'") == [(True,)]  # untouched
    assert db_exec("SELECT ST_GeometryType(area) FROM zones WHERE slug = 'uyo'") == [("ST_MultiPolygon",)]

    second = await import_geojson(session, doc)
    assert second.unchanged == 3
    assert (second.zones_added, second.zones_updated, second.markets_updated) == (0, 0, 0)


@pytest.mark.parametrize(
    ("feature", "message"),
    [
        (_feature("city", "x", "X", _square(7.9, 5.0, 0.01)), "kind"),
        (_feature("market", "x", "X", [_square(7.9, 5.0, 0.01)], "MultiPolygon"), "needs Polygon"),
        (_feature("zone", "", "X", _square(7.9, 5.0, 0.01)), "slug"),
        (_feature("market", "x", "X", [[[7.9, 5.0], [7.91, 5.01], [7.91, 5.0], [7.9, 5.01], [7.9, 5.0]]]), "valid"),
    ],
)
async def test_import_geo_rejects_bad_features(session: AsyncSession, feature: dict[str, object], message: str) -> None:
    from app.catalog.import_geo import GeoImportError, import_geojson

    with pytest.raises(GeoImportError, match=message):
        await import_geojson(session, _geojson([feature]))
