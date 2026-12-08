"""Agent sign-in (Phase 4A): an SMS code (OTP purpose `agent_login`), then a session.

The session mirrors the admin one: a short access token (purpose `agent_access`) and a
refresh token in an httpOnly SameSite=Strict cookie on `agent_refresh_cookie_path`. Agent
token purposes differ from admin ones, so neither can stand in for the other. Signing in with
a new phone creates an `applicant`; only the onboarding endpoints accept an applicant.
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

import jwt
import structlog
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent, AgentEvent, AgentKyc
from app.auth.deps import SessionDep, SettingsDep
from app.catalog.config_store import load_settings
from app.core.config import Settings
from app.core.errors import ProblemError
from app.core.logging import mask_tail
from app.core.security import decode_token, encode_token

log = structlog.get_logger(__name__)

_bearer = HTTPBearer(auto_error=False)

# Placeholder until step 2 ("How you move"); the directory only ever lists active agents.
UNSET_TRANSPORT = "unset"


@dataclass(frozen=True)
class AgentTokens:
    access_token: str
    refresh_token: str
    agent: Agent


def issue(agent: Agent, settings: Settings, session_days: int) -> AgentTokens:
    access = encode_token(
        "agent_access", str(agent.id), settings.access_token_ttl_seconds, settings, sv=agent.session_version
    )
    refresh = encode_token("agent_refresh", str(agent.id), session_days * 86_400, settings, sv=agent.session_version)
    return AgentTokens(access, refresh, agent)


async def sign_in(
    session: AsyncSession, phone_e164: str, *, consent: bool, settings: Settings, now: datetime | None = None
) -> tuple[AgentTokens, bool]:
    """Find or create the agent for a verified phone. Returns (tokens, created)."""
    now = now or datetime.now(UTC)
    views = await load_settings(session)
    agent = (await session.execute(select(Agent).where(Agent.phone_e164 == phone_e164))).scalar_one_or_none()
    created = False
    if agent is None:
        if not consent:
            raise ProblemError(
                422,
                "Consent needed",
                "Agree to how Runns uses your details to continue.",
                code="consent_required",
            )
        agent = Agent(
            phone_e164=phone_e164,
            display_name=f"Agent {phone_e164[-4:]}",
            status="applicant",
            transport_mode=UNSET_TRANSPORT,
            tier="T0",
            channel="pwa",
        )
        session.add(agent)
        await session.flush()
        session.add(
            AgentKyc(agent_id=agent.id, step=2, consent_version=str(views.get("kyc.consent_version")), consent_at=now)
        )
        session.add(AgentEvent(agent_id=agent.id, kind="signed_up", actor_type="agent", actor_id=str(agent.id)))
        created = True
    log.info("agent_signed_in", agent=str(agent.id), phone=mask_tail(phone_e164), created=created)
    return issue(agent, settings, views.get_int("agents.session_days")), created


def _subject(token: str, purpose: str, settings: Settings) -> tuple[uuid.UUID, int]:
    try:
        payload = decode_token(token, purpose, settings)  # type: ignore[arg-type]
        return uuid.UUID(payload["sub"]), int(payload.get("sv", 0))
    except (jwt.PyJWTError, ValueError, KeyError) as exc:
        raise ProblemError(401, "Unauthorized", "Your session has expired. Sign in again.") from exc


async def from_token(session: AsyncSession, token: str, purpose: str, settings: Settings) -> Agent:
    agent_id, sv = _subject(token, purpose, settings)
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.session_version != sv or agent.is_sample:
        raise ProblemError(401, "Unauthorized", "Your session has expired. Sign in again.")
    return agent


async def refresh(session: AsyncSession, refresh_token: str, settings: Settings) -> AgentTokens:
    agent = await from_token(session, refresh_token, "agent_refresh", settings)
    views = await load_settings(session)
    return issue(agent, settings, views.get_int("agents.session_days"))


async def sign_out(session: AsyncSession, agent: Agent) -> None:
    agent.session_version += 1
    agent.online = False
    await session.flush()


# ---- dependencies ----


async def current_agent(
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> Agent:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise ProblemError(401, "Unauthorized", "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    return await from_token(session, credentials.credentials, "agent_access", settings)


AnyAgent = Annotated[Agent, Depends(current_agent)]


def require_status(*statuses: str) -> Callable[[Agent], Awaitable[Agent]]:
    allowed = set(statuses)

    async def _check(agent: AnyAgent) -> Agent:
        if agent.status not in allowed:
            if agent.status == "suspended":
                raise ProblemError(403, "Suspended", "Your account is paused. Chat with Runns ops.", code="suspended")
            raise ProblemError(403, "Not yet", "Finish joining first.", code=f"agent_{agent.status}")
        return agent

    return _check


ActiveAgent = Annotated[Agent, Depends(require_status("active"))]
Applicant = Annotated[Agent, Depends(require_status("applicant", "rejected", "in_review"))]
