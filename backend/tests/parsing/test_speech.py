"""Voice notes: duration from the Ogg stream, the English-only gate, and Whisper on Groq and
Cloudflare over HTTP (the speech chain is in test_ai_providers.py)."""

from __future__ import annotations

import base64
import json
import struct

import httpx
import pytest
import respx

from app.catalog.config_store import default_settings
from app.core.config import Settings
from app.parsing.chain import ChainSpeech
from app.parsing.providers import provider_config
from app.parsing.speech import (
    FakeSpeech,
    OpenAICompatSpeech,
    SpeechUnavailable,
    Transcript,
    local_keyterms,
    ogg_duration_seconds,
    speech_from_settings,
    transcribe_voice,
    whisper_prompt,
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


KEYS = Settings(groq_api_key="gsk-test", cloudflare_account_id="acct", cloudflare_ai_token="cf-test")
GROQ = provider_config(KEYS, "groq")
CLOUDFLARE = provider_config(KEYS, "cloudflare")
GROQ_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
CF_URL = "https://api.cloudflare.com/client/v4/accounts/acct/ai/run/@cf/openai/whisper-large-v3-turbo"
SEGMENTS = [
    {"start": 0.0, "end": 4.0, "avg_logprob": -0.1, "no_speech_prob": 0.01},
    {"start": 4.0, "end": 9.5, "avg_logprob": -0.3, "no_speech_prob": 0.02},
]


@respx.mock
async def test_groq_whisper_request_and_response() -> None:
    body = {
        "text": " Two paint garri, ugwu one thousand.",
        "language": "English",
        "duration": 9.5,
        "segments": SEGMENTS,
    }
    route = respx.post(GROQ_URL).mock(return_value=httpx.Response(200, json=body))
    assert GROQ is not None
    transcript = await OpenAICompatSpeech(GROQ, 5).transcribe(ogg(9.5), ("ugwu", "editan"))
    assert (transcript.text, transcript.language, transcript.language_confidence, transcript.seconds) == (
        "Two paint garri, ugwu one thousand.",
        "en",
        None,  # Whisper gives no language confidence; judge() skips that check
        9.5,
    )
    assert transcript.confidence == pytest.approx(0.8099, abs=1e-3)  # duration-weighted exp(avg_logprob)
    assert [(a.provider, a.purpose, a.outcome, a.audio_seconds) for a in transcript.attempts] == [
        ("groq", "speech", "ok", 9.5)
    ]
    sent = route.calls.last.request
    assert sent.headers["authorization"] == "Bearer gsk-test"
    form = sent.content.decode(errors="ignore")
    assert 'name="prompt"' in form
    assert "ugwu, editan" in form
    assert "whisper-large-v3-turbo" in form
    assert "verbose_json" in form
    assert 'filename="voice.ogg"' in form


@respx.mock
async def test_cloudflare_whisper_request_and_response() -> None:
    result = {
        "text": "garri two paint",
        "transcription_info": {"language": "en", "language_probability": 0.96, "duration": 3.0},
        "segments": [{"start": 0.0, "end": 3.0, "avg_logprob": -0.2, "no_speech_prob": 0.0}],
    }
    route = respx.post(CF_URL).mock(return_value=httpx.Response(200, json={"result": result, "success": True}))
    assert CLOUDFLARE is not None
    transcript = await OpenAICompatSpeech(CLOUDFLARE, 5).transcribe(ogg(3), ("ugwu",))
    assert (transcript.language, transcript.language_confidence, transcript.seconds) == ("en", 0.96, 3.0)
    sent = json.loads(route.calls.last.request.content)
    assert sent["initial_prompt"] == "ugwu"
    assert sent["task"] == "transcribe"
    assert base64.b64decode(sent["audio"]) == ogg(3)


async def test_a_yoruba_note_is_turned_away() -> None:
    yoruba = Transcript("ata rodo meji", 0.9, "yoruba", None, 4.0)
    result = await transcribe_voice(ogg(4), FakeSpeech(transcript=yoruba), SETTINGS)
    assert result.rejected == "not_english"


async def test_silence_has_no_confidence() -> None:
    from app.parsing.speech import whisper_confidence

    assert whisper_confidence("", [{"start": 0, "end": 2, "avg_logprob": -0.1, "no_speech_prob": 0.9}]) == 0.0


@respx.mock
@pytest.mark.parametrize(
    ("response", "outcome"),
    [
        (httpx.Response(500), "error"),
        (httpx.Response(429, headers={"retry-after": "60"}), "rate_limited"),
        (httpx.Response(200, json=["not", "a", "transcript"]), "invalid"),
    ],
)
async def test_whisper_failures(response: httpx.Response, outcome: str) -> None:
    respx.post(GROQ_URL).mock(return_value=response)
    assert GROQ is not None
    with pytest.raises(SpeechUnavailable) as caught:
        await OpenAICompatSpeech(GROQ, 5).transcribe(ogg(3))
    assert [a.outcome for a in caught.value.attempts] == [outcome]


@respx.mock
async def test_whisper_timeout() -> None:
    respx.post(GROQ_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    assert GROQ is not None
    with pytest.raises(SpeechUnavailable) as caught:
        await OpenAICompatSpeech(GROQ, 5).transcribe(ogg(3))
    assert caught.value.attempts[0].outcome == "timeout"


def test_keyterms_and_prompt() -> None:
    assert local_keyterms(["Ugwu", "ugwu", "Afang leaf", "editan"]) == ("Ugwu", "editan")
    long = tuple(f"word{i:03d}" for i in range(200))
    assert len(whisper_prompt(long)) <= 600  # Whisper's prompt holds at most 224 tokens


def test_speech_provider_from_settings() -> None:
    assert speech_from_settings(Settings()) is None  # off unless switched on
    assert isinstance(speech_from_settings(Settings(speech_provider="fake")), FakeSpeech)
    assert speech_from_settings(Settings(speech_provider="chain")) is None  # no key: voice notes off
    chain = speech_from_settings(Settings(speech_provider="chain", groq_api_key="k", gemini_api_key="g"))
    assert isinstance(chain, ChainSpeech)
    assert [p.provider for p in chain.providers] == ["groq"]  # Gemini does no speech
