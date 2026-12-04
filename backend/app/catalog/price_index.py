"""The price index in memory: items, local names, their units per city and the median price
of each unit per market. Units are a city's market words ("cup", "custard bucket" in Uyo) and
are never converted into one another.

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
class IndexUnit:
    """One way an item is sold in a city ("cup", "custard bucket"), priced on its own."""

    id: uuid.UUID
    city: str
    name: str
    aliases: tuple[str, ...]
    est_weight_g: int
    position: int = 0
    recent: dict[str, tuple[int, bool]] = field(default_factory=dict)  # market -> (median, sample)
    older: dict[str, tuple[int, bool]] = field(default_factory=dict)  # market -> (latest, sample)
    counts: dict[str, int] | None = None  # market -> recent observations (None: unknown, trust the median)
    uyo: tuple[int, bool] | None = None  # city-wide recent median (the "uyo" basis)

    @property
    def words(self) -> tuple[str, ...]:
        return tuple(w for w in (normalize(u) for u in (self.name, *self.aliases)) if w)

    def price(self, market_slug: str | None, min_observations: int = 0) -> IndexPrice | None:
        """The market's own recent median when it has at least `min_observations` recent
        prices; else the city-wide recent median; else the latest older price (stale)."""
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


def _singular(word: str) -> str:
    return word[:-1] if word.endswith("s") and not word.endswith("ss") else word


@dataclass(frozen=True)
class IndexItem:
    id: uuid.UUID
    slug: str
    name: str
    aliases: tuple[str, ...]
    category: str
    is_sample: bool
    units: tuple[IndexUnit, ...] = ()

    def units_in(self, city: str) -> tuple[IndexUnit, ...]:
        """The units this item is sold in, in the city's words; the usual one first."""
        return tuple(sorted((u for u in self.units if u.city == city), key=lambda u: (u.position, u.name)))

    def unit(self, city: str, word: str | None = None) -> IndexUnit | None:
        """The unit a customer's word names ("cups" is the cup), or the usual unit when they gave
        none. None when the item isn't sold that way in the city: units are never converted."""
        units = self.units_in(city)
        if not units:
            return None
        if word is None or not normalize(word):
            return units[0]
        wanted = normalize(word)
        for candidate in (wanted, " ".join(_singular(w) for w in wanted.split())):
            for unit in units:
                if candidate in unit.words:
                    return unit
        return None

    def price(
        self, market_slug: str | None, min_observations: int = 0, *, city: str = UYO, unit: str | None = None
    ) -> IndexPrice | None:
        found = self.unit(city, unit)
        return found.price(market_slug, min_observations) if found else None

    @property
    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases)


@dataclass(frozen=True)
class Match:
    item: IndexItem
    score: float
    matched: str


