"""Price-index endpoints: public autocomplete and the admin read view (the edit UI is Phase 5)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.admin.models import AdminRole, AdminUser
from app.auth.deps import SessionDep, require_roles
from app.catalog.config_store import load_settings
from app.catalog.maps import basis_market
from app.catalog.price_index import IndexItem, get_index
from app.pricing.items import type_b_estimate

router = APIRouter(tags=["catalog"])

PriceReaderDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops, AdminRole.finance))]


class CatalogItemOut(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    unit: str
    category: str
    price_kobo: int | None  # median price per unit near the delivery spot (else across Uyo)
    is_sample: bool


class CatalogSearchOut(BaseModel):
    items: list[CatalogItemOut]


def _out(item: IndexItem, market: str | None, min_observations: int) -> CatalogItemOut:
    price = item.price(market, min_observations)
    return CatalogItemOut(
        id=item.id,
        slug=item.slug,
        name=item.name,
        unit=item.unit,
        category=item.category,
        price_kobo=price.price_kobo if price else None,
        is_sample=item.is_sample or bool(price and price.is_sample),
    )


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
    return CatalogSearchOut(items=[_out(i, market, min_obs) for i in index.search(q, limit)])


class EstimateLine(BaseModel):
    item_id: uuid.UUID
    quantity_milli: int = Field(gt=0, le=1_000_000)


class EstimateIn(BaseModel):
    lat: float | None = Field(default=None, ge=-90, le=90)
    lng: float | None = Field(default=None, ge=-180, le=180)
    items: list[EstimateLine] = Field(max_length=100)


class EstimateOut(BaseModel):
    item_id: uuid.UUID
    unit_price_kobo: int | None
    est_kobo: int | None  # price × quantity + the buffer, rounded (as the quote will price it)


@router.post("/v1/catalog/estimate", response_model=list[EstimateOut])
async def estimate_items(body: EstimateIn, session: SessionDep) -> list[EstimateOut]:
    """Estimates for quantity items, so the list screen's running total matches the quote."""
    views = await load_settings(session)
    index = await get_index(session, views)
    market = await basis_market(session, body.lat, body.lng)
    min_obs = views.get_int("quote.min_market_observations")
    out = []
    for line in body.items:
        item = index.by_id.get(line.item_id)
        price = item.price(market, min_obs) if item else None
        est = type_b_estimate(price.price_kobo, line.quantity_milli, views)[0] if price else None
        out.append(EstimateOut(item_id=line.item_id, unit_price_kobo=price.price_kobo if price else None, est_kobo=est))
    return out


class MarketPriceOut(BaseModel):
    market: str
    price_kobo: int
    from_market: str
    stale: bool
    is_sample: bool


class AdminPriceItemOut(BaseModel):
    slug: str
    name: str
    aliases: list[str]
    unit: str
    unit_aliases: list[str]
    category: str
    est_weight_g: int
    is_sample: bool
    prices: list[MarketPriceOut]


class AdminPriceIndexOut(BaseModel):
    items: list[AdminPriceItemOut]
    markets: list[str]


@router.get("/v1/admin/price-index", response_model=AdminPriceIndexOut, tags=["admin-catalog"])
async def admin_price_index(session: SessionDep, _admin: PriceReaderDep) -> AdminPriceIndexOut:
    from sqlalchemy import select

    from app.catalog.models import Market

    markets = list((await session.execute(select(Market.slug).order_by(Market.slug))).scalars())
    index = await get_index(session, await load_settings(session))
    items = []
    for item in index.items:
        prices = []
        for market in markets:
            p = item.price(market)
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
        items.append(
            AdminPriceItemOut(
                slug=item.slug,
                name=item.name,
                aliases=list(item.aliases),
                unit=item.unit,
                unit_aliases=list(item.unit_aliases),
                category=item.category,
                est_weight_g=item.est_weight_g,
                is_sample=item.is_sample,
                prices=prices,
            )
        )
    return AdminPriceIndexOut(items=items, markets=markets)
