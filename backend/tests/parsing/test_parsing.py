"""List parsing: rules details, the AI fallback (fake), privacy of what leaves the server, and
AI usage logging. The real providers and the chain are tested in test_ai_providers.py."""

from __future__ import annotations

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import default_settings
from app.catalog.price_index import sample_index
from app.core.config import Settings
from app.parsing.attempts import attempt_for
from app.parsing.chain import ChainParser
from app.parsing.llm import FakeParser
from app.parsing.models import AiUsage, ListParse
from app.parsing.rules import RulesParser, mask_phone_numbers, split_lines
from app.parsing.service import attempt_cost_kobo, parse_list, parser_from_settings, record_parse_usage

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
    assert mask_phone_numbers("or +234 803 123 4567, or 234-803-123-4567") == "or [number], or [number]"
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
    assert [a.outcome for a in outcome.attempts] == ["error"]  # the failed try is still recorded


async def test_no_llm_call_when_everything_resolves() -> None:
    llm = FakeParser()
    outcome = await parse_list("garri 1 paint\nugwu 1000", index=INDEX, settings=SETTINGS, llm=llm)
    assert llm.requests == []
    assert (outcome.resolved, outcome.llm_lines) == (2, 0)


def test_cost_from_settings() -> None:
    # Free tiers cost nothing; a priced provider (a later paid tier) is still costed per token.
    assert attempt_cost_kobo(attempt_for("groq", "m", "text", "ok", 10**6, 10**6), SETTINGS) == 0
    paid = SETTINGS.with_overrides(
        **{
            "ai.prices": {
                "groq": {"input_usd_per_mtok": "0.10", "output_usd_per_mtok": "0.50", "usd_per_minute": "0.06"}
            }
        }
    )
    # 1,500 in + 500 out = $0.0004 = ₦0.58 at ₦1,450/$
    assert attempt_cost_kobo(attempt_for("groq", "m", "text", "ok", 1_500, 500), paid) == 58
    # 30 s at $0.06/min = $0.03 = ₦43.50
    assert attempt_cost_kobo(attempt_for("groq", "w", "speech", "ok", audio_seconds=30.0), paid) == 4_350


async def test_usage_rows_and_list_stats_are_recorded(session: AsyncSession) -> None:
    llm = FakeParser(answers={"strange item": ("ugwu", None, None, 500)})
    outcome = await parse_list("garri 1 paint\nstrange item\nzzz", index=INDEX, settings=SETTINGS, llm=llm)
    failed = attempt_for("groq", "gpt", "text", "rate_limited")
    outcome.attempts = [failed, *outcome.attempts]
    record_parse_usage(session, outcome, SETTINGS, parse_key="abc")
    await session.commit()
    rows = (await session.execute(select(AiUsage).order_by(AiUsage.provider))).scalars().all()
    assert [(r.provider, r.purpose, r.task, r.outcome) for r in rows] == [
        ("fake", "text", "list_text", "ok"),
        ("groq", "text", "list_text", "rate_limited"),
    ]
    stats = (await session.execute(select(ListParse))).scalar_one()
    assert (stats.lines_total, stats.lines_rules, stats.lines_ai, stats.source) == (3, 1, 1, "text")


def test_provider_from_settings() -> None:
    assert parser_from_settings(Settings()) is None  # off unless switched on
    assert isinstance(parser_from_settings(Settings(parser_provider="fake")), FakeParser)
    assert parser_from_settings(Settings(parser_provider="chain")) is None  # no key: rules only
    chain = parser_from_settings(
        Settings(parser_provider="chain", groq_api_key="gsk", gemini_api_key="g", ai_text_chain="gemini,groq")
    )
    assert isinstance(chain, ChainParser)
    assert [p.provider for p in chain.text] == ["gemini", "groq"]  # the configured order
    assert [p.provider for p in chain.vision] == ["groq", "gemini"]  # cloudflare has no key: skipped


def test_item_requests_use_clean_names_for_unmatched_lines() -> None:
    unmatched = RULES.parse_line("stockfish head 2500").to_item_request()
    assert (unmatched["text"], unmatched["item_id"], unmatched["cap_kobo"]) == ("stockfish head", None, 250_000)
    matched = RULES.parse_line("garri 2 paint").to_item_request()
    assert matched["text"] == "garri 2 paint"  # the customer's own words, kept for the agent
