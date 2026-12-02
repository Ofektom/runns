"""Customers, phone numbers, rate limits, SMS (Termii and the fake) and one-time codes."""

from __future__ import annotations

import io
import json
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import default_settings
from app.core.config import Settings
from app.core.logging import configure_logging, mask_phones
from app.customers import rate_limit
from app.customers.models import Customer, Lead, OtpChallenge
from app.customers.otp import OtpError, OtpService, code_hmac, otp_key
from app.customers.phones import InvalidPhone, to_e164
from app.customers.service import add_lead, record_consent, upsert_customer
from app.customers.sms import (
    OTP_TEXT,
    SMS_MAX_CHARS,
    FakeSms,
    SmsOtpProvider,
    SmsSendError,
    TermiiSms,
    sms_from_settings,
)
from tests.conftest import db_exec

SETTINGS = default_settings()
KEY = b"k" * 40
NOW = datetime(2026, 12, 2, 10, 0, tzinfo=UTC)
PHONE = "0803 123 4567"
E164 = "+2348031234567"


# ---- phones and logs ----


@pytest.mark.parametrize("raw", ["08031234567", "0803 123 4567", "+234 803 123 4567", "2348031234567", "0703-123-4567"])
def test_nigerian_mobiles_become_e164(raw: str) -> None:
    assert to_e164(raw).startswith("+234")
    assert len(to_e164(raw)) == 14


@pytest.mark.parametrize("raw", ["", "hello", "+447911123456", "+12025550123", "0803123", "01 234 5678"])
def test_other_numbers_are_refused(raw: str) -> None:
    with pytest.raises(InvalidPhone):
        to_e164(raw)


def test_phone_numbers_are_masked_in_every_log_line() -> None:
    assert mask_phones("from +2348031234567 and 08031234567, ref 3100") == (
        "from **********4567 and *******4567, ref 3100"
    )
    import structlog

    from app.core.config import get_settings

    out = io.StringIO()
    configure_logging("INFO", json=True, stream=out)
    try:
        structlog.get_logger("t").info("inbound", text="call me on 08031234567", phone=E164)
    finally:
        configure_logging(get_settings().log_level, json=True)
    line = json.loads(out.getvalue().strip().splitlines()[-1])
    assert "4567" in line["text"]
    assert "0803123" not in out.getvalue()
    assert "+234803" not in out.getvalue()


# ---- rate limits ----


async def test_rate_limit_counts_per_fixed_window(session: AsyncSession) -> None:
    bucket = rate_limit.bucket_key("test", E164)
    assert E164 not in bucket
    results = [await rate_limit.hit(session, bucket, limit=2, window_seconds=60, now=NOW) for _ in range(3)]
    assert [r.allowed for r in results] == [True, True, False]
    assert results[-1].retry_after_seconds == 61
    later = await rate_limit.hit(session, bucket, limit=2, window_seconds=60, now=NOW + timedelta(seconds=60))
    assert (later.allowed, later.count) == (True, 1)


# ---- SMS ----

TERMII = "https://acme.api.termii.com"


@respx.mock
async def test_termii_sends_on_the_dnd_route() -> None:
    route = respx.post(f"{TERMII}/api/sms/send").mock(
        return_value=httpx.Response(
            200, json={"code": "ok", "message_id": 3017544054459, "message": "Successfully Sent"}
        )
    )
    receipt = await TermiiSms(TERMII + "/", "tk", "Runns", 5).send(E164, "hello", "otp")
    body = json.loads(route.calls.last.request.content)
    assert body == {
        "to": "2348031234567",
        "from": "Runns",
        "sms": "hello",
        "type": "plain",
        "channel": "dnd",
        "api_key": "tk",
    }
    assert receipt.message_id == "3017544054459"


