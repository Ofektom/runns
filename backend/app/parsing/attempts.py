"""One model call attempt: what `ai_usage` records for every try, failed ones included."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Literal

Purpose = Literal["text", "vision", "speech"]
Outcome = Literal["ok", "rate_limited", "timeout", "error", "invalid"]
# What the call was for (admin AI usage "By purpose"). photo_check and rule_question arrive
# with Intelligence stage 1.
Task = Literal["list_text", "list_photo", "voice", "proof_code"]

FAILURES: frozenset[str] = frozenset({"rate_limited", "timeout", "error", "invalid"})


@dataclass(frozen=True)
class AiAttempt:
    provider: str
    model: str
    purpose: Purpose
    outcome: Outcome
    input_tokens: int = 0
    output_tokens: int = 0
    audio_seconds: float = 0.0
    latency_ms: int | None = None
    attempt: int = 1  # 2+ when an earlier provider failed for the same call
    call_id: uuid.UUID = field(default_factory=uuid.uuid4)


def attempt_for(
    provider: str,
    model: str,
    purpose: Purpose,
    outcome: Outcome = "ok",
    input_tokens: int = 0,
    output_tokens: int = 0,
    *,
    audio_seconds: float = 0.0,
    latency_ms: int | None = None,
) -> AiAttempt:
    return AiAttempt(
        provider=provider,
        model=model,
        purpose=purpose,
        outcome=outcome,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        audio_seconds=audio_seconds,
        latency_ms=latency_ms,
    )
