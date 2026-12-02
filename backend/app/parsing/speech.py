"""Voice notes in English only (CLAUDE.md rule 16), behind `SpeechProvider`.

The duration is read from the Ogg stream before any provider call: over
`speech.max_seconds` gets the one polite "please type your list". After transcription,
a note is rejected when the language isn't English or the language or transcript
confidence is below its setting. The transcript then goes through the same list parser.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

import httpx
import structlog

from app.catalog.config_store import SettingsView
from app.core.config import Settings

log = structlog.get_logger(__name__)

OPUS_GRANULE_RATE = 48_000  # Opus granule positions always count 48 kHz samples
DEEPGRAM_URL = "https://api.deepgram.com/v1/listen"
MAX_KEYTERMS = 40  # Deepgram allows 500 tokens of keyterms; stay well under it

Rejection = Literal["too_long", "unreadable", "not_english", "low_confidence", "empty", "unavailable"]


@dataclass(frozen=True)
class Transcript:
    text: str
    confidence: float
    language: str | None
    language_confidence: float | None
    seconds: float


@dataclass(frozen=True)
class VoiceResult:
    transcript: Transcript | None
    rejected: Rejection | None = None
    seconds: float = 0.0

    @property
    def accepted(self) -> bool:
        return self.rejected is None and self.transcript is not None


class SpeechUnavailable(Exception):
    pass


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
        return VoiceResult(None, "unavailable", seconds)
    rejected = judge(transcript, settings)
    if rejected:
        log.info("voice_rejected", reason=rejected, language=transcript.language, seconds=round(seconds, 1))
    return VoiceResult(transcript, rejected, seconds)


class DeepgramSpeech:
    """Deepgram Nova-3, pre-recorded REST over httpx (no SDK)."""

    provider = "deepgram"

    def __init__(self, api_key: str, timeout_seconds: float, client: httpx.AsyncClient | None = None) -> None:
        self._api_key = api_key
        self._timeout = timeout_seconds
        self._client = client

    async def transcribe(self, audio: bytes, keyterms: tuple[str, ...] = ()) -> Transcript:
        params: list[tuple[str, str | int | float | bool | None]] = [
            ("model", "nova-3"),
            ("detect_language", "true"),
            ("smart_format", "true"),
            *(("keyterm", term) for term in keyterms),
        ]
        headers = {"Authorization": f"Token {self._api_key}", "Content-Type": "audio/ogg"}
        client = self._client or httpx.AsyncClient(timeout=self._timeout)
        try:
            response = await client.post(DEEPGRAM_URL, params=params, headers=headers, content=audio)
        except httpx.HTTPError as exc:
            raise SpeechUnavailable(type(exc).__name__) from exc
        finally:
            if self._client is None:
                await client.aclose()
        if response.status_code != 200:
            raise SpeechUnavailable(f"status_{response.status_code}")
        return parse_deepgram(response.json())


def parse_deepgram(body: dict[str, Any]) -> Transcript:
    try:
        channel = body["results"]["channels"][0]
        best = channel["alternatives"][0]
    except (KeyError, IndexError, TypeError) as exc:
        raise SpeechUnavailable("unexpected_response") from exc
    return Transcript(
        text=str(best.get("transcript", "")),
        confidence=float(best.get("confidence", 0.0)),
        language=channel.get("detected_language"),
        language_confidence=(
            float(channel["language_confidence"]) if channel.get("language_confidence") is not None else None
        ),
        seconds=float(body.get("metadata", {}).get("duration", 0.0)),
    )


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
            raise SpeechUnavailable("fake failure")
        return self.transcript


def speech_from_settings(settings: Settings) -> SpeechProvider | None:
    """None when SPEECH_PROVIDER=off (voice notes are not accepted)."""
    if settings.speech_provider == "off":
        return None
    if settings.speech_provider == "deepgram":
        if settings.deepgram_api_key is None:
            raise RuntimeError("DEEPGRAM_API_KEY is not set")
        return DeepgramSpeech(settings.deepgram_api_key.get_secret_value(), settings.speech_timeout_seconds)
    return FakeSpeech()


def local_keyterms(index_names: list[str]) -> tuple[str, ...]:
    """Local item names worth boosting (single words a general English model may miss)."""
    seen: list[str] = []
    for name in index_names:
        if name.isascii() and " " not in name and name.lower() not in {n.lower() for n in seen}:
            seen.append(name)
    return tuple(seen[:MAX_KEYTERMS])
