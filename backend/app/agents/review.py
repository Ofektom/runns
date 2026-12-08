"""Admin decisions on agents (Phase 4A; spec phase-4a §3.5): approve as T0, reject, ask for a
bank fix, confirm the guarantor, change tier, suspend and unsuspend.

Approval needs the guarantor confirmed and a bank name that matches the NIN name; it creates
the agent's Paystack transfer recipient in the same transaction, so an approved agent can
always be paid. The router writes the audit rows; this module writes `agent_events`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent, AgentEvent, AgentKyc
from app.catalog.config_store import load_settings
from app.core.security import decrypt_field
from app.escrow.service import TIERS
from app.payments.gateway import GatewayError, PaymentGateway
from app.payments.models import TransferRecipient


class ReviewError(Exception):
    def __init__(self, code: str, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


def _event(session: AsyncSession, agent: Agent, kind: str, by: str, **data: Any) -> None:
    session.add(AgentEvent(agent_id=agent.id, kind=kind, actor_type="admin", actor_id=by, data=data))


async def _kyc(session: AsyncSession, agent: Agent) -> AgentKyc:
    kyc = await session.get(AgentKyc, agent.id, with_for_update=True)
    if kyc is None:
        raise ReviewError("no_application", "this agent hasn't applied")
    return kyc


async def approval_blockers(session: AsyncSession, agent: Agent, kyc: AgentKyc) -> list[str]:
    settings = await load_settings(session)
    blockers = []
    if agent.status != "in_review":
        blockers.append("not_in_review")
    if kyc.guarantor_confirmed_at is None:
        blockers.append("guarantor_not_confirmed")
    if kyc.account_number_enc is None or kyc.bank_code is None:
        blockers.append("no_bank_account")
    elif (kyc.name_match_bp or 0) < settings.get_int("kyc.name_match_min_bp"):
        blockers.append("bank_name_mismatch")
    if kyc.selfie_media_id is None or kyc.nin_hmac is None:
        blockers.append("no_id")
    return blockers


async def approve(session: AsyncSession, agent: Agent, gateway: PaymentGateway | None, by: str) -> TransferRecipient:
    kyc = await _kyc(session, agent)
    blockers = await approval_blockers(session, agent, kyc)
    if blockers:
        raise ReviewError("cannot_approve", "can't approve yet: " + ", ".join(blockers))
    if gateway is None:
        raise ReviewError("payments_off", "payments are off, so the agent's bank account can't be set up", 503)
    assert kyc.account_number_enc is not None
    assert kyc.bank_code is not None
    assert kyc.account_last4 is not None
    account = decrypt_field(kyc.account_number_enc)
    name = kyc.resolved_name or agent.display_name
    try:
        code = await gateway.create_recipient(name=name, account_number=account, bank_code=kyc.bank_code)
    except GatewayError as exc:
        raise ReviewError("recipient_failed", f"Paystack couldn't add the bank account: {exc}", 502) from None
    await session.execute(
        update(TransferRecipient)
        .where(TransferRecipient.owner_type == "agent", TransferRecipient.owner_id == agent.id)
        .values(is_active=False)
    )
    recipient = TransferRecipient(
        owner_type="agent",
        owner_id=agent.id,
        bank_code=kyc.bank_code,
        account_last4=kyc.account_last4,
        account_number_enc=kyc.account_number_enc,
        account_name=name[:120],
        recipient_code=code,
    )
    session.add(recipient)
    now = datetime.now(UTC)
    agent.status = "active"
    agent.tier = "T0"
    agent.approved_at = now
    agent.approved_by = by
    agent.reject_reason = None
    _event(session, agent, "approved", by, tier="T0")
    await session.flush()
    return recipient


async def reject(session: AsyncSession, agent: Agent, reason: str, by: str) -> None:
    if agent.status not in ("in_review", "applicant"):
        raise ReviewError("not_in_review", "only an application can be rejected")
    if len(reason.strip()) < 5:
        raise ReviewError("reason_needed", "give the agent a reason they can act on", 422)
    agent.status = "rejected"
    agent.reject_reason = reason.strip()[:500]
    agent.left_at = datetime.now(UTC)  # starts the retention clock for a rejected application
    _event(session, agent, "rejected", by, reason=agent.reject_reason)
    await session.flush()


async def request_bank_fix(session: AsyncSession, agent: Agent, reason: str, by: str) -> None:
    kyc = await _kyc(session, agent)
    if agent.status != "in_review":
        raise ReviewError("not_in_review", "only an application in review can be sent back")
    kyc.bank_fix_requested = reason.strip()[:500] or "Use a bank account in the same name as your NIN."
    kyc.step = 4
    agent.status = "applicant"
    _event(session, agent, "bank_fix_requested", by, reason=kyc.bank_fix_requested)
    await session.flush()


async def confirm_guarantor(session: AsyncSession, agent: Agent, by: str) -> None:
    kyc = await _kyc(session, agent)
    if kyc.guarantor_phone_enc is None:
        raise ReviewError("no_guarantor", "the agent hasn't named a guarantor")
    kyc.guarantor_confirmed_at = datetime.now(UTC)
    kyc.guarantor_confirmed_by = by
    _event(session, agent, "guarantor_confirmed", by)
    await session.flush()


async def set_tier(session: AsyncSession, agent: Agent, tier: str, note: str, by: str) -> None:
    if tier not in TIERS:
        raise ReviewError("invalid_tier", "tier is T0, T1 or T2", 422)
    if agent.status not in ("active", "suspended"):
        raise ReviewError("not_active", "only approved agents have a tier")
    before = agent.tier
    agent.tier = tier
    _event(session, agent, "tier_changed", by, before=before, after=tier, note=note[:200])
    await session.flush()


async def suspend(session: AsyncSession, agent: Agent, reason: str, by: str) -> None:
    if agent.status != "active":
        raise ReviewError("not_active", "only an active agent can be suspended")
    if len(reason.strip()) < 5:
        raise ReviewError("reason_needed", "give a reason", 422)
    agent.status = "suspended"
    agent.suspend_reason = reason.strip()[:500]
    agent.online = False
    _event(session, agent, "suspended", by, reason=agent.suspend_reason)
    await session.flush()


async def unsuspend(session: AsyncSession, agent: Agent, by: str) -> None:
    if agent.status != "suspended":
        raise ReviewError("not_suspended", "the agent isn't suspended")
    agent.status = "active"
    agent.suspend_reason = None
    _event(session, agent, "unsuspended", by)
    await session.flush()


async def approve_transport(session: AsyncSession, agent: Agent, by: str) -> str:
    """Apply the agent's latest requested transport change."""
    from sqlalchemy import select

    asked = (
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
    if asked is None or asked.kind != "transport_change_requested":
        raise ReviewError("nothing_requested", "the agent hasn't asked to change how they move")
    to = str(asked.data.get("to"))
    before = agent.transport_mode
    agent.transport_mode = to
    _event(session, agent, "transport_changed", by, before=before, to=to)
    await session.flush()
    return to
