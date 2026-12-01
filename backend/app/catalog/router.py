"""Price-index endpoints: public autocomplete and the admin read view (the edit UI is Phase 5)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.admin.models import AdminRole, AdminUser
from app.auth.deps import SessionDep, require_roles
from app.catalog.config_store import load_settings
from app.catalog.price_index import IndexItem, get_index

router = APIRouter(tags=["catalog"])

PriceReaderDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops, AdminRole.finance))]


class CatalogItemOut(BaseModel):
    slug: str
    name: str
    unit: str
    category: str
    price_kobo: int | None  # median index price per unit at the requested market
    is_sample: bool


class CatalogSearchOut(BaseModel):
    items: list[CatalogItemOut]


def _out(item: IndexItem, market: str) -> CatalogItemOut:
    price = item.price(market)
    return CatalogItemOut(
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
    market: Annotated[str, Query(max_length=64)] = "itam",
    limit: Annotated[int, Query(ge=1, le=20)] = 8,
) -> CatalogSearchOut:
    index = await get_index(session, await load_settings(session))
    return CatalogSearchOut(items=[_out(i, market) for i in index.search(q, limit)])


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
