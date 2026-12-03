"""The price index in memory: items, local names and the median price per market.

About a hundred items, so the whole index is cached per process and reloaded when an
import changes it (checked at most once a minute). Matching uses rapidfuzz on
normalised names and aliases; prices are medians of recent observations (setting
`pricing.index_window_days`), falling back to the other market, then to older prices.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field

import structlog
from rapidfuzz import fuzz
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.catalog.price_import import normalize

log = structlog.get_logger(__name__)

REFRESH_SECONDS = 60


@dataclass(frozen=True)
class IndexPrice:
    price_kobo: int
    market_slug: str  # where the price came from: a market slug, or "uyo" for the Uyo-wide median
    is_sample: bool
    stale: bool  # no observation inside the window

    @property
    def basis(self) -> str:
        """ "market" (that market's own median), "uyo" (Uyo-wide median) or "stale"."""
        if self.stale:
            return "stale"
        return "uyo" if self.market_slug == UYO else "market"


UYO = "uyo"  # the Uyo-wide basis: the median over every market's recent observations


@dataclass(frozen=True)
class IndexItem:
    id: uuid.UUID
    slug: str
    name: str
    aliases: tuple[str, ...]
    unit: str
    unit_aliases: tuple[str, ...]
    category: str
    est_weight_g: int
    is_sample: bool
    recent: dict[str, tuple[int, bool]] = field(default_factory=dict)  # market -> (median, sample)
    older: dict[str, tuple[int, bool]] = field(default_factory=dict)  # market -> (latest, sample)
    counts: dict[str, int] | None = None  # market -> recent observations (None: unknown, trust the median)
    uyo: tuple[int, bool] | None = None  # Uyo-wide recent median

    def price(self, market_slug: str | None, min_observations: int = 0) -> IndexPrice | None:
        """The market's own recent median when it has at least `min_observations` recent
        prices; else the Uyo-wide recent median; else the latest older price (stale)."""
        if market_slug in self.recent:
            seen = self.counts.get(market_slug, 0) if self.counts is not None else min_observations
            if seen >= min_observations:
                kobo, sample = self.recent[market_slug]
                return IndexPrice(kobo, market_slug, sample, False)
        if self.uyo is not None:
            return IndexPrice(self.uyo[0], UYO, self.uyo[1], False)
        if self.recent:
            values = sorted(self.recent.values())
            kobo, sample = values[(len(values) - 1) // 2]  # lower median, like percentile_disc
            return IndexPrice(kobo, UYO, any(s for _, s in values), False)
        for other, (kobo, sample) in sorted(self.older.items(), key=lambda kv: kv[0] != market_slug):
            return IndexPrice(kobo, other, sample, True)
        return None

    @property
    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


@dataclass(frozen=True)
class Match:
    item: IndexItem
    score: float
    matched: str


class PriceIndex:
    def __init__(self, items: list[IndexItem]) -> None:
        self.items = items
        self.by_id = {i.id: i for i in items}
        self.by_slug = {i.slug: i for i in items}
        # (normalised name, item); exact lookups first, fuzzy after.
        self._choices: list[tuple[str, IndexItem]] = []
        self._exact: dict[str, IndexItem] = {}
        for item in items:
            for name in item.names:
                key = normalize(name)
                if key:
                    self._choices.append((key, item))
                    self._exact.setdefault(key, item)
        self.unit_words: dict[str, set[str]] = {}
        for item in items:
            for unit in (item.unit, *item.unit_aliases):
                self.unit_words.setdefault(normalize(unit), set()).add(item.slug)

    def match(self, phrase: str, threshold: float) -> Match | None:
        """Best item for a phrase, or None below the threshold (0-100). Never guesses wildly:
        extra words only help when every word of the item's name is present."""
        query = normalize(phrase)
        if not query:
            return None
        if query in self._exact:
            return Match(self._exact[query], 100.0, query)
        q_tokens = set(query.split())
        best: Match | None = None
        for choice, item in self._choices:
            score = max(fuzz.ratio(query, choice), fuzz.token_sort_ratio(query, choice))
            if set(choice.split()) <= q_tokens:
                score = max(score, fuzz.token_set_ratio(query, choice))
            better = best is None or score > best.score or (score == best.score and len(choice) > len(best.matched))
            if better:
                best = Match(item, score, choice)
        if best is None or best.score < threshold:
            return None
        return best

    def search(self, query: str, limit: int = 8) -> list[IndexItem]:
        """Autocomplete: prefix matches first, then fuzzy ones; one entry per item."""
        q = normalize(query)
        if not q:
            return []
        scored: dict[uuid.UUID, tuple[float, IndexItem]] = {}
        for choice, item in self._choices:
            if choice.startswith(q) or any(word.startswith(q) for word in choice.split()):
                score = 200.0 - len(choice) / 100
            else:
                score = fuzz.partial_ratio(q, choice) if len(q) >= 3 else 0.0
            if score >= 75 and score > scored.get(item.id, (-1.0, item))[0]:
                scored[item.id] = (score, item)
        ranked = sorted(scored.values(), key=lambda pair: (-pair[0], pair[1].name))
        return [item for _, item in ranked[:limit]]


_LOAD_ITEMS = text(
    """
    SELECT id, slug, name, aliases, unit, unit_aliases, category, est_weight_g, is_sample
    FROM price_index_items WHERE is_active ORDER BY name
    """
)
_LOAD_RECENT = text(
    """
    SELECT o.item_id, m.slug,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY o.price_kobo) AS median,
           bool_or(o.source = 'sample') AS sample,
           count(*) AS n
    FROM price_observations o JOIN markets m ON m.id = o.market_id
    WHERE o.observed_at >= now() - make_interval(days => :days)
    GROUP BY o.item_id, m.slug
    """
)
_LOAD_UYO = text(
    """
    SELECT o.item_id,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY o.price_kobo) AS median,
           bool_or(o.source = 'sample') AS sample
    FROM price_observations o
    WHERE o.observed_at >= now() - make_interval(days => :days)
    GROUP BY o.item_id
    """
)
_LOAD_OLDER = text(
    """
    SELECT DISTINCT ON (o.item_id, m.slug) o.item_id, m.slug, o.price_kobo, o.source = 'sample'
    FROM price_observations o JOIN markets m ON m.id = o.market_id
    ORDER BY o.item_id, m.slug, o.observed_at DESC
    """
)
_SIGNATURE = text(
    """
    SELECT (SELECT coalesce(max(updated_at)::text, '') || ':' || count(*) FROM price_index_items)
        || '|' || (SELECT coalesce(max(observed_at)::text, '') || ':' || count(*) FROM price_observations)
    """
)


async def load_index(session: AsyncSession, settings: SettingsView) -> PriceIndex:
    days = settings.get_int("pricing.index_window_days")
    recent: dict[uuid.UUID, dict[str, tuple[int, bool]]] = {}
    counts: dict[uuid.UUID, dict[str, int]] = {}
    for item_id, market, median, sample, n in (await session.execute(_LOAD_RECENT, {"days": days})).all():
        recent.setdefault(item_id, {})[market] = (int(median), bool(sample))
        counts.setdefault(item_id, {})[market] = int(n)
    uyo = {
        item_id: (int(median), bool(sample))
        for item_id, median, sample in (await session.execute(_LOAD_UYO, {"days": days})).all()
    }
    older: dict[uuid.UUID, dict[str, tuple[int, bool]]] = {}
    for item_id, market, price, sample in (await session.execute(_LOAD_OLDER)).all():
        older.setdefault(item_id, {})[market] = (int(price), bool(sample))
    items = [
        IndexItem(
            id=row.id,
            slug=row.slug,
            name=row.name,
            aliases=tuple(row.aliases or ()),
            unit=row.unit,
            unit_aliases=tuple(row.unit_aliases or ()),
            category=row.category,
            est_weight_g=row.est_weight_g,
            is_sample=row.is_sample,
            recent=recent.get(row.id, {}),
            older=older.get(row.id, {}),
            counts=counts.get(row.id, {}),
            uyo=uyo.get(row.id),
        )
        for row in (await session.execute(_LOAD_ITEMS)).all()
    ]
    return PriceIndex(items)


@dataclass
class _Cache:
    index: PriceIndex | None = None
    signature: str = ""
    checked_at: float = 0.0


_cache = _Cache()


async def get_index(session: AsyncSession, settings: SettingsView) -> PriceIndex:
    """The cached index, reloaded when the tables changed (checked at most once a minute)."""
    now = time.monotonic()
    if _cache.index is not None and now - _cache.checked_at < REFRESH_SECONDS:
        return _cache.index
    signature = str((await session.execute(_SIGNATURE)).scalar_one())
    if _cache.index is None or signature != _cache.signature:
        _cache.index = await load_index(session, settings)
        _cache.signature = signature
        log.info("price_index_loaded", items=len(_cache.index.items))
    _cache.checked_at = now
    return _cache.index


def invalidate_cache() -> None:
    _cache.index = None
    _cache.checked_at = 0.0


_SAMPLE_NAMESPACE = uuid.UUID("0d6b8f3e-2f6a-4c55-9a77-5f1e3c2b8a41")


def sample_item_id(slug: str) -> uuid.UUID:
    """Stable id of a sample item in `sample_index()` (not the database id)."""
    return uuid.uuid5(_SAMPLE_NAMESPACE, slug)


def sample_index() -> PriceIndex:
    """The seeded [SAMPLE] items in memory, every price fresh (pure unit tests and contract samples)."""
    from app.catalog.price_import import DEFAULT_WEIGHT_G, sample_rows

    return PriceIndex(
        [
            IndexItem(
                id=sample_item_id(row.slug),
                slug=row.slug,
                name=row.name,
                aliases=tuple(row.aliases),
                unit=row.unit,
                unit_aliases=tuple(row.unit_aliases),
                category=row.category,
                est_weight_g=row.est_weight_g or DEFAULT_WEIGHT_G,
                is_sample=True,
                recent={market: (kobo, True) for market, kobo in row.prices_kobo.items()},
            )
            for row in sample_rows()
        ]
    )
