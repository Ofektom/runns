"""Who is on an order and where they are, for the customer's tracking page (Phase 4A;
replaces `NoAssignments`). The position comes only from the agent app's fixes in
`rider_presence`; `tracking.payload` decides when it may be shown (CLAUDE.md rule 20).

From 4B the agent is the custodian (whoever holds the bags): after a hand-off the customer sees,
calls and tracks the rider, never the foot agent."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.dispatch.models import RiderPresence
from app.orders import legs
from app.orders.models import Order
from app.orders.tracking import AssignedAgent


class DbAssignments:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def _agent(self, order: Order) -> Agent | None:
        holder = await legs.custodian(self.session, order)
        return await self.session.get(Agent, holder) if holder else None

    async def agent(self, order: Order) -> AssignedAgent | None:
        agent = await self._agent(order)
        if agent is None:
            return None
        first = agent.first_name or agent.display_name.split(" ")[0]
        initials = (first[:1] + (agent.last_name or "")[:1]).upper()
        return AssignedAgent(
            ref=str(agent.id),
            first_name=first,
            initials=initials,
            photo_public_id=None,  # the KYC selfie is private
            rating_tenths=agent.rating_tenths or 0,
            vehicle=order.vehicle_class or agent.transport_mode,
        )

    async def position(self, order: Order) -> tuple[float, float, datetime] | None:
        holder = await legs.custodian(self.session, order)
        if holder is None:
            return None
        row = (
            await self.session.execute(
                select(func.ST_Y(RiderPresence.point), func.ST_X(RiderPresence.point), RiderPresence.at).where(
                    RiderPresence.agent_id == holder
                )
            )
        ).first()
        return None if row is None else (float(row[0]), float(row[1]), row[2])

    async def phone_for_call(self, order: Order) -> str | None:
        agent = await self._agent(order)
        return agent.phone_e164 if agent else None
