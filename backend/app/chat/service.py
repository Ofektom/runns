"""Order chat: customer ↔ agent (Runns ops until Phase 4 brings agents).

Text from customers and agents is masked on write (`masking.mask`); the original goes to
`order_messages_raw` for admins and disputes. Photos and voice are private media
(`chat_photo`, `chat_voice`) served only through short-lived signed URLs. No WhatsApp
messages are sent: chat is web only and adds nothing to the customer message budget.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.chat import masking
from app.chat.models import OrderMessage, OrderMessageRaw
from app.media.models import MediaRecord
from app.orders.models import Order, OrderStatus

OPEN = (
    OrderStatus.awaiting_payment,
    OrderStatus.funded,
    OrderStatus.agent_assigned,
    OrderStatus.shopping,
    OrderStatus.extra_approval,
    OrderStatus.out_for_delivery,
    OrderStatus.arrived,
    OrderStatus.disputed,
)
MASKED_ROLES = ("customer", "agent")
MAX_BODY = 1_000


class ChatError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ChatEntry:
    message: OrderMessage
    media: MediaRecord | None


def is_open(order: Order) -> bool:
    return order.status in OPEN


async def post(
    session: AsyncSession,
    order: Order,
    *,
    role: str,
    sender_id: str | None = None,
    kind: str = "text",
    body: str | None = None,
    media_id: uuid.UUID | None = None,
    duration_ms: int | None = None,
    approval_id: uuid.UUID | None = None,
    client_id: str | None = None,
    check_open: bool = True,
) -> OrderMessage:
    """Add a message. Idempotent by `client_id` per order (a retried send returns the first)."""
    if check_open and not is_open(order):
        raise ChatError("chat_closed", "this order's chat is closed")
    if client_id:
        existing = await session.execute(
            select(OrderMessage).where(OrderMessage.order_id == order.id, OrderMessage.client_id == client_id)
        )
        found = existing.scalar_one_or_none()
        if found is not None:
            return found
    text = (body or "").strip()[:MAX_BODY] or None
    if kind == "text" and not text:
        raise ChatError("empty", "write a message first")
    masked = masking.mask(text) if (text and role in MASKED_ROLES) else None
    message = OrderMessage(
        order_id=order.id,
        sender_role=role,
        sender_id=sender_id,
        kind=kind,
        body=masked.text if masked else text,
        media_id=media_id,
        duration_ms=duration_ms,
        approval_id=approval_id,
        client_id=client_id,
        masked=bool(masked and masked.masked),
    )
    session.add(message)
    await session.flush()
    if masked and masked.masked and text:
        session.add(OrderMessageRaw(message_id=message.id, original_body=text))
    return message


async def notice(session: AsyncSession, order: Order, text: str, *, approval_id: uuid.UUID | None = None) -> None:
    """A Runns system line in the chat (auto-approvals, skipped items)."""
    await post(session, order, role="system", kind="notice", body=text, approval_id=approval_id, check_open=False)


async def thread(
    session: AsyncSession, order_id: uuid.UUID, *, after: uuid.UUID | None = None, limit: int = 200
) -> list[ChatEntry]:
    stmt = (
        select(OrderMessage, MediaRecord)
        .outerjoin(MediaRecord, MediaRecord.id == OrderMessage.media_id)
        .where(OrderMessage.order_id == order_id)
        .order_by(OrderMessage.id)
        .limit(limit)
    )
    if after is not None:
        stmt = stmt.where(OrderMessage.id > after)
    return [ChatEntry(m, media) for m, media in (await session.execute(stmt)).all()]


def _others(viewer_role: str) -> Sequence[str]:
    """Whose messages count as unread for this viewer (system notices count for customers)."""
    if viewer_role == "customer":
        return ("agent", "ops", "system")
    return ("customer",)


async def mark_read(session: AsyncSession, order_id: uuid.UUID, viewer_role: str) -> int:
    result = await session.execute(
        update(OrderMessage)
        .where(
            OrderMessage.order_id == order_id,
            OrderMessage.read_at.is_(None),
            OrderMessage.sender_role.in_(_others(viewer_role)),
        )
        .values(read_at=func.now())
    )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def unread(session: AsyncSession, order_id: uuid.UUID, viewer_role: str) -> int:
    count = await session.execute(
        select(func.count()).where(
            and_(
                OrderMessage.order_id == order_id,
                OrderMessage.read_at.is_(None),
                OrderMessage.sender_role.in_(_others(viewer_role)),
            )
        )
    )
    return int(count.scalar_one())


async def note_as_first_message(session: AsyncSession, order: Order) -> None:
    """The customer's note for the agent (text and/or voice) opens the chat at checkout."""
    if order.agent_note:
        await post(session, order, role="customer", body=order.agent_note, client_id="agent-note", check_open=False)
    if order.agent_note_media_id is not None:
        media = await session.get(MediaRecord, order.agent_note_media_id)
        await post(
            session,
            order,
            role="customer",
            kind="voice",
            media_id=order.agent_note_media_id,
            duration_ms=int((media.duration or 0) * 1000) if media else None,
            client_id="agent-note-voice",
            check_open=False,
        )


async def prune(session: AsyncSession, retention_days: int, now: datetime | None = None) -> int:
    """Drop masked originals older than the retention window (dispute evidence is kept while
    an order is disputed). Chat media rows are removed by the media pruning job."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    old = (
        select(OrderMessage.id)
        .join(Order, Order.id == OrderMessage.order_id)
        .where(OrderMessage.created_at < cutoff, Order.status != OrderStatus.disputed)
    )
    from sqlalchemy import delete

    result = await session.execute(delete(OrderMessageRaw).where(OrderMessageRaw.message_id.in_(old)))
    return int(result.rowcount or 0)  # type: ignore[attr-defined]
