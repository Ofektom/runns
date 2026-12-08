"""The real agent directory and supply check (Phase 4A; spec §3.7).

An agent is a candidate when they are active and online, their location is fresh
(`agents.location_fresh_seconds`), they are not on another order (one at a time in 4A),
their tier covers the basket (cap × `escrow.dispatch_cap_multiplier`, the dispatch rule) and
they move the way the order goes (walker → walker, bicycle → bicycle, motorbike → motorbike).
`matching.rank` then applies the distance caps and the score.

`features.order_real_agents` switches between this and the Phase 2 samples; the switching
classes read it on each call, so the order service needs no flag of its own.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.catalog.config_store import SettingsView, load_settings
from app.catalog.maps import GeoPoint
from app.dispatch.matching import Candidate
from app.dispatch.models import RiderPresence
from app.orders.agents import SampleAgentDirectory
from app.orders.models import Order, OrderStatus
from app.orders.supply import StubSupplyCheck, SupplyResult

BUSY = (
    OrderStatus.agent_assigned,
    OrderStatus.shopping,
    OrderStatus.extra_approval,
    OrderStatus.out_for_delivery,
    OrderStatus.arrived,
)


def _initials(agent: Agent) -> str:
    first = (agent.first_name or agent.display_name or "?")[:1]
    last = (agent.last_name or "")[:1]
    return (first + last).upper()


def _candidate(agent: Agent, lat: float, lng: float) -> Candidate:
    return Candidate(
        ref=str(agent.id),
        first_name=agent.first_name or agent.display_name.split(" ")[0],
        initials=_initials(agent),
        photo_public_id=None,  # the KYC selfie is private; cards show initials in 4A
        rating_tenths=agent.rating_tenths or 0,
        completed_orders=agent.completed_orders,
        badge="New" if agent.completed_orders == 0 else None,
        point=GeoPoint(lat, lng),
    )


def _cap_ok(agent: Agent, basket_kobo: int, settings: SettingsView) -> bool:
    caps = settings.get("escrow.tranche_cap_kobo")
    cap = int(caps.get(agent.tier, 0))
    return basket_kobo <= settings.get_int("escrow.dispatch_cap_multiplier") * cap


class DbAgentDirectory:
    def __init__(self, session: AsyncSession, *, now: datetime | None = None, need_online: bool = True) -> None:
        self.session = session
        self._now = now
        self.need_online = need_online

    async def candidates(self, pin: GeoPoint, vehicle: str, basket_kobo: int = 0) -> list[Candidate]:
        settings = await load_settings(self.session)
        now = self._now or datetime.now(UTC)
        busy = exists().where(Order.agent_id == Agent.id, Order.status.in_(BUSY))
        stmt = (
            select(Agent, func.ST_Y(RiderPresence.point), func.ST_X(RiderPresence.point))
            .join(RiderPresence, RiderPresence.agent_id == Agent.id)
            .where(
                Agent.status == "active",
                Agent.is_sample.is_(False),
                Agent.transport_mode == vehicle,
                ~busy,
            )
        )
        if self.need_online:
            fresh = now - timedelta(seconds=settings.get_int("agents.location_fresh_seconds"))
            stmt = stmt.where(Agent.online.is_(True), RiderPresence.at >= fresh)
        rows = (await self.session.execute(stmt)).all()
        return [_candidate(a, lat, lng) for a, lat, lng in rows if _cap_ok(a, basket_kobo, settings)]


class SwitchingDirectory:
    """Real agents when `features.order_real_agents` is on, the samples otherwise."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def candidates(self, pin: GeoPoint, vehicle: str, basket_kobo: int = 0) -> list[Candidate]:
        if (await load_settings(self.session)).get_bool("features.order_real_agents"):
            return await DbAgentDirectory(self.session).candidates(pin, vehicle, basket_kobo)
        return await SampleAgentDirectory().candidates(pin, vehicle, basket_kobo)


class DbSupplyCheck:
    """At confirm: Today needs a candidate now; Book ahead needs `dispatch.min_agents_for_booking`
    active agents in range (online not required)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def check(self, order: Order) -> SupplyResult:
        from app.orders.service import OrderService
        from app.orders.slots import is_today

        settings = await load_settings(self.session)
        if not settings.get_bool("features.order_real_agents"):
            return await StubSupplyCheck().check(order)
        if order.vehicle_class is None:
            return SupplyResult(available=False, reason="no_option")
        today = is_today(order.slot_key)
        directory = DbAgentDirectory(self.session, need_online=today)
        ranked = await OrderService(self.session, agents=directory).rank_for(order, order.vehicle_class)
        needed = 1 if today else max(1, settings.get_int("dispatch.min_agents_for_booking"))
        if len(ranked) >= needed:
            return SupplyResult(available=True)
        return SupplyResult(available=False, reason="no_agent_now" if today else "no_agent_for_booking")
