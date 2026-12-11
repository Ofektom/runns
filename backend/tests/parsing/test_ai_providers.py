"""The free AI providers: the OpenAI-compatible adapter against a mocked server, the fallback
chain and its cooldown, and what leaves the server (founder, 10 Dec 2026). No network."""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx
import pytest
import respx

from app.catalog.price_index import sample_index
from app.core.config import Settings
from app.parsing.chain import ChainParser, ChainSpeech, Cooldown
from app.parsing.llm import LlmRequest, LlmUnavailable, build_request
from app.parsing.openai_compat import OpenAICompatParser, extract_json
from app.parsing.providers import ProviderConfig, chain_configs, provider_config
from app.parsing.speech import OpenAICompatSpeech, SpeechUnavailable

INDEX = sample_index()
KEYS = Settings(
    groq_api_key="gsk-test", cloudflare_account_id="acct", cloudflare_ai_token="cf-test", gemini_api_key="gm-test"
)
GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
CF_URL = "https://api.cloudflare.com/client/v4/accounts/acct/ai/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
JPEG = b"\xff\xd8\xff\xe0fake-jpeg"
MAPPED = {"lines": [{"index": 0, "slug": "ugwu", "quantity": None, "unit": None, "spend_naira": 1000}]}


def _config(name: str) -> ProviderConfig:
    config = provider_config(KEYS, name)
    assert config is not None
    return config


def _parser(name: str) -> OpenAICompatParser:
    return OpenAICompatParser(_config(name), 5.0)


def _reply(payload: Any, *, raw: str | None = None) -> httpx.Response:
    content = raw if raw is not None else json.dumps(payload)
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 1_200, "completion_tokens": 80},
        },
    )


def _request() -> LlmRequest:
    return build_request(["the green leaf for edikang ikong 1000"], INDEX)


# ---- configuration ----


def test_providers_come_from_env_and_are_skipped_without_a_key() -> None:
    assert provider_config(Settings(), "groq") is None
    assert provider_config(Settings(cloudflare_account_id="acct"), "cloudflare") is None  # token missing
    groq = _config("groq")
    assert (groq.base_url, groq.json_mode, groq.text_model) == (
        "https://api.groq.com/openai/v1",
        "json_schema",
        KEYS.groq_text_model,
    )
    cloudflare = _config("cloudflare")
    assert cloudflare.base_url == "https://api.cloudflare.com/client/v4/accounts/acct/ai/v1"
    assert cloudflare.speech_style == "cloudflare"
    assert [c.name for c in chain_configs(KEYS, "speech")] == ["groq", "cloudflare"]  # Gemini: no speech
    only_groq = Settings(groq_api_key="k", ai_text_chain="gemini, groq ,cloudflare")
    assert [c.name for c in chain_configs(only_groq, "text")] == ["groq"]


def test_production_start_check_needs_one_provider_per_chain() -> None:
    from app.core.config import ai_problems

    off = Settings(parser_provider="off", speech_provider="off")
    assert ai_problems(off) == []
    keyless = Settings(parser_provider="chain", speech_provider="chain")
    assert any("AI_TEXT_CHAIN has no provider" in p for p in ai_problems(keyless))
    assert any("AI_SPEECH_CHAIN has no provider" in p for p in ai_problems(keyless))
    unknown = Settings(parser_provider="chain", groq_api_key="k", ai_text_chain="groq,openrouter")
    assert any("unknown providers: openrouter" in p for p in ai_problems(unknown))
    good = Settings(parser_provider="chain", speech_provider="chain", groq_api_key="k")
    assert ai_problems(good) == []
    assert any("fake" in p for p in ai_problems(Settings(parser_provider="fake")))


# ---- the adapter ----


@respx.mock
async def test_map_lines_sends_a_json_schema_request_and_reads_usage() -> None:
    route = respx.post(GROQ_URL).mock(return_value=_reply(MAPPED))
    result = await _parser("groq").map_lines(_request())
    body = json.loads(route.calls.last.request.content)
    assert route.calls.last.request.headers["authorization"] == "Bearer gsk-test"
    assert body["model"] == KEYS.groq_text_model
    assert body["temperature"] == 0
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["name"] == "LlmAnswer"
    assert body["reasoning_effort"] == "low"  # gpt-oss: little thinking needed
    assert "0. the green leaf for edikang ikong 1000" in body["messages"][1]["content"]
    assert result.answer.lines[0].slug == "ugwu"
    (attempt,) = result.attempts
    assert (attempt.provider, attempt.purpose, attempt.outcome, attempt.input_tokens, attempt.output_tokens) == (
        "groq",
        "text",
        "ok",
        1_200,
        80,
    )


