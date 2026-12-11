"""Split-Milestone Escrow as domain functions (CLAUDE.md rule 15; spec phase-3 §3.6).

Item money reaches the agent in tranches capped by tier, each unlocked by a milestone:

    assign()       plans the tranches with the agent's tier cap (dispatch rule: a basket above
                   `escrow.dispatch_cap_multiplier` × cap needs a higher tier)
    check_in()     M1: a fresh live selfie wherever the agent shops; GPS refuses only when far from the delivery
                   -> tranche 1 is released and the order starts shopping
    record_proof() purchases proven -> when proof covers `escrow.m2_proof_bp` of the money
                   released so far (M2), the next tranche is released; an item far above its
                   quoted median pauses it and raises an ops flag
    approve_extra() an approved price increase is released as its own tranche, only up to the
                   order's spare item money
    complete()     fees to wallets and revenue, unproven float netted from the agent's wallet,
                   then reserve (M3), change refunded

Every release is a journal into `agent_float:{agent}` followed by a transfer. No agent-facing
endpoint exists in Phase 3; Phase 4's agent API calls these.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.catalog.config_store import SettingsView, load_settings
from app.ledger.models import LedgerJournal
from app.ledger.service import Ledger, acct, cr, dr
from app.ledger.settle import request_settle
from app.media.models import MediaRecord
from app.media.store import MediaKind
from app.ops.alerts import raise_alert
from app.orders.models import Order, OrderApproval, OrderFlag, OrderItem, OrderPurchase, OrderQuote, OrderStatus
from app.orders.purchases import item_quoted_kobo, item_states
from app.orders.state_machine import Actor, OrderEventName, lock_order, record_event, transition
from app.payments import refunds, transfers
from app.payments.models import Payment, Transfer, TransferRecipient

from .models import Milestone, Tranche

log = structlog.get_logger(__name__)

TIERS = ("T0", "T1", "T2")
WHATSAPP_MAX_TIER = "T1"  # CLAUDE.md rule 18
RELEASED = ("sending", "sent")


class EscrowError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def effective_tier(agent: Agent) -> str:
    tier = agent.tier if agent.tier in TIERS else "T0"
    if agent.channel == "whatsapp" and TIERS.index(tier) > TIERS.index(WHATSAPP_MAX_TIER):
        return WHATSAPP_MAX_TIER
    return tier


def plan_amounts(basket_kobo: int, cap_kobo: int) -> list[int]:
    out: list[int] = []
    left = basket_kobo
    while left > 0:
        out.append(min(cap_kobo, left))
        left -= out[-1]
    return out


def max_fix_accuracy_m(settings: SettingsView) -> int:
    """The GPS accuracy Arrived must beat (at the customer's gate)."""
    return settings.get_int("escrow.m1_max_accuracy_m")


def proof_needed_kobo(released_kobo: int, settings: SettingsView) -> int:
    """M2: the proof the next tranche needs (90% of the money released so far)."""
    return released_kobo * settings.get_int("escrow.m2_proof_bp") // 10_000


def can_carry(tier: str, basket_kobo: int, settings: SettingsView) -> bool:
    """The dispatch rule: a tier may take a basket up to its cap × the multiplier."""
    caps: dict[str, int] = settings.get("escrow.tranche_cap_kobo")
    return basket_kobo <= settings.get_int("escrow.dispatch_cap_multiplier") * int(caps.get(tier, 0))


def cap_for(agent: Agent, settings: SettingsView) -> int:
    caps: dict[str, int] = settings.get("escrow.tranche_cap_kobo")
    return int(caps[effective_tier(agent)])


# ---- money read from the ledger and the tranche rows ----


async def released_kobo(session: AsyncSession, order_id: uuid.UUID) -> int:
    stmt = select(func.coalesce(func.sum(Tranche.amount_kobo), 0)).where(
        Tranche.order_id == order_id, Tranche.status.in_(RELEASED)
    )
    return int((await session.execute(stmt)).scalar_one())


async def proven_kobo(session: AsyncSession, order_id: uuid.UUID) -> int:
    return await Ledger(session).debited(acct("customer_funds", order_id), "proof")


async def recipient_for(session: AsyncSession, agent: Agent) -> TransferRecipient | None:
    """The agent's active bank account for transfers, if any."""
    return (
        await session.execute(
            select(TransferRecipient)
            .where(
                TransferRecipient.owner_type == "agent",
                TransferRecipient.owner_id == agent.id,
                TransferRecipient.is_active.is_(True),
            )
            .order_by(TransferRecipient.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _recipient(session: AsyncSession, agent: Agent) -> TransferRecipient:
    recipient = await recipient_for(session, agent)
    if recipient is None:
        raise EscrowError("no_bank_account", "the agent has no bank account for transfers")
    return recipient


async def _round(session: AsyncSession, tranche: Tranche) -> int:
    """Each release after a failed or reversed transfer is a new round with new keys."""
    undone = (
        await session.execute(
            select(func.count())
            .select_from(LedgerJournal)
            .where(LedgerJournal.idempotency_key.like(f"unrelease:{tranche.id}:%"))
        )
    ).scalar_one()
    return int(undone) + 1


async def _release(session: AsyncSession, tranche: Tranche, agent: Agent, now: datetime) -> None:
    recipient = await _recipient(session, agent)
    n = await _round(session, tranche)
    await Ledger(session).post(
        f"release:{tranche.id}:r{n}",
        "release",
        [dr(acct("agent_float", agent.id), tranche.amount_kobo), cr(acct("paystack_balance"), tranche.amount_kobo)],
        order_id=tranche.order_id,
        memo=f"tranche {tranche.seq} ({tranche.milestone})",
    )
    tranche.status = "sending"
    tranche.unlocked_at = tranche.unlocked_at or now
    await transfers.queue(
        session,
        purpose="tranche",
        ref_id=tranche.id,
        recipient=recipient,
        amount_kobo=tranche.amount_kobo,
        key=f"tranche:{tranche.id}:r{n}",
        order_id=tranche.order_id,
    )
    log.info("tranche_released", order_id=str(tranche.order_id), seq=tranche.seq, amount=tranche.amount_kobo)


async def on_tranche_transfer(session: AsyncSession, transfer: Transfer, outcome: str, *, was_success: bool) -> None:
    """Called by app.payments.transfers when a tranche's transfer finishes."""
    tranche = await session.get(Tranche, transfer.ref_id, with_for_update=True)
    if tranche is None:
        return
    if outcome == "success":
        tranche.status = "sent"
        tranche.sent_at = datetime.now(UTC)
        if tranche.kind == "extra":
            # The customer pays the extra transfer (spec §6 Q3a): taken from their change.
            cost = (transfer.fee_kobo or 0) + (transfer.stamp_duty_kobo or 0)
            await Ledger(session).post(
                f"extra_cost:{tranche.id}",
                "extra_cost",
                [dr(acct("customer_funds", tranche.order_id), cost), cr(acct("platform_revenue"), cost)],
                order_id=tranche.order_id,
            )
        await request_settle(session, tranche.order_id)
        return
    # failed (after every retry) or reversed: the money is back in the balance.
    n = await _round(session, tranche)
    await Ledger(session).post(
        f"unrelease:{tranche.id}:r{n}",
        "unrelease",
        [
            dr(acct("paystack_balance"), tranche.amount_kobo),
            cr(acct("agent_float", tranche.agent_id), tranche.amount_kobo),
        ],
        order_id=tranche.order_id,
        memo=outcome,
    )
    if outcome == "reversed":
        tranche.status = "unlocked"
        agent = await session.get_one(Agent, tranche.agent_id)
        await _release(session, tranche, agent, datetime.now(UTC))
    else:
        tranche.status = "failed"  # an admin retries (Finance) once the cause is fixed


async def retry_tranche(session: AsyncSession, tranche_id: uuid.UUID) -> None:
    tranche = await session.get(Tranche, tranche_id, with_for_update=True)
    if tranche is None or tranche.status != "failed":
        raise EscrowError("not_failed", "only a failed tranche can be sent again")
    agent = await session.get_one(Agent, tranche.agent_id)
    await _release(session, tranche, agent, datetime.now(UTC))


# ---- assign and plan ----


async def assign(session: AsyncSession, order_id: uuid.UUID, agent_id: uuid.UUID, actor: Actor) -> list[Tranche]:
    order = await lock_order(session, order_id)
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.status != "active":
        raise EscrowError("unknown_agent", "that agent can't take orders")
    settings = await load_settings(session)
    cap = cap_for(agent, settings)
    if order.basket_kobo > settings.get_int("escrow.dispatch_cap_multiplier") * cap:
        raise EscrowError("tier_too_low", f"a {effective_tier(agent)} agent can't take a basket this size")
    order.agent_id = agent.id
    await transition(session, order.id, OrderEventName.assign, actor, data={"agent": str(agent.id)})
    planned: list[Tranche] = []
    for seq, amount in enumerate(plan_amounts(order.basket_kobo, cap), start=1):
        tranche = Tranche(
            order_id=order.id,
            agent_id=agent.id,
            seq=seq,
            kind="planned",
            amount_kobo=amount,
            milestone="M1" if seq == 1 else "M2",
            status="planned",
            idempotency_key=f"tranche:{order.id}:{seq}",
        )
        session.add(tranche)
        planned.append(tranche)
    await session.flush()
    return planned


async def cancel_planned(session: AsyncSession, order_id: uuid.UUID) -> None:
    """Drop the planned tranches of an agent who leaves before any money moved (unassign)."""
    if await released_kobo(session, order_id):
        raise EscrowError("money_released", "money was already released to the agent")
    await session.execute(delete(Tranche).where(Tranche.order_id == order_id, Tranche.status == "planned"))


async def _agent_on(session: AsyncSession, order: Order, agent_id: uuid.UUID) -> Agent:
    if order.agent_id != agent_id:
        raise EscrowError("not_your_order", "this order is assigned to another agent")
    return await session.get_one(Agent, agent_id)


# ---- M1: check-in (founder, 10 Dec 2026: a market or any shop; the selfie decides) ----


async def check_in(
    session: AsyncSession,
    order_id: uuid.UUID,
    agent_id: uuid.UUID,
    *,
    lat: float,
    lng: float,
    accuracy_m: int,
    selfie_media_id: uuid.UUID | None,
    now: datetime | None = None,
) -> Milestone:
    now = now or datetime.now(UTC)
    order = await lock_order(session, order_id)
    agent = await _agent_on(session, order, agent_id)
    if order.status != OrderStatus.agent_assigned:
        raise EscrowError("wrong_status", f"check-in needs an assigned order, not {order.status.value}")
    settings = await load_settings(session)
    reasons: list[str] = []
    from app.catalog.maps import GeoPoint
    from app.orders import checkin

    here = GeoPoint(lat, lng)
    away = await checkin.too_far(session, order, here, settings)
    if away is not None:
        reasons.append("too_far")  # the only thing GPS decides (4B §3.17)
    place = await checkin.where(session, order, here, settings)
    selfie = await session.get(MediaRecord, selfie_media_id) if selfie_media_id else None
    max_age = timedelta(seconds=settings.get_int("escrow.m1_selfie_max_age_s"))
    if selfie is None or selfie.kind != MediaKind.selfie_live.value:
        reasons.append("selfie_missing")
    elif now - selfie.created_at > max_age:
        reasons.append("selfie_stale")
    milestone = Milestone(
        order_id=order.id,
        agent_id=agent.id,
        kind="M1",
        evidence={
            "lat": lat,
            "lng": lng,
            "accuracy_m": accuracy_m,
            "selfie": str(selfie_media_id),
            "place": place.as_json(),
            "distance_m": away,
            "gps_rough": accuracy_m > settings.get_int("agents.online_max_accuracy_m"),
        },
        passed=not reasons,
        reason=",".join(reasons) or None,
    )
    session.add(milestone)
    await session.flush()
    if reasons:
        log.info("m1_refused", order=order.code, reasons=reasons)
        return milestone
    first = (
        await session.execute(select(Tranche).where(Tranche.order_id == order.id, Tranche.seq == 1).with_for_update())
    ).scalar_one()
    if first.status == "planned":
        await _release(session, first, agent, now)
    await transition(session, order.id, OrderEventName.start_shopping, Actor("agent", str(agent.id)))
    return milestone


# ---- M2: proof, then the next tranche ----


def _expected_kobo(item: OrderItem) -> int:
    """What the item should cost at the quoted median (before the buffer)."""
    if item.unit_price_kobo and item.quantity_milli:
        return item.unit_price_kobo * item.quantity_milli // 1000
    return item_quoted_kobo(item)


async def record_proof(
    session: AsyncSession, order_id: uuid.UUID, agent_id: uuid.UUID, purchase_ids: list[uuid.UUID]
) -> Tranche | None:
    """Prove purchases (each once) and release the next tranche when M2 is met. Returns it."""
    order = await lock_order(session, order_id)
    agent = await _agent_on(session, order, agent_id)
    if order.status not in (OrderStatus.shopping, OrderStatus.extra_approval):
        raise EscrowError("wrong_status", f"proof needs a shopping order, not {order.status.value}")
    settings = await load_settings(session)
    ledger = Ledger(session)
    rows = (
        await session.execute(
            select(OrderPurchase, OrderItem)
            .join(OrderItem, OrderItem.id == OrderPurchase.order_item_id)
            .where(OrderPurchase.order_id == order.id, OrderPurchase.id.in_(purchase_ids))
        )
    ).all()
    if len(rows) != len(set(purchase_ids)):
        raise EscrowError("unknown_purchase", "a purchase isn't on this order")
    pause_bp = settings.get_int("escrow.m2_price_pause_bp")
    paused: list[str] = []
    for purchase, item in rows:
        posted = await ledger.post(
            f"proof:{purchase.id}",
            "proof",
            [
                dr(acct("customer_funds", order.id), purchase.price_kobo),
                cr(acct("agent_float", agent.id), purchase.price_kobo),
            ],
            order_id=order.id,
            memo=item.name,
        )
        expected = _expected_kobo(item)
        if posted is not None and expected and purchase.price_kobo * 10_000 > expected * (10_000 + pause_bp):
            paused.append(item.name)
            session.add(
                OrderFlag(
                    order_id=order.id,
                    kind="price_over_median",
                    evidence={"item": item.name, "price": purchase.price_kobo, "expected": expected},
                )
            )
    released = await released_kobo(session, order.id)
    proven = await proven_kobo(session, order.id)
    met = proven * 10_000 >= released * settings.get_int("escrow.m2_proof_bp")
    session.add(
        Milestone(
            order_id=order.id,
            agent_id=agent.id,
            kind="M2",
            evidence={"proven": proven, "released": released, "purchases": [str(p) for p in purchase_ids]},
            passed=met and not paused,
            reason="price_pause" if paused else (None if met else "not_enough_proof"),
        )
    )
    await session.flush()
    if paused or not met:
        return None
    nxt = (
        await session.execute(
            select(Tranche)
            .where(Tranche.order_id == order.id, Tranche.status == "planned", Tranche.kind == "planned")
            .order_by(Tranche.seq)
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()
    if nxt is None:
        return None
    planned_released = (
        await session.execute(
            select(func.coalesce(func.sum(Tranche.amount_kobo), 0)).where(
                Tranche.order_id == order.id, Tranche.kind == "planned", Tranche.status.in_(RELEASED)
            )
        )
    ).scalar_one()
    amount = min(nxt.amount_kobo, order.basket_kobo - int(planned_released))
    if amount <= 0:
        nxt.status = "cancelled"
        return None
    nxt.amount_kobo = amount
    await _release(session, nxt, agent, datetime.now(UTC))
    return nxt


# ---- extra approvals ----


async def spare_item_kobo(session: AsyncSession, order: Order) -> int:
    """Item money not yet spent nor needed for the items still to buy."""
    states = await item_states(session, order.id)
    items = (await session.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
    still_needed = sum(item_quoted_kobo(i) for i in items if states.get(i.id) not in ("bought", "skipped"))
    return order.basket_kobo - await proven_kobo(session, order.id) - still_needed


async def approve_extra(
    session: AsyncSession, order_id: uuid.UUID, approval_id: uuid.UUID, now: datetime | None = None
) -> Tranche:
    order = await lock_order(session, order_id)
    if order.status not in (OrderStatus.shopping, OrderStatus.extra_approval) or order.agent_id is None:
        raise EscrowError("wrong_status", "extras are released only while shopping")
    approval = await session.get(OrderApproval, approval_id, with_for_update=True)
    if approval is None or approval.order_id != order.id or approval.status not in ("approved", "auto_approved"):
        raise EscrowError("not_approved", "the customer hasn't approved this")
    if approval.delta_kobo <= 0:
        raise EscrowError("nothing_extra", "this approval needs no extra money")
    existing = (await session.execute(select(Tranche).where(Tranche.approval_id == approval.id))).scalar_one_or_none()
    if existing is not None:
        return existing
    if approval.delta_kobo > await spare_item_kobo(session, order):
        raise EscrowError("not_enough_held", "the money held for items doesn't cover this extra")
    agent = await session.get_one(Agent, order.agent_id)
    seq = (
        await session.execute(select(func.coalesce(func.max(Tranche.seq), 0)).where(Tranche.order_id == order.id))
    ).scalar_one() + 1
    tranche = Tranche(
        order_id=order.id,
        agent_id=agent.id,
        seq=seq,
        kind="extra",
        amount_kobo=approval.delta_kobo,
        milestone="extra",
        approval_id=approval.id,
        status="planned",
        idempotency_key=f"tranche:{order.id}:extra:{approval.id}",
    )
    session.add(tranche)
    await session.flush()
    await _release(session, tranche, agent, now or datetime.now(UTC))
    return tranche


# ---- delivery (domain calls; Phase 4's agent API drives them) ----


async def dispatch(session: AsyncSession, order_id: uuid.UUID, agent_id: uuid.UUID) -> Order:
    order = await lock_order(session, order_id)
    await _agent_on(session, order, agent_id)
    return await transition(session, order.id, OrderEventName.dispatch, Actor("agent", str(agent_id)))


async def arrive(session: AsyncSession, order_id: uuid.UUID, agent_id: uuid.UUID) -> Order:
    from app.orders import legs as order_legs

    order = await lock_order(session, order_id)
    if await order_legs.custodian(session, order) != agent_id:  # 4B: whoever holds the bags
        raise EscrowError("not_your_order", "this order is assigned to another agent")
    return await transition(session, order.id, OrderEventName.arrive, Actor("agent", str(agent_id)))


# ---- completion (M3) ----


async def quoted_fees(session: AsyncSession, order: Order) -> tuple[int, int, int, int]:
    """(shopping, delivery, service, commission) from the quote option the customer paid."""
    quote = await session.get_one(OrderQuote, order.current_quote_id)
    option = next(o for o in quote.options if o["vehicle"] == order.vehicle_class)
    return (
        int(option["shopping_fee_kobo"]),
        int(option["delivery_fee_kobo"]),
        int(option["service_fee_kobo"]),
        int(option["costs"]["commission"]),
    )


async def _success_payment(session: AsyncSession, order_id: uuid.UUID) -> Payment | None:
    return (
        (
            await session.execute(
                select(Payment)
                .where(Payment.order_id == order_id, Payment.status == "success")
                .order_by(Payment.paid_at)
            )
        )
        .scalars()
        .first()
    )


async def _earner_lines(
    session: AsyncSession, order: Order, gross: int, commission: int
) -> list[tuple[uuid.UUID, int]]:
    """(agent, net) per earning leg; platform revenue takes the rest (commission and service
    fee). Unsplit orders: the one agent, as in 4A (4B §3.8)."""
    from app.orders import legs as order_legs

    found = await order_legs.for_order(session, order.id)
    if not order_legs.is_split(found):
        assert order.agent_id is not None
        return [(order.agent_id, gross - commission)]
    return [(leg.agent_id, order_legs.leg_net(leg, gross, commission)) for leg in found if leg.agent_id is not None]


async def complete(
    session: AsyncSession, order_id: uuid.UUID, actor: Actor, *, event: OrderEventName = OrderEventName.complete
) -> Order:
    """arrived -> completed (or disputed -> completed with `resolve`, 4B §3.9), with the
    completion journals in the same transaction."""
    order = await lock_order(session, order_id)
    if order.agent_id is None:
        raise EscrowError("no_agent", "the order has no agent")
    await transition(session, order.id, event, actor)
    order.completed_at = datetime.now(UTC)
    agent = await session.get_one(Agent, order.agent_id)
    ledger = Ledger(session)
    shopping, delivery, service, commission = await quoted_fees(session, order)
    funds = acct("customer_funds", order.id)
    earners = await _earner_lines(session, order, shopping + delivery, commission)
    to_agents = sum(net for _, net in earners)
    from app.disputes.service import debt_share

    # An agent who owes Runns (an at-fault dispute) has a share of these earnings kept
    # towards it; what's already in their wallet is never touched (4B decision 6).
    kept = {agent_id: await debt_share(session, agent_id, net) for agent_id, net in earners}
    await ledger.post(
        f"complete:{order.id}",
        "complete",
        [
            dr(funds, shopping + delivery + service),
            *(cr(acct("agent_wallet", agent_id), net - kept[agent_id]) for agent_id, net in earners),
            *(cr(acct("agent_debt", agent_id), kept[agent_id]) for agent_id, _ in earners),
            cr(acct("platform_revenue"), shopping + delivery + service - to_agents),
        ],
        order_id=order.id,
    )
    for left in (
        await session.execute(select(Tranche).where(Tranche.order_id == order.id, Tranche.status == "planned"))
    ).scalars():
        left.status = "cancelled"
    await _net_float(session, order, agent)

    # Change: what's left on the order, less the cost of extra transfers still in flight.
    pending_extra = (
        (
            await session.execute(
                select(Tranche).where(
                    Tranche.order_id == order.id, Tranche.kind == "extra", Tranche.status == "sending"
                )
            )
        )
        .scalars()
        .all()
    )
    in_flight = 0
    for t in pending_extra:
        fee, duty = await transfers.expected_fees(session, t.amount_kobo)
        in_flight += fee + duty
    change = await ledger.balance(funds) - in_flight
    payment = await _success_payment(session, order.id)
    if change > 0 and payment is not None:
        settings = await load_settings(session)
        await refunds.create(
            session,
            payment,
            "change",
            change,
            key=f"change:{order.id}",
            needs_approval=change > settings.get_int("refunds.auto_max_kobo"),
        )
    await request_settle(session, order.id)
    return order


async def _net_float(session: AsyncSession, order: Order, agent: Agent) -> None:
    """M3: float released for this order and never proven comes back from the agent's
    wallet, then the trust reserve; anything left goes to guarantor recovery (Phase 4)."""
    ledger = Ledger(session)
    unproven = await released_kobo(session, order.id) - await proven_kobo(session, order.id)
    float_acct = acct("agent_float", agent.id)
    if unproven < 0:
        # The agent proved more than Runns sent (a failed or late tranche): they paid the rest
        # from their own pocket. It goes to their wallet with the fees (Phase 4B, 0.14).
        await ledger.post(
            f"float_repay:{order.id}",
            "float_repay",
            [dr(float_acct, -unproven), cr(acct("agent_wallet", agent.id), -unproven)],
            order_id=order.id,
            memo="Items the agent paid for with their own money",
        )
        return
    if unproven == 0:
        return
    from_wallet = min(unproven, max(await ledger.balance(acct("agent_wallet", agent.id)), 0))
    await ledger.post(
        f"net_float:{order.id}",
        "net_float",
        [dr(acct("agent_wallet", agent.id), from_wallet), cr(float_acct, from_wallet)],
        order_id=order.id,
    )
    rest = unproven - from_wallet
    from_reserve = min(rest, max(await ledger.balance(acct("agent_reserve", agent.id)), 0))
    await ledger.post(
        f"net_float_reserve:{order.id}",
        "net_float",
        [dr(acct("agent_reserve", agent.id), from_reserve), cr(float_acct, from_reserve)],
        order_id=order.id,
    )
    if rest - from_reserve > 0:
        await raise_alert(
            session,
            "float_unrecovered",
            f"{order.code}: ₦{(rest - from_reserve) / 100:,.2f} of unproven float couldn't be netted; "
            "recover it from the agent's guarantor.",
            ref=str(order.id),
            severity="critical",
        )


# ---- admin correction of a recorded purchase (Phase 4B, 0.20) ----

CORRECTABLE = (
    OrderStatus.shopping,
    OrderStatus.extra_approval,
    OrderStatus.out_for_delivery,
    OrderStatus.arrived,
    OrderStatus.completed,
)


async def correct_purchase(
    session: AsyncSession,
    order_id: uuid.UUID,
    purchase_id: uuid.UUID,
    *,
    price_kobo: int,
    quantity_milli: int | None,
    by: str,
) -> tuple[int, int]:
    """Fix a mistyped purchase before the order settles. Returns (old price, new price).

    The difference moves the proof: Dr customer_funds, Cr agent_float (a higher price) or back.
    Before completion that's all: completion nets the float and refunds the right change.
    After completion only a higher price is accepted: the agent is repaid to their wallet,
    and the change already refunded on the old price is carried by Runns (`adjustments`)."""
    order = await lock_order(session, order_id)
    if order.status not in CORRECTABLE:
        raise EscrowError("wrong_status", f"a {order.status.value} order's purchases can't be corrected")
    purchase = await session.get(OrderPurchase, purchase_id, with_for_update=True)
    if purchase is None or purchase.order_id != order.id:
        raise EscrowError("unknown_purchase", "that purchase isn't on this order")
    if price_kobo <= 0:
        raise EscrowError("invalid_price", "the price must be more than ₦0")
    old = purchase.price_kobo
    delta = price_kobo - old
    completed = order.status == OrderStatus.completed
    if completed and delta < 0:
        raise EscrowError(
            "lower_after_delivery", "after delivery a price can only go up; refund the customer from Finance"
        )
    if order.agent_id is None:
        raise EscrowError("no_agent", "the order has no agent")
    ledger = Ledger(session)
    n = len((await session.execute(select(LedgerJournal.id).where(
        LedgerJournal.idempotency_key.like(f"purchase_fix:{purchase.id}:%")))).all()) + 1  # fmt: skip
    funds, float_acct = acct("customer_funds", order.id), acct("agent_float", order.agent_id)
    if delta:
        lines = [dr(funds, delta), cr(float_acct, delta)] if delta > 0 else [dr(float_acct, -delta), cr(funds, -delta)]
        await ledger.post(f"purchase_fix:{purchase.id}:{n}", "purchase_fix", lines, order_id=order.id, by=by,
                          memo=f"Purchase corrected from ₦{old / 100:,.2f} to ₦{price_kobo / 100:,.2f}")  # fmt: skip
    if completed and delta > 0:
        await ledger.post(f"float_repay:{order.id}:fix{n}", "float_repay",
                          [dr(float_acct, delta), cr(acct("agent_wallet", order.agent_id), delta)],
                          order_id=order.id, by=by, memo="Items the agent paid for with their own money")  # fmt: skip
        await ledger.post(f"purchase_fix_carry:{purchase.id}:{n}", "purchase_fix", [dr(acct("adjustments"), delta),
                          cr(funds, delta)], order_id=order.id, by=by,
                          memo="Change refunded on the mistyped price, carried by Runns")  # fmt: skip
    purchase.price_kobo = price_kobo
    purchase.quantity_milli = quantity_milli
    await record_event(session, order, "purchase_corrected", Actor("admin", by),
                       data={"purchase": str(purchase.id), "from": old, "to": price_kobo})  # fmt: skip
    await session.flush()
    return old, price_kobo


# ---- refund before shopping (no agent, customer cancels, admin) ----


async def refund_order(
    session: AsyncSession, order_id: uuid.UUID, reason: str, actor: Actor, *, keep_kobo: int = 0
) -> Order:
    """funded | agent_assigned -> refunded, only while no tranche has been released.

    `keep_kobo` (a customer cancel after an agent accepted, Phase 4A): that much of the held
    money is kept as revenue (it recovers the collection fee already posted to provider_fees)
    and the rest is refunded."""
    order = await lock_order(session, order_id)
    sent = (
        await session.execute(
            select(Tranche.id).where(Tranche.order_id == order.id, Tranche.status.in_((*RELEASED, "failed")))
        )
    ).first()
    if sent is not None:
        raise EscrowError("money_released", "money was already released to the agent")
    await transition(session, order.id, OrderEventName.refund, actor, data={"reason": reason})
    for left in (await session.execute(select(Tranche).where(Tranche.order_id == order.id))).scalars():
        left.status = "cancelled"
    payment = await _success_payment(session, order.id)
    ledger = Ledger(session)
    funds = acct("customer_funds", order.id)
    held = await ledger.balance(funds)
    kept = min(max(keep_kobo, 0), max(held, 0))
    if kept > 0:
        await ledger.post(
            f"cancel_fee:{order.id}",
            "cancel_fee",
            [dr(funds, kept), cr(acct("platform_revenue"), kept)],
            order_id=order.id,
        )
        held -= kept
    if payment is not None and held > 0:
        await refunds.create(session, payment, reason, held, key=f"refund_order:{order.id}")
    await record_event(session, order, "refund_started", actor, data={"amount": held, "reason": reason, "kept": kept})
    return order
