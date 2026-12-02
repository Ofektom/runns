"""Admin view of chats a person should take over ("agent"), and closing a handover.

Phones are shown as the last 4 digits only. While a handover is open the bot stays
quiet (except for "cancel"); resolving it lets the bot answer again.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, or_, select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.conversation.models import Conversation
from app.core.errors import ProblemError
from app.customers.models import Customer
from app.orders.models import Order

router = APIRouter(prefix="/v1/admin/conversations", tags=["admin-conversations"])

SupportDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops, AdminRole.support))]


class ConversationOut(BaseModel):
    id: uuid.UUID
    channel: str
    state: str
    customer_name: str | None
    phone_last4: str
    order_code: str | None
    handover_requested_at: datetime | None
    handover_resolved_at: datetime | None
    last_inbound_at: datetime | None
    service_window_expires_at: datetime | None


class ConversationPage(BaseModel):
    items: list[ConversationOut]
    next_cursor: str | None


def _open_handover() -> object:
    return and_(
        Conversation.handover_requested_at.is_not(None),
        or_(
            Conversation.handover_resolved_at.is_(None),
            Conversation.handover_resolved_at < Conversation.handover_requested_at,
        ),
    )


@router.get("", response_model=ConversationPage)
async def list_conversations(
    _: SupportDep,
    session: SessionDep,
    handover: Annotated[str | None, Query(pattern="^open$")] = None,
    cursor: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ConversationPage:
    stmt = (
        select(Conversation, Customer, Order.code)
        .join(Customer, Customer.id == Conversation.customer_id)
        .outerjoin(Order, Order.id == Conversation.order_id)
        .order_by(Conversation.id)
        .limit(limit + 1)
    )
    if handover == "open":
        stmt = stmt.where(_open_handover())  # type: ignore[arg-type]
    if cursor is not None:
        stmt = stmt.where(Conversation.id > cursor)
    rows = list((await session.execute(stmt)).all())
    items = [
        ConversationOut(
            id=conv.id,
            channel=conv.channel,
            state=conv.state,
            customer_name=customer.name or customer.wa_name,
            phone_last4=customer.phone_e164[-4:],
            order_code=code,
            handover_requested_at=conv.handover_requested_at,
            handover_resolved_at=conv.handover_resolved_at,
            last_inbound_at=conv.last_inbound_at,
            service_window_expires_at=conv.service_window_expires_at,
        )
        for conv, customer, code in rows[:limit]
    ]
    next_cursor = str(rows[limit - 1][0].id) if len(rows) > limit else None
    return ConversationPage(items=items, next_cursor=next_cursor)


@router.post("/{conversation_id}/resolve-handover", status_code=204)
async def resolve_handover(conversation_id: uuid.UUID, admin: SupportDep, session: SessionDep, meta: MetaDep) -> None:
    conv = await session.get(Conversation, conversation_id, with_for_update=True)
    if conv is None:
        raise ProblemError(404, "Not found", "No such conversation.")
    if conv.handover_requested_at is None:
        raise ProblemError(409, "Conflict", "No handover was requested in this conversation.")
    conv.handover_resolved_at = datetime.now(UTC)
    audit.record(
        session,
        "conversation.handover_resolved",
        actor_admin_id=admin.id,
        entity_type="conversation",
        entity_id=conv.id,
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