@respx.mock
async def test_cloudflare_asks_for_json_in_the_prompt_and_tolerates_extra_text() -> None:
    route = respx.post(CF_URL).mock(
        return_value=_reply(None, raw="<think>hmm</think>Here you go:\n```json\n" + json.dumps(MAPPED) + "\n```")
    )
    result = await _parser("cloudflare").map_lines(_request())
    body = json.loads(route.calls.last.request.content)
    assert "response_format" not in body
    assert "JSON schema" in body["messages"][0]["content"]
    assert result.answer.lines[0].slug == "ugwu"


def test_extract_json() -> None:
    assert extract_json('{"a": 1}') == {"a": 1}
    assert extract_json('Sure! {"a": 1} hope that helps') == {"a": 1}
    with pytest.raises(ValueError, match="Expecting value"):
        extract_json("no json here")


@respx.mock
@pytest.mark.parametrize(
    ("response", "outcome"),
    [
        (httpx.Response(429, headers={"retry-after": "120"}), "rate_limited"),
        (httpx.Response(503), "error"),
        (httpx.Response(400, json={"error": "bad request"}), "error"),
        (_reply(None, raw="I can't help with that"), "invalid"),
        (_reply({"lines": [{"slug": "ugwu"}]}), "invalid"),  # fails LlmAnswer: no index
        (httpx.Response(200, json={"unexpected": True}), "invalid"),
    ],
)
async def test_failures_carry_their_outcome(response: httpx.Response, outcome: str) -> None:
    respx.post(GROQ_URL).mock(return_value=response)
    with pytest.raises(LlmUnavailable) as caught:
        await _parser("groq").map_lines(_request())
    assert [a.outcome for a in caught.value.attempts] == [outcome]
    if outcome == "rate_limited":
        assert caught.value.retry_after == 120


@respx.mock
async def test_timeout_is_its_own_outcome() -> None:
    respx.post(GROQ_URL).mock(side_effect=httpx.ConnectTimeout("slow"))
    with pytest.raises(LlmUnavailable) as caught:
        await _parser("groq").map_lines(_request())
    assert caught.value.attempts[0].outcome == "timeout"


@respx.mock
async def test_read_list_sends_pages_as_images_in_batches() -> None:
    route = respx.post(CF_URL).mock(
        side_effect=[
            _reply({"lines": ["garri 2 paint"], "confidence": 0.9}),
            _reply({"lines": ["ugwu 1000"], "confidence": 0.7}),
        ]
    )
    read = await _parser("cloudflare").read_list([JPEG, JPEG])  # Cloudflare: one image a request
    assert read.lines == ("garri 2 paint", "ugwu 1000")
    assert read.confidence == 0.7  # the least clear page
    assert len(route.calls) == 2
    (attempt,) = read.attempts  # one call, both batches' tokens
    assert (attempt.purpose, attempt.input_tokens) == ("vision", 2_400)
    body = json.loads(route.calls[0].request.content)
    assert body["model"] == KEYS.cloudflare_vision_model
    image = body["messages"][1]["content"][0]["image_url"]["url"]
    assert image == "data:image/jpeg;base64," + base64.b64encode(JPEG).decode()


@respx.mock
async def test_read_code_keeps_confidence_and_rejects_non_codes() -> None:
    respx.post(GROQ_URL).mock(
        side_effect=[_reply({"code": "417", "confidence": 0.62}), _reply({"code": "41", "confidence": 0.99})]
    )
    low = await _parser("groq").read_code(JPEG)
    assert (low.code, low.confidence) == ("417", 0.62)  # the caller sends low confidence to ops
    bad = await _parser("groq").read_code(JPEG)
    assert bad.code is None


# ---- the chain ----


class Clock:
    def __init__(self) -> None:
        self.now = 1_000.0

    def __call__(self) -> float:
        return self.now


def _chain(*names: str, cooldown: Cooldown | None = None) -> ChainParser:
    parsers = [_parser(n) for n in names]
    return ChainParser(parsers, parsers, cooldown or Cooldown())


