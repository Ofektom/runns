"""Disputes (Phase 4B §3.9, §3.10). Domain code only: no channel imports (CLAUDE.md rule 7).

    report()    the customer reports items (at the gate: arrived -> disputed; or within
                `disputes.window_hours` of delivery). Builds the evidence pack, tells the agents.
    reply()     an involved agent gives their side, until `reply_due_at` (the review never waits).
    decide()    ops: upheld | partial | rejected, a fault, a note. At the gate the order first
                completes (`resolve`, with the completion journals). Then the refund and recovery:
                  dispute_losses funds every refund (bank: the Phase 3 refund; credit: customer_credit),
                  recovered from the at-fault agent's wallet, then reserve; the rest is a
                  `dispute_guarantor` alert. Fault `none`: Runns carries it.
                Penalties: a strike per at-fault upheld/partial dispute, suspension after
                `disputes.suspend_after`; card-only payment after `disputes.customer_card_only_after`
                rejected disputes.
    held_kobo() an agent's payout is capped while a dispute about their order is open.

Every money movement is a balanced journal through `Ledger.post` (rules 2 and 3), keyed on the
dispute, so a retry posts nothing twice.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent, AgentEvent
from app.catalog.config_store import SettingsView, load_settings
from app.customers.models import Customer
from app.disputes.models import FAULT_CAUSES, FAULTS, REASONS, Dispute
from app.ledger.models import LedgerAccount, LedgerEntry, LedgerJournal
from app.ledger.service import Ledger, acct, cr, dr
from app.media.models import MediaRecord
from app.media.store import MediaKind
from app.notify import service as notices
from app.ops.alerts import raise_alert
from app.orders.models import Order, OrderItem, OrderPurchase, OrderStatus
from app.orders.state_machine import Actor, OrderEventName, lock_order, record_event, transition

log = structlog.get_logger(__name__)

LAGOS = ZoneInfo("Africa/Lagos")
Outcome = Literal["upheld", "partial", "rejected"]


class DisputeError(Exception):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


@dataclass(frozen=True)
class Reportable:
    stage: Literal["at_gate", "after_delivery"] | None  # None: can't report now
    until: datetime | None  # after delivery: the end of the window


# ---- who and what ----


async def involved(session: AsyncSession, order: Order) -> dict[str, uuid.UUID]:
    """{"shopper": agent, "rider": agent} (rider only when the bags changed hands)."""
    from app.orders import legs as order_legs

    found = await order_legs.for_order(session, order.id)
    if not order_legs.is_split(found):
        return {"shopper": order.agent_id} if order.agent_id else {}
    out: dict[str, uuid.UUID] = {}
    shop, deliver = order_legs.leg_of_kind(found, "shop"), order_legs.leg_of_kind(found, "deliver")
    if shop is not None and shop.agent_id is not None:
        out["shopper"] = shop.agent_id
    if deliver is not None and deliver.agent_id is not None:
        out["rider"] = deliver.agent_id
    return out


async def item_costs(session: AsyncSession, order_id: uuid.UUID) -> dict[uuid.UUID, tuple[int, list[uuid.UUID]]]:
    """What each bought item cost (the sum of its purchases) and those purchases."""
    rows = (await session.execute(select(OrderPurchase).where(OrderPurchase.order_id == order_id))).scalars()
    out: dict[uuid.UUID, tuple[int, list[uuid.UUID]]] = {}
    for p in rows:
        cost, ids = out.get(p.order_item_id, (0, []))
        out[p.order_item_id] = (cost + p.price_kobo, [*ids, p.id])
    return out


async def open_for(session: AsyncSession, order_id: uuid.UUID) -> Dispute | None:
    stmt = select(Dispute).where(Dispute.order_id == order_id, Dispute.status == "open")
    return (await session.execute(stmt)).scalar_one_or_none()


async def latest_for(session: AsyncSession, order_id: uuid.UUID) -> Dispute | None:
    stmt = select(Dispute).where(Dispute.order_id == order_id).order_by(Dispute.created_at.desc()).limit(1)
    return (await session.execute(stmt)).scalar_one_or_none()


def reportable(order: Order, settings: SettingsView, now: datetime) -> Reportable:
    if not settings.get_bool("features.disputes"):
        return Reportable(None, None)
    if order.status == OrderStatus.arrived:
        return Reportable("at_gate", None)
    if order.status in (OrderStatus.completed, OrderStatus.settled) and order.completed_at is not None:
        until = order.completed_at + timedelta(hours=settings.get_int("disputes.window_hours"))
        return Reportable("after_delivery", until) if now < until else Reportable(None, until)
    return Reportable(None, None)


def due_inside_hours(start: datetime, minutes: int, hours: str) -> datetime:
    """`start` + `minutes`, counting only time inside `hours` ("07:00-19:00", Lagos)."""
    opens_s, closes_s = hours.split("-")
    opens, closes = time.fromisoformat(opens_s), time.fromisoformat(closes_s)
    at = start.astimezone(LAGOS)
    left = timedelta(minutes=minutes)
    while True:
        day_open = at.replace(hour=opens.hour, minute=opens.minute, second=0, microsecond=0)
        day_close = at.replace(hour=closes.hour, minute=closes.minute, second=0, microsecond=0)
        if at < day_open:
            at = day_open
        if at >= day_close:
            at = (day_open + timedelta(days=1)).replace(hour=opens.hour, minute=opens.minute)
            continue
        if at + left <= day_close:
            return (at + left).astimezone(UTC)
        left -= day_close - at
        at = day_open + timedelta(days=1)


def inside_hours(now: datetime, hours: str) -> bool:
    opens_s, closes_s = hours.split("-")
    here = now.astimezone(LAGOS).time()
    return time.fromisoformat(opens_s) <= here < time.fromisoformat(closes_s)


# ---- report ----


async def report(
    session: AsyncSession,
    order_id: uuid.UUID,
    *,
    items: list[dict[str, Any]],
    photo_media_ids: list[uuid.UUID],
    note: str | None,
    now: datetime | None = None,
) -> Dispute:
    """`items`: [{item_id, reason}]. Refused unless every rule in §3.9 holds."""
    now = now or datetime.now(UTC)
    settings = await load_settings(session)
    order = await lock_order(session, order_id)
    can = reportable(order, settings, now)
    if can.stage is None:
        raise DisputeError("not_reportable", "this order can't have a problem reported now")
    if await open_for(session, order.id) is not None:
        raise DisputeError("already_open", "a problem with this order is already being looked at")
    if not items:
        raise DisputeError("no_items", "choose the items with a problem", 422)
    if not photo_media_ids:
        raise DisputeError("photo_needed", "take a photo of the problem", 422)
    for media_id in photo_media_ids:
        media = await session.get(MediaRecord, media_id)
        if media is None or media.kind != MediaKind.dispute_photo:
            raise DisputeError("photo_needed", "take the photo with your camera in Runns", 422)
    costs = await item_costs(session, order.id)
    names = {
        i.id: i.name for i in (await session.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars()
    }
    chosen: list[dict[str, Any]] = []
    for entry in items:
        item_id = uuid.UUID(str(entry["item_id"]))
        reason = str(entry.get("reason"))
        if reason not in REASONS:
            raise DisputeError("bad_reason", "the reason must be spoiled, wrong item or short quantity", 422)
        if item_id not in names:
            raise DisputeError("unknown_item", "that item isn't on this order", 422)
        if item_id not in costs:  # skipped: never bought, its money already came back
            raise DisputeError("not_bought", f"{names[item_id]} wasn't bought, so its money came back", 422)
        if any(c["item_id"] == str(item_id) for c in chosen):
            raise DisputeError("duplicate_item", "each item once", 422)
        cost, purchases = costs[item_id]
        chosen.append(
            {
                "item_id": str(item_id), "name": names[item_id], "reason": reason, "cost_kobo": cost,
                "purchase_ids": [str(p) for p in purchases],
            }
        )  # fmt: skip
    dispute = Dispute(
        order_id=order.id,
        customer_id=order.customer_id,
        stage=can.stage,
        items=chosen,
        photo_media_ids=[str(m) for m in photo_media_ids],
        customer_note=(note or "").strip()[:1000] or None,
        replies=[],
        reply_due_at=now + timedelta(minutes=settings.get_int("disputes.reply_minutes")),
        decide_due_at=due_inside_hours(
            now, settings.get_int("disputes.sla_minutes"), settings.get_str("disputes.hours")
        ),
    )
    session.add(dispute)
    await session.flush()
    customer = Actor("customer", str(order.customer_id) if order.customer_id else None)
    if can.stage == "at_gate":
        await transition(session, order.id, OrderEventName.dispute, customer)
    await record_event(session, order, "dispute_opened", customer, data={"dispute": dispute.code})
    dispute.evidence = await build_evidence(session, order, dispute)
    for agent_id in (await involved(session, order)).values():
        await notices.queue(session, "agent", agent_id, "dispute_opened", {"code": order.code}, order_id=order.id)
    await session.flush()
    log.info("dispute_opened", dispute=dispute.code, stage=dispute.stage, items=len(chosen))
    return dispute


# ---- evidence ----


async def build_evidence(session: AsyncSession, order: Order, dispute: Dispute) -> dict[str, Any]:
    """What ops see beside the photos: never shown to the customer."""
    from app.chat.models import OrderMessage
    from app.escrow.models import Tranche
    from app.orders import legs as order_legs

    purchases = (
        await session.execute(
            select(OrderPurchase, func.ST_Y(OrderPurchase.point), func.ST_X(OrderPurchase.point))
            .where(OrderPurchase.order_id == order.id)
            .order_by(OrderPurchase.recorded_at)
        )
    ).all()
    tranches = (
        (
            await session.execute(
                select(Tranche)
                .where(Tranche.order_id == order.id, Tranche.status.in_(("sent", "sending", "success")))
                .order_by(Tranche.seq)
            )
        )
        .scalars()
        .all()
    )
    # Which tranche paid for each purchase: purchases in time order against the money sent.
    bounds: list[tuple[int, int]] = []
    total = 0
    for t in tranches:
        total += t.amount_kobo
        bounds.append((t.seq, total))
    spent = 0
    paid_from: dict[uuid.UUID, int | None] = {}
    for p, _, _ in purchases:
        spent += p.price_kobo
        paid_from[p.id] = next((seq for seq, upto in bounds if spent <= upto), None)
    by_id = {p.id: (p, lat, lng) for p, lat, lng in purchases}
    items = []
    for entry in dispute.items:
        bought = []
        for pid in entry["purchase_ids"]:
            p, lat, lng = by_id[uuid.UUID(pid)]
            bought.append(
                {
                    "purchase_id": pid, "price_kobo": p.price_kobo, "quantity_milli": p.quantity_milli,
                    "photo_media_id": str(p.photo_media_id) if p.photo_media_id else None,
                    "at": p.recorded_at.isoformat(), "place": p.place_kind,
                    "lat": float(lat) if lat is not None else None, "lng": float(lng) if lng is not None else None,
                    "tranche": paid_from.get(p.id),
                }
            )  # fmt: skip
        words = [w for w in str(entry["name"]).lower().replace(",", " ").split() if len(w) > 2]
        chat: list[dict[str, Any]] = []
        if words:
            rows = (
                (
                    await session.execute(
                        select(OrderMessage)
                        .where(
                            OrderMessage.order_id == order.id,
                            OrderMessage.body.is_not(None),
                            func.lower(OrderMessage.body).contains(words[0]),
                        )
                        .order_by(OrderMessage.created_at.desc())
                        .limit(20)
                    )
                )
                .scalars()
                .all()
            )
            chat = [
                {"role": m.sender_role, "text": m.body, "at": m.created_at.isoformat()}  # stored masked
                for m in reversed(rows)
            ]
        items.append({"item_id": entry["item_id"], "purchases": bought, "chat": chat})

    legs = await order_legs.for_order(session, order.id)
    handoff = None
    if order_legs.is_split(legs):
        deliver = order_legs.leg_of_kind(legs, "deliver")
        handoff = {
            "at": deliver.handed_off_at.isoformat() if deliver and deliver.handed_off_at else None,
            **{role: str(agent) for role, agent in (await involved(session, order)).items()},
        }
    photos = [
        (await session.get_one(MediaRecord, uuid.UUID(m))).created_at.isoformat() for m in dispute.photo_media_ids
    ]
    since = datetime.now(UTC) - timedelta(days=30)
    agents: dict[str, Any] = {}
    for role, agent_id in (await involved(session, order)).items():
        upheld = (
            await session.execute(
                select(func.count())
                .select_from(AgentEvent)
                .where(
                    AgentEvent.agent_id == agent_id, AgentEvent.kind == "dispute_strike", AgentEvent.created_at >= since
                )
            )
        ).scalar_one()
        agents[role] = {"agent_id": str(agent_id), "at_fault_30d": int(upheld)}
    history: dict[str, int] = {}
    if order.customer_id is not None:
        counts = (
            await session.execute(
                select(Dispute.status, func.count())
                .where(Dispute.customer_id == order.customer_id, Dispute.id != dispute.id)
                .group_by(Dispute.status)
            )
        ).all()
        history = {str(status): int(n) for status, n in counts}
        history["orders"] = int(
            (
                await session.execute(
                    select(func.count()).select_from(Order).where(Order.customer_id == order.customer_id)
                )
            ).scalar_one()
        )
    return {
        "items": items,
        "handoff": handoff,
        "delivered_at": order.completed_at.isoformat() if order.completed_at else None,
        "arrived_at": order.arrived_at.isoformat() if order.arrived_at else None,
        "photos_at": photos,
        "agents": agents,
        "customer_history": history,
    }


# ---- replies and the refund route ----


async def reply(
    session: AsyncSession, dispute_id: uuid.UUID, agent: Agent, text: str, now: datetime | None = None
) -> Dispute:
    now = now or datetime.now(UTC)
    dispute = await session.get(Dispute, dispute_id, with_for_update=True)
    if dispute is None:
        raise DisputeError("not_found", "no such problem report", 404)
    order = await session.get_one(Order, dispute.order_id)
    roles = {agent_id: role for role, agent_id in (await involved(session, order)).items()}
    if agent.id not in roles:
        raise DisputeError("not_found", "no such problem report", 404)
    if dispute.status != "open":
        raise DisputeError("closed", "Runns has already decided this")
    if now > dispute.reply_due_at:
        raise DisputeError("reply_closed", "the time to reply has passed; Runns is deciding")
    if any(r["agent_id"] == str(agent.id) for r in dispute.replies):
        raise DisputeError("already_replied", "you've already sent your side")
    text = text.strip()
    if len(text) < 3:
        raise DisputeError("reply_too_short", "say what happened", 422)
    dispute.replies = [
        *dispute.replies,
        {"agent_id": str(agent.id), "role": roles[agent.id], "text": text[:1000], "at": now.isoformat()},
    ]
    await record_event(session, order, "dispute_reply", Actor("agent", str(agent.id)), data={"dispute": dispute.code})
    await session.flush()
    return dispute


async def set_refund_to(session: AsyncSession, dispute: Dispute, to: str) -> Dispute:
    if dispute.status != "open":
        raise DisputeError("closed", "Runns has already decided this")
    if to not in ("source", "credit"):
        raise DisputeError("bad_refund_to", "choose your bank or Runns credit", 422)
    if to == "credit" and not (await load_settings(session)).get_bool("refunds.credit_enabled"):
        raise DisputeError("credit_off", "Runns credit isn't available yet", 422)
    dispute.refund_to = to
    await session.flush()
    return dispute


# ---- decision ----


def at_fault_agent(fault: str, people: dict[str, uuid.UUID]) -> uuid.UUID | None:
    if fault == "shopping_agent":
        return people.get("shopper")
    if fault == "rider":
        return people.get("rider")
    return None


async def decide(
    session: AsyncSession,
    dispute_id: uuid.UUID,
    *,
    outcome: Outcome,
    fault: str,
    fault_cause: str,
    note: str | None,
    by: str,
    by_owner: bool,
    refund_kobo: int | None = None,
    now: datetime | None = None,
) -> Dispute:
    now = now or datetime.now(UTC)
    dispute = await session.get(Dispute, dispute_id, with_for_update=True)
    if dispute is None:
        raise DisputeError("not_found", "no such dispute", 404)
    if dispute.status != "open":
        raise DisputeError("closed", "this dispute is already decided")
    if dispute.escalated and not by_owner:
        raise DisputeError("owner_only", "an escalated dispute is decided by an owner", 403)
    if fault not in FAULTS or fault_cause not in FAULT_CAUSES:
        raise DisputeError("bad_fault", "choose a fault", 422)
    cost = sum(int(i["cost_kobo"]) for i in dispute.items)
    if outcome == "upheld":
        amount = cost
    elif outcome == "partial":
        if refund_kobo is None or not 0 < refund_kobo <= cost:
            raise DisputeError("bad_amount", f"a partial refund is more than ₦0 and at most ₦{cost / 100:,.0f}", 422)
        amount = refund_kobo
    else:
        amount = 0
    order = await lock_order(session, dispute.order_id)
    people = await involved(session, order)
    actor = Actor("admin", by)
    if dispute.stage == "at_gate" and order.status == OrderStatus.disputed:
        from app.escrow import service as escrow

        # The order completes first (completion journals, change refund), so the at-fault
        # agent's fee is in their wallet before recovery.
        await escrow.complete(session, order.id, actor, event=OrderEventName.resolve)
    dispute.status = outcome
    dispute.fault, dispute.fault_cause = fault, fault_cause
    dispute.refund_kobo = amount
    dispute.note_to_customer = (note or "").strip()[:1000] or None
    dispute.decided_by, dispute.decided_at = by, now
    await _refund(session, order, dispute, amount)
    culprit = at_fault_agent(fault, people)
    if amount > 0 and culprit is not None:
        await _recover(session, order, dispute, culprit, amount)
    if outcome != "rejected" and culprit is not None:
        await _strike(session, dispute, culprit, by, now)
    if outcome == "rejected" and dispute.customer_id is not None:
        await _maybe_card_only(session, dispute.customer_id, now)
    await record_event(
        session, order, "dispute_decided", actor,
        data={"dispute": dispute.code, "outcome": outcome, "refund_kobo": amount, "fault": fault},
    )  # fmt: skip
    if order.customer_id is not None:
        await notices.queue(
            session, "customer", order.customer_id, "dispute_decided",
            {"code": order.code, "outcome": CUSTOMER_OUTCOME[outcome], "amount": f"{amount / 100:,.0f}"},
            order_id=order.id,
        )  # fmt: skip
    for agent_id in people.values():
        await notices.queue(session, "agent", agent_id, "dispute_decided", {"code": order.code}, order_id=order.id)
    await session.flush()
    log.info("dispute_decided", dispute=dispute.code, outcome=outcome, fault=fault, amount=amount)
    return dispute


CUSTOMER_OUTCOME = {
    "upheld": "We agree",
    "partial": "We agree in part",
    "rejected": "We couldn't agree",
}


async def _refund(session: AsyncSession, order: Order, dispute: Dispute, amount: int) -> None:
    if amount <= 0:
        return
    ledger = Ledger(session)
    settings = await load_settings(session)
    if dispute.refund_to == "credit" and settings.get_bool("refunds.credit_enabled") and dispute.customer_id:
        await ledger.post(
            f"dispute_refund:{dispute.id}",
            "dispute_refund",
            [dr(acct("dispute_losses"), amount), cr(acct("customer_credit", dispute.customer_id), amount)],
            order_id=order.id,
            memo=f"{dispute.code} as Runns credit",
        )
        return
    from app.escrow.service import _success_payment
    from app.payments import refunds

    payment = await _success_payment(session, order.id)
    if payment is None:
        await raise_alert(
            session, "dispute_refund_unpaid", f"{dispute.code}: no payment to refund to.", ref=str(dispute.id),
            severity="critical",
        )  # fmt: skip
        return
    await refunds.create(
        session, payment, "dispute", amount, key=f"dispute_refund:{dispute.id}", funds_account=acct("dispute_losses")
    )


async def _recover(session: AsyncSession, order: Order, dispute: Dispute, agent_id: uuid.UUID, amount: int) -> None:
    """At fault: the agent's unpaid fees, then their trust reserve, then a guarantor alert."""
    ledger = Ledger(session)
    wallet, reserve, losses = acct("agent_wallet", agent_id), acct("agent_reserve", agent_id), acct("dispute_losses")
    from_wallet = min(amount, max(await ledger.balance(wallet), 0))
    await ledger.post(
        f"dispute_recover_wallet:{dispute.id}", "dispute_recover",
        [dr(wallet, from_wallet), cr(losses, from_wallet)], order_id=order.id, memo=dispute.code,
    )  # fmt: skip
    rest = amount - from_wallet
    from_reserve = min(rest, max(await ledger.balance(reserve), 0))
    await ledger.post(
        f"dispute_recover_reserve:{dispute.id}", "dispute_recover",
        [dr(reserve, from_reserve), cr(losses, from_reserve)], order_id=order.id, memo=dispute.code,
    )  # fmt: skip
    left = rest - from_reserve
    if left > 0:
        await raise_alert(
            session,
            "dispute_guarantor",
            f"{dispute.code} ({order.code}): ₦{left / 100:,.2f} couldn't be recovered from the agent; "
            "recover it from their guarantor.",
            ref=str(dispute.id),
            severity="critical",
        )


