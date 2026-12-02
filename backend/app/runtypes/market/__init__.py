"""Market run: an agent shops Itam or Akpan Andem market and the order is delivered."""

from __future__ import annotations

from typing import Any

from app.catalog.config_store import SettingsView
from app.catalog.price_index import sample_item_id
from app.conversation.messages import InboundEvent
from app.pricing.service_fee import plan_tranches
from app.runtypes import registry
from app.runtypes.base import (
    FormField,
    FormOption,
    FormSpec,
    IntakeContext,
    IntakeResult,
    LegSpec,
    Measures,
    Place,
    PricingContext,
    Quote,
    ReleasePlan,
    Requirements,
    RunType,
    TrancheStep,
)
from app.runtypes.market import rules, whatsapp
from app.runtypes.market.copy import COPY
from app.runtypes.market.intake import NEAREST, MarketIntakeV1
from app.runtypes.market.quote import build_quote


@registry.register
class MarketRunType(RunType):
    key = "market"
    name = "Market run"
    intake_version = 1
    Intake = MarketIntakeV1
    copy = COPY

    def web_form(self) -> FormSpec:
        return FormSpec(
            fields=(
                FormField(key="delivery", kind="location", label="Where should we deliver?"),
                FormField(
                    key="market",
                    kind="market_choice",
                    label="Which market?",
                    options=(FormOption(value=NEAREST, label="Nearest", description="We choose"),),
                ),
                FormField(key="slot", kind="slot", label="When?"),
                FormField(key="items", kind="item_list", label="Your list"),
            )
        )

    def delivery_place(self, intake: Any) -> Place:
        return intake.delivery  # type: ignore[no-any-return]

    def requirements(self, intake: Any, measures: Measures, settings: SettingsView) -> Requirements:
        return rules.requirements(measures, settings)

    def quote(self, intake: Any, ctx: PricingContext) -> Quote:
        return build_quote(intake, ctx)

    def legs(self, intake: Any, vehicle: str) -> list[LegSpec]:
        return rules.legs(vehicle)

    def release_plan(self, intake: Any, quote: Quote, settings: SettingsView) -> ReleasePlan:
        """M1 (market check-in) unlocks the first tranche; each later one needs M2 proof."""
        plan = plan_tranches(quote.basket_kobo, settings)
        steps = tuple(TrancheStep(amount, "M1" if i == 0 else "M2") for i, amount in enumerate(plan.tranches_kobo))
        return ReleasePlan(tier=plan.tier, tranches=steps)

    async def whatsapp_intake(self, ctx: IntakeContext, event: InboundEvent) -> IntakeResult:
        return whatsapp.intake(ctx, event)

    def contract_sample(self) -> dict[str, Any]:
        garri = sample_item_id("garri-white")
        return {
            "market": NEAREST,
            "delivery": {"lat": 5.0377, "lng": 7.9128, "landmark": "Near the church"},
            "items": [
                {"text": "ugwu 1000", "cap_kobo": 100_000},
                {"text": "garri 1 paint", "item_id": str(garri), "quantity_milli": 1_000},
                {"text": "stockfish head 2200", "cap_kobo": 220_000},
            ],
            "slot": "morning",
        }