@respx.mock
async def test_chain_falls_back_in_order_and_records_every_attempt() -> None:
    groq = respx.post(GROQ_URL).mock(return_value=httpx.Response(429))
    cloudflare = respx.post(CF_URL).mock(return_value=_reply(None, raw="garbage"))
    gemini = respx.post(GEMINI_URL).mock(return_value=_reply(MAPPED))
    result = await _chain("groq", "cloudflare", "gemini").map_lines(_request())
    assert result.answer.lines[0].slug == "ugwu"
    assert [(a.provider, a.outcome, a.attempt) for a in result.attempts] == [
        ("groq", "rate_limited", 1),
        ("cloudflare", "invalid", 2),
        ("gemini", "ok", 3),
    ]
    assert len({a.call_id for a in result.attempts}) == 1  # one call, three attempts
    assert (groq.call_count, cloudflare.call_count, gemini.call_count) == (1, 1, 1)


@respx.mock
async def test_a_rate_limited_provider_sits_out_its_cooldown() -> None:
    clock = Clock()
    cooldown = Cooldown(seconds=300, clock=clock)
    groq = respx.post(GROQ_URL).mock(side_effect=[httpx.Response(429), _reply(MAPPED)])
    respx.post(CF_URL).mock(return_value=_reply(MAPPED))
    chain = _chain("groq", "cloudflare", cooldown=cooldown)
    await chain.map_lines(_request())
    second = await chain.map_lines(_request())
    assert [a.provider for a in second.attempts] == ["cloudflare"]  # Groq skipped
    assert groq.call_count == 1
    # Vision has its own limit: still tried.
    assert not cooldown.active("groq", "vision")
    clock.now += 301
    third = await chain.map_lines(_request())
    assert [a.provider for a in third.attempts] == ["groq"]


def test_retry_after_longer_than_the_cooldown_wins() -> None:
    clock = Clock()
    cooldown = Cooldown(seconds=300, clock=clock)
    cooldown.start("groq", "text", retry_after=3_600)
    clock.now += 301
    assert cooldown.active("groq", "text")


@respx.mock
async def test_all_failing_raises_with_every_attempt() -> None:
    respx.post(GROQ_URL).mock(side_effect=httpx.ReadTimeout("slow"))
    respx.post(CF_URL).mock(return_value=httpx.Response(500))
    with pytest.raises(LlmUnavailable) as caught:
        await _chain("groq", "cloudflare").read_code(JPEG)
    assert [(a.provider, a.outcome, a.attempt) for a in caught.value.attempts] == [
        ("groq", "timeout", 1),
        ("cloudflare", "error", 2),
    ]


async def test_an_empty_chain_is_unavailable() -> None:
    with pytest.raises(LlmUnavailable) as caught:
        await ChainParser([], [], Cooldown()).map_lines(_request())
    assert caught.value.attempts == ()


@respx.mock
async def test_speech_chain_falls_back_to_cloudflare() -> None:
    respx.post("https://api.groq.com/openai/v1/audio/transcriptions").mock(return_value=httpx.Response(429))
    result = {"text": "garri", "transcription_info": {"language": "en", "language_probability": 0.9, "duration": 2}}
    respx.post("https://api.cloudflare.com/client/v4/accounts/acct/ai/run/@cf/openai/whisper-large-v3-turbo").mock(
        return_value=httpx.Response(200, json={"result": result, "success": True})
    )
    speech = ChainSpeech([OpenAICompatSpeech(c, 5.0) for c in chain_configs(KEYS, "speech")], Cooldown())
    transcript = await speech.transcribe(b"OggS...", ("ugwu",))
    assert transcript.text == "garri"
    assert [(a.provider, a.outcome) for a in transcript.attempts] == [("groq", "rate_limited"), ("cloudflare", "ok")]


async def test_speech_chain_all_failing_is_unavailable() -> None:
    with pytest.raises(SpeechUnavailable):
        await ChainSpeech([], Cooldown()).transcribe(b"OggS")


# ---- privacy: only list text leaves the server ----


@respx.mock
async def test_outgoing_body_has_no_phone_number_or_customer_name() -> None:
    route = respx.post(GROQ_URL).mock(return_value=_reply({"lines": []}))
    request = build_request(
        ["Ngozi Okon 08031234567 garri 2 paint", "call +234 803 123 4567 for ugwu", "tomatoes for ngozi"],
        INDEX,
        redact=["Ngozi Okon", "Ngozi"],
    )
    await _parser("groq").map_lines(request)
    sent = route.calls.last.request.content.decode()
    for secret in ("08031234567", "803 123 4567", "2348031234567", "Ngozi", "ngozi", "Okon"):
        assert secret not in sent
    assert "garri 2 paint" in sent