async def recover_from_guarantor(session: AsyncSession, dispute: Dispute, amount: int, by: str) -> None:
    """Ops record money recovered from the guarantor (audited by the caller)."""
    if amount <= 0:
        raise DisputeError("bad_amount", "enter the amount recovered", 422)
    open_loss = await recoverable_kobo(session, dispute)
    if amount > open_loss:
        raise DisputeError("bad_amount", f"at most ₦{open_loss / 100:,.0f} is still to recover", 422)
    n = (
        await session.execute(
            select(func.count())
            .select_from(LedgerJournal)
            .where(LedgerJournal.idempotency_key.like(f"dispute_recover_guarantor:{dispute.id}:%"))
        )
    ).scalar_one()
    await Ledger(session).post(
        f"dispute_recover_guarantor:{dispute.id}:{n + 1}", "dispute_recover",
        [dr(acct("paystack_balance"), amount), cr(acct("dispute_losses"), amount)],
        order_id=dispute.order_id, memo=f"{dispute.code} from the guarantor", by=by,
    )  # fmt: skip


async def recoverable_kobo(session: AsyncSession, dispute: Dispute) -> int:
    """What this dispute still has in dispute_losses (refunded less recovered) when it had a
    culprit; zero for fault `none` (Runns carries it)."""
    if dispute.fault in (None, "none") or not dispute.refund_kobo:
        return 0
    stmt = (
        select(func.coalesce(func.sum(LedgerEntry.credit_kobo), 0))
        .join(LedgerJournal, LedgerJournal.id == LedgerEntry.journal_id)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(
            LedgerAccount.code == "dispute_losses",
            LedgerJournal.idempotency_key.like(f"dispute_recover%:{dispute.id}%"),
        )
    )
    recovered = int((await session.execute(stmt)).scalar_one())
    return max(dispute.refund_kobo - recovered, 0)


