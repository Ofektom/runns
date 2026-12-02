"""Voice notes: duration from the Ogg stream, the English-only gate, and Deepgram over HTTP."""

from __future__ import annotations

import struct

import httpx
import pytest
import respx

from app.catalog.config_store import default_settings
from app.core.config import Settings
from app.parsing.service import speech_cost_kobo
from app.parsing.speech import (
    DEEPGRAM_URL,
    DeepgramSpeech,
    FakeSpeech,
    SpeechUnavailable,
    Transcript,
    local_keyterms,
    ogg_duration_seconds,
    speech_from_settings,
    transcribe_voice,
)

SETTINGS = default_settings()
PRE_SKIP = 312


def _page(granule: int, payload: bytes, header_type: int = 0, seq: int = 0) -> bytes:
    header = b"OggS" + struct.pack("<BBqIIIB", 0, header_type, granule, 1, seq, 0, 1) + bytes([len(payload)])
    return header + payload


def ogg(seconds: float) -> bytes:
    """A minimal Ogg/Opus stream whose last page ends at `seconds`."""
    head = b"OpusHead" + struct.pack("<BBHIhB", 1, 1, PRE_SKIP, 48_000, 0, 0)
    tags = b"OpusTags" + struct.pack("<I", 0) + struct.pack("<I", 0)
    end = round(seconds * 48_000) + PRE_SKIP
    return (
        _page(0, head, 2, 0)
        + _page(0, tags, 0, 1)
        + _page(end // 2, b"\x00" * 10, 0, 2)
        + _page(end, b"\x00" * 10, 4, 3)
    )


def test_duration_comes_from_the_last_granule() -> None:
    assert ogg_duration_seconds(ogg(12.5)) == pytest.approx(12.5)
    assert ogg_duration_seconds(ogg(0)) == 0
    assert ogg_duration_seconds(b"RIFF....WAVE") is None


ENGLISH = Transcript("two paint garri, ugwu one thousand", 0.93, "en", 0.98, 12.0)


async def test_english_voice_note_is_accepted() -> None:
    speech = FakeSpeech(ENGLISH)
    result = await transcribe_voice(ogg(12), speech, SETTINGS, keyterms=("ugwu", "editan"))
    assert result.accepted
    assert result.transcript == ENGLISH
    assert speech.calls[0][1] == ("ugwu", "editan")


@pytest.mark.parametrize(
    ("transcript", "reason"),
    [
        (Transcript("ndi ke ufok", 0.9, "ig", 0.95, 5), "not_english"),  # another language
        (Transcript("garri", 0.9, "en", 0.4, 5), "not_english"),  # unsure it's English
        (Transcript("garri ugwu", 0.3, "en", 0.99, 5), "low_confidence"),
        (Transcript("  ", 0.9, "en", 0.99, 5), "empty"),
        (Transcript("garri", 0.9, "en-NG", 0.99, 5), None),  # Nigerian English is English
    ],
)
async def test_the_gate(transcript: Transcript, reason: str | None) -> None:
    result = await transcribe_voice(ogg(5), FakeSpeech(transcript), SETTINGS)
    assert result.rejected == reason


async def test_long_notes_are_refused_before_any_provider_call() -> None:
    speech = FakeSpeech(ENGLISH)
    result = await transcribe_voice(ogg(121), speech, SETTINGS)
    assert result.rejected == "too_long"
    assert speech.calls == []
    assert (await transcribe_voice(b"not ogg", speech, SETTINGS)).rejected == "unreadable"


async def test_voice_notes_off_give_unavailable() -> None:
    assert (await transcribe_voice(ogg(5), None, SETTINGS)).rejected == "unavailable"


async def test_provider_down_gives_unavailable() -> None:
    result = await transcribe_voice(ogg(5), FakeSpeech(fail=True), SETTINGS)
    assert result.rejected == "unavailable"


@respx.mock
async def test_deepgram_request_and_response() -> None:
    body = {
        "metadata": {"duration": 9.5},
        "results": {
            "channels": [
                {
                    "alternatives": [{"transcript": "two paint garri", "confidence": 0.91}],
                    "detected_language": "en",
                    "language_confidence": 0.97,
                }
            ]
        },
    }
    route = respx.post(DEEPGRAM_URL).mock(return_value=httpx.Response(200, json=body))
    transcript = await DeepgramSpeech("dg-key", 5).transcribe(ogg(9.5), ("ugwu", "editan"))
    assert transcript == Transcript("two paint garri", 0.91, "en", 0.97, 9.5)
    sent = route.calls.last.request
    assert sent.headers["authorization"] == "Token dg-key"
    assert sent.headers["content-type"] == "audio/ogg"
    assert sent.url.params.get_list("keyterm") == ["ugwu", "editan"]
    assert sent.url.params["model"] == "nova-3"
    assert sent.url.params["detect_language"] == "true"


@respx.mock
@pytest.mark.parametrize("response", [httpx.Response(500), httpx.Response(200, json={"results": {}})])
async def test_deepgram_failures(response: httpx.Response) -> None:
    respx.post(DEEPGRAM_URL).mock(return_value=response)
    with pytest.raises(SpeechUnavailable):
        await DeepgramSpeech("dg-key", 5).transcribe(ogg(3))


def test_speech_cost_and_keyterms() -> None:
    # $0.0048 per minute at ₦1,450/$: one minute is about ₦7
    assert speech_cost_kobo("deepgram", 60, SETTINGS) == 696
    assert local_keyterms(["Ugwu", "ugwu", "Afang leaf", "editan"]) == ("Ugwu", "editan")


def test_speech_provider_from_settings() -> None:
    assert speech_from_settings(Settings()) is None  # off unless switched on
    assert isinstance(speech_from_settings(Settings(speech_provider="fake")), FakeSpeech)
    assert isinstance(speech_from_settings(Settings(speech_provider="deepgram", deepgram_api_key="k")), DeepgramSpeech)
    with pytest.raises(RuntimeError):
        speech_from_settings(Settings(speech_provider="deepgram"))