@respx.mock
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"message": "Unauthorized"}),
        httpx.Response(200, json={"code": "error", "message": "Insufficient balance"}),
        httpx.Response(502, text="bad gateway"),
    ],
)
async def test_termii_failures_raise(response: httpx.Response) -> None:
    respx.post(f"{TERMII}/api/sms/send").mock(return_value=response)
    with pytest.raises(SmsSendError):
        await TermiiSms(TERMII, "tk", "Runns", 5).send(E164, "hello", "otp")


def test_code_text_is_short_and_clean() -> None:
    text = OTP_TEXT.format(code="123456", minutes=5)
    assert len(text) <= SMS_MAX_CHARS
    assert "escrow" not in text.lower()


def test_sms_provider_from_settings() -> None:
    assert isinstance(sms_from_settings(Settings(sms_provider="fake")), FakeSms)
    termii = Settings(sms_provider="termii", termii_api_key="tk", termii_base_url=TERMII, termii_from="Runns")  # type: ignore[call-arg]
    assert isinstance(sms_from_settings(termii), TermiiSms)
    assert Settings().termii_sender_id is None  # never a built-in sender ID
    with pytest.raises(RuntimeError, match="TERMII_FROM"):
        sms_from_settings(Settings(sms_provider="termii", termii_api_key="tk", termii_base_url=TERMII))
    kopkad_names = Settings(termii_from="Runns", termii_channel="generic")  # type: ignore[call-arg]
    assert (kopkad_names.termii_sender_id, kopkad_names.termii_channel) == ("Runns", "generic")
    with pytest.raises(RuntimeError):
        sms_from_settings(Settings(sms_provider="termii", termii_api_key="tk"))
    assert otp_key(Settings(otp_hmac_key="z" * 40)) == b"z" * 40


# ---- one-time codes ----


def _service(session: AsyncSession, sms: FakeSms, at: datetime = NOW) -> OtpService:
    return OtpService(session, SmsOtpProvider(sms), KEY, SETTINGS, clock=lambda: at)


def _code(sms: FakeSms) -> str:
    match = re.search(r"\b(\d{6})\b", sms.sent[-1][1])
    assert match
    return match.group(1)


async def test_send_and_verify(session: AsyncSession) -> None:
    sms = FakeSms()
    sent = await _service(session, sms).send(PHONE, "checkout", "102.89.1.1")
    assert (sent.phone_e164, sent.expires_at, sent.resend_after_seconds) == (E164, NOW + timedelta(minutes=5), 60)
    assert sms.sent[0][0] == E164
    assert sms.sent[0][2] == "otp"
    code = _code(sms)
    stored = (await session.execute(select(OtpChallenge))).scalar_one()
    assert code not in stored.code_hmac
    assert stored.code_hmac == code_hmac(KEY, E164, "checkout", code)
    assert not (await _service(session, sms).verify(PHONE, "find_order", code)).ok  # other purpose
    check = await _service(session, sms, NOW + timedelta(minutes=4)).verify("+2348031234567", "checkout", code)
    assert (check.ok, check.phone_e164) == (True, E164)
    again = await _service(session, sms).verify(PHONE, "checkout", code)
    assert (again.ok, again.failure) == (False, "no_code")  # used once only


async def test_wrong_codes_then_locked(session: AsyncSession) -> None:
    sms = FakeSms()
    await _service(session, sms).send(PHONE, "checkout", None)
    code = _code(sms)
    wrong = "000000" if code != "000000" else "111111"
    results = [await _service(session, sms).verify(PHONE, "checkout", wrong) for _ in range(5)]
    assert [r.attempts_left for r in results] == [4, 3, 2, 1, 0]
    assert results[0].failure == "wrong_code"
    assert results[-1].failure == "too_many_attempts"
    locked = await _service(session, sms).verify(PHONE, "checkout", code)
    assert (locked.ok, locked.failure) == (False, "too_many_attempts")
    assert (await _service(session, sms).verify(PHONE, "checkout", "12ab")).failure == "too_many_attempts"


