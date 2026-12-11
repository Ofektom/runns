"""Where agents are (Phase 4A; spec §3.6, CLAUDE.md rule 20).

The agent app posts a fix every `agents.location_seconds` (15) while online, every
`agents.location_seconds_on_order` (10) during an order. The latest fix is upserted into
`rider_presence` (one row per agent); during an order one breadcrumb per
`location.sample_seconds` (30) goes to `rider_positions`, pruned after 30 days.
Browsers pause location when the screen locks, so an online agent silent for
`agents.offline_after_seconds` is set offline by `go_offline_stale`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent, AgentEvent
from app.catalog.config_store import load_settings
from app.dispatch.directory import BUSY
from app.dispatch.models import RiderPosition, RiderPresence
from app.orders.models import Order


class PresenceError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _point(lat: float, lng: float) -> WKTElement:
    return WKTElement(f"POINT({lng} {lat})", srid=4326)


def _valid(lat: float, lng: float, accuracy_m: float) -> None:
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or accuracy_m < 0:
        raise PresenceError("invalid_fix", "that location isn't valid")


async def current_order(session: AsyncSession, agent_id: uuid.UUID) -> Order | None:
    """The order the agent is working on: through an active leg (4B), else an active order they
    shop and haven't handed off."""
    from app.dispatch.directory import ACTIVE_LEG
    from app.orders.models import OrderLeg

    on_leg = (
        await session.execute(
            select(Order)
            .join(OrderLeg, OrderLeg.order_id == Order.id)
            .where(OrderLeg.agent_id == agent_id, OrderLeg.status.in_(ACTIVE_LEG), Order.status.in_(BUSY))
            .limit(1)
        )
    ).scalar_one_or_none()
    if on_leg is not None:
        return on_leg
    from app.dispatch.directory import handed_off

    return (
        await session.execute(
            select(Order).where(Order.agent_id == agent_id, Order.status.in_(BUSY), ~handed_off()).limit(1)
        )
    ).scalar_one_or_none()


async def report(
    session: AsyncSession, agent: Agent, *, lat: float, lng: float, accuracy_m: float, now: datetime | None = None
) -> bool:
    """Save a fix. Returns True when a breadcrumb was sampled for the agent's order."""
    _valid(lat, lng, accuracy_m)
    now = now or datetime.now(UTC)
    point = _point(lat, lng)
    accuracy = round(accuracy_m)
    await session.execute(
        insert(RiderPresence)
        .values(agent_id=agent.id, point=point, accuracy_m=accuracy, at=now)
        .on_conflict_do_update(
            index_elements=[RiderPresence.agent_id],
            set_={"point": point, "accuracy_m": accuracy, "at": now},
            where=RiderPresence.at <= now,
        )
    )
    order = await current_order(session, agent.id)
    if order is None:
        return False
    settings = await load_settings(session)
    last = (
        await session.execute(
            select(func.max(RiderPosition.at)).where(
                RiderPosition.agent_id == agent.id, RiderPosition.order_id == order.id
            )
        )
    ).scalar_one()
    if last is not None and now - last < timedelta(seconds=settings.get_int("location.sample_seconds")):
        return False
    session.add(RiderPosition(agent_id=agent.id, order_id=order.id, point=point, accuracy_m=accuracy, at=now))
    return True


async def set_online(
    session: AsyncSession,
    agent: Agent,
    online: bool,
    *,
    lat: float | None = None,
    lng: float | None = None,
    accuracy_m: float | None = None,
    now: datetime | None = None,
) -> None:
    """Going online needs a fix within `agents.online_max_accuracy_m`: a rough indoor fix is
    enough to match nearby orders. The strict `escrow.m1_max_accuracy_m` is for Arrived at the
    customer's gate. Going offline needs no fix."""
    now = now or datetime.now(UTC)
    if online:
        if lat is None or lng is None or accuracy_m is None:
            raise PresenceError("location_needed", "turn on location to go online")
        settings = await load_settings(session)
        if accuracy_m > settings.get_int("agents.online_max_accuracy_m"):
            raise PresenceError(
                "location_weak",
                "your phone can't find your location accurately yet. Turn on Location Accuracy (Google) and Wi-Fi, "
                "then try again",
            )
        await report(session, agent, lat=lat, lng=lng, accuracy_m=accuracy_m, now=now)
    if agent.online != online:
        agent.online = online
        agent.online_changed_at = now
        session.add(
            AgentEvent(
                agent_id=agent.id, kind="online" if online else "offline", actor_type="agent", actor_id=str(agent.id)
            )
        )
    await session.flush()


async def go_offline_stale(session: AsyncSession, now: datetime | None = None) -> int:
    """Online agents with no fix for `agents.offline_after_seconds` go offline (with an event)."""
    now = now or datetime.now(UTC)
    settings = await load_settings(session)
    cutoff = now - timedelta(seconds=settings.get_int("agents.offline_after_seconds"))
    from app.agents.models import AgentWaState

    last_fix = select(RiderPresence.at).where(RiderPresence.agent_id == Agent.id).scalar_subquery()
    # A WhatsApp-mode agent sends no stream of fixes (4B Part D): online until they say OFFLINE
    # or their 24-hour WhatsApp window closes.
    window = select(AgentWaState.window_expires_at).where(AgentWaState.agent_id == Agent.id).scalar_subquery()
    app_stale = (Agent.channel != "whatsapp") & (func.coalesce(last_fix, Agent.online_changed_at, now) < cutoff)
    day_on = Agent.online_changed_at + timedelta(hours=24)
    wa_stale = (Agent.channel == "whatsapp") & (func.coalesce(window, day_on, now) < now)
    stale = list(
        (await session.execute(select(Agent.id).where(Agent.online.is_(True), app_stale | wa_stale))).scalars()
    )
    if not stale:
        return 0
    await session.execute(update(Agent).where(Agent.id.in_(stale)).values(online=False, online_changed_at=now))
    for agent_id in stale:
        session.add(AgentEvent(agent_id=agent_id, kind="offline", actor_type="system", data={"reason": "no_location"}))
    return len(stale)
