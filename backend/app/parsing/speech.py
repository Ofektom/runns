"""Voice notes in English only (CLAUDE.md rule 16), behind `SpeechProvider`.

Transcription is Whisper on the free providers (Groq first, then Cloudflare), through
`OpenAICompatSpeech` and the speech chain (`parsing.chain`). The market words go in
Whisper's prompt so local item names are spelled the way the catalog knows them.

The duration is read from the Ogg stream before any provider call: over
`speech.max_seconds` gets the one polite "please type your list". After transcription,
a note is rejected when the language isn't English or the language or transcript
confidence is below its setting. The transcript then goes through the same list parser.
"""

from __future__ import annotations

import base64
import math
import struct
import time
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any, Literal, Protocol

import httpx
import structlog

from app.catalog.config_store import SettingsView
from app.core.config import Settings
from app.parsing.attempts import AiAttempt, Outcome, attempt_for

if TYPE_CHECKING:
    from app.parsing.providers import ProviderConfig

log = structlog.get_logger(__name__)

OPUS_GRANULE_RATE = 48_000  # Opus granule positions always count 48 kHz samples
MAX_KEYTERMS = 40
MAX_PROMPT_CHARS = 600  # Whisper's prompt is at most 224 tokens; stay well under it
NO_SPEECH_PROB = 0.6  # Whisper's own default threshold for "this segment is silence"

Rejection = Literal["too_long", "unreadable", "not_english", "low_confidence", "empty", "unavailable"]


