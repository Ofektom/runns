"""Agent sign-up and KYC (Phase 4A; spec phase-4a §3.5).

Five steps, saved one by one (`agent_kyc.step` is the next step to fill):
1. phone (the SMS code at sign-in; creates the applicant and logs consent)
2. how you move: walker, bicycle or motorbike, and the agent's name
3. NIN, a live selfie and (while the provider is `manual`) a photo of the NIN slip or card
4. bank account: Paystack resolves the name, compared with the NIN name
5. guarantor; submitting moves the agent to `in_review`

`KycProvider` is the seam for an ID provider later; `ManualKyc` asks a human and calls
nothing. NIN, account number and guarantor phone are encrypted; NIN is also kept as a keyed
digest so one NIN can't sign up twice.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent, AgentEvent, AgentKyc
from app.agents.names import match_bp
from app.catalog.config_store import load_settings
from app.core.logging import mask_tail
from app.core.security import encrypt_field, keyed_digest
from app.customers.phones import InvalidPhone, to_e164
from app.media.models import MediaRecord
from app.media.store import MediaKind
from app.payments.gateway import GatewayError, PaymentGateway

log = structlog.get_logger(__name__)

TRANSPORT = ("walker", "bicycle", "motorbike")
EDITABLE = ("applicant", "rejected")
LAST_STEP = 5


class KycError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class KycResult:
    needs_human: bool
    nin_name: str | None = None
    face_match_bp: int | None = None
    raw: dict[str, Any] = field(default_factory=dict)


class KycProvider(Protocol):
    name: str

    async def verify(self, nin: str, selfie: MediaRecord) -> KycResult: ...


class ManualKyc:
    """No provider yet: an admin compares the selfie with the NIN document photo."""

    name = "manual"

    async def verify(self, nin: str, selfie: MediaRecord) -> KycResult:
        return KycResult(needs_human=True, raw={"provider": "manual"})


def nin_digest(nin: str) -> str:
    return keyed_digest("nin", nin)


def _editable(agent: Agent) -> None:
    if agent.status not in EDITABLE:
        raise KycError("not_editable", "your details are being reviewed; chat with Runns ops to change them")


async def _kyc(session: AsyncSession, agent: Agent) -> AgentKyc:
    kyc = await session.get(AgentKyc, agent.id, with_for_update=True)
    if kyc is None:
        kyc = AgentKyc(agent_id=agent.id, step=2)
        session.add(kyc)
        await session.flush()
    return kyc


def _advance(kyc: AgentKyc, done: int) -> None:
    kyc.step = max(kyc.step, done + 1)


async def save_move(session: AsyncSession, agent: Agent, *, transport: str, first_name: str, last_name: str) -> None:
    _editable(agent)
    if transport not in TRANSPORT:
        raise KycError("invalid_transport", "choose walk, bicycle or motorbike")
    first, last = first_name.strip(), last_name.strip()
    if not (1 < len(first) <= 60 and 1 < len(last) <= 60):
        raise KycError("invalid_name", "enter your first and last name")
    agent.transport_mode = transport
    agent.first_name, agent.last_name = first, last
    agent.display_name = f"{first} {last[0]}."
    _advance(await _kyc(session, agent), 2)


async def save_id(
    session: AsyncSession,
    agent: Agent,
    provider: KycProvider,
    *,
    nin: str,
    nin_name: str,
    selfie: MediaRecord,
    id_document: MediaRecord | None,
) -> None:
    _editable(agent)
    digits = "".join(ch for ch in nin if ch.isdigit())
    if len(digits) != 11:
        raise KycError("invalid_nin", "your NIN has 11 digits")
    if len(nin_name.strip()) < 3:
        raise KycError("invalid_name", "enter your name as it is on your NIN")
    if selfie.kind != MediaKind.kyc_selfie.value:
        raise KycError("selfie_missing", "take a selfie with the camera")
    if provider.name == "manual" and id_document is None:
        raise KycError("document_missing", "take a photo of your NIN slip or card")
    kyc = await _kyc(session, agent)
    digest = nin_digest(digits)
    taken = (
        await session.execute(
            select(AgentKyc.agent_id).where(AgentKyc.nin_hmac == digest, AgentKyc.agent_id != agent.id)
        )
    ).first()
    if taken is not None:
        raise KycError("nin_in_use", "this NIN is already used by another agent; chat with Runns ops")
    result = await provider.verify(digits, selfie)
    kyc.nin_enc = encrypt_field(digits)
    kyc.nin_hmac = digest
    kyc.nin_last4 = digits[-4:]
    kyc.nin_name = nin_name.strip()
    kyc.selfie_media_id = selfie.id
    kyc.id_doc_media_id = id_document.id if id_document else None
    kyc.provider = provider.name
    kyc.provider_result = {"needs_human": result.needs_human, "face_match_bp": result.face_match_bp}
    agent.photo_media_id = selfie.id
    if kyc.resolved_name:  # an account was resolved before: compare again with the new name
        kyc.name_match_bp = match_bp(kyc.nin_name, kyc.resolved_name)
    try:
        await session.flush()
    except IntegrityError:
        raise KycError("nin_in_use", "this NIN is already used by another agent; chat with Runns ops") from None
    _advance(kyc, 3)
    log.info("agent_id_saved", agent=str(agent.id), nin=mask_tail(digits))


@dataclass(frozen=True)
class BankCheck:
    account_name: str
    account_last4: str
    match_bp: int
    matches: bool


async def save_bank(
    session: AsyncSession, agent: Agent, gateway: PaymentGateway, *, bank_code: str, bank_name: str, account_number: str
) -> BankCheck:
    _editable(agent)
    if not (account_number.isdigit() and len(account_number) == 10):
        raise KycError("invalid_account", "enter the 10-digit account number")
    kyc = await _kyc(session, agent)
    if not kyc.nin_name:
        raise KycError("id_first", "add your NIN first")
    try:
        name = await gateway.resolve_account(account_number=account_number, bank_code=bank_code)
    except GatewayError:
        raise KycError("unresolved", "we couldn't find that account; check the bank and number") from None
    settings = await load_settings(session)
    score = match_bp(kyc.nin_name, name)
    kyc.bank_code, kyc.bank_name = bank_code, bank_name[:80]
    kyc.account_number_enc = encrypt_field(account_number)
    kyc.account_last4 = account_number[-4:]
    kyc.resolved_name = name[:160]
    kyc.name_match_bp = score
    kyc.bank_fix_requested = None
    _advance(kyc, 4)
    log.info("agent_bank_saved", agent=str(agent.id), account=mask_tail(account_number), match_bp=score)
    return BankCheck(name, account_number[-4:], score, score >= settings.get_int("kyc.name_match_min_bp"))


async def save_guarantor(session: AsyncSession, agent: Agent, *, name: str, phone: str, relationship: str) -> None:
    _editable(agent)
    try:
        e164 = to_e164(phone)
    except InvalidPhone:
        raise KycError("invalid_phone", "enter a Nigerian mobile number for your guarantor") from None
    if e164 == agent.phone_e164:
        raise KycError("own_phone", "your guarantor can't be you")
    if len(name.strip()) < 3 or len(relationship.strip()) < 2:
        raise KycError("invalid_guarantor", "enter your guarantor's name and how you know them")
    kyc = await _kyc(session, agent)
    kyc.guarantor_name = name.strip()[:120]
    kyc.guarantor_phone_enc = encrypt_field(e164)
    kyc.guarantor_phone_last4 = e164[-4:]
    kyc.guarantor_relationship = relationship.strip()[:60]
    kyc.guarantor_confirmed_at = None
    kyc.guarantor_confirmed_by = None
    _advance(kyc, 5)


def missing(agent: Agent, kyc: AgentKyc) -> list[str]:
    """What still has to be filled before submitting."""
    gaps = []
    if agent.transport_mode not in TRANSPORT or not agent.first_name:
        gaps.append("move")
    if not (kyc.nin_hmac and kyc.selfie_media_id):
        gaps.append("id")
    if not kyc.account_number_enc or kyc.bank_fix_requested:
        gaps.append("bank")
    if not kyc.guarantor_phone_enc:
        gaps.append("guarantor")
    return gaps


async def submit(session: AsyncSession, agent: Agent, now: datetime | None = None) -> None:
    _editable(agent)
    kyc = await _kyc(session, agent)
    gaps = missing(agent, kyc)
    if gaps:
        raise KycError("incomplete", "finish these first: " + ", ".join(gaps))
    agent.status = "in_review"
    agent.reject_reason = None
    kyc.submitted_at = now or datetime.now(UTC)
    kyc.step = LAST_STEP + 1
    session.add(AgentEvent(agent_id=agent.id, kind="submitted", actor_type="agent", actor_id=str(agent.id)))
    await session.flush()
