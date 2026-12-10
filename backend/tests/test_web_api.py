"""The customer web API end to end: config, locations, leads, parsing, the draft cookie,
SMS code, checkout, the order page, find my order, and the read-only quote."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Iterator
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.catalog.price_index import get_index, invalidate_cache
from app.catalog.seed import run_seed
from app.core.config import Settings, get_settings
from app.customers.sms import FakeSms
from app.orders import router as orders_router
from tests.conftest import db_exec

PIN = {"lat": 5.0377, "lng": 7.9128, "landmark": "Near the church"}
PHONE = "0803 123 4567"


@pytest.fixture(autouse=True)
async def _seeded(session: AsyncSession) -> None:
    invalidate_cache()
    await run_seed(session, get_settings())
    await session.commit()


@pytest.fixture
def sms() -> Iterator[FakeSms]:
    fake = FakeSms()
    orders_router.use_sms(fake)
    yield fake
    orders_router.use_sms(None)


def _client_for(settings: Settings | None = None) -> httpx.AsyncClient:
    from app.main import create_app

    app = create_app()
    if settings is not None:
        app.dependency_overrides[get_settings] = lambda: settings
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver")


@pytest.fixture
async def web() -> AsyncIterator[httpx.AsyncClient]:
    async with _client_for() as c:
        yield c


async def _garri(session: AsyncSession) -> str:
    index = await get_index(session, await load_settings(session))
    return str(index.by_slug["garri-white"].id)


async def _details(session: AsyncSession, **overrides: Any) -> dict[str, Any]:
    return {
        "market": "itam",
        "delivery": PIN,
        "items": [
            {"text": "garri 2 paint", "item_id": await _garri(session), "quantity_milli": 2000},
            {"text": "ugwu", "cap_kobo": 100_000},
            {"text": "tomatoes", "cap_kobo": 200_000},
        ],
        "slot": "morning",
        **overrides,
    }


def _code(sms: FakeSms) -> str:
    match = re.search(r"\b(\d{6})\b", sms.sent[-1][1])
    assert match
    return match.group(1)


async def _quoted(web: httpx.AsyncClient, session: AsyncSession) -> dict[str, Any]:
    r = await web.post("/v1/orders", json={"run_type": "market", "details": await _details(session)})
    assert r.status_code == 201, r.text
    return r.json()


async def _checkout(web: httpx.AsyncClient, sms: FakeSms, version: str = "2026-12-draft") -> httpx.Response:
    sent = await web.post("/v1/otp", json={"phone": PHONE, "purpose": "checkout"})
    assert sent.status_code == 200, sent.text
    body = {"name": "Ima Udo", "phone": PHONE, "code": _code(sms), "consent_version": version, "vehicle": "bicycle"}
    return await web.post("/v1/orders/current/checkout", json=body)


# ---- config, locations, leads ----


async def test_public_config(web: httpx.AsyncClient) -> None:
    body = (await web.get("/v1/public/config")).json()
    types = {t["key"]: t for t in body["run_types"]}
    assert types["market"]["available"]
    assert {f["kind"] for f in types["market"]["form"]["fields"]} == {"location", "slot", "item_list"}
    assert (types["courier"]["available"], types["errands"]["available"]) == (False, False)
    assert "markets" not in body  # customers never see markets (Phase 2.1)
    assert [s["key"] for s in body["slots"] if not s["key"].startswith(("now", "today-"))] == [
        "morning",
        "afternoon",
        "evening",
    ]
    assert (body["same_day_enabled"], body["voice_enabled"], body["min_basket_kobo"]) == (True, False, 500_000)
    assert body["now_hours"] == {"open": "07:00", "close": "17:00"}
    # "As soon as possible" leads while ordering for now is open; after `now_hours` close the
    # first slot is a later-today one until the next-day cut-off, then a next-day one.
    first = body["slots"][0]["kind"]
    assert first == "now" if body["now_available"] else first in ("today", "scheduled")
    assert body["features"] == {
        "order_live_purchases": False,
        "order_chat": True,
        "order_live_map": False,
        "order_live_gps": False,
        "order_real_agents": False,
        "order_agent_approvals": False,
    }
    assert (body["note_voice_max_seconds"], body["tracking_poll_seconds"], body["rematch_distance_m"]) == (60, 10, 1000)
    assert body["cities"] == [{"slug": "uyo", "name": "Uyo", "state": "Akwa Ibom", "status": "live"}]  # 4B Part A


async def test_locations(web: httpx.AsyncClient) -> None:
    inside = (await web.post("/v1/locations/resolve", json={"lat": PIN["lat"], "lng": PIN["lng"]})).json()
    assert inside == {"in_zone": True, "place": None}  # no places imported here; never a market
    outside = (await web.post("/v1/locations/resolve", json={"lat": 6.45, "lng": 3.39})).json()
    assert outside == {"in_zone": False, "place": None}


async def test_leads(web: httpx.AsyncClient) -> None:
    no_consent = await web.post("/v1/leads", json={"lat": 6.45, "lng": 3.39, "phone": PHONE})
    assert no_consent.status_code == 422
    ok = await web.post(
        "/v1/leads", json={"lat": 6.45, "lng": 3.39, "phone": PHONE, "consent": True, "landmark": "Ikeja"}
    )
    assert ok.status_code == 201
    assert db_exec("SELECT phone_e164, source, reason FROM leads") == [("+2348031234567", "web", "out_of_zone")]
    no_agent = await web.post(
        "/v1/leads", json={"lat": 5.03, "lng": 7.92, "phone": PHONE, "consent": True, "reason": "no_agent"}
    )
    assert no_agent.status_code == 201
    assert db_exec("SELECT reason FROM leads ORDER BY created_at")[-1] == ("no_agent",)


# ---- parsing ----


async def test_parse_text_with_rules_only(web: httpx.AsyncClient) -> None:
    # Prices near the spot; Itam has one sample price (< 3), so the Uyo-wide median is used.
    r = await web.post(
        "/v1/parse/text", json={"text": "garri 2 paint\nugwu 1000\nstockfish head", "lat": 5.045, "lng": 7.901}
    )
    body = r.json()
    assert (body["status"], body["token"]) == ("done", None)
    garri, ugwu, stockfish = body["rows"]
    assert (garri["slug"], garri["quantity_milli"], garri["unit_price_kobo"], garri["est_kobo"]) == (
        "garri-white",
        2000,
        300_000,
        660_000,
    )
    assert (ugwu["cap_kobo"], ugwu["est_kobo"]) == (100_000, None)
    assert (stockfish["matched"], stockfish["name"]) == (False, "stockfish head")


async def test_parse_text_with_the_llm_job(session: AsyncSession) -> None:
    from app.parsing import router as parsing_router

    settings = get_settings().model_copy(update={"parser_provider": "fake"})
    async with _client_for(settings) as web:
        r = await web.post("/v1/parse/text", json={"text": "garri 2 paint\nsomething odd"})
        body = r.json()
        assert body["status"] == "pending"
        assert body["token"]
        assert (await web.get(f"/v1/parse/jobs/{body['token']}")).json()["status"] == "pending"
        (job_id,) = db_exec("SELECT args->>'job_id' FROM procrastinate_jobs WHERE task_name = 'parse.text'")[0]
        import uuid

        await parsing_router.run_text_job(session, uuid.UUID(str(job_id)), settings)
        done = (await web.get(f"/v1/parse/jobs/{body['token']}")).json()
        assert done["status"] == "done"
        assert [row["matched"] for row in done["rows"]] == [True, False]
        assert (await web.get("/v1/parse/jobs/nope")).status_code == 404


async def test_parse_voice(web: httpx.AsyncClient) -> None:
    from tests.parsing.test_speech import ogg

    off = await web.post("/v1/parse/voice", content=ogg(5), headers={"Content-Type": "audio/ogg"})
    assert off.status_code == 503
    settings = get_settings().model_copy(update={"speech_provider": "fake"})
    async with _client_for(settings) as voice_web:
        ok = await voice_web.post("/v1/parse/voice", content=ogg(5), headers={"Content-Type": "audio/ogg"})
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["transcript"] == "two paint garri, ugwu one thousand"
        assert [(r["slug"], r["quantity_milli"], r["cap_kobo"]) for r in body["rows"]] == [
            ("garri-white", 2000, None),
            ("ugwu", None, 100_000),
        ]
        too_long = await voice_web.post("/v1/parse/voice", content=ogg(130), headers={"Content-Type": "audio/ogg"})
        assert (too_long.status_code, too_long.json()["reason"]) == (422, "too_long")
        junk = await voice_web.post("/v1/parse/voice", content=b"not audio", headers={"Content-Type": "audio/ogg"})
        assert junk.status_code == 422


# ---- the order flow ----


async def test_web_order_flow_to_awaiting_payment(web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms) -> None:
    quoted = await _quoted(web, session)
    assert quoted["status"] == "quoted"
    assert web.cookies.get("runns_draft")
    assert quoted["quote_token"]
    assert [o["vehicle"] for o in quoted["quote"]["options"]] == ["bicycle", "walker", "motorbike"]
    assert "costs" not in quoted["quote"]["options"][0]  # internal cost lines never leave the server
    assert (await web.get("/v1/orders/current")).json()["code"] == quoted["code"]

    chosen = await web.patch("/v1/orders/current", json={"vehicle": "bicycle"})
    assert chosen.status_code == 200
    match = (await web.get("/v1/orders/current/agents")).json()
    assert match["best_match"] is not None
    assert match["count"] == 4
    assert match["eta_minutes"] > 0
    assert all(a["is_sample"] for a in match["agents"])
    assert all("phone" not in a and "market" not in a for a in match["agents"])
    # Picking an agent doesn't re-quote: the fee never depends on the agent (4B §3.17).
    picked = await web.patch("/v1/orders/current", json={"agent": match["agents"][1]["ref"]})
    assert picked.status_code == 200
    assert picked.json()["agent_preference"] == {"kind": "agent", "ref": match["agents"][1]["ref"]}
    assert picked.json()["quote"]["version"] == chosen.json()["quote"]["version"]
    assert picked.json()["eta_minutes"] is not None
    bicycle = next(o for o in picked.json()["quote"]["options"] if o["vehicle"] == "bicycle")
    assert picked.json()["total_kobo"] == bicycle["total_kobo"]

    assert picked.json()["quote_token"] is None  # no new quote, so no new link
    page = await web.get(f"/v1/quotes/{quoted['quote_token']}")
    assert page.json()["code"] == quoted["code"]

    done = await _checkout(web, sms)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body["status"] == "awaiting_payment"
    token = body["token"]
    assert web.cookies.get("runns_orders") == token
    assert web.cookies.get("runns_draft") is None
    assert db_exec("SELECT name, consent_version FROM customers") == [("Ima Udo", "2026-12-draft")]

    view = (await web.get(f"/v1/orders/by-token/{token}")).json()
    assert (view["status"], view["total_kobo"]) == ("awaiting_payment", bicycle["total_kobo"])
    pay = (await web.post(f"/v1/orders/by-token/{token}/pay")).json()
    assert pay == {
        "status": "not_live",
        "message": "Payment is not live yet. We'll message you when it is.",
        "url": None,
        "reference": None,
        "access_code": None,
        "amount_kobo": None,
        "public_key": None,
    }
    cancelled = (await web.post(f"/v1/orders/by-token/{token}/cancel")).json()
    assert cancelled["status"] == "cancelled"
    again = await web.post(f"/v1/orders/by-token/{token}/cancel")
    assert (again.status_code, again.json()["status"], again.json()["order_status"]) == (409, 409, "cancelled")
    assert (await web.get("/v1/orders/by-token/not-a-token")).status_code == 404


async def test_checkout_refusals(web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms) -> None:
    await _quoted(web, session)
    outdated = await _checkout(web, sms, version="2025-old")
    assert (outdated.status_code, outdated.json()["code"]) == (422, "consent_outdated")
    await web.post("/v1/otp", json={"phone": PHONE, "purpose": "checkout"})  # resend too soon
    wrong = await web.post(
        "/v1/orders/current/checkout",
        json={"name": "Ima", "phone": PHONE, "code": "000000", "consent_version": "2026-12-draft"},
    )
    assert wrong.status_code == 422
    assert wrong.json()["code"] in ("wrong_code", "no_code")
    assert db_exec("SELECT status::text FROM orders") == [("quoted",)]


async def test_expired_quote_at_checkout_returns_the_refreshed_quote(
    web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms
) -> None:
    await _quoted(web, session)
    await session.execute(text("UPDATE order_quotes SET expires_at = now() - interval '1 minute'"))
    await session.commit()
    r = await _checkout(web, sms)
    assert r.status_code == 409
    body = r.json()
    assert body["code"] == "quote_refreshed"
    assert body["order"]["quote"]["version"] == 2
    assert db_exec("SELECT status::text FROM orders") == [("quoted",)]


async def test_an_expired_draft_is_no_order_in_progress_so_a_new_one_starts(
    web: httpx.AsyncClient, session: AsyncSession
) -> None:
    old = await _quoted(web, session)
    await session.execute(text("UPDATE orders SET status = 'expired'"))  # the quote timer ran
    await session.commit()
    gone = await web.get("/v1/orders/current")
    assert (gone.status_code, gone.json()["code"]) == (404, "no_draft")
    assert (await web.patch("/v1/orders/current", json={"vehicle": "bicycle"})).status_code == 404
    new = await _quoted(web, session)  # what the location screen does on a 404
    assert new["code"] != old["code"]
    assert (await web.patch("/v1/orders/current", json={"vehicle": "bicycle"})).status_code == 200


async def test_start_a_new_order_discards_the_one_in_progress(web: httpx.AsyncClient, session: AsyncSession) -> None:
    old = await _quoted(web, session)
    assert (await web.delete("/v1/orders/current")).status_code == 204
    assert db_exec("SELECT code, status::text FROM orders") == [(old["code"], "cancelled")]
    assert not web.cookies.get("runns_draft")
    assert (await web.get("/v1/orders/current")).status_code == 404
    assert (await web.delete("/v1/orders/current")).status_code == 204  # nothing in progress: still fine
    new = await _quoted(web, session)
    assert new["code"] != old["code"]
    assert (await web.get("/v1/orders/current")).json()["code"] == new["code"]


async def test_order_refusals(web: httpx.AsyncClient, session: AsyncSession) -> None:
    outside = await web.post(
        "/v1/orders",
        json={"details": await _details(session, delivery={"lat": 6.45, "lng": 3.39, "landmark": "Lagos Island"})},
    )
    assert (outside.status_code, outside.json()["code"]) == (422, "outside_zone")
    bad = await web.post("/v1/orders", json={"details": {"market": "itam"}})
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_details")
    assert (await web.get("/v1/orders/current")).status_code == 404
    assert (await web.patch("/v1/orders/current", json={"vehicle": "bicycle"})).status_code == 404


async def test_quotes_are_limited_per_ip(web: httpx.AsyncClient, session: AsyncSession) -> None:
    await session.execute(text("UPDATE settings SET value = '2' WHERE key = 'public.max_quotes_per_ip_hour'"))
    await session.commit()
    codes = [(await web.post("/v1/orders", json={"details": await _details(session)})).status_code for _ in range(3)]
    assert codes == [201, 201, 429]


async def test_find_my_order(web: httpx.AsyncClient, session: AsyncSession, sms: FakeSms) -> None:
    await _quoted(web, session)
    token = (await _checkout(web, sms)).json()["token"]
    await web.post("/v1/otp", json={"phone": "08039999999", "purpose": "find_order"})
    nobody = await web.post("/v1/orders/find", json={"phone": "08039999999", "code": _code(sms)})
    assert nobody.json() == {"orders": []}  # the same answer as a phone with no recent orders
    # Expired orders are listed too (Your orders is history, not only open orders).
    db_exec("UPDATE orders SET status = 'expired'")
    texts_before = len(sms.sent)

    async with _client_for() as other_device:
        await other_device.post("/v1/otp", json={"phone": PHONE, "purpose": "find_order"})
        found = await other_device.post("/v1/orders/find", json={"phone": PHONE, "code": _code(sms)})
    assert len(sms.sent) == texts_before + 1  # the code only: the list is shown in the app
    (order,) = found.json()["orders"]
    assert (order["status"], order["label"]) == ("expired", "Expired")
    assert order["total_kobo"]
    assert order["items"]
    assert {"text", "name", "item_id", "unit", "cap_kobo", "quantity_milli"} <= order["items"][0].keys()
    assert "market" not in str(order).lower()
    assert order["token"] != token  # a fresh link
    assert (await web.get(f"/v1/orders/by-token/{order['token']}")).json()["status"] == "expired"

    # Older than orders.history_days: not listed.
    db_exec("UPDATE orders SET created_at = now() - interval '91 days'")
    await web.post("/v1/otp", json={"phone": PHONE, "purpose": "find_order"})
    old = await web.post("/v1/orders/find", json={"phone": PHONE, "code": _code(sms)})
    assert old.json() == {"orders": []}
