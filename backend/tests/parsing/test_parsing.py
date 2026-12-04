"""List parsing: rules details, the LLM fallback (fake and the real client against a mock
transport), privacy of what leaves the server, and AI cost logging."""

from __future__ import annotations

import json
from typing import Any

import httpx2
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import default_settings
from app.catalog.price_index import sample_index
from app.core.config import Settings
from app.parsing.llm import AnthropicParser, FakeParser, LlmRequest, LlmUnavailable, LlmUsage, build_request
from app.parsing.models import AiUsage
from app.parsing.rules import RulesParser, mask_phone_numbers, split_lines
from app.parsing.service import parse_list, parser_from_settings, record_parse_usage, usage_cost_kobo

INDEX = sample_index()
SETTINGS = default_settings()
RULES = RulesParser(INDEX, 85)


@pytest.mark.parametrize(
    ("text", "lines"),
    [
        ("a\nb\n\n c ", ["a", "b", "c"]),
        ("ugwu 1,000, pepper 500", ["ugwu 1,000", "pepper 500"]),  # thousands comma kept
        ("1. garri\n2) rice\n- beans\n• yam", ["garri", "rice", "beans", "yam"]),
        ("x;y", ["x", "y"]),
    ],
)
def test_split_lines(text: str, lines: list[str]) -> None:
    assert split_lines(text) == lines


def test_lines_are_capped() -> None:
    assert len(split_lines("\n".join(f"item {i}" for i in range(200)))) == 60
    assert len(split_lines("x" * 500)[0]) == 160


@pytest.mark.parametrize(
    ("line", "slug", "quantity_milli", "cap_kobo"),
    [
        ("garri 2 paint rubber", "garri-white", 2_000, None),
        ("₦1.5k tomatoes", "tomatoes", None, 150_000),
        ("pepper two hundred", "pepper", None, 20_000),
        ("2 paint garri 6000", "garri-white", None, 600_000),  # both given: the cap wins
        ("ugwu 50", "ugwu", 50_000, None),  # a small bare number is a quantity
    ],
)
def test_rules_line(line: str, slug: str, quantity_milli: int | None, cap_kobo: int | None) -> None:
    row = RULES.parse_line(line)
    assert row.item_id == INDEX.by_slug[slug].id
    assert (row.quantity_milli, row.cap_kobo) == (quantity_milli, cap_kobo)
    assert row.source == "rules"


def test_masking() -> None:
    assert mask_phone_numbers("call 0803 123 4567 or +2348031234567") == "call [number] or [number]"
    assert mask_phone_numbers("garri 3100") == "garri 3100"


async def test_only_unresolved_lines_reach_the_llm_with_numbers_and_names_masked() -> None:
    llm = FakeParser()
    text = "garri 1 paint\nEkaette's stockfish 08031234567\nsmall fish for Mama Ekaette soup 1500"
    await parse_list(text, index=INDEX, settings=SETTINGS, llm=llm, redact=["Ekaette"])
    (request,) = llm.requests
    assert request.lines == ("[name]'s stockfish [number]", "small fish for Mama [name] soup 1500")
    sent = request.prompt()
    assert "0803" not in sent
    assert "Ekaette" not in sent
    assert "garri 1 paint" not in sent
    assert "₦" not in sent
    assert "3100" not in sent


async def test_unit_mismatch_lines_need_a_cap_not_an_llm_call() -> None:
    llm = FakeParser()
    outcome = await parse_list("tomatoes 2 kg", index=INDEX, settings=SETTINGS, llm=llm)
    assert llm.requests == []
    assert outcome.unpriced[0].reason == "unit_mismatch"


