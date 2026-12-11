"""Admin AI usage (board admin-ai-usage): calls per provider, rate limits, fallbacks, the rules'
share of lines, and the free-limit banner (founder, 10 Dec 2026)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.admin.ai_usage_router import Row, alerts, provider_rows
from app.admin.models import AdminRole
from app.agents.wa_mode import PROOF_OK, PROOF_REVIEW
from app.catalog.config_store import default_settings
from app.core.config import Settings
from app.parsing.models import AiUsage, ListParse
from tests.factories import make_admin, sign_in

NOW = datetime(2026, 12, 11, 10, 0, tzinfo=UTC)


def _row(provider: str, purpose: str, outcome: str, call: uuid.UUID, attempt: int = 1, **extra: object) -> Row:
    values: dict[str, object] = {
        "call_id": call, "attempt": attempt, "provider": provider, "model": "m", "purpose": purpose,
        "task": "list_text", "outcome": outcome, "input_tokens": 0, "output_tokens": 0, "audio_seconds": 0.0,
        "cost_kobo": 0, "ref": str(call), "parse_key": None, "created_at": NOW,
    }  # fmt: skip
    values.update(extra)
    return Row(**values)  # type: ignore[arg-type]


def test_banner_says_who_took_over_each_time() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    rows = [
        _row("groq", "text", "rate_limited", a),
        _row("cloudflare", "text", "ok", a, 2),
        _row("groq", "text", "rate_limited", b),
        _row("cloudflare", "text", "ok", b, 2),
        _row("groq", "text", "rate_limited", uuid.uuid4(), created_at=NOW - timedelta(days=1)),  # not today
    ]
    assert alerts(rows, NOW) == [
        "Groq text hit its free limit 2 times today. Cloudflare Workers AI took over each time and no order waited. "
        "If this happens every day, it's time to consider a paid tier."
    ]


def test_banner_when_nobody_could_take_over() -> None:
    a, b = uuid.uuid4(), uuid.uuid4()
    rows = [
        _row("groq", "speech", "rate_limited", a),
        _row("cloudflare", "speech", "ok", a, 2),
        _row("groq", "speech", "rate_limited", b),
    ]
    (text,) = alerts(rows, NOW)
    assert text.startswith(
        "Groq Whisper hit its free limit 2 times today. Cloudflare Workers AI took over 1 of 2 times"
    )
    assert alerts([_row("groq", "text", "ok", a)], NOW) == []


def test_provider_rows_split_the_lead_provider_and_show_status() -> None:
    settings = Settings(groq_api_key="k", cloudflare_account_id="acct", cloudflare_ai_token="t")
    views = default_settings()
    call = uuid.uuid4()
    rows = [
        _row("groq", "text", "rate_limited", call),
        _row("cloudflare", "text", "ok", call, 2, model="@cf/meta/llama-3.3-70b-instruct-fp8-fast",
             input_tokens=100_000, output_tokens=10_000),
        _row("groq", "speech", "error", uuid.uuid4()),
    ]  # fmt: skip
    out = {(r.label, r.used_for): r for r in provider_rows(rows, settings, views, NOW)}
    assert list(out) == [
        ("Groq", "Text: lists"),
        ("Groq", "Vision: list photos, proof codes"),
        ("Groq Whisper", "Voice notes"),
        ("Cloudflare Workers AI", "Backup for text, vision, voice"),
        ("Gemini", "Optional backup"),
    ]
    assert (out[("Groq", "Text: lists")].calls, out[("Groq", "Text: lists")].rate_limited) == (1, 1)
    assert out[("Groq Whisper", "Voice notes")].errors == 1
    cloudflare = out[("Cloudflare Workers AI", "Backup for text, vision, voice")]
    # 100k in x 26,668/M + 10k out x 204,805/M = 2,667 + 2,048
    assert (cloudflare.status, cloudflare.neurons_used, cloudflare.neurons_daily) == ("neurons", 4_715, 10_000)
    gemini = out[("Gemini", "Optional backup")]
    assert (gemini.status, gemini.calls) == ("not_set_up", None)


async def test_ai_usage_page(client: httpx.AsyncClient, session: AsyncSession) -> None:
    now = datetime.now(UTC)
    fell_back, plain, proof, proof_bad = (uuid.uuid4() for _ in range(4))
    session.add_all(
        [
            AiUsage(call_id=fell_back, attempt=1, provider="groq", model="g", purpose="text", task="list_text",
                    outcome="rate_limited", parse_key="job-1"),
            AiUsage(call_id=fell_back, attempt=2, provider="cloudflare", model="c", purpose="text", task="list_text",
                    outcome="ok", parse_key="job-1"),
            AiUsage(call_id=plain, provider="groq", model="g", purpose="text", task="list_text", parse_key="job-2"),
            AiUsage(call_id=proof, provider="groq", model="v", purpose="vision", task="proof_code", parse_key=PROOF_OK),
            AiUsage(call_id=proof_bad, provider="groq", model="v", purpose="vision", task="proof_code",
                    parse_key=PROOF_REVIEW),
            AiUsage(call_id=uuid.uuid4(), provider="groq", model="g", purpose="text", task="list_text",
                    created_at=now - timedelta(days=40)),  # outside 30 days
            ListParse(source="text", lines_total=10, lines_rules=7, lines_ai=2),
            ListParse(source="voice", lines_total=4, lines_rules=3, lines_ai=1),
        ]
    )  # fmt: skip
    await session.commit()
    _, secret = await make_admin(session, "fin@example.com", AdminRole.finance)
    finance = await sign_in(client, "fin@example.com", secret)

    r = await client.get("/v1/admin/ai-usage", params={"range": "30d"}, headers=finance.headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["calls"], body["attempts"], body["fallbacks"], body["rate_limited"]) == (4, 5, 1, 1)
    assert body["rate_limited_bp"] == 2_000
    assert body["rules_share_bp"] == 7_143  # 10 of 14 lines
    assert (body["target_kobo"], body["budget_kobo"], body["cost_per_order_kobo"]) == (1_500, 2_500, 0)
    purposes = {p["task"]: p for p in body["purposes"]}
    assert list(purposes) == ["list_text", "list_photo", "voice", "proof_code"]  # no photo checks yet
    assert (purposes["list_text"]["calls"], purposes["list_text"]["orders"]) == (2, 2)
    assert purposes["list_text"]["without_ai"] == "Rules matched 71% of lines"
    assert purposes["proof_code"]["without_ai"] == "1 sent to Photos to check"
    assert purposes["voice"]["per_order"] is None
    assert {p["status"] for p in body["providers"]} == {"not_set_up"}  # no keys in tests
    assert body["alerts"][0].startswith("Groq text hit its free limit once today. Cloudflare Workers AI took over")

    _, secret = await make_admin(session, "help@example.com", AdminRole.support)
    support = await sign_in(client, "help@example.com", secret)
    assert (await client.get("/v1/admin/ai-usage", headers=support.headers)).status_code == 403
