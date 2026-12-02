"""ChannelAdapter: how the conversation layer sends without knowing the channel
(CLAUDE.md rule 7). Domain code never imports a concrete channel."""

from __future__ import annotations

import uuid
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.conversation.messages import Reply
from app.conversation.models import Conversation


class ChannelAdapter(Protocol):
    channel: str

    async def queue(
        self,
        session: AsyncSession,
        conversation: Conversation,
        reply: Reply,
        *,
        key: str,
        billed_to: str,
        counts_toward_budget: bool,
        order_id: uuid.UUID | None,
    ) -> None:
        """Write the reply to the outbox in the caller's transaction; a job sends it after commit."""

    async def acknowledge(self, inbound_ref: str) -> None:
        """Free signals that a message is being handled (read receipt, typing). Best effort."""

    async def fetch_audio(self, ref: str, max_bytes: int) -> tuple[bytes, str | None]:
        """Download a voice note the customer sent (bytes, declared content type)."""