async def _strike(session: AsyncSession, dispute: Dispute, agent_id: uuid.UUID, by: str, now: datetime) -> None:
    from app.agents import review

    session.add(
        AgentEvent(
            agent_id=agent_id, kind="dispute_strike", actor_type="admin", actor_id=by,
            data={"dispute": dispute.code, "fault_cause": dispute.fault_cause},
        )
    )  # fmt: skip
    await session.flush()
    rule = (await load_settings(session)).get("disputes.suspend_after")
    since = now - timedelta(days=int(rule["days"]))
    strikes = (
        await session.execute(
            select(func.count())
            .select_from(AgentEvent)
            .where(AgentEvent.agent_id == agent_id, AgentEvent.kind == "dispute_strike", AgentEvent.created_at >= since)
        )
    ).scalar_one()
    agent = await session.get_one(Agent, agent_id, with_for_update=True)
    if strikes >= int(rule["count"]) and agent.status == "active":
        await review.suspend(
            session, agent, f"{strikes} problems found to be their fault in {rule['days']} days", "system:disputes"
        )
        await raise_alert(
            session, "agent_suspended", f"{agent.first_name or 'An agent'} was paused after {strikes} disputes.",
            ref=str(agent.id),
        )  # fmt: skip
        await notices.queue(session, "agent", agent.id, "suspended", {})


