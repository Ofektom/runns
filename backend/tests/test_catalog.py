"""Price index: CSV import, medians and fallbacks, matching, autocomplete and the admin read."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole
from app.catalog.config_store import default_settings
from app.catalog.maps import GeoPoint, StraightLineMaps, load_markets, nearest, sample_markets
from app.catalog.price_import import PriceImportError, import_csv, parse_naira_to_kobo
from app.catalog.price_index import get_index, invalidate_cache, load_index, sample_index
from app.catalog.seed import run_seed
from app.core.config import get_settings
from tests.conftest import db_exec
from tests.factories import make_admin, sign_in

CSV = b"""name,aliases,unit,price_itam,price_akpan_andem
Ugwu,ugu|ikong ubong,bunch,600,550
"Garri, white",garri|gari,paint,"3,200",
Stockfish head,okporoko head|stockfish,piece,"\xe2\x82\xa64,500",4400
"""


@pytest.fixture(autouse=True)
def _fresh_index() -> None:
    invalidate_cache()


async def _seeded(session: AsyncSession) -> None:
    await run_seed(session, get_settings())


def test_naira_parsing() -> None:
    assert parse_naira_to_kobo("1,200") == 120_000
    assert parse_naira_to_kobo("₦1200.5") == 120_050
    assert parse_naira_to_kobo("  ") is None
    with pytest.raises(PriceImportError):
        parse_naira_to_kobo("about 1k")


async def test_import_prices_is_idempotent_and_replaces_samples(session: AsyncSession) -> None:
    await _seeded(session)
    first = await import_csv(session, CSV)
    assert (first.items_added, first.items_updated, first.observations_added) == (1, 2, 5)
    again = await import_csv(session, CSV)
    assert (again.items_added, again.items_updated, again.observations_added) == (0, 0, 0)
    assert db_exec("SELECT is_sample, aliases FROM price_index_items WHERE slug = 'ugwu'") == [
        (False, ["ugu", "ikong ubong"])
    ]
    # The index median now mixes the sample (₦500) and imported (₦600) Itam prices.
    index = await load_index(session, default_settings())
    assert index.by_slug["stockfish-head"].price("itam").price_kobo == 450_000  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"name,unit\nUgwu,bunch\n", "missing columns"),
        (b"name,aliases,unit,price_itam,price_akpan_andem\nUgwu,,bunch,cheap,\n", "line 2"),
        (b"name,aliases,unit,price_itam,price_akpan_andem\nUgwu,,bunch,1,\nugwu,,bunch,2,\n", "twice"),
        (b"name,aliases,unit,price_itam,price_akpan_andem\nUgwu,,,1,\n", "unit is required"),
    ],
)
async def test_import_prices_rejects_bad_files(session: AsyncSession, content: bytes, message: str) -> None:
    await _seeded(session)
    with pytest.raises(PriceImportError, match=message):
        await import_csv(session, content)


async def test_median_and_fallbacks(session: AsyncSession) -> None:
    await _seeded(session)
    item = db_exec("SELECT id FROM price_index_items WHERE slug = 'crayfish'")[0][0]
    itam = db_exec("SELECT id FROM markets WHERE slug = 'itam'")[0][0]
    for price, age in ((130_000, "1 day"), (140_000, "2 days"), (999_900, "40 days")):
        db_exec(
            "INSERT INTO price_observations (id, item_id, market_id, price_kobo, source, observed_at) "
            "VALUES (gen_random_uuid(), %s, %s, %s, 'admin', now() - %s::interval)",
            item,
            itam,
            price,
            age,
        )
    index = await load_index(session, default_settings())
    price = index.by_slug["crayfish"].price("itam")
    assert price is not None
    assert (price.price_kobo, price.stale) == (
        130_000,
        False,
    )  # median of 120k (sample), 130k, 140k; 40-day one ignored
    # Fewer recent prices at Itam than the area rule needs: the Uyo-wide median is used.
    uyo_wide = index.by_slug["crayfish"].price("itam", 4)
    assert uyo_wide is not None
    assert uyo_wide.basis == "uyo"
    assert index.by_slug["crayfish"].price("itam", 3).basis == "market"  # type: ignore[union-attr]
    # No Itam price at all: the Uyo-wide median (never another single market).
    db_exec(
        "DELETE FROM price_observations WHERE item_id = (SELECT id FROM price_index_items WHERE slug = 'ugwu') "
        "AND market_id = %s",
        itam,
    )
    index = await load_index(session, default_settings())
    ugwu = index.by_slug["ugwu"].price("itam")
    assert ugwu is not None
    assert ugwu.market_slug == "uyo"
    # Only old prices left: used, but flagged stale.
    db_exec("UPDATE price_observations SET observed_at = now() - '60 days'::interval")
    index = await load_index(session, default_settings())
    assert index.by_slug["egusi"].price("itam").stale  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("phrase", "slug"),
    [
        ("ugwu", "ugwu"),
        ("ugu", "ugwu"),
        ("Ikong ubong", "ugwu"),
        ("tomatos", "tomatoes"),
        ("fresh tomatoes", "tomatoes"),
        ("ground crayfish", "crayfish-ground"),
        ("crayfish", "crayfish"),
        ("yellow garri", "garri-yellow"),
        ("garri", "garri-white"),
        ("palm oil", "palm-oil"),
        ("red oil", "palm-oil"),
        ("periwinkle", "periwinkle"),
        ("perriwinkle", "periwinkle"),
        ("okro", "okra"),
    ],
)
async def test_match_names_aliases_and_typos(session: AsyncSession, phrase: str, slug: str) -> None:
    await _seeded(session)
    index = await get_index(session, default_settings())
    match = index.match(phrase, threshold=85)
    assert match is not None
    assert match.item.slug == slug


@pytest.mark.parametrize("phrase", ["stockfish head medium", "phone charger", "big pot", "pampers"])
async def test_no_wild_guesses(session: AsyncSession, phrase: str) -> None:
    await _seeded(session)
    index = await get_index(session, default_settings())
    assert index.match(phrase, threshold=85) is None


async def test_autocomplete(client: httpx.AsyncClient, session: AsyncSession) -> None:
    await _seeded(session)
    # Prices come from the market nearest the delivery spot (here Itam); none is ever named.
    r = await client.get("/v1/catalog/items", params={"q": "cray", "lat": 5.045, "lng": 7.901})
    assert r.status_code == 200
    items = r.json()["items"]
    assert [i["slug"] for i in items[:2]] == ["crayfish", "crayfish-ground"]
    crayfish_id = items[0].pop("id")
    assert items[0] == {
        "slug": "crayfish",
        "name": "Crayfish",
        "unit": "mudu",
        "category": "fish",
        "price_kobo": 115_000,  # Itam has one sample price (< 3), so the Uyo-wide median
        "is_sample": True,
    }
    r = await client.get("/v1/catalog/items", params={"q": "ikong"})
    assert r.json()["items"][0]["slug"] in {"ugwu", "waterleaf"}

    # The list screen's running total uses the server's estimate: 2 mudu × ₦1,150 + 10% -> ₦2,500.
    r = await client.post(
        "/v1/catalog/estimate",
        json={"lat": 5.045, "lng": 7.901, "items": [{"item_id": crayfish_id, "quantity_milli": 2000}]},
    )
    assert r.json() == [{"item_id": crayfish_id, "unit_price_kobo": 115_000, "est_kobo": 250_000}]


async def test_admin_price_index_needs_a_reader_role(client: httpx.AsyncClient, session: AsyncSession) -> None:
    await _seeded(session)
    assert (await client.get("/v1/admin/price-index")).status_code == 401
    _, secret = await make_admin(session, "support@example.com", AdminRole.support)
    support = await sign_in(client, "support@example.com", secret)
    assert (await client.get("/v1/admin/price-index", headers=support.headers)).status_code == 403
    _, secret = await make_admin(session, "finance@example.com", AdminRole.finance)
    finance = await sign_in(client, "finance@example.com", secret)
    r = await client.get("/v1/admin/price-index", headers=finance.headers)
    assert r.status_code == 200
    body = r.json()
    assert body["markets"] == ["akpan-andem", "itam"]
    garri = next(i for i in body["items"] if i["slug"] == "garri-white")
    assert garri["unit_aliases"] == ["paint bucket", "paint rubber", "paint"]
    assert {p["market"]: p["price_kobo"] for p in garri["prices"]} == {"akpan-andem": 300_000, "itam": 310_000}


async def test_markets_and_distances_match_postgis(session: AsyncSession) -> None:
    await _seeded(session)
    markets = await load_markets(session)
    assert [(m.slug, m.name) for m in markets] == [(m.slug, m.name) for m in sample_markets()]
    for loaded, sample in zip(markets, sample_markets(), strict=True):
        assert abs(loaded.point.lat - sample.point.lat) < 1e-6
        assert abs(loaded.point.lng - sample.point.lng) < 1e-6
    maps = StraightLineMaps.from_settings(default_settings())
    pin = GeoPoint(5.0377, 7.9128)
    for market in markets:
        sql = (
            "SELECT ST_Distance(ST_SetSRID(ST_MakePoint(:a_lng, :a_lat), 4326)::geography,"
            " ST_SetSRID(ST_MakePoint(:b_lng, :b_lat), 4326)::geography)"
        )
        args = {"a_lng": market.point.lng, "a_lat": market.point.lat, "b_lng": pin.lng, "b_lat": pin.lat}
        postgis = (await session.execute(text(sql), args)).scalar_one()
        assert maps.distance_m(market.point, pin) == pytest.approx(postgis * 1.3, rel=0.005)
    closest, metres = nearest(markets, pin, maps)
    assert closest.slug == "akpan-andem"
    assert metres > 0


def test_sample_index_mirrors_the_seeded_items() -> None:
    index = sample_index()
    garri = index.by_slug["garri-white"]
    assert garri.price("itam") is not None
    assert garri.price("itam").price_kobo == 310_000  # type: ignore[union-attr]
    assert all(item.is_sample for item in index.items)
