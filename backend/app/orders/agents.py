"""Who can serve an order. Phase 2.1 returns [SAMPLE] agents placed around the seeded
markets; Phase 4 builds the real directory (online, verified, live position) behind the
same protocol.

Nothing here carries a phone number or other contact details, so they can't leak.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import structlog

from app.catalog.maps import GeoPoint
from app.dispatch.matching import Candidate

log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class AgentCard:
    """What a customer sees about one agent: no market, no phone."""

    ref: str  # opaque id, stored as agent_preference {"kind": "agent", "ref": ...}
    first_name: str
    initials: str
    photo_public_id: str | None
    rating_tenths: int  # 49 = ★ 4.9
    completed_orders: int
    distance_m: int  # agent to the delivery spot (road estimate)
    badge: str | None
    is_sample: bool


class AgentDirectory(Protocol):
    async def candidates(self, pin: GeoPoint, vehicle: str, basket_kobo: int = 0) -> list[Candidate]: ...


# (candidate, vehicles they work with). Positions sit around Akpan Andem and Itam.
_SAMPLE: tuple[tuple[Candidate, frozenset[str]], ...] = (
    (
        Candidate("sample-aniekan", "Aniekan E.", "AE", None, 49, 212, "Gold", GeoPoint(5.0305, 7.9240), True),
        frozenset({"bicycle", "walker"}),
    ),
    (
        Candidate("sample-idara", "Idara U.", "IU", None, 48, 96, None, GeoPoint(5.0440, 7.9000), True),
        frozenset({"walker"}),
    ),
    (
        Candidate("sample-mfon", "Mfon A.", "MA", None, 47, 18, "New", GeoPoint(5.0350, 7.9150), True),
        frozenset({"motorbike", "bicycle"}),
    ),
    (
        Candidate("sample-ekemini", "Ekemini B.", "EB", None, 46, 54, None, GeoPoint(5.0470, 7.9030), True),
        frozenset({"bicycle"}),
    ),
    (
        Candidate("sample-uduak", "Uduak S.", "US", None, 48, 131, "Gold", GeoPoint(5.0200, 7.9300), True),
        frozenset({"motorbike"}),
    ),
    (
        Candidate("sample-nsikak", "Nsikak O.", "NO", None, 45, 33, None, GeoPoint(5.0270, 7.9210), True),
        frozenset({"walker", "bicycle"}),
    ),
)


class SampleAgentDirectory:
    async def candidates(self, pin: GeoPoint, vehicle: str, basket_kobo: int = 0) -> list[Candidate]:
        log.info("sample_agents_listed", tag="[SAMPLE]", vehicle=vehicle)
        return [c for c, vehicles in _SAMPLE if vehicle in vehicles]

    @staticmethod
    def is_known(ref: str) -> bool:
        return any(c.ref == ref for c, _ in _SAMPLE)
