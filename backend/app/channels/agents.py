"""How agent code talks to a WhatsApp-mode agent without knowing the channel (CLAUDE.md
rule 7; 4B Part D). `agents.wa_mode` and the notifier use `agent_channel()`; the WhatsApp
adapter implements it. Tests install a fake with `use_agent_channel()`."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.models import Agent
from app.conversation.messages import Reply


@dataclass(frozen=True)
class AgentInbound:
    """One message from an agent, channel-neutral."""

    ref: str  # the channel's message id
    kind: str  # text | location | choice | image | other
    text: str | None = None  # typed text, or a photo's caption
    lat: float | None = None
    lng: float | None = None
    choice_id: str | None = None
    image_ref: str | None = None  # fetch with `AgentChannel.fetch_media`


@dataclass(frozen=True)
class Template:
    """A pre-approved message for when the agent's 24-hour window is closed (offers only)."""

    name: str
    params: tuple[str, ...]
    button_payload: str | None = None


class AgentChannel(Protocol):
    async def send_to_agent(
        self,
        session: AsyncSession,
        agent: Agent,
        reply: Reply,
        *,
        key: str,
        order_id: uuid.UUID | None,
        window_open: bool,
        template: Template | None = None,
    ) -> bool:
        """Write the message to the outbox (billed to the agent) in the caller's transaction.
        Outside the window only a template goes; returns whether anything will be sent."""

    async def fetch_media(self, ref: str, max_bytes: int) -> tuple[bytes, str | None]:
        """Download a photo the agent sent (bytes, declared content type)."""


async def billed_replies(session: AsyncSession, agent_id: uuid.UUID, since: datetime | None) -> int:
    """Runns messages to the agent billed to them (rule 18) since `since`: every one that went
    out or is going (not those skipped outside the window, nor failed)."""
    from sqlalchemy import text

    found = await session.execute(
        text(
            "SELECT count(*) FROM wa_messages WHERE agent_id = :agent AND direction = 'out' "
            "AND billed_to = 'agent' AND status IN ('queued', 'sent', 'delivered', 'read') "
            "AND (CAST(:since AS timestamptz) IS NULL OR created_at > :since)"
        ),
        {"agent": agent_id, "since": since},
    )
    return int(found.scalar_one())


_channel: AgentChannel | None = None


def use_agent_channel(channel: AgentChannel | None) -> None:
    global _channel
    _channel = channel


def agent_channel() -> AgentChannel:
    """The registered channel: the API (`main.create_app`) and the worker register WhatsApp
    (only they may import the WhatsApp channel)."""
    if _channel is None:
        raise RuntimeError("no agent channel registered")
    return _channel
