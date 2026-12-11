"""Admin AI usage (board `admin-ai-usage`): what the free AI providers did, so the founder sees
when free limits start to bite (founder, 10 Dec 2026).

Roles: owner, finance and ops view. Read only. Days are Africa/Lagos days; Cloudflare's
neuron allowance resets at 00:00 UTC, so its "used today" counts from then.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.models import AdminRole, AdminUser
from app.agents.wa_mode import PROOF_REVIEW
from app.auth.deps import SessionDep, SettingsDep, require_roles
from app.catalog.config_store import SettingsView, load_settings
from app.core.config import AI_PROVIDERS, Settings, ai_chain
from app.orders.models import Order, OrderStatus
from app.parsing.models import AiUsage, ListParse
from app.parsing.providers import LABELS, Kind, chain_value, provider_config

router = APIRouter(prefix="/v1/admin", tags=["admin-ai-usage"])

ViewDep = Annotated[AdminUser, Depends(require_roles(AdminRole.owner, AdminRole.finance, AdminRole.ops))]

LAGOS = ZoneInfo("Africa/Lagos")
Range = Literal["today", "7d", "30d"]
DAYS: dict[str, int] = {"today": 1, "7d": 7, "30d": 30}
KINDS: tuple[Kind, ...] = ("text", "vision", "speech")
USED_FOR: dict[str, str] = {
    "text": "Text: lists",
    "vision": "Vision: list photos, proof codes",
    "speech": "Voice notes",
}
KIND_WORD: dict[str, str] = {"text": "text", "vision": "vision", "speech": "voice"}
TASKS: tuple[tuple[str, str], ...] = (
    ("list_text", "List matching (typed)"),
    ("list_photo", "List photos"),
    ("voice", "Voice notes"),
    ("proof_code", "Proof codes (WhatsApp agents)"),
)
ERRORS = frozenset({"timeout", "error", "invalid"})
# The customer has gone ahead with these orders (anything past a quote).
NOT_PLACED = (OrderStatus.draft, OrderStatus.quoted, OrderStatus.expired)


class ProviderRow(BaseModel):
    provider: str
    label: str  # "Groq", "Groq Whisper", "Cloudflare Workers AI"
    used_for: str
    calls: int | None  # None when not set up
    rate_limited: int | None
    errors: int | None
    cost_kobo: int | None
    status: Literal["free_tier", "neurons", "not_set_up"]
    neurons_used: int | None = None  # Cloudflare, today (estimated from tokens and audio)
    neurons_daily: int | None = None


class PurposeRow(BaseModel):
    task: str
    label: str
    orders: int
    calls: int
    per_order: float | None
    without_ai: str | None  # "Rules matched 71% of lines", "1 sent to Photos to check"


class AiUsageOut(BaseModel):
    range: Range
    since: datetime
    orders: int
    cost_kobo: int
    cost_per_order_kobo: int
    target_kobo: int
    budget_kobo: int
    calls: int
    attempts: int
    rules_share_bp: int | None  # share of list lines the rules handled, in basis points
    fallbacks: int
    rate_limited: int
    rate_limited_bp: int
    providers: list[ProviderRow]
    purposes: list[PurposeRow]
    alerts: list[str]  # today: a provider hit its free limit, and who took over


@dataclass(frozen=True)
class Row:
    call_id: uuid.UUID
    attempt: int
    provider: str
    model: str
    purpose: str
    task: str
    outcome: str
    input_tokens: int
    output_tokens: int
    audio_seconds: float
    cost_kobo: int
    ref: str  # the order, conversation or web parse the call was for
    parse_key: str | None
    created_at: datetime


def _since(range_: Range, now: datetime) -> datetime:
    today = now.astimezone(LAGOS).replace(hour=0, minute=0, second=0, microsecond=0)
    return (today - timedelta(days=DAYS[range_] - 1)).astimezone(UTC)


async def _rows(session: AsyncSession, since: datetime) -> list[Row]:
    result = await session.execute(
        select(
            AiUsage.call_id, AiUsage.attempt, AiUsage.provider, AiUsage.model, AiUsage.purpose, AiUsage.task,
            AiUsage.outcome, AiUsage.input_tokens, AiUsage.output_tokens, AiUsage.audio_seconds, AiUsage.cost_kobo,
            AiUsage.order_id, AiUsage.conversation_id, AiUsage.parse_key, AiUsage.created_at,
        ).where(AiUsage.created_at >= since)
    )  # fmt: skip
    return [
        Row(
            call_id=r.call_id,
            attempt=r.attempt,
            provider=r.provider,
            model=r.model,
            purpose=r.purpose,
            task=r.task,
            outcome=r.outcome,
            input_tokens=r.input_tokens,
            output_tokens=r.output_tokens,
            audio_seconds=r.audio_seconds,
            cost_kobo=r.cost_kobo,
            ref=str(r.order_id or r.conversation_id or r.parse_key or r.call_id),
            parse_key=r.parse_key,
            created_at=r.created_at,
        )
        for r in result.all()
    ]


def neurons(rows: Sequence[Row], table: dict[str, object]) -> int:
    """Cloudflare neurons, estimated from tokens and audio minutes with `ai.cloudflare_neurons`."""
    models = table.get("models")
    rates = models if isinstance(models, dict) else {}
    total = 0.0
    for r in rows:
        rate = rates.get(r.model) or {}
        total += float(rate.get("input_per_mtok", 0)) * r.input_tokens / 1_000_000
        total += float(rate.get("output_per_mtok", 0)) * r.output_tokens / 1_000_000
        total += float(rate.get("per_audio_minute", 0)) * r.audio_seconds / 60
    return round(total)


def provider_rows(rows: Sequence[Row], settings: Settings, views: SettingsView, now: datetime) -> list[ProviderRow]:
    """The first provider of a chain gets a row per kind; backups get one row each."""
    chains = {kind: ai_chain(chain_value(settings, kind)) for kind in KINDS}
    neuron_table = views.get("ai.cloudflare_neurons")
    cf_today = now.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    out: list[ProviderRow] = []
    for name in AI_PROVIDERS:
        config = provider_config(settings, name)
        kinds_in = [k for k in KINDS if name in chains[k]]
        leads = [k for k in kinds_in if chains[k] and chains[k][0] == name]
        if config is None:
            used = "Optional backup" if name == "gemini" else "Backup for " + ", ".join(KIND_WORD[k] for k in kinds_in)
            out.append(
                ProviderRow(
                    provider=name,
                    label=LABELS[name],
                    used_for=used if kinds_in else "Not in a chain",
                    calls=None,
                    rate_limited=None,
                    errors=None,
                    cost_kobo=None,
                    status="not_set_up",
                )
            )
            continue
        groups: list[tuple[str, str, list[Kind]]] = [
            (LABELS[name] + (" Whisper" if k == "speech" else ""), USED_FOR[k], [k]) for k in leads
        ]
        backups = [k for k in kinds_in if k not in leads]
        if backups or not groups:
            words = ["text", "vision", "voice"] if len(backups) == len(KINDS) else [KIND_WORD[k] for k in backups]
            groups.append((LABELS[name], "Backup for " + (", ".join(words) or "nothing yet"), backups))
        for label, used_for, kinds in groups:
            mine = [r for r in rows if r.provider == name and r.purpose in kinds]
            row = ProviderRow(
                provider=name, label=label, used_for=used_for, calls=len(mine),
                rate_limited=sum(r.outcome == "rate_limited" for r in mine),
                errors=sum(r.outcome in ERRORS for r in mine), cost_kobo=sum(r.cost_kobo for r in mine),
                status="free_tier",
            )  # fmt: skip
            if name == "cloudflare" and isinstance(neuron_table, dict):
                today = [r for r in rows if r.provider == name and r.created_at >= cf_today]
                row.status = "neurons"
                row.neurons_used = neurons(today, neuron_table)
                row.neurons_daily = int(neuron_table.get("daily_free", 10_000))
            out.append(row)
    return out


async def line_totals(session: AsyncSession, since: datetime) -> tuple[int, int]:
    """(lines parsed, lines the rules handled) since `since`, from `list_parses`."""
    total, rules = (
        await session.execute(
            select(func.coalesce(func.sum(ListParse.lines_total), 0), func.coalesce(func.sum(ListParse.lines_rules), 0))
            .where(ListParse.created_at >= since)
        )
    ).one()  # fmt: skip
    return int(total), int(rules)


def purpose_rows(rows: Sequence[Row], lines: tuple[int, int]) -> list[PurposeRow]:
    out = []
    for task, label in TASKS:
        mine = [r for r in rows if r.task == task]
        orders = len({r.ref for r in mine})
        calls = len({r.call_id for r in mine})
        without: str | None = None
        if task == "list_text" and lines[0]:
            without = f"Rules matched {round(100 * lines[1] / lines[0])}% of lines"
        elif task == "proof_code":
            review = len({r.call_id for r in mine if r.parse_key == PROOF_REVIEW})
            without = f"{review} sent to Photos to check" if review else None
        out.append(
            PurposeRow(
                task=task,
                label=label,
                orders=orders,
                calls=calls,
                per_order=round(calls / orders, 1) if orders else None,
                without_ai=without,
            )
        )
    return out


def alerts(rows: Sequence[Row], now: datetime) -> list[str]:
    """Today only: each provider and kind that hit its free limit, and who took over."""
    start = _since("today", now)
    today = [r for r in rows if r.created_at >= start]
    by_call: dict[uuid.UUID, list[Row]] = defaultdict(list)
    for r in today:
        by_call[r.call_id].append(r)
    out = []
    for name in AI_PROVIDERS:
        for kind in KINDS:
            limited = [r for r in today if r.provider == name and r.purpose == kind and r.outcome == "rate_limited"]
            if not limited:
                continue
            calls = {r.call_id for r in limited}
            rescuers: Counter[str] = Counter()
            for call in calls:
                later = [r for r in by_call[call] if r.outcome == "ok" and r.provider != name]
                if later:
                    rescuers[LABELS.get(later[0].provider, later[0].provider)] += 1
            who = f"{LABELS[name]} {'Whisper' if kind == 'speech' else KIND_WORD[kind]}"
            times = "once" if len(limited) == 1 else f"{len(limited)} times"
            text = f"{who} hit its free limit {times} today."
            saved = sum(rescuers.values())
            helper = rescuers.most_common(1)[0][0] if rescuers else None
            if helper and saved == len(calls):
                text += f" {helper} took over each time and no order waited."
            elif helper:
                text += f" {helper} took over {saved} of {len(calls)} times; the rest went without AI."
            else:
                text += " No other provider could take over, so those went without AI."
            out.append(text + " If this happens every day, it's time to consider a paid tier.")
    return out


@router.get("/ai-usage", response_model=AiUsageOut)
async def ai_usage(_: ViewDep, session: SessionDep, settings: SettingsDep, range: Range = "today") -> AiUsageOut:
    now = datetime.now(UTC)
    since = _since(range, now)
    views = await load_settings(session)
    rows = await _rows(session, since)
    placed = await session.scalar(
        select(func.count()).where(Order.created_at >= since, Order.status.not_in(NOT_PLACED))
    )  # fmt: skip
    lines = await line_totals(session, since)
    orders = int(placed or 0)
    cost = sum(r.cost_kobo for r in rows)
    attempts = len(rows)
    limited = sum(r.outcome == "rate_limited" for r in rows)
    fallbacks = len({r.call_id for r in rows if r.outcome == "ok" and r.attempt > 1})
    return AiUsageOut(
        range=range,
        since=since,
        orders=orders,
        cost_kobo=cost,
        cost_per_order_kobo=round(cost / orders) if orders else 0,
        target_kobo=views.get_int("ai.order_target_kobo"),
        budget_kobo=views.get_int("ai.order_budget_kobo"),
        calls=len({r.call_id for r in rows}),
        attempts=attempts,
        rules_share_bp=round(10_000 * lines[1] / lines[0]) if lines[0] else None,
        fallbacks=fallbacks,
        rate_limited=limited,
        rate_limited_bp=round(10_000 * limited / attempts) if attempts else 0,
        providers=provider_rows(rows, settings, views, now),
        purposes=purpose_rows(rows, lines),
        alerts=alerts(rows, now),
    )