@pytest.mark.parametrize(
    ("line", "slug", "unit", "quantity_milli"),
    [
        # Uyo's words (founder, 2026-12-04): each unit is priced on its own, never converted.
        ("garri 10 cups", "garri-white", "cup", 10_000),
        ("garri 2 custard", "garri-white", "custard bucket", 2_000),
        ("2 paint bucket garri", "garri-white", "custard bucket", 2_000),  # the same bucket, other cities' name
        ("crayfish 1 half custard", "crayfish", "half custard bucket", 1_000),
        ("crayfish 3 heaps", "crayfish", "heap", 3_000),
        ("crayfish 1 small bag", "crayfish", "heap", 1_000),
        ("rice 4 cups", "rice-foreign", "cup", 4_000),
        ("egusi 2 portions", "egusi", "heap", 2_000),
        ("waterleaf 4 bundles", "waterleaf", "bundle", 4_000),
        ("garri", "garri-white", "custard bucket", None),  # no unit: the usual one
    ],
)
def test_lines_are_priced_in_the_unit_the_customer_wrote(
    line: str, slug: str, unit: str, quantity_milli: int | None
) -> None:
    row = RULES.parse_line(line)
    assert row.item_id == INDEX.by_slug[slug].id, row
    assert (row.unit, row.quantity_milli) == (unit, quantity_milli)


def test_a_unit_the_item_isnt_sold_in_here_keeps_its_quantity_and_needs_a_spend() -> None:
    row = RULES.parse_line("rice 2 mudu")  # Uyo sells rice by the cup
    assert (row.item_id, row.name, row.quantity_milli, row.unit, row.reason) == (
        None,
        "Rice, foreign",
        2_000,
        "mudu",
        "unit_mismatch",
    )
    assert RULES.parse_line("rice 2 mudu 5000").item_id == INDEX.by_slug["rice-foreign"].id  # a spend is enough


def test_units_are_the_citys_words() -> None:
    other = RulesParser(INDEX, 85, city="port-harcourt")  # no Port Harcourt units yet: nothing is priced there
    assert other.parse_line("garri 2 custard").reason == "unit_mismatch"
    garri = INDEX.by_slug["garri-white"]
    assert [u.name for u in garri.units_in("uyo")] == ["custard bucket", "cup"]
    assert garri.unit("uyo", "cups") is garri.unit("uyo", "cup")
    assert garri.unit("uyo", "mudu") is None
    assert garri.unit("port-harcourt") is None


async def test_llm_answers_keep_the_written_unit() -> None:
    llm = FakeParser(answers={"the white cassava flakes 2 cups": ("garri-white", 2, "cup", None)})  # type: ignore[dict-item]
    outcome = await parse_list("the white cassava flakes 2 cups", index=INDEX, settings=SETTINGS, llm=llm)
    (row,) = outcome.rows
    assert (row.item_id, row.unit, row.quantity_milli, row.source) == (
        INDEX.by_slug["garri-white"].id,
        "cup",
        2_000,
        "llm",
    )
    (request,) = llm.requests
    assert (
        "garri-white | Garri, white | garri, gari, white garri, white gari | custard bucket / cup" in request.prompt()
    )


async def test_llm_failure_falls_back_to_rules_only() -> None:
    outcome = await parse_list(
        "garri 1 paint\nsomething odd", index=INDEX, settings=SETTINGS, llm=FakeParser(fail=True)
    )
    assert outcome.llm_failed
    assert [r.resolved for r in outcome.rows] == [True, False]
    assert outcome.usage == []


async def test_no_llm_call_when_everything_resolves() -> None:
    llm = FakeParser()
    outcome = await parse_list("garri 1 paint\nugwu 1000", index=INDEX, settings=SETTINGS, llm=llm)
    assert llm.requests == []
    assert (outcome.resolved, outcome.llm_lines) == (2, 0)


def test_cost_from_settings() -> None:
    # Haiku 5.5: $0.10 / $0.50 per MTok; 1,500 in + 500 out = $0.0004 = ₦0.58 at ₦1,450/$
    assert usage_cost_kobo(LlmUsage("anthropic", "claude-haiku-5-5", 1_500, 500), SETTINGS) == 58
    assert usage_cost_kobo(LlmUsage("fake", "x", 10**6, 10**6), SETTINGS) == 0


