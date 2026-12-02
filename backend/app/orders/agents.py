"""Agents a customer may pick. Phase 2 returns three [SAMPLE] agents from code; Phase 4
builds the real directory behind the same protocol.

`AgentCard` has no phone or contact field on purpose, so contact details can't leak.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import structlog

from app.orders.models import Order

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class AgentCard:
    ref: str  # opaque id, stored as agent_preference {"kind": "agent", "ref": ...}
    first_name: str
    initials: str
    photo_public_id: str | None
    rating_tenths: int  # 49 = ★ 4.9
    completed_runs: int
    distance_m: int
    badge: str | None
    is_sample: bool


class AgentDirectory(Protocol):
    async def available(self, order: Order, vehicle: str) -> list[AgentCard]: ...


_SAMPLE = (
    AgentCard("sample-aniekan", "Aniekan E.", "AE", None, 49, 212, 1_200, "Gold", True),
    AgentCard("sample-idara", "Idara U.", "IU", None, 48, 96, 2_000, None, True),
    AgentCard("sample-mfon", "Mfon A.", "MA", None, 47, 18, 800, "New", True),
)


class SampleAgentDirectory:
    async def available(self, order: Order, vehicle: str) -> list[AgentCard]:
        log.info("sample_agents_listed", tag="[SAMPLE]", order=order.code, vehicle=vehicle)
        return list(_SAMPLE)

    @staticmethod
    def is_known(ref: str) -> bool:
        return any(a.ref == ref for a in _SAMPLE)
