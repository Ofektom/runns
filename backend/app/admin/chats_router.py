"""Admin "Order chats": Runns support answers customers until agents chat in Phase 4.

Admins see the original text of masked messages (dispute evidence); customers never do.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from app.admin import audit
from app.admin.models import AdminRole, AdminUser
from app.auth.deps import MetaDep, SessionDep, require_roles
from app.chat import service as chat
from app.chat.models import OrderMessage, OrderMessageRaw
from app.core.errors import ProblemError
from app.media.service import signed_url
from app.media.store import MediaStoreError
from app.orders.models import Order

router = APIRouter(prefix="/v1/admin/order-chats", tags=["admin-chats"])

SupportDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.ops, AdminRole.support))]


class ChatSummary(BaseModel):
    order_id: uuid.UUID
    order_code: str
    order_status: str
    unread: int
    last_message_at: datetime
    last_body: str | None


class AdminMessage(BaseModel):
    id: uuid.UUID
    sender: str
    kind: str
    body: str | None
    original_body: str | None  # only when masked
    media_url: str | None
    duration_ms: int | None
    created_at: datetime
    read: bool


class ReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=chat.MAX_BODY)
    client_id: str = Field(min_length=8, max_length=64)


@router.get("", response_model=list[ChatSummary])
async def inbox(_: SupportDep, session: SessionDep) -> list[ChatSummary]:
    """Orders with chat, those waiting on Runns first."""
    unread = func.count().filter(OrderMessage.sender_role == "customer", OrderMessage.read_at.is_(None))
    last_at = func.max(OrderMessage.created_at)
    rows = (
        await session.execute(
            select(Order.id, Order.code, Order.status, unread.label("unread"), last_at.label("last_at"))
            .join(OrderMessage, OrderMessage.order_id == Order.id)
            .group_by(Order.id)
            .order_by(unread.desc(), last_at.desc())
            .limit(200)
        )
    ).all()
    out = []
    for r in rows:
        last = (
            await session.execute(
                select(OrderMessage.body).where(OrderMessage.order_id == r.id).order_by(OrderMessage.id.desc()).limit(1)
            )
        ).scalar()
        out.append(
            ChatSummary(
                order_id=r.id,
                order_code=r.code,
                order_status=r.status.value,
                unread=int(r.unread),
                last_message_at=r.last_at,
                last_body=last,
            )
        )
    return out


@router.get("/{order_id}", response_model=list[AdminMessage])
async def conversation(order_id: uuid.UUID, _: SupportDep, session: SessionDep) -> list[AdminMessage]:
    if await session.get(Order, order_id) is None:
        raise ProblemError(404, "Not found", "No such order.")
    raws = {
        r.message_id: r.original_body
        for r in (
            await session.execute(select(OrderMessageRaw).join(OrderMessage).where(OrderMessage.order_id == order_id))
        ).scalars()
    }
    out = []
    for e in await chat.thread(session, order_id, limit=500):
        url = None
        if e.media is not None:
            try:
                url = signed_url(e.media)
            except MediaStoreError:
                url = None
        out.append(
            AdminMessage(
                id=e.message.id,
                sender=e.message.sender_role,
                kind=e.message.kind,
                body=e.message.body,
                original_body=raws.get(e.message.id),
                media_url=url,
                duration_ms=e.message.duration_ms,
                created_at=e.message.created_at,
                read=e.message.read_at is not None,
            )
        )
    await chat.mark_read(session, order_id, "ops")
    await session.commit()
    return out


@router.post("/{order_id}/messages", response_model=AdminMessage, status_code=201)
async def reply(
    order_id: uuid.UUID, body: ReplyIn, admin: SupportDep, session: SessionDep, meta: MetaDep
) -> AdminMessage:
    order = await session.get(Order, order_id)
    if order is None:
        raise ProblemError(404, "Not found", "No such order.")
    try:
        message = await chat.post(
            session, order, role="ops", sender_id=str(admin.id), body=body.body, client_id=body.client_id
        )
    except chat.ChatError as exc:
        raise ProblemError(409, "Message not sent", str(exc), code=exc.code) from None
    audit.record(
        session,
        "order_chat.reply",
        actor_admin_id=admin.id,
        entity_type="order",
        entity_id=order.id,
        ip=meta.ip,
        user_agent=meta.user_agent,
    )
    await session.commit()
    return AdminMessage(
        id=message.id,
        sender="ops",
        kind=message.kind,
        body=message.body,
        original_body=None,
        media_url=None,
        duration_ms=None,
        created_at=message.created_at,
        read=False,
    )
