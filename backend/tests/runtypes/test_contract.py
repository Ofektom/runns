"""Every run type, including the test-only courier, honours the RunType contract."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from pydantic import BaseModel

from app.catalog.config_store import default_fee_rules, default_settings
from app.catalog.maps import StraightLineMaps, sample_markets
from app.catalog.price_index import sample_index
from app.conversation.messages import InboundEvent
from app.pricing.quote import price_options
from app.runtypes import registry
from app.runtypes.base import FIELD_KINDS, IntakeContext, PricingContext, RunType

from .courier import CourierRunType

SETTINGS = default_settings()
KEYS = sorted({*registry.discover(), CourierRunType.key})


@pytest.fixture(params=KEYS)
def run_type(request: pytest.FixtureRequest) -> Iterator[RunType]:
    registry.register(CourierRunType)
    try:
        yield registry.get(request.param)
    finally:
        registry.unregister(CourierRunType.key)


def _ctx(run_type: RunType) -> PricingContext:
    rules = default_fee_rules().with_defaults(dict(run_type.fee_rule_defaults))
    return PricingContext(SETTINGS, rules, sample_index(), sample_markets(), StraightLineMaps.from_settings(SETTINGS))


def _intake(run_type: RunType) -> BaseModel:
    return run_type.parse_details(run_type.contract_sample())


def test_intake_round_trips(run_type: RunType) -> None:
    intake = _intake(run_type)
    dumped = intake.model_dump(mode="json")
    assert run_type.parse_details(dumped, run_type.intake_version) == intake


def test_web_form_uses_known_field_kinds(run_type: RunType) -> None:
    form = run_type.web_form()
    assert form.fields
    assert {f.kind for f in form.fields} <= set(FIELD_KINDS)
    assert len({f.key for f in form.fields}) == len(form.fields)


def test_requirements_allow_a_vehicle(run_type: RunType) -> None:
    quote = run_type.quote(_intake(run_type), _ctx(run_type))
    req = run_type.requirements(_intake(run_type), quote.measures, SETTINGS)
    assert req.vehicles


def test_quote_is_integer_kobo_with_one_option_per_allowed_vehicle(run_type: RunType) -> None:
    ctx = _ctx(run_type)
    intake = _intake(run_type)
    quote = run_type.quote(intake, ctx)
    allowed = run_type.requirements(intake, quote.measures, SETTINGS).vehicles
    assert [o.vehicle for o in quote.options] == list(allowed)
    assert not quote.blockers
    amounts = [quote.basket_kobo] + [v for o in quote.options for v in (o.shopping_fee_kobo, o.delivery_fee_kobo)]
    for line in quote.lines:
        amounts += [v for v in (line.cap_kobo, line.est_kobo, line.unit_price_kobo) if v is not None]
    assert all(type(v) is int and v >= 0 for v in amounts)
    priced = price_options(quote, "whatsapp", SETTINGS, ctx.rules)
    assert sum(o.best for o in priced) == 1
    assert all(type(o.total_kobo) is int and o.total_kobo == quote.basket_kobo + o.fees_kobo for o in priced)


def test_legs_have_vehicles(run_type: RunType) -> None:
    intake = _intake(run_type)
    for option in run_type.quote(intake, _ctx(run_type)).options:
        legs = run_type.legs(intake, option.vehicle)
        assert legs
        assert all(leg.vehicle for leg in legs)
        assert [leg.seq for leg in legs] == list(range(1, len(legs) + 1))


def test_release_plan_sums_to_the_item_budget(run_type: RunType) -> None:
    intake = _intake(run_type)
    quote = run_type.quote(intake, _ctx(run_type))
    assert run_type.release_plan(intake, quote, SETTINGS).total_kobo == quote.basket_kobo


def test_copy_is_clean_and_fits_whatsapp(run_type: RunType) -> None:
    copy = run_type.copy
    for text in copy.all_text():
        assert not re.search(r"escrow", text, re.IGNORECASE), text
    assert len(copy.name) <= 24  # a WhatsApp list row title
    assert len(copy.description) <= 72  # a list row description
    assert all(len(label) <= 20 for label in copy.vehicles.values())  # reply-button titles
    assert all(len(text) <= 1024 for text in copy.whatsapp.values())


async def test_whatsapp_intake_handles_text_and_cancel(run_type: RunType) -> None:
    ctx = IntakeContext(settings=SETTINGS, draft={}, markets=sample_markets())
    result = await run_type.whatsapp_intake(ctx, InboundEvent(kind="text", text="2 paint garri"))
    assert not result.cancelled
    assert result.replies or result.draft
    cancelled = await run_type.whatsapp_intake(ctx, InboundEvent(kind="text", text="Cancel"))
    assert cancelled.cancelled
