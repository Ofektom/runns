"""Price-index endpoints: public autocomplete and the admin read view (the edit UI is Phase 5)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.admin.models import AdminRole, AdminUser
from app.auth.deps import SessionDep, require_roles
from app.catalog.config_store import SettingsView, load_settings
from app.catalog.maps import basis_market
from app.catalog.price_index import IndexItem, PriceIndex, get_index
from app.pricing.items import type_b_estimate

router = APIRouter(tags=["catalog"])

PriceReaderDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops, AdminRole.finance))]


class UnitPriceOut(BaseModel):
    """A way the item is sold in the city, in the city's words, with its own price (never converted)."""

    name: str
    price_kobo: int | None  # median price of one unit near the delivery spot (else across the city)


class CatalogItemOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    unit: str | None  # the usual unit in the city (the first of `units`)
    units: list[UnitPriceOut]
    category: str
    price_kobo: int | None  # the usual unit's price
    is_sample: bool


class CatalogSearchOut(BaseModel):
    items: list[CatalogItemOut]


def units_out(item: IndexItem, city: str, market: str | None, min_observations: int) -> list[UnitPriceOut]:
    out = []
    for unit in item.units_in(city):
        price = unit.price(market, min_observations)
        out.append(UnitPriceOut(name=unit.name, price_kobo=price.price_kobo if price else None))
    return out


def _out(item: IndexItem, city: str, market: str | None, min_observations: int) -> CatalogItemOut:
    units = units_out(item, city, market, min_observations)
    usual = item.unit(city)
    price = usual.price(market, min_observations) if usual else None
    return CatalogItemOut(
        id=item.id,
        slug=item.slug,
        name=item.name,
        unit=units[0].name if units else None,
        units=units,
        category=item.category,
        price_kobo=price.price_kobo if price else None,
        is_sample=item.is_sample or bool(price and price.is_sample),
    )


def city_for(index: PriceIndex, market: str | None, views: SettingsView) -> str:
    """The city whose market words apply: the basis market's, else the default city."""
    return index.city_of(market, views.get_str("catalog.default_city"))


@router.get("/v1/catalog/items", response_model=CatalogSearchOut)
async def search_items(
    session: SessionDep,
    q: Annotated[str, Query(min_length=1, max_length=60)],
    lat: Annotated[float | None, Query(ge=-90, le=90)] = None,
    lng: Annotated[float | None, Query(ge=-180, le=180)] = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
) -> CatalogSearchOut:
    views = await load_settings(session)
    index = await get_index(session, views)
    market = await basis_market(session, lat, lng)
    min_obs = views.get_int("quote.min_market_observations")
    city = city_for(index, market, views)
    # Only items sold in this city: another city's catalog has its own words and prices.
    found = [i for i in index.search(q, limit * 2) if i.units_in(city)][:limit]
    return CatalogSearchOut(items=[_out(i, city, market, min_obs) for i in found])


class EstimateLine(BaseModel):
    item_id: uuid.UUID
    quantity_milli: int = Field(gt=0, le=1_000_000)
    unit: str | None = Field(default=None, max_length=40)  # one of the item's units; the usual one when absent


class EstimateIn(BaseModel):
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    items: list[EstimateLine] = Field(max_length=100)


class EstimateOut(BaseModel):
    item_id: uuid.UUID
    unit: str | None  # the unit priced; None when the item isn't sold in the asked unit here
    unit_price_kobo: int | None
    est_kobo: int | None  # price × quantity + the buffer, rounded (as the quote will price it)


@router.post("/v1/catalog/estimate", response_model=list[EstimateOut])
async def estimate_items(body: EstimateIn, session: SessionDep) -> list[EstimateOut]:
    """Estimates for quantity items, so the list screen's running total matches the quote."""
    views = await load_settings(session)
    index = await get_index(session, views)
    market = await basis_market(session, body.lat, body.lng)
    min_obs = views.get_int("quote.min_market_observations")
    city = city_for(index, market, views)
    out = []
    for line in body.items:
        item = index.by_id.get(line.item_id)
        unit = item.unit(city, line.unit) if item else None
        price = unit.price(market, min_obs) if unit else None
        est = type_b_estimate(price.price_kobo, line.quantity_milli, views)[0] if price else None
        out.append(
            EstimateOut(
                item_id=line.item_id,
                unit=unit.name if unit else None,
                unit_price_kobo=price.price_kobo if price else None,
                est_kobo=est,
            )
        )
    return out


class MarketPriceOut(BaseModel):
    market: str
    price_kobo: int
    from_market: str
    stale: bool
    is_sample: bool


class AdminUnitOut(BaseModel):
    city: str
    name: str
    aliases: list[str]
    est_weight_g: int
    prices: list[MarketPriceOut]


class AdminPriceItemOut(BaseModel):
    slug: str
    name: str
    aliases: list[str]
    category: str
    is_sample: bool
    units: list[AdminUnitOut]


class AdminPriceIndexOut(BaseModel):
    items: list[AdminPriceItemOut]
    markets: list[str]


@router.get("/v1/admin/price-index", response_model=AdminPriceIndexOut, tags=["admin-catalog"])
async def admin_price_index(session: SessionDep, _admin: PriceReaderDep) -> AdminPriceIndexOut:
    from sqlalchemy import select

    from app.catalog.models import Market

    markets = list((await session.execute(select(Market.slug, Market.city).order_by(Market.slug))).all())
    index = await get_index(session, await load_settings(session))
    items = []
    for item in index.items:
        units = []
        for unit in sorted(item.units, key=lambda u: (u.city, u.position, u.name)):
            prices = []
            for market, city in markets:
                p = unit.price(market) if city == unit.city else None
                if p is not None:
                    prices.append(
                        MarketPriceOut(
                            market=market,
                            price_kobo=p.price_kobo,
                            from_market=p.market_slug,
                            stale=p.stale,
                            is_sample=p.is_sample,
                        )
                    )
            units.append(
                AdminUnitOut(
                    city=unit.city,
                    name=unit.name,
                    aliases=list(unit.aliases),
                    est_weight_g=unit.est_weight_g,
                    prices=prices,
                )
            )
        items.append(
            AdminPriceItemOut(
                slug=item.slug,
                name=item.name,
                aliases=list(item.aliases),
                category=item.category,
                is_sample=item.is_sample,
                units=units,
            )
        )
    return AdminPriceIndexOut(items=items, markets=[m for m, _ in markets])
