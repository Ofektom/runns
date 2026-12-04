"""Customers are keyed by phone across channels: the same number on WhatsApp and the
web is one customer. The web binds a phone only after an SMS code is verified."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from geoalchemy2 import WKTElement
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import uuid7
from app.customers.models import Customer, Lead


async def upsert_customer(
    session: AsyncSession,
    phone_e164: str,
    *,
    channel: str,
    name: str | None = None,
    wa_name: str | None = None,
    ref_code: str | None = None,
    ctwa_clid: str | None = None,
    source: str | None = None,
) -> Customer:
    """Find or create the customer for a verified phone. First-touch attribution is kept;
    names are updated to the latest one given."""
    await session.execute(
        pg_insert(Customer)
        .values(
            id=uuid7(),
            phone_e164=phone_e164,
            first_channel=channel,
            acquisition_source=source,
            ref_code=ref_code,
            ctwa_clid=ctwa_clid,
        )
        .on_conflict_do_nothing(index_elements=["phone_e164"])
    )
    customer = (
        await session.execute(
            select(Customer).where(Customer.phone_e164 == phone_e164).execution_options(populate_existing=True)
        )
    ).scalar_one()
    if name:
        customer.name = name.strip()[:120]
    if wa_name:
        customer.wa_name = wa_name.strip()[:120]
    await session.flush()
    return customer


def record_consent(customer: Customer, version: str, at: datetime | None = None) -> None:
    customer.consent_version = version
    customer.consent_at = at or datetime.now(UTC)


async def add_lead(
    session: AsyncSession,
    *,
    lat: float,
    lng: float,
    source: str,
    landmark: str | None = None,
    phone_e164: str | None = None,
    consent: bool = False,
    reason: str = "out_of_zone",
) -> Lead:
    """Someone we can't serve yet (outside every zone, or no agent near) who wants to hear from us."""
    lead = Lead(
        phone_e164=phone_e164,
        point=WKTElement(f"POINT({lng} {lat})", srid=4326),
        landmark=(landmark or "").strip()[:200] or None,
        source=source,
        reason=reason,
        consent_at=datetime.now(UTC) if consent else None,
    )
    session.add(lead)
    await session.flush()
    return lead


def customer_summary(customer: Customer) -> dict[str, Any]:
    """What may be shown back to the customer themselves (never to agents)."""
    return {"name": customer.name, "phone_last4": customer.phone_e164[-4:]}


async def sync_places(
    session: AsyncSession, customer_id: uuid.UUID, places: list[dict[str, Any]], *, limit: int
) -> list[dict[str, Any]]:
    """Upsert the device's saved places (Home, Office, named) on the customer and return the
    full list, newest first, at most `limit` (the oldest are dropped)."""
    from sqlalchemy import delete

    from app.customers.models import CustomerPlace

    for p in places[:limit]:
        label = str(p["label"]).strip()[:40]
        if not label:
            continue
        stmt = pg_insert(CustomerPlace).values(
            id=uuid7(),
            customer_id=customer_id,
            label=label,
            point=WKTElement(f"POINT({float(p['lng'])} {float(p['lat'])})", srid=4326),
            landmark=(str(p.get("landmark") or "").strip()[:200] or None),
            address_text=(str(p.get("address_text") or "").strip()[:200] or None),
            place_id=(str(p.get("place_id") or "").strip()[:255] or None),
        )
        await session.execute(
            stmt.on_conflict_do_update(
                index_elements=["customer_id", "label"],
                set_={
                    "point": stmt.excluded.point,
                    "landmark": stmt.excluded.landmark,
                    "address_text": stmt.excluded.address_text,
                    "place_id": stmt.excluded.place_id,
                    "updated_at": func.now(),
                },
            )
        )
    rows = (
        await session.execute(
            select(CustomerPlace, func.ST_Y(CustomerPlace.point), func.ST_X(CustomerPlace.point))
            .where(CustomerPlace.customer_id == customer_id)
            .order_by(CustomerPlace.updated_at.desc())
        )
    ).all()
    keep, drop = rows[:limit], rows[limit:]
    if drop:
        await session.execute(delete(CustomerPlace).where(CustomerPlace.id.in_([r[0].id for r in drop])))
    return [
        {
            "label": r[0].label,
            "address_text": r[0].address_text,
            "place_id": r[0].place_id,
            "lat": float(r[1]),
            "lng": float(r[2]),
            "landmark": r[0].landmark,
        }
        for r in keep
    ]
