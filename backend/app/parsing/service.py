"""Parse a customer's list: rules first, then the AI chain for unresolved lines only, then
"not priced" for whatever is left. Records every model attempt in `ai_usage` and every list
in `list_parses` (how many lines the rules handled), for the admin AI usage page.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from decimal import ROUND_HALF_UP, Decimal

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView
from app.catalog.price_index import PriceIndex
from app.core.config import Settings
from app.parsing.attempts import AiAttempt, Task
from app.parsing.llm import FakeParser, LlmUnavailable, ParserProvider, build_request
from app.parsing.models import AiUsage, ListParse
from app.parsing.rules import ParsedRow, RulesParser

log = structlog.get_logger(__name__)


@dataclass
class ParseOutcome:
    rows: list[ParsedRow]
    attempts: list[AiAttempt] = field(default_factory=list)
    llm_lines: int = 0  # lines sent to the AI chain
    llm_failed: bool = False

    @property
    def resolved(self) -> int:
        return sum(r.resolved for r in self.rows)

    @property
    def unpriced(self) -> list[ParsedRow]:
        return [r for r in self.rows if not r.resolved and r.cap_kobo is None]


def parser_from_settings(settings: Settings) -> ParserProvider | None:
    """None when PARSER_PROVIDER=off, or when no provider has its key: rules alone."""
    if settings.parser_provider == "off":
        return None
    if settings.parser_provider == "chain":
        from app.parsing.chain import ChainParser
        from app.parsing.openai_compat import OpenAICompatParser
        from app.parsing.providers import chain_configs

        text = [OpenAICompatParser(c, settings.ai_timeout_seconds) for c in chain_configs(settings, "text")]
        vision = [OpenAICompatParser(c, settings.ai_timeout_seconds) for c in chain_configs(settings, "vision")]
        if not text and not vision:
            return None
        return ChainParser(text, vision)
    return FakeParser()


async def parse_list(
    text: str,
    *,
    index: PriceIndex,
    settings: SettingsView,
    llm: ParserProvider | None,
    redact: Sequence[str] = (),
    city: str | None = None,
) -> ParseOutcome:
    """`city`: whose market units apply (the delivery spot's market's city); the default city
    when no market is known yet."""
    city = city or settings.get_str("catalog.default_city")
    rules = RulesParser(index, float(settings.get_int("parser.match_threshold")), city)
    rows = rules.parse(text)
    pending = [i for i, r in enumerate(rows) if not r.resolved and r.reason is None]
    outcome = ParseOutcome(rows=rows)
    if not pending or llm is None:
        return outcome

    request = build_request([rows[i].line for i in pending], index, redact, city)
    outcome.llm_lines = len(pending)
    try:
        result = await llm.map_lines(request)
    except LlmUnavailable as exc:
        log.warning("parser_llm_unavailable", reason=str(exc), lines=len(pending))
        outcome.attempts.extend(exc.attempts)
        outcome.llm_failed = True
        return outcome
    outcome.attempts.extend(result.attempts)
    for answer in result.answer.lines:
        if not 0 <= answer.index < len(pending) or answer.slug is None:
            continue
        item = index.by_slug.get(answer.slug)
        if item is None:
            log.warning("parser_llm_unknown_slug", slug=answer.slug[:64])
            continue
        at = pending[answer.index]
        row = rows[at]
        cap = answer.spend_naira * 100 if answer.spend_naira and answer.spend_naira > 0 else row.cap_kobo
        quantity = round(answer.quantity * 1000) if answer.quantity and answer.quantity > 0 else row.quantity_milli
        written = row.unit or answer.unit
        unit = item.unit(city, written)
        if unit is None and not cap:
            # Recognised, but not sold in that unit here: keep what they asked for, ask for a spend.
            rows[at] = replace(
                row, name=item.name, quantity_milli=quantity, unit=written, source="llm", reason="unit_mismatch"
            )
            continue
        rows[at] = replace(
            row,
            name=item.name,
            item_id=item.id,
            cap_kobo=cap,
            quantity_milli=None if cap else (quantity or 1_000),
            unit=unit.name if unit else written,
            source="llm",
        )
    return outcome


def attempt_cost_kobo(attempt: AiAttempt, settings: SettingsView) -> int:
    """From `ai.prices` (all 0 on the free tiers): tokens and audio minutes, in kobo."""
    prices = settings.get("ai.prices").get(attempt.provider, {})
    usd = (
        Decimal(str(prices.get("input_usd_per_mtok", "0"))) * attempt.input_tokens
        + Decimal(str(prices.get("output_usd_per_mtok", "0"))) * attempt.output_tokens
    ) / Decimal(1_000_000) + Decimal(str(prices.get("usd_per_minute", "0"))) * Decimal(str(attempt.audio_seconds)) / 60
    kobo = usd * Decimal(settings.get_int("fx.ngn_per_usd")) * 100
    return int(kobo.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def record_attempts(
    session: AsyncSession,
    attempts: Sequence[AiAttempt],
    settings: SettingsView,
    *,
    task: Task,
    order_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    parse_key: str | None = None,
) -> int:
    """One `ai_usage` row per attempt, in the caller's transaction; returns the cost in kobo."""
    from app.parsing.chain import set_cooldown_seconds

    set_cooldown_seconds(settings.get_int("ai.cooldown_seconds"))
    total = 0
    for attempt in attempts:
        cost = attempt_cost_kobo(attempt, settings)
        total += cost
        session.add(
            AiUsage(
                order_id=order_id,
                conversation_id=conversation_id,
                parse_key=parse_key,
                call_id=attempt.call_id,
                attempt=attempt.attempt,
                provider=attempt.provider,
                model=attempt.model[:64],
                purpose=attempt.purpose,
                task=task,
                outcome=attempt.outcome,
                input_tokens=attempt.input_tokens,
                output_tokens=attempt.output_tokens,
                audio_seconds=attempt.audio_seconds,
                latency_ms=attempt.latency_ms,
                cost_kobo=cost,
            )
        )
    return total


def record_list_parse(
    session: AsyncSession,
    rows: Sequence[ParsedRow],
    *,
    source: str,
    order_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    parse_key: str | None = None,
) -> None:
    """`source`: text | voice | photo (how the list arrived)."""
    session.add(
        ListParse(
            order_id=order_id,
            conversation_id=conversation_id,
            parse_key=parse_key,
            source=source,
            lines_total=len(rows),
            lines_rules=sum(1 for r in rows if r.resolved and r.source == "rules"),
            lines_ai=sum(1 for r in rows if r.resolved and r.source == "llm"),
        )
    )


def record_parse_usage(
    session: AsyncSession,
    outcome: ParseOutcome,
    settings: SettingsView,
    *,
    source: str = "text",
    order_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    parse_key: str | None = None,
) -> int:
    """The list's model attempts in `ai_usage`, and one `list_parses` row (lines handled by
    rules, by a model, or left over). Returns the AI cost in kobo."""
    record_list_parse(
        session, outcome.rows, source=source, order_id=order_id, conversation_id=conversation_id, parse_key=parse_key
    )
    return record_attempts(
        session,
        outcome.attempts,
        settings,
        task="list_text",
        order_id=order_id,
        conversation_id=conversation_id,
        parse_key=parse_key,
    )
