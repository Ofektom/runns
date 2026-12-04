"""Load price-index items and observations: the seeded samples and `make import-prices FILE=...`.

CSV columns: name, aliases (pipe-separated), unit, price_itam, price_akpan_andem. One row per
item and unit: garri by the cup and garri by the custard bucket are two rows with the same name.
Units are the city's market words and are never converted. Prices are naira ("1,200", "₦1200"
and "1200" all work); a blank price means none observed. Optional columns: category,
est_weight_g (of one unit), unit_aliases (pipe-separated), city (default `uyo`).

Idempotent: items are upserted by slug and units by (item, city, unit), and observations carry
the file's SHA-256 as their batch, so importing the same file twice adds nothing.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import unicodedata
import uuid
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog import seed_data
from app.catalog.models import ItemUnit, Market, PriceIndexItem, PriceObservation
from app.core.ids import uuid7

MARKET_COLUMNS = {"price_itam": "itam", "price_akpan_andem": "akpan-andem"}
REQUIRED_COLUMNS = {"name", "aliases", "unit", *MARKET_COLUMNS}
DEFAULT_WEIGHT_G = 500


class PriceImportError(ValueError):
    pass


def normalize(text: str) -> str:
    """Lowercase ASCII words separated by single spaces (for slugs and matching)."""
    decomposed = unicodedata.normalize("NFKD", text)
    ascii_text = decomposed.encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", ascii_text).strip()


def slugify(text: str) -> str:
    return normalize(text).replace(" ", "-")


def parse_naira_to_kobo(raw: str) -> int | None:
    cleaned = raw.strip().replace("₦", "").replace(",", "").replace("NGN", "").strip()
    if not cleaned:
        return None
    if not re.fullmatch(r"\d+(\.\d{1,2})?", cleaned):
        raise PriceImportError(f"not a naira amount: {raw!r}")
    naira, _, kobo = cleaned.partition(".")
    return int(naira) * 100 + int((kobo + "00")[:2])


@dataclass(frozen=True)
class UnitRow:
    city: str
    name: str
    aliases: list[str]
    est_weight_g: int | None
    prices_kobo: dict[str, int]  # market slug -> price of one unit


@dataclass(frozen=True)
class ItemRow:
    slug: str
    name: str
    aliases: list[str]
    category: str
    units: list[UnitRow]  # the usual unit first


@dataclass
class PriceImportReport:
    items_added: int = 0
    items_updated: int = 0
    units_added: int = 0
    observations_added: int = 0
    rows: int = 0
    notes: list[str] = field(default_factory=list)


def _split(raw: str | None) -> list[str]:
    return [a.strip() for a in (raw or "").split("|") if a.strip()]


def parse_csv(content: bytes) -> list[ItemRow]:
    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    columns = {c.strip() for c in (reader.fieldnames or [])}
    missing = REQUIRED_COLUMNS - columns
    if missing:
        raise PriceImportError(f"missing columns: {', '.join(sorted(missing))}")
    items: dict[str, ItemRow] = {}
    seen: set[tuple[str, str, str]] = set()
    for line, raw in enumerate(reader, start=2):
        rec = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
        if not rec["name"]:
            continue
        slug = slugify(rec["name"])
        if not rec["unit"]:
            raise PriceImportError(f"line {line}: unit is required")
        city = slugify(rec.get("city") or "") or seed_data.SAMPLE_CITY
        key = (slug, city, normalize(rec["unit"]))
        if key in seen:
            raise PriceImportError(f"line {line}: {rec['name']} by the {rec['unit']} appears twice")
        seen.add(key)
        try:
            prices = {
                market: kobo
                for column, market in MARKET_COLUMNS.items()
                if (kobo := parse_naira_to_kobo(rec[column])) is not None
            }
        except PriceImportError as exc:
            raise PriceImportError(f"line {line}: {exc}") from None
        weight = rec.get("est_weight_g") or ""
        unit = UnitRow(
            city=city,
            name=rec["unit"],
            aliases=_split(rec.get("unit_aliases")),
            est_weight_g=int(weight) if weight.isdigit() else None,
            prices_kobo=prices,
        )
        if slug in items:
            items[slug].units.append(unit)
            continue
        items[slug] = ItemRow(
            slug=slug,
            name=rec["name"],
            aliases=_split(rec["aliases"]),
            category=rec.get("category") or "other",
            units=[unit],
        )
    return list(items.values())


def sample_rows() -> list[ItemRow]:
    return [
        ItemRow(
            slug=slug,
            name=name,
            aliases=aliases,
            category=category,
            units=[
                UnitRow(
                    city=seed_data.SAMPLE_CITY,
                    name=unit,
                    aliases=list(unit_aliases),
                    est_weight_g=weight,
                    prices_kobo={"itam": itam * 100, "akpan-andem": akpan * 100},
                )
                for unit, unit_aliases, weight, itam, akpan in units
            ],
        )
        for slug, name, aliases, category, units in seed_data.SAMPLE_ITEMS
    ]


async def upsert_prices(
    session: AsyncSession, rows: list[ItemRow], *, source: str, batch: str, is_sample: bool
) -> PriceImportReport:
    """Few round trips: one read each of existing items and units, bulk inserts for the rest."""
    report = PriceImportReport(rows=sum(len(r.units) for r in rows))
    markets = {m.slug: m.id for m in (await session.execute(select(Market))).scalars()}
    for wanted in {m for r in rows for u in r.units for m in u.prices_kobo}:
        if wanted not in markets:
            raise PriceImportError(f"market {wanted} does not exist (run make seed first)")
    slugs = [r.slug for r in rows]
    existing = {
        i.slug: i
        for i in (await session.execute(select(PriceIndexItem).where(PriceIndexItem.slug.in_(slugs)))).scalars()
    }
    new_rows = [r for r in rows if r.slug not in existing]
    if new_rows:
        inserted = await session.execute(
            pg_insert(PriceIndexItem)
            .values(
                [
                    {
                        "id": uuid7(),
                        "slug": r.slug,
                        "name": r.name,
                        "aliases": r.aliases,
                        "category": r.category,
                        "is_sample": is_sample,
                    }
                    for r in new_rows
                ]
            )
            .on_conflict_do_nothing(index_elements=["slug"])
            .returning(PriceIndexItem.slug, PriceIndexItem.id)
        )
        report.items_added = len(inserted.all())
    if not is_sample:
        # Real data replaces sample data; sample seeding never overwrites a real item.
        for row in rows:
            item = existing.get(row.slug)
            if item is None:
                continue
            if item.name != row.name or list(item.aliases) != row.aliases or item.is_sample:
                item.name, item.aliases, item.is_sample = row.name, row.aliases, False
                if row.category != "other":
                    item.category = row.category
                report.items_updated += 1
        await session.flush()
    found = await session.execute(
        select(PriceIndexItem.slug, PriceIndexItem.id, PriceIndexItem.is_sample).where(PriceIndexItem.slug.in_(slugs))
    )
    items = {str(r.slug): (r.id, bool(r.is_sample)) for r in found.all()}
    unit_ids = await _upsert_units(session, rows, items, is_sample, report)
    observations = [
        {
            "id": uuid7(),
            "item_id": items[row.slug][0],
            "unit_id": unit_ids[(row.slug, unit.city, normalize(unit.name))],
            "market_id": markets[market_slug],
            "price_kobo": price,
            "source": source,
            "import_batch": batch,
        }
        for row in rows
        for unit in row.units
        if (row.slug, unit.city, normalize(unit.name)) in unit_ids
        for market_slug, price in unit.prices_kobo.items()
    ]
    if observations:
        added = await session.execute(
            pg_insert(PriceObservation)
            .values(observations)
            .on_conflict_do_nothing(constraint="uq_price_observations_unit_batch")
            .returning(PriceObservation.id)
        )
        report.observations_added = len(added.all())
    await session.commit()
    from app.catalog.price_index import invalidate_cache

    invalidate_cache()
    return report


async def _upsert_units(
    session: AsyncSession,
    rows: list[ItemRow],
    items: dict[str, tuple[uuid.UUID, bool]],
    is_sample: bool,
    report: PriceImportReport,
) -> dict[tuple[str, str, str], uuid.UUID]:
    """Each row's units, added or updated; (slug, city, unit) -> unit id. A real import updates
    any item it names; sample seeding only touches sample items, and there it also retires the
    units the samples no longer list (so `seed` moves a sample catalog to the city's words)."""
    item_ids = [item_id for item_id, _ in items.values()]
    current: dict[tuple[uuid.UUID, str, str], ItemUnit] = {
        (u.item_id, u.city, normalize(u.name)): u
        for u in (await session.execute(select(ItemUnit).where(ItemUnit.item_id.in_(item_ids)))).scalars()
    }
    # Another name for a unit ("paint" for Uyo's custard bucket) is that unit, not a new one.
    by_alias: dict[tuple[uuid.UUID, str, str], ItemUnit] = {
        (u.item_id, u.city, normalize(alias)): u for u in current.values() for alias in u.aliases
    }
    out: dict[tuple[str, str, str], uuid.UUID] = {}
    for row in rows:
        item_id, item_is_sample = items[row.slug]
        if is_sample and not item_is_sample:
            continue  # a real item keeps its real units and prices
        listed: set[tuple[uuid.UUID, str, str]] = set()
        for position, unit in enumerate(row.units):
            key = (item_id, unit.city, normalize(unit.name))
            weight = unit.est_weight_g or DEFAULT_WEIGHT_G
            found = current.get(key)
            if found is None and not is_sample and key in by_alias:
                found = by_alias[key]
                listed.add((item_id, found.city, normalize(found.name)))
                out[(row.slug, unit.city, normalize(unit.name))] = found.id
                continue
            listed.add(key)
            if found is None:
                found = ItemUnit(
                    id=uuid7(),
                    item_id=item_id,
                    city=unit.city,
                    name=unit.name,
                    aliases=unit.aliases,
                    est_weight_g=weight,
                    position=position,
                )
                session.add(found)
                current[key] = found
                report.units_added += 1
            else:
                found.name, found.position, found.is_active = unit.name, position, True
                if unit.aliases or is_sample:
                    found.aliases = unit.aliases
                if unit.est_weight_g is not None or is_sample:
                    found.est_weight_g = weight
            out[(row.slug, unit.city, normalize(unit.name))] = found.id
        if is_sample:
            cities = {u.city for u in row.units}
            for key, unit_row in current.items():
                if key[0] == item_id and key[1] in cities and key not in listed:
                    unit_row.is_active = False
    await session.flush()
    return out


async def import_csv(session: AsyncSession, content: bytes) -> PriceImportReport:
    rows = parse_csv(content)
    batch = hashlib.sha256(content).hexdigest()
    return await upsert_prices(session, rows, source="import", batch=batch, is_sample=False)


async def seed_samples(session: AsyncSession) -> PriceImportReport:
    return await upsert_prices(
        session, sample_rows(), source="sample", batch=seed_data.SAMPLE_IMPORT_BATCH, is_sample=True
    )