async def test_expired_code(session: AsyncSession) -> None:
    sms = FakeSms()
    await _service(session, sms).send(PHONE, "checkout", None)
    late = await _service(session, sms, NOW + timedelta(minutes=5, seconds=1)).verify(PHONE, "checkout", _code(sms))
    assert late.failure == "expired"


async def test_resend_wait_and_new_code_replaces_old(session: AsyncSession) -> None:
    sms = FakeSms()
    await _service(session, sms).send(PHONE, "checkout", None)
    first = _code(sms)
    with pytest.raises(OtpError) as err:
        await _service(session, sms, NOW + timedelta(seconds=20)).send(PHONE, "checkout", None)
    assert (err.value.code, err.value.retry_after_seconds) == ("resend_too_soon", 40)
    await _service(session, sms, NOW + timedelta(seconds=61)).send(PHONE, "checkout", None)
    second = _code(sms)
    if first != second:
        old = await _service(session, sms, NOW + timedelta(seconds=62)).verify(PHONE, "checkout", first)
        assert old.failure == "wrong_code"
    ok = await _service(session, sms, NOW + timedelta(seconds=63)).verify(PHONE, "checkout", second)
    assert ok.ok


async def test_per_phone_and_per_ip_limits(session: AsyncSession) -> None:
    sms = FakeSms()
    for i in range(3):
        await _service(session, sms, NOW + timedelta(seconds=61 * i)).send(PHONE, "checkout", "10.0.0.1")
    with pytest.raises(OtpError) as err:
        await _service(session, sms, NOW + timedelta(seconds=200)).send(PHONE, "checkout", "10.0.0.1")
    assert err.value.code == "rate_limited"
    assert len(sms.sent) == 3
    # Ten different phones from one address in an hour, then refused.
    ip_sms = FakeSms()
    for i in range(7):
        await _service(session, ip_sms).send(f"0803000{i:04d}", "checkout", "10.0.0.1")
    with pytest.raises(OtpError) as err:
        await _service(session, ip_sms).send("08039999999", "checkout", "10.0.0.1")
    assert err.value.code == "rate_limited"
    assert db_exec("SELECT count(*) FROM rate_limits WHERE bucket LIKE %s", "%0803%") == [(0,)]


async def test_invalid_phone_and_send_failure(session: AsyncSession) -> None:
    with pytest.raises(OtpError) as err:
        await _service(session, FakeSms()).send("+447911123456", "checkout", None)
    assert err.value.code == "invalid_phone"
    with pytest.raises(OtpError) as err:
        await _service(session, FakeSms(fail=True)).send(PHONE, "checkout", None)
    assert err.value.code == "send_failed"


# ---- customers ----


async def test_one_customer_per_phone_across_channels(session: AsyncSession) -> None:
    first = await upsert_customer(session, E164, channel="whatsapp", wa_name="Ima", ref_code="RX-IG-07", source="ctwa")
    second = await upsert_customer(session, E164, channel="web", name="Ima Udo", ref_code="OTHER")
    await session.commit()
    assert first.id == second.id
    customer = (await session.execute(select(Customer))).scalar_one()
    assert (customer.first_channel, customer.ref_code, customer.acquisition_source) == ("whatsapp", "RX-IG-07", "ctwa")
    assert (customer.name, customer.wa_name) == ("Ima Udo", "Ima")
    record_consent(customer, "2026-12-draft", NOW)
    assert (customer.consent_version, customer.consent_at) == ("2026-12-draft", NOW)


async def test_leads_outside_the_zone(session: AsyncSession) -> None:
    await add_lead(session, lat=4.95, lng=8.32, source="web", landmark="Calabar road", consent=True)
    await session.commit()
    lead = (await session.execute(select(Lead))).scalar_one()
    assert (lead.source, lead.landmark, lead.phone_e164) == ("web", "Calabar road", None)
    assert lead.consent_at is not None