async def _maybe_card_only(session: AsyncSession, customer_id: uuid.UUID, now: datetime) -> None:
    rule = (await load_settings(session)).get("disputes.customer_card_only_after")
    since = now - timedelta(days=int(rule["days"]))
    rejected = (
        await session.execute(
            select(func.count())
            .select_from(Dispute)
            .where(Dispute.customer_id == customer_id, Dispute.status == "rejected", Dispute.decided_at >= since)
        )
    ).scalar_one()
    if rejected >= int(rule["count"]):
        customer = await session.get_one(Customer, customer_id, with_for_update=True)
        if customer.payment_restriction != "card_only":
            customer.payment_restriction = "card_only"
            log.info("customer_card_only", rejected=rejected)


async def escalate(session: AsyncSession, dispute_id: uuid.UUID, by: str) -> Dispute:
    dispute = await session.get(Dispute, dispute_id, with_for_update=True)
    if dispute is None:
        raise DisputeError("not_found", "no such dispute", 404)
    if dispute.status != "open":
        raise DisputeError("closed", "this dispute is already decided")
    if dispute.escalated:
        raise DisputeError("already_escalated", "already with the owner")
    dispute.escalated = True
    order = await session.get_one(Order, dispute.order_id)
    await record_event(session, order, "dispute_escalated", Actor("admin", by), data={"dispute": dispute.code})
    await raise_alert(
        session, "dispute_escalated", f"{dispute.code} ({order.code}) needs an owner's decision.",
        ref=str(dispute.id), severity="critical",
    )  # fmt: skip
    await session.flush()
    return dispute


# ---- payout hold ----


async def held_kobo(session: AsyncSession, agent_id: uuid.UUID) -> int:
    """What the orders with an open dispute paid the agent, net (fees in, unproven float
    netted out), never more than the wallet holds. At the gate nothing is held: the fees
    aren't posted until the decision."""
    wallet = acct("agent_wallet", agent_id)
    open_orders = select(Dispute.order_id).where(Dispute.status == "open")
    stmt = (
        select(func.coalesce(func.sum(LedgerEntry.credit_kobo - LedgerEntry.debit_kobo), 0))
        .join(LedgerJournal, LedgerJournal.id == LedgerEntry.journal_id)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .where(LedgerAccount.code == wallet, LedgerJournal.order_id.in_(open_orders))
    )
    paid = int((await session.execute(stmt)).scalar_one())
    return max(0, min(paid, await Ledger(session).balance(wallet)))
