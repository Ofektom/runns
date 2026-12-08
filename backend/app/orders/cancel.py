"""Customer cancellation by stage (Phase 4A Part B; spec phase-4a §3.12).

- before payment: the existing `cancel` edge (nothing was paid);
- paid, no agent yet (up to `cancel.free_until`): a full refund, Runns absorbs Paystack's fee;
- an agent accepted, shopping not started (from `cancel.keep_collection_fee_from`): the
  collection fee is kept and the rest refunded; the amount is shown before the customer confirms;
- past `cancel.self_cancel_until`: no self-cancel; the customer gets help from ops.

The amounts come from one function (`preview`), so what the sheet shows is what is charged.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView, load_settings
from app.escrow import service as escrow
from app.ledger.service import Ledger, acct
from app.orders.models import Order, OrderQuote, OrderStatus
from app.orders.state_machine import Actor

S = OrderStatus

# The order lifecycle, for "up to" and "from" comparisons in the cancel settings.
_ORDER = (
    S.draft,
    S.quoted,
    S.awaiting_payment,
    S.funded,
    S.agent_assigned,
    S.shopping,
    S.extra_approval,
    S.out_for_delivery,
    S.arrived,
    S.completed,
)
UNPAID = (S.draft, S.quoted, S.awaiting_payment)

CancelKind = Literal["unpaid", "free", "fee", "help", "none"]


@dataclass(frozen=True)
class CancelPreview:
    kind: CancelKind
    refund_kobo: int = 0
    fee_kobo: int = 0


class CancelRefused(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _rank(status: OrderStatus) -> int:
    return _ORDER.index(status) if status in _ORDER else len(_ORDER)


def _stage(settings: SettingsView, key: str) -> int:
    return _rank(OrderStatus(settings.get(key)))


async def collection_fee_kobo(session: AsyncSession, order: Order) -> int:
    """The quote's collection fee for the option the customer paid for."""
    if order.current_quote_id is None:
        return 0
    quote = await session.get(OrderQuote, order.current_quote_id)
    if quote is None:
        return 0
    option = next((o for o in quote.options if o.get("vehicle") == order.vehicle_class), None)
    if option is None:
        return 0
    return int((option.get("costs") or {}).get("collection_fee", 0))


async def preview(session: AsyncSession, order: Order) -> CancelPreview:
    if order.status in UNPAID:
        return CancelPreview("unpaid")
    rank = _rank(order.status)
    if rank >= len(_ORDER) - 1:  # completed and beyond, refunded, cancelled, expired
        return CancelPreview("none")
    settings = await load_settings(session)
    if rank > _stage(settings, "cancel.self_cancel_until"):
        return CancelPreview("help")
    held = max(await Ledger(session).balance(acct("customer_funds", order.id)), 0)
    if rank <= _stage(settings, "cancel.free_until"):
        return CancelPreview("free", refund_kobo=held)
    if rank >= _stage(settings, "cancel.keep_collection_fee_from"):
        fee = min(await collection_fee_kobo(session, order), held)
        return CancelPreview("fee", refund_kobo=held - fee, fee_kobo=fee)
    return CancelPreview("free", refund_kobo=held)


async def cancel_paid(session: AsyncSession, order: Order, actor: Actor) -> CancelPreview:
    """Cancel a paid order by its stage. The caller commits."""
    result = await preview(session, order)
    if result.kind == "help":
        raise CancelRefused("ask_for_help", "shopping has started: ask Runns for help to change or cancel")
    if result.kind not in ("free", "fee"):
        raise CancelRefused("not_cancellable", f"an order that is {order.status} can't be cancelled here")
    try:
        await escrow.refund_order(session, order.id, "cancelled", actor, keep_kobo=result.fee_kobo)
    except escrow.EscrowError as exc:
        raise CancelRefused(exc.code, str(exc)) from None
    return result
