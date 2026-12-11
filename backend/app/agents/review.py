"""Admin decisions on agents (Phase 4A; spec phase-4a §3.5): approve as T0, reject, ask for a
bank fix, confirm the guarantor, change tier, suspend and unsuspend.

Approval needs the guarantor confirmed and a bank name that matches the NIN name; it creates
the agent's Paystack transfer recipient in the same transaction, so an approved agent can
always be paid. The router writes the audit rows; this module writes `agent_events`.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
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
    if kyc.face_confirmed_at is None:
        blockers.append("face_not_confirmed")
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


BLOCKER_TEXT = {
    "not_in_review": "The application isn't waiting for review (it was approved, rejected or is still being filled).",
    "guarantor_not_confirmed": "Call the guarantor, then tap Guarantor called and confirmed.",
    "face_not_confirmed": "Open the selfie and the ID, compare the faces, then tap Face matches the ID.",
    "no_bank_account": "The agent hasn't added a bank account yet.",
    "bank_name_mismatch": "The bank account name doesn't match the name on the ID. Ask for a bank fix.",
    "no_id": "The NIN or the selfie is missing.",
}


def blocker_text(code: str) -> str:
    return BLOCKER_TEXT.get(code, code.replace("_", " "))


async def confirm_face(session: AsyncSession, agent: Agent, by: str) -> None:
    """An admin compared the selfie with the ID document photo. Both must have been opened
    (each view is audited) before this counts (Phase 4B, 0.4)."""
    from app.admin.models import AuditLog

    kyc = await _kyc(session, agent)
    if kyc.selfie_media_id is None or kyc.id_doc_media_id is None:
        raise ReviewError("no_id", "the selfie or the ID document is missing")
    viewed = set(
        (
            await session.execute(
                select(AuditLog.action).where(
                    AuditLog.entity_type == "agent",
                    AuditLog.entity_id == str(agent.id),
                    AuditLog.action.in_(("agent.viewed_selfie", "agent.viewed_document")),
                )
            )
        ).scalars()
    )
    if viewed != {"agent.viewed_selfie", "agent.viewed_document"}:
        raise ReviewError("not_viewed", "open both the selfie and the ID document first")
    kyc.face_confirmed_at = datetime.now(UTC)
    kyc.face_confirmed_by = by
    _event(session, agent, "face_confirmed", by)
    await session.flush()


async def unblock_sign_in(session: AsyncSession, agent: Agent, by: str) -> None:
    """Clear the sign-in code limits for the agent's phone (Phase 4B, 0.26). The limits stay:
    each code is a paid SMS, and they stop SMS pumping."""
    from app.customers import rate_limit

    if agent.phone_e164 is None:
        raise ReviewError("no_phone", "this agent has no phone number")
    removed = await rate_limit.clear_phone(session, agent.phone_e164)
    _event(session, agent, "sign_in_unblocked", by, counters=removed)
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
