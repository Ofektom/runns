"""Parse a customer's list: rules first, then the LLM for unresolved lines only, then
"not priced" for whatever is left. Logs AI cost per order in `ai_usage`.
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
from app.parsing.llm import AnthropicParser, FakeParser, LlmUnavailable, LlmUsage, ParserProvider, build_request
from app.parsing.models import AiUsage
from app.parsing.rules import ParsedRow, RulesParser

log = structlog.get_logger(__name__)


@dataclass
class ParseOutcome:
    rows: list[ParsedRow]
    usage: list[LlmUsage] = field(default_factory=list)
    llm_lines: int = 0  # lines sent to the LLM
    llm_failed: bool = False

    @property
    def resolved(self) -> int:
        return sum(r.resolved for r in self.rows)

    @property
    def unpriced(self) -> list[ParsedRow]:
        return [r for r in self.rows if not r.resolved and r.cap_kobo is None]


def parser_from_settings(settings: Settings) -> ParserProvider | None:
    """None when PARSER_PROVIDER=off: lists are parsed by the rules alone."""
    if settings.parser_provider == "off":
        return None
    if settings.parser_provider == "anthropic":
        if settings.anthropic_api_key is None:
            raise RuntimeError("ANTHROPIC_API_KEY is not set")
        return AnthropicParser(
            settings.anthropic_api_key.get_secret_value(), settings.parser_model, settings.parser_timeout_seconds
        )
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
        outcome.llm_failed = True
        return outcome
    if result.usage:
        outcome.usage.append(result.usage)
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


def usage_cost_kobo(usage: LlmUsage, settings: SettingsView) -> int:
    prices = settings.get("ai.prices").get(usage.provider, {})
    usd = (
        Decimal(str(prices.get("input_usd_per_mtok", "0"))) * usage.input_tokens
        + Decimal(str(prices.get("output_usd_per_mtok", "0"))) * usage.output_tokens
    ) / Decimal(1_000_000)
    kobo = usd * Decimal(settings.get_int("fx.ngn_per_usd")) * 100
    return int(kobo.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def speech_cost_kobo(provider: str, seconds: float, settings: SettingsView) -> int:
    prices = settings.get("ai.prices").get(provider, {})
    usd = Decimal(str(prices.get("usd_per_minute", "0"))) * Decimal(str(seconds)) / 60
    kobo = usd * Decimal(settings.get_int("fx.ngn_per_usd")) * 100
    return int(kobo.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def record_parse_usage(
    session: AsyncSession,
    outcome: ParseOutcome,
    settings: SettingsView,
    *,
    order_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    parse_key: str | None = None,
) -> int:
    """Add `ai_usage` rows for this parse to the caller's transaction; returns the cost in kobo."""
    total = 0
    for usage in outcome.usage:
        cost = usage_cost_kobo(usage, settings)
        total += cost
        session.add(
            AiUsage(
                order_id=order_id,
                conversation_id=conversation_id,
                parse_key=parse_key,
                provider=usage.provider,
                model=usage.model,
                purpose="parse",
                input_tokens=usage.input_tokens,
                output_tokens=usage.output_tokens,
                cost_kobo=cost,
            )
        )
    return total


def record_speech_usage(
    session: AsyncSession,
    provider: str,
    seconds: float,
    settings: SettingsView,
    *,
    order_id: uuid.UUID | None = None,
    conversation_id: uuid.UUID | None = None,
    parse_key: str | None = None,
) -> int:
    cost = speech_cost_kobo(provider, seconds, settings)
    session.add(
        AiUsage(
            order_id=order_id,
            conversation_id=conversation_id,
            parse_key=parse_key,
            provider=provider,
            model="nova-3" if provider == "deepgram" else provider,
            purpose="speech",
            audio_seconds=seconds,
            cost_kobo=cost,
        )
    )
    return cost


def record_vision_usage(session: AsyncSession, usage: LlmUsage, settings: SettingsView, *, parse_key: str) -> int:
    """One `ai_usage` row (purpose "vision") per list photo or file read; cost in kobo."""
    cost = usage_cost_kobo(usage, settings)
    session.add(
        AiUsage(
            parse_key=parse_key,
            provider=usage.provider,
            model=usage.model,
            purpose="vision",
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cost_kobo=cost,
        )
    )
    return cost
