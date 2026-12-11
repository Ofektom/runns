"""The agent's home, wallet and profile (Phase 4A; spec §3.14). Every amount is read from the
ledger (agent_wallet, agent_float, agent_reserve); nothing here moves money except
`POST /withdrawals`, which goes through `payouts.request_withdrawal`."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Query
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import auth, payouts
from app.agents.models import Agent, AgentEvent, AgentKyc, PayoutLine
from app.auth.deps import SessionDep
from app.catalog.config_store import load_settings
from app.core.errors import ProblemError
from app.dispatch.presence import current_order
from app.disputes.service import owed_kobo
from app.escrow import service as escrow
from app.ledger.models import LedgerAccount, LedgerEntry, LedgerJournal
from app.ledger.service import Ledger, acct
from app.orders.models import Order, OrderStatus
from app.payments import transfers

router = APIRouter(prefix="/v1/agent", tags=["agent-home"])

LAGOS = ZoneInfo("Africa/Lagos")
DONE = (OrderStatus.completed, OrderStatus.settled)


def _day_start(now: datetime) -> datetime:
    local = now.astimezone(LAGOS)
    return local.replace(hour=0, minute=0, second=0, microsecond=0).astimezone(UTC)


async def _credits_since(session: AsyncSession, agent: Agent, since: datetime) -> int:
    stmt = (
        select(func.coalesce(func.sum(LedgerEntry.credit_kobo), 0))
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .join(LedgerJournal, LedgerJournal.id == LedgerEntry.journal_id)
        .where(LedgerAccount.code == acct("agent_wallet", agent.id), LedgerJournal.posted_at >= since)
    )
    return int((await session.execute(stmt)).scalar_one())


# ---- home ----


class CurrentCard(BaseModel):
    order_id: uuid.UUID
    code: str
    status: str
    released_kobo: int
    proven_kobo: int
    action: Literal["start_shopping", "add_item", "deliver", "finish"]


class RecentOrder(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    at: datetime


class HomeOut(BaseModel):
    first_name: str
    vehicle: str
    tier: str
    online: bool
    earned_today_kobo: int
    week_orders: int
    week_earned_kobo: int
    rating_tenths: int | None  # None shows "New" (no customer ratings in 4A)
    completed_orders: int
    next_tier: str | None
    next_tier_orders: int | None
    current: CurrentCard | None
    recent: list[RecentOrder]


_ACTION: dict[OrderStatus, Literal["start_shopping", "add_item", "deliver", "finish"]] = {
    OrderStatus.agent_assigned: "start_shopping",
    OrderStatus.shopping: "add_item",
    OrderStatus.extra_approval: "add_item",
    OrderStatus.out_for_delivery: "deliver",
    OrderStatus.arrived: "finish",
}


@router.get("/home", response_model=HomeOut)
async def home(agent: auth.ActiveAgent, session: SessionDep) -> HomeOut:
    views = await load_settings(session)
    now = datetime.now(UTC)
    today = _day_start(now)
    week = today - timedelta(days=now.astimezone(LAGOS).weekday())
    week_orders = (
        await session.execute(select(func.count()).where(Order.agent_id == agent.id, Order.completed_at >= week))
    ).scalar_one()
    order = await current_order(session, agent.id)
    card = None
    if order is not None:
        card = CurrentCard(
            order_id=order.id, code=order.code, status=order.status.value,
            released_kobo=await escrow.released_kobo(session, order.id),
            proven_kobo=await escrow.proven_kobo(session, order.id), action=_ACTION[order.status],
        )  # fmt: skip
    recent = (
        await session.execute(select(Order).where(Order.agent_id == agent.id).order_by(Order.id.desc()).limit(5))
    ).scalars()
    t1, t2 = views.get_int("tiers.T1_orders"), views.get_int("tiers.T2_orders")
    next_tier, needed = {"T0": ("T1", t1), "T1": ("T2", t2)}.get(agent.tier, (None, None))
    return HomeOut(
        first_name=agent.first_name or agent.display_name.split(" ")[0],
        vehicle=agent.transport_mode,
        tier=agent.tier,
        online=agent.online,
        earned_today_kobo=await _credits_since(session, agent, today),
        week_orders=int(week_orders),
        week_earned_kobo=await _credits_since(session, agent, week),
        rating_tenths=agent.rating_tenths,
        completed_orders=agent.completed_orders,
        next_tier=next_tier,
        next_tier_orders=needed,
        current=card,
        recent=[RecentOrder(id=o.id, code=o.code, status=o.status.value, at=o.updated_at) for o in recent],
    )


# ---- wallet ----


class PayoutOut(BaseModel):
    id: uuid.UUID
    net_kobo: int
    fee_kobo: int
    reserve_kobo: int
    messages_kobo: int = 0  # WhatsApp replies from Runns (rule 18)
    instant: bool
    status: str
    at: datetime


class WalletOut(BaseModel):
    available_kobo: int
    goods_money_kobo: int  # money for goods still with the agent (agent_float)
    reserve_kobo: int
    owed_kobo: int = 0  # owed to Runns after an at-fault dispute; kept from later orders' earnings (decision 6)
    owed_share_bp: int = 0  # the share of each order's earnings kept while owing
    bank_name: str | None
    account_last4: str | None
    payout_time: str  # the daily automatic payout, Africa/Lagos
    payouts: list[PayoutOut]


@router.get("/wallet", response_model=WalletOut)
async def wallet(agent: auth.ActiveAgent, session: SessionDep) -> WalletOut:
    ledger = Ledger(session)
    kyc = await session.get(AgentKyc, agent.id)
    recipient = await escrow.recipient_for(session, agent)
    lines = (
        await session.execute(
            select(PayoutLine)
            .where(PayoutLine.owner_type == "agent", PayoutLine.owner_id == agent.id)
            .order_by(PayoutLine.id.desc())
            .limit(10)
        )
    ).scalars()
    views = await load_settings(session)
    return WalletOut(
        available_kobo=max(0, await ledger.balance(acct("agent_wallet", agent.id))),
        goods_money_kobo=max(0, await ledger.balance(acct("agent_float", agent.id))),
        reserve_kobo=max(0, await ledger.balance(acct("agent_reserve", agent.id))),
        owed_kobo=await owed_kobo(session, agent.id),
        owed_share_bp=views.get_int("disputes.recovery_share_bp"),
        bank_name=kyc.bank_name if kyc else None,
        account_last4=recipient.account_last4 if recipient else None,
        payout_time=views.get_str("payouts.batch_time"),
        payouts=[
            PayoutOut(id=p.id, net_kobo=p.net_kobo, fee_kobo=p.fee_kobo, reserve_kobo=p.reserve_kobo,
                      messages_kobo=p.messages_kobo, instant=p.instant, status=p.status, at=p.created_at)
            for p in lines
        ],
    )  # fmt: skip


class TransactionOut(BaseModel):
    id: uuid.UUID
    kind: str
    memo: str | None
    order_id: uuid.UUID | None
    amount_kobo: int  # + money in, − money out
    at: datetime


class TransactionsOut(BaseModel):
    items: list[TransactionOut]
    next_cursor: str | None


@router.get("/wallet/transactions", response_model=TransactionsOut)
async def transactions(
    agent: auth.ActiveAgent,
    session: SessionDep,
    account: Literal["wallet", "float"] = "wallet",
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 30,
) -> TransactionsOut:
    code = acct("agent_wallet" if account == "wallet" else "agent_float", agent.id)
    sign = 1 if account == "wallet" else -1  # the wallet is a liability (credit = in); the float an asset
    stmt = (
        select(LedgerEntry, LedgerJournal)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
        .join(LedgerJournal, LedgerJournal.id == LedgerEntry.journal_id)
        .where(LedgerAccount.code == code)
    )
    if cursor:
        stmt = stmt.where(LedgerEntry.id < uuid.UUID(cursor))
    rows = (await session.execute(stmt.order_by(LedgerEntry.id.desc()).limit(limit + 1))).all()
    items = [
        TransactionOut(
            id=e.id, kind=j.kind, memo=j.memo, order_id=j.order_id,
            amount_kobo=sign * (e.credit_kobo - e.debit_kobo), at=j.posted_at,
        )
        for e, j in rows[:limit]
    ]  # fmt: skip
    return TransactionsOut(items=items, next_cursor=str(rows[limit - 1][0].id) if len(rows) > limit else None)


class WithdrawalOut(BaseModel):
    gross_kobo: int
    reserve_kobo: int
    fee_kobo: int
    net_kobo: int
    status: Literal["preview", "sending", "sent", "failed"]


@router.post("/withdrawals", response_model=WithdrawalOut)
async def withdraw(
    agent: auth.ActiveAgent, session: SessionDep, preview: Annotated[bool, Query()] = False
) -> WithdrawalOut:
    """Withdraw now. With `?preview=1`, only shows the amounts (the transfer fee first)."""
    if preview:
        ledger = Ledger(session)
        views = await load_settings(session)
        gross = max(0, await ledger.balance(acct("agent_wallet", agent.id)))
        reserve = payouts.reserve_for(gross, await ledger.balance(acct("agent_reserve", agent.id)), views)
        fee = 0
        if views.get_bool("payouts.instant_fee_passthrough") and gross:
            amount, duty = await transfers.expected_fees(session, gross - reserve)
            fee = amount + duty
        return WithdrawalOut(
            gross_kobo=gross, reserve_kobo=reserve, fee_kobo=fee, net_kobo=max(0, gross - reserve - fee),
            status="preview",
        )  # fmt: skip
    try:
        line = await payouts.request_withdrawal(session, "agent", agent.id)
    except payouts.PayoutError as exc:
        raise ProblemError(409, "Nothing to withdraw", str(exc), code=exc.code) from None
    out = WithdrawalOut(
        gross_kobo=line.gross_kobo, reserve_kobo=line.reserve_kobo, fee_kobo=line.fee_kobo, net_kobo=line.net_kobo,
        status="sending" if line.status in ("planned", "sending") else line.status,
    )  # fmt: skip
    await session.commit()
    return out


# ---- profile ----


class ProfileOut(BaseModel):
    first_name: str | None
    last_name: str | None
    phone_last4: str | None
    transport_mode: str
    transport_change_pending: str | None
    tier: str
    job_alerts: Literal["push", "push_sms"]
    nin_verified: bool
    selfie_on_file: bool
    bank_name: str | None
    account_last4: str | None
    guarantor_confirmed: bool
    channel: Literal["pwa", "whatsapp"] = "pwa"  # how they take orders (4B Part D)
    whatsapp_mode_available: bool = False  # features.agent_whatsapp_mode
    whatsapp_reply_cost_kobo: int = 0


async def _profile(session: AsyncSession, agent: Agent) -> ProfileOut:
    settings = await load_settings(session)
    kyc = await session.get(AgentKyc, agent.id)
    pending = (
        await session.execute(
            select(AgentEvent)
            .where(
                AgentEvent.agent_id == agent.id,
                AgentEvent.kind.in_(("transport_change_requested", "transport_changed")),
            )
            .order_by(AgentEvent.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return ProfileOut(
        first_name=agent.first_name,
        last_name=agent.last_name,
        phone_last4=agent.phone_e164[-4:] if agent.phone_e164 else None,
        transport_mode=agent.transport_mode,
        transport_change_pending=(
            pending.data.get("to") if pending and pending.kind == "transport_change_requested" else None
        ),
        tier=agent.tier,
        job_alerts="push" if agent.job_alerts == "push" else "push_sms",
        nin_verified=agent.status in ("active", "suspended"),
        selfie_on_file=bool(kyc and kyc.selfie_media_id),
        bank_name=kyc.bank_name if kyc else None,
        account_last4=kyc.account_last4 if kyc else None,
        guarantor_confirmed=bool(kyc and kyc.guarantor_confirmed_at),
        channel="whatsapp" if agent.channel == "whatsapp" else "pwa",
        whatsapp_mode_available=settings.get_bool("features.agent_whatsapp_mode"),
        whatsapp_reply_cost_kobo=settings.get_int("whatsapp.agent_reply_cost_kobo"),
    )


@router.get("/profile", response_model=ProfileOut)
async def profile(agent: auth.ActiveAgent, session: SessionDep) -> ProfileOut:
    return await _profile(session, agent)


class ProfilePatch(BaseModel):
    job_alerts: Literal["push", "push_sms"] | None = None
    transport_mode: Literal["walker", "bicycle", "motorbike"] | None = None
    channel: Literal["pwa", "whatsapp"] | None = None


@router.patch("/profile", response_model=ProfileOut)
async def update_profile(body: ProfilePatch, agent: auth.ActiveAgent, session: SessionDep) -> ProfileOut:
    """Job alerts change at once; a transport change goes to admin review (an agent event)."""
    if body.job_alerts is not None:
        agent.job_alerts = body.job_alerts
    if body.channel is not None and body.channel != agent.channel:
        if not (await load_settings(session)).get_bool("features.agent_whatsapp_mode"):
            raise ProblemError(409, "Not available yet", "Taking orders in WhatsApp isn't open yet.", code="flag_off")
        if await current_order(session, agent.id) is not None:
            raise ProblemError(409, "Finish your order first", "Change how you take orders after this order.",
                               code="order_open")  # fmt: skip
        session.add(
            AgentEvent(agent_id=agent.id, kind="channel_changed", actor_type="agent", actor_id=str(agent.id),
                       data={"from": agent.channel, "to": body.channel})
        )  # fmt: skip
        agent.channel = body.channel
    if body.transport_mode is not None and body.transport_mode != agent.transport_mode:
        session.add(
            AgentEvent(agent_id=agent.id, kind="transport_change_requested", actor_type="agent",
                       actor_id=str(agent.id), data={"from": agent.transport_mode, "to": body.transport_mode})
        )  # fmt: skip
    await session.flush()
    out = await _profile(session, agent)
    await session.commit()
    return out