async def test_usage_rows_are_recorded(session: AsyncSession) -> None:
    outcome = await parse_list("strange item", index=INDEX, settings=SETTINGS, llm=FakeParser())
    outcome.usage = [LlmUsage("anthropic", "claude-haiku-5-5", 3_000, 1_000)]
    total = record_parse_usage(session, outcome, SETTINGS, parse_key="abc")
    await session.commit()
    row = (await session.execute(select(AiUsage))).scalar_one()
    assert (row.provider, row.purpose, row.input_tokens, row.output_tokens, row.cost_kobo) == (
        "anthropic",
        "parse",
        3_000,
        1_000,
        total,
    )
    assert total == 116


def test_provider_from_settings() -> None:
    assert parser_from_settings(Settings()) is None  # off unless switched on
    assert isinstance(parser_from_settings(Settings(parser_provider="fake")), FakeParser)
    real = parser_from_settings(Settings(parser_provider="anthropic", anthropic_api_key="sk-x"))
    assert isinstance(real, AnthropicParser)
    assert real.model == "claude-haiku-5-5"
    with pytest.raises(RuntimeError):
        parser_from_settings(Settings(parser_provider="anthropic"))


# ---- the real client against a mock transport (no network) ----


def _message(payload: dict[str, Any], stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": json.dumps(payload)}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 1_200, "output_tokens": 80},
    }


def _anthropic(handler: Any) -> AnthropicParser:
    import anthropic

    client = anthropic.DefaultAsyncHttpxClient(transport=httpx2.MockTransport(handler))
    return AnthropicParser("sk-test", "claude-haiku-5-5", 5.0, http_client=client)


def _request() -> LlmRequest:
    return build_request(["the green leaf for edikang ikong 1000"], INDEX)


async def test_anthropic_parser_sends_a_structured_request_and_reads_usage() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen.append(json.loads(request.content))
        answer = {"lines": [{"index": 0, "slug": "ugwu", "quantity": None, "unit": None, "spend_naira": 1000}]}
        return httpx2.Response(200, json=_message(answer))

    result = await _anthropic(handler).map_lines(_request())
    body = seen[0]
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "0. the green leaf for edikang ikong 1000" in body["messages"][0]["content"]
    assert result.answer.lines[0].slug == "ugwu"
    assert result.usage == LlmUsage("anthropic", "claude-haiku-5-5", 1_200, 80)


@pytest.mark.parametrize(
    "response",
    [
        httpx2.Response(200, json=_message({"lines": []}, stop_reason="refusal")),
        httpx2.Response(400, json={"type": "error", "error": {"type": "invalid_request_error", "message": "bad"}}),
    ],
)
async def test_anthropic_parser_failures_become_unavailable(response: httpx2.Response) -> None:
    with pytest.raises(LlmUnavailable):
        await _anthropic(lambda request: response).map_lines(_request())


async def test_speech_usage_rows_are_recorded(session: AsyncSession) -> None:
    from app.parsing.service import record_speech_usage

    cost = record_speech_usage(session, "deepgram", 30.0, SETTINGS, parse_key="voice-1")
    await session.commit()
    row = (await session.execute(select(AiUsage))).scalar_one()
    assert (row.purpose, row.model, row.audio_seconds, row.cost_kobo) == ("speech", "nova-3", 30.0, cost)
    assert cost == 348


def test_item_requests_use_clean_names_for_unmatched_lines() -> None:
    unmatched = RULES.parse_line("stockfish head 2500").to_item_request()
    assert (unmatched["text"], unmatched["item_id"], unmatched["cap_kobo"]) == ("stockfish head", None, 250_000)
    matched = RULES.parse_line("garri 2 paint").to_item_request()
    assert matched["text"] == "garri 2 paint"  # the customer's own words, kept for the agent