class PriceIndex:
    def __init__(self, items: list[IndexItem], market_cities: dict[str, str] | None = None) -> None:
        self.items = items
        self.market_cities = market_cities or {}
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
        # city -> every unit word used there (the parser recognises these as units)
        self.unit_words: dict[str, set[str]] = {}
        for item in items:
            for unit in item.units:
                self.unit_words.setdefault(unit.city, set()).update(unit.words)

    def city_of(self, market_slug: str | None, default: str) -> str:
        """The city whose units apply to prices from this market (the default when none is known)."""
        return self.market_cities.get(market_slug or "", default)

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
    SELECT id, slug, name, aliases, category, is_sample
    FROM price_index_items WHERE is_active ORDER BY name
    """
)
_LOAD_UNITS = text(
    """
    SELECT id, item_id, city, name, aliases, est_weight_g, position
    FROM item_units WHERE is_active ORDER BY item_id, city, position, name
    """
)
_LOAD_MARKET_CITIES = text("SELECT slug, city FROM markets")
_LOAD_RECENT = text(
    """
    SELECT o.unit_id, m.slug,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY o.price_kobo) AS median,
           bool_or(o.source = 'sample') AS sample,
           count(*) AS n
    FROM price_observations o JOIN markets m ON m.id = o.market_id
    WHERE o.observed_at >= now() - make_interval(days => :days)
    GROUP BY o.unit_id, m.slug
    """
)
_LOAD_UYO = text(
    """
    SELECT o.unit_id,
           percentile_disc(0.5) WITHIN GROUP (ORDER BY o.price_kobo) AS median,
           bool_or(o.source = 'sample') AS sample
    FROM price_observations o
    WHERE o.observed_at >= now() - make_interval(days => :days)
    GROUP BY o.unit_id
    """
)
_LOAD_OLDER = text(
    """
    SELECT DISTINCT ON (o.unit_id, m.slug) o.unit_id, m.slug, o.price_kobo, o.source = 'sample'
    FROM price_observations o JOIN markets m ON m.id = o.market_id
    ORDER BY o.unit_id, m.slug, o.observed_at DESC
    """
)
_SIGNATURE = text(
    """
    SELECT (SELECT coalesce(max(updated_at)::text, '') || ':' || count(*) FROM price_index_items)
        || '|' || (SELECT coalesce(max(observed_at)::text, '') || ':' || count(*) FROM price_observations)
        || '|' || (SELECT count(*) || ':' || coalesce(sum(hashtext(id::text || name || array_to_string(aliases, ',')
                   || is_active::text || position::text || est_weight_g::text)::bigint), 0) FROM item_units)
        || '|' || (SELECT coalesce(string_agg(slug || '=' || city, ',' ORDER BY slug), '') FROM markets)
    """
)


async def load_index(session: AsyncSession, settings: SettingsView) -> PriceIndex:
    days = settings.get_int("pricing.index_window_days")
    recent: dict[uuid.UUID, dict[str, tuple[int, bool]]] = {}
    counts: dict[uuid.UUID, dict[str, int]] = {}
    for unit_id, market, median, sample, n in (await session.execute(_LOAD_RECENT, {"days": days})).all():
        recent.setdefault(unit_id, {})[market] = (int(median), bool(sample))
        counts.setdefault(unit_id, {})[market] = int(n)
    city_wide = {
        unit_id: (int(median), bool(sample))
        for unit_id, median, sample in (await session.execute(_LOAD_UYO, {"days": days})).all()
    }
    older: dict[uuid.UUID, dict[str, tuple[int, bool]]] = {}
    for unit_id, market, price, sample in (await session.execute(_LOAD_OLDER)).all():
        older.setdefault(unit_id, {})[market] = (int(price), bool(sample))
    units: dict[uuid.UUID, list[IndexUnit]] = {}
    for row in (await session.execute(_LOAD_UNITS)).all():
        units.setdefault(row.item_id, []).append(
            IndexUnit(
                id=row.id,
                city=row.city,
                name=row.name,
                aliases=tuple(row.aliases or ()),
                est_weight_g=row.est_weight_g,
                position=row.position,
                recent=recent.get(row.id, {}),
                older=older.get(row.id, {}),
                counts=counts.get(row.id, {}),
                uyo=city_wide.get(row.id),
            )
        )
    items = [
        IndexItem(
            id=row.id,
            slug=row.slug,
            name=row.name,
            aliases=tuple(row.aliases or ()),
            category=row.category,
            is_sample=row.is_sample,
            units=tuple(units.get(row.id, ())),
        )
        for row in (await session.execute(_LOAD_ITEMS)).all()
    ]
    cities = {str(slug): str(city) for slug, city in (await session.execute(_LOAD_MARKET_CITIES)).all()}
    return PriceIndex(items, cities)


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


def sample_unit_id(slug: str, unit: str, city: str = UYO) -> uuid.UUID:
    return uuid.uuid5(_SAMPLE_NAMESPACE, f"{slug}:{city}:{unit}")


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
                category=row.category,
                is_sample=True,
                units=tuple(
                    IndexUnit(
                        id=sample_unit_id(row.slug, unit.name, unit.city),
                        city=unit.city,
                        name=unit.name,
                        aliases=tuple(unit.aliases),
                        est_weight_g=unit.est_weight_g or DEFAULT_WEIGHT_G,
                        position=position,
                        recent={market: (kobo, True) for market, kobo in unit.prices_kobo.items()},
                    )
                    for position, unit in enumerate(row.units)
                ),
            )
            for row in sample_rows()
        ],
        {"itam": UYO, "akpan-andem": UYO},
    )
