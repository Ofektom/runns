"""Load price-index items and observations: the seeded samples and `make import-prices FILE=...`.

CSV columns: name, aliases (pipe-separated), unit, price_itam, price_akpan_andem. Prices
are naira ("1,200", "₦1200" and "1200" all work); a blank price means none observed.
Optional columns: category, est_weight_g, unit_aliases (pipe-separated).

Idempotent: items are upserted by slug, and observations carry the file's SHA-256 as
their batch, so importing the same file twice adds nothing.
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
from app.catalog.models import Market, PriceIndexItem, PriceObservation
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
class ItemRow:
    slug: str
    name: str
    aliases: list[str]
    unit: str
    unit_aliases: list[str]
    category: str
    est_weight_g: int | None
    prices_kobo: dict[str, int]  # market slug -> price


@dataclass
class PriceImportReport:
    items_added: int = 0
    items_updated: int = 0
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
    rows: list[ItemRow] = []
    seen: set[str] = set()
    for line, raw in enumerate(reader, start=2):
        rec = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
        if not rec["name"]:
            continue
        slug = slugify(rec["name"])
        if slug in seen:
            raise PriceImportError(f"line {line}: {rec['name']} appears twice")
        seen.add(slug)
        if not rec["unit"]:
            raise PriceImportError(f"line {line}: unit is required")
        try:
            prices = {
                market: kobo
                for column, market in MARKET_COLUMNS.items()
                if (kobo := parse_naira_to_kobo(rec[column])) is not None
            }
        except PriceImportError as exc:
            raise PriceImportError(f"line {line}: {exc}") from None
        weight = rec.get("est_weight_g") or ""
        rows.append(
            ItemRow(
                slug=slug,
                name=rec["name"],
                aliases=_split(rec["aliases"]),
                unit=rec["unit"],
                unit_aliases=_split(rec.get("unit_aliases")),
                category=rec.get("category") or "other",
                est_weight_g=int(weight) if weight.isdigit() else None,
                prices_kobo=prices,
            )
        )
    return rows


def sample_rows() -> list[ItemRow]:
    return [
        ItemRow(
            slug=slug,
            name=name,
            aliases=aliases,
            unit=unit,
            unit_aliases=unit_aliases,
            category=category,
            est_weight_g=weight,
            prices_kobo={"itam": itam * 100, "akpan-andem": akpan * 100},
        )
        for slug, name, aliases, unit, unit_aliases, category, weight, itam, akpan in seed_data.SAMPLE_ITEMS
    ]


async def upsert_prices(
    session: AsyncSession, rows: list[ItemRow], *, source: str, batch: str, is_sample: bool
) -> PriceImportReport:
    """Few round trips: one read of existing items, one bulk insert each for new items and prices."""
    report = PriceImportReport(rows=len(rows))
    markets = {m.slug: m.id for m in (await session.execute(select(Market))).scalars()}
    for wanted in {m for r in rows for m in r.prices_kobo}:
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
                        "unit": r.unit,
                        "unit_aliases": r.unit_aliases,
                        "category": r.category,
                        "est_weight_g": r.est_weight_g or DEFAULT_WEIGHT_G,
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
        # Real data replaces sample data; sample seeding never overwrites anything.
        for row in rows:
            item = existing.get(row.slug)
            if item is None:
                continue
            changed = (
                item.name != row.name
                or list(item.aliases) != row.aliases
                or item.unit != row.unit
                or item.is_sample
                or (row.unit_aliases and list(item.unit_aliases) != row.unit_aliases)
                or (row.est_weight_g is not None and item.est_weight_g != row.est_weight_g)
            )
            if changed:
                item.name, item.aliases, item.unit, item.is_sample = row.name, row.aliases, row.unit, False
                if row.unit_aliases:
                    item.unit_aliases = row.unit_aliases
                if row.est_weight_g is not None:
                    item.est_weight_g = row.est_weight_g
                if row.category != "other":
                    item.category = row.category
                report.items_updated += 1
        await session.flush()
    found = await session.execute(select(PriceIndexItem.slug, PriceIndexItem.id).where(PriceIndexItem.slug.in_(slugs)))
    ids: dict[str, uuid.UUID] = {str(row.slug): row.id for row in found.all()}
    observations = [
        {
            "id": uuid7(),
            "item_id": ids[row.slug],
            "market_id": markets[market_slug],
            "price_kobo": price,
            "source": source,
            "import_batch": batch,
        }
        for row in rows
        for market_slug, price in row.prices_kobo.items()
    ]
    if observations:
        added = await session.execute(
            pg_insert(PriceObservation)
            .values(observations)
            .on_conflict_do_nothing(constraint="uq_price_observations_batch")
            .returning(PriceObservation.id)
        )
        report.observations_added = len(added.all())
    await session.commit()
    from app.catalog.price_index import invalidate_cache

    invalidate_cache()
    return report


async def import_csv(session: AsyncSession, content: bytes) -> PriceImportReport:
    rows = parse_csv(content)
    batch = hashlib.sha256(content).hexdigest()
    return await upsert_prices(session, rows, source="import", batch=batch, is_sample=False)


async def seed_samples(session: AsyncSession) -> PriceImportReport:
    return await upsert_prices(
        session, sample_rows(), source="sample", batch=seed_data.SAMPLE_IMPORT_BATCH, is_sample=True
    )
