"""Fallback chains over the free providers (founder, 10 Dec 2026).

Each call tries the providers of its chain in order (text: `AI_TEXT_CHAIN`; list photos and
proof codes: `AI_VISION_CHAIN`; voice: `AI_SPEECH_CHAIN`) and moves on after a 429, a timeout,
an error or an invalid answer. A provider that answered 429 sits out for `ai.cooldown_seconds`
(or its Retry-After, when longer), so a used-up free quota isn't asked again on every call.
When every provider fails, `LlmUnavailable` / `SpeechUnavailable` is raised as before and the
caller falls back to rules only. Every attempt, failed or not, travels with the result or the
exception so the caller records it in `ai_usage`.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace

import structlog

from app.parsing.attempts import AiAttempt, Purpose
from app.parsing.llm import CodeRead, LlmRequest, LlmResult, LlmUnavailable, ReadResult
from app.parsing.openai_compat import OpenAICompatParser
from app.parsing.speech import OpenAICompatSpeech, SpeechUnavailable, Transcript

log = structlog.get_logger(__name__)

DEFAULT_COOLDOWN_SECONDS = 300


@dataclass
class Cooldown:
    """In memory, per process: a restart forgets it, which costs at most one more 429."""

    seconds: int = DEFAULT_COOLDOWN_SECONDS
    until: dict[tuple[str, str], float] = field(default_factory=dict)
    clock: Callable[[], float] = time.monotonic

    def active(self, provider: str, purpose: str) -> bool:
        return self.until.get((provider, purpose), 0.0) > self.clock()

    def start(self, provider: str, purpose: str, retry_after: float | None = None) -> None:
        wait = max(float(self.seconds), retry_after or 0.0)
        self.until[(provider, purpose)] = self.clock() + wait

    def clear(self) -> None:
        self.until.clear()


COOLDOWN = Cooldown()


def set_cooldown_seconds(seconds: int) -> None:
    """Kept in step with the `ai.cooldown_seconds` setting whenever usage is recorded."""
    COOLDOWN.seconds = max(0, seconds)


def _stamp(attempts: Sequence[AiAttempt], call_id: uuid.UUID, number: int) -> tuple[AiAttempt, ...]:
    return tuple(replace(a, call_id=call_id, attempt=number) for a in attempts)


async def _run[T](
    purpose: Purpose,
    providers: Sequence[T],
    name: Callable[[T], str],
    call: Callable[[T], Awaitable[tuple[object, tuple[AiAttempt, ...]]]],
    unavailable: type[Exception],
    cooldown: Cooldown,
) -> tuple[object, tuple[AiAttempt, ...]]:
    call_id = uuid.uuid4()
    tried: list[AiAttempt] = []
    for provider in providers:
        if cooldown.active(name(provider), purpose):
            continue
        number = len(tried) + 1
        try:
            result, attempts = await call(provider)
        except (LlmUnavailable, SpeechUnavailable) as exc:
            tried.extend(_stamp(exc.attempts, call_id, number))
            if any(a.outcome == "rate_limited" for a in exc.attempts):
                cooldown.start(name(provider), purpose, exc.retry_after)
            log.info("ai_fallback", provider=name(provider), purpose=purpose, reason=str(exc))
            continue
        return result, (*tried, *_stamp(attempts, call_id, number))
    reason = "all_failed" if tried else "none_available"
    raise unavailable(reason, tuple(tried))


@dataclass
class ChainParser:
    """`ParserProvider` over the text and vision chains."""

    text: list[OpenAICompatParser]
    vision: list[OpenAICompatParser]
    cooldown: Cooldown = field(default_factory=lambda: COOLDOWN)
    provider: str = "chain"

    async def map_lines(self, request: LlmRequest) -> LlmResult:
        async def call(p: OpenAICompatParser) -> tuple[object, tuple[AiAttempt, ...]]:
            r = await p.map_lines(request)
            return r, r.attempts

        result, attempts = await _run("text", self.text, _name, call, LlmUnavailable, self.cooldown)
        assert isinstance(result, LlmResult)
        return replace(result, attempts=attempts)

    async def read_list(self, pages: Sequence[bytes]) -> ReadResult:
        async def call(p: OpenAICompatParser) -> tuple[object, tuple[AiAttempt, ...]]:
            r = await p.read_list(pages)
            return r, r.attempts

        result, attempts = await _run("vision", self.vision, _name, call, LlmUnavailable, self.cooldown)
        assert isinstance(result, ReadResult)
        return replace(result, attempts=attempts)

    async def read_code(self, image: bytes) -> CodeRead:
        async def call(p: OpenAICompatParser) -> tuple[object, tuple[AiAttempt, ...]]:
            r = await p.read_code(image)
            return r, r.attempts

        result, attempts = await _run("vision", self.vision, _name, call, LlmUnavailable, self.cooldown)
        assert isinstance(result, CodeRead)
        return replace(result, attempts=attempts)


@dataclass
class ChainSpeech:
    """`SpeechProvider` over the speech chain."""

    providers: list[OpenAICompatSpeech]
    cooldown: Cooldown = field(default_factory=lambda: COOLDOWN)
    provider: str = "chain"

    async def transcribe(self, audio: bytes, keyterms: tuple[str, ...] = ()) -> Transcript:
        async def call(p: OpenAICompatSpeech) -> tuple[object, tuple[AiAttempt, ...]]:
            t = await p.transcribe(audio, keyterms)
            return t, t.attempts

        result, attempts = await _run("speech", self.providers, _name, call, SpeechUnavailable, self.cooldown)
        assert isinstance(result, Transcript)
        return replace(result, attempts=attempts)


def _name(provider: OpenAICompatParser | OpenAICompatSpeech) -> str:
    return provider.provider