@dataclass(frozen=True)
class Transcript:
    text: str
    confidence: float
    language: str | None
    language_confidence: float | None
    seconds: float
    attempts: tuple[AiAttempt, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class VoiceResult:
    transcript: Transcript | None
    rejected: Rejection | None = None
    seconds: float = 0.0
    attempts: tuple[AiAttempt, ...] = ()  # recorded in ai_usage by the caller

    @property
    def accepted(self) -> bool:
        return self.rejected is None and self.transcript is not None


class SpeechUnavailable(Exception):
    def __init__(self, reason: str, attempts: tuple[AiAttempt, ...] = (), retry_after: float | None = None) -> None:
        super().__init__(reason)
        self.attempts = attempts
        self.retry_after = retry_after


class SpeechProvider(Protocol):
    provider: str

    async def transcribe(self, audio: bytes, keyterms: tuple[str, ...] = ()) -> Transcript: ...


def ogg_duration_seconds(audio: bytes) -> float | None:
    """Duration from the last Ogg page's granule position, or None if it isn't an Ogg stream."""
    if not audio.startswith(b"OggS"):
        return None
    at = audio.rfind(b"OggS")
    if at < 0 or at + 14 > len(audio):
        return None
    (granule,) = struct.unpack_from("<q", audio, at + 6)
    if granule < 0:
        return None
    pre_skip = 0
    head = audio.find(b"OpusHead")
    if head >= 0 and head + 12 <= len(audio):
        (pre_skip,) = struct.unpack_from("<H", audio, head + 10)
    return max(0.0, float(granule - pre_skip) / OPUS_GRANULE_RATE)


def judge(transcript: Transcript, settings: SettingsView) -> Rejection | None:
    language = (transcript.language or "").lower()
    if language and not language.startswith("en"):
        return "not_english"
    min_language = settings.get_int("speech.min_language_confidence_bp") / 10_000
    if transcript.language_confidence is not None and transcript.language_confidence < min_language:
        return "not_english"
    if not transcript.text.strip():
        return "empty"
    if transcript.confidence < settings.get_int("speech.min_confidence_bp") / 10_000:
        return "low_confidence"
    return None


async def transcribe_voice(
    audio: bytes, provider: SpeechProvider | None, settings: SettingsView, keyterms: tuple[str, ...] = ()
) -> VoiceResult:
    """`provider` is None when SPEECH_PROVIDER=off: every note gets "please type your list"."""
    if provider is None:
        return VoiceResult(None, "unavailable")
    seconds = ogg_duration_seconds(audio)
    if seconds is None:
        return VoiceResult(None, "unreadable")
    if seconds > settings.get_int("speech.max_seconds"):
        return VoiceResult(None, "too_long", seconds)
    try:
        transcript = await provider.transcribe(audio, keyterms[:MAX_KEYTERMS])
    except SpeechUnavailable as exc:
        log.warning("speech_unavailable", reason=str(exc))
        return VoiceResult(None, "unavailable", seconds, _with_seconds(exc.attempts, seconds))
    rejected = judge(transcript, settings)
    if rejected:
        log.info("voice_rejected", reason=rejected, language=transcript.language, seconds=round(seconds, 1))
    return VoiceResult(transcript, rejected, seconds, _with_seconds(transcript.attempts, seconds))


def _with_seconds(attempts: tuple[AiAttempt, ...], seconds: float) -> tuple[AiAttempt, ...]:
    """Every attempt sent the whole note: record its length on each (neurons, minutes)."""
    return tuple(a if a.audio_seconds else replace(a, audio_seconds=seconds) for a in attempts)


def whisper_prompt(keyterms: tuple[str, ...]) -> str:
    """Market words as Whisper's prompt (its vocabulary hint), trimmed to its limit."""
    out: list[str] = []
    for term in keyterms:
        if len(", ".join([*out, term])) > MAX_PROMPT_CHARS:
            break
        out.append(term)
    return ", ".join(out)


def iso_language(name: str | None) -> str | None:
    """Whisper names languages ("english"); `judge()` compares ISO codes ("en")."""
    if not name:
        return None
    value = name.strip().lower()
    return "en" if value.startswith("en") else value


def whisper_confidence(text: str, segments: list[dict[str, Any]] | None) -> float:
    """Duration-weighted exp(avg_logprob) over the segments; 0 when every segment is silence."""
    if not segments:
        return 1.0 if text.strip() else 0.0
    if all(float(s.get("no_speech_prob") or 0.0) > NO_SPEECH_PROB for s in segments):
        return 0.0
    total = weight = 0.0
    for s in segments:
        span = max(float(s.get("end") or 0.0) - float(s.get("start") or 0.0), 0.01)
        total += math.exp(min(float(s.get("avg_logprob") or 0.0), 0.0)) * span
        weight += span
    return round(total / weight, 4) if weight else 0.0


def parse_whisper(body: dict[str, Any]) -> Transcript:
    """Groq's verbose_json, or Cloudflare's `result` (same Whisper fields, language in
    `transcription_info`)."""
    if not isinstance(body, dict) or not isinstance(body.get("text", ""), str):
        raise SpeechUnavailable("unexpected_response")
    info = body.get("transcription_info") or {}
    text = str(body.get("text") or "")
    probability = info.get("language_probability")
    return Transcript(
        text=text.strip(),
        confidence=whisper_confidence(text, body.get("segments")),
        language=iso_language(body.get("language") or info.get("language")),
        language_confidence=float(probability) if probability is not None else None,
        seconds=float(body.get("duration") or info.get("duration") or 0.0),
    )


class OpenAICompatSpeech:
    """Whisper on Groq (OpenAI /audio/transcriptions) or Cloudflare Workers AI (its run endpoint)."""

    def __init__(self, config: ProviderConfig, timeout_seconds: float, client: httpx.AsyncClient | None = None) -> None:
        self.config = config
        self.provider = config.name
        self.model = config.speech_model or ""
        self._timeout = timeout_seconds
        self._client = client

    async def transcribe(self, audio: bytes, keyterms: tuple[str, ...] = ()) -> Transcript:
        prompt = whisper_prompt(keyterms)
        headers = {"Authorization": f"Bearer {self.config.api_key}"}
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        started = time.monotonic()

        def failed(outcome: Outcome, reason: str) -> SpeechUnavailable:
            ms = int((time.monotonic() - started) * 1000)
            return SpeechUnavailable(
                reason, (attempt_for(self.provider, self.model, "speech", outcome, latency_ms=ms),)
            )

        try:
            if self.config.speech_style == "cloudflare":
                assert self.config.speech_url is not None
                payload: dict[str, Any] = {"audio": base64.b64encode(audio).decode(), "task": "transcribe"}
                if prompt:
                    payload["initial_prompt"] = prompt
                response = await client.post(self.config.speech_url, json=payload, headers=headers)
            else:
                form = {"model": self.model, "response_format": "verbose_json", "temperature": "0"}
                if prompt:
                    form["prompt"] = prompt
                response = await client.post(
                    f"{self.config.base_url}/audio/transcriptions",
                    data=form,
                    files={"file": ("voice.ogg", audio, "audio/ogg")},
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            raise failed("timeout" if isinstance(exc, httpx.TimeoutException) else "error", type(exc).__name__) from exc
        finally:
            if self._client is None:
                await client.aclose()
        if response.status_code != 200:
            error = failed("rate_limited" if response.status_code == 429 else "error", f"status_{response.status_code}")
            from app.parsing.openai_compat import retry_after_seconds

            error.retry_after = retry_after_seconds(response)
            raise error
        try:
            body = response.json()
            if self.config.speech_style == "cloudflare":
                body = body["result"]
            transcript = parse_whisper(body)
        except (ValueError, KeyError, TypeError, SpeechUnavailable) as exc:
            raise failed("invalid", "unexpected_response") from exc
        ms = int((time.monotonic() - started) * 1000)
        attempt = attempt_for(
            self.provider, self.model, "speech", "ok", audio_seconds=transcript.seconds, latency_ms=ms
        )
        return replace(transcript, attempts=(attempt,))


@dataclass
class FakeSpeech:
    """Returns a scripted transcript; records what it was asked."""

    transcript: Transcript = field(
        default_factory=lambda: Transcript("two paint garri, ugwu one thousand", 0.93, "en", 0.98, 12.0)
    )
    fail: bool = False
    calls: list[tuple[int, tuple[str, ...]]] = field(default_factory=list)
    provider: str = "fake"

    async def transcribe(self, audio: bytes, keyterms: tuple[str, ...] = ()) -> Transcript:
        self.calls.append((len(audio), keyterms))
        if self.fail:
            raise SpeechUnavailable("fake failure", (attempt_for(self.provider, "fake-speech", "speech", "error"),))
        return replace(self.transcript, attempts=(attempt_for(self.provider, "fake-speech", "speech", "ok"),))


def speech_from_settings(settings: Settings) -> SpeechProvider | None:
    """None when SPEECH_PROVIDER=off, or when no provider of the chain has its key (voice
    notes then get "please type your list")."""
    if settings.speech_provider == "off":
        return None
    if settings.speech_provider == "chain":
        from app.parsing.chain import ChainSpeech
        from app.parsing.providers import chain_configs

        configs = chain_configs(settings, "speech")
        if not configs:
            return None
        return ChainSpeech([OpenAICompatSpeech(c, settings.speech_timeout_seconds) for c in configs])
    return FakeSpeech()


def local_keyterms(index_names: list[str]) -> tuple[str, ...]:
    """Local item names worth boosting (single words a general English model may miss)."""
    seen: list[str] = []
    for name in index_names:
        if name.isascii() and " " not in name and name.lower() not in {n.lower() for n in seen}:
            seen.append(name)
    return tuple(seen[:MAX_KEYTERMS])
