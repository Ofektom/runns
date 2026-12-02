"""A courier run that lives only in tests. It proves a new kind of run needs no change
under `app/`: it is registered by a fixture and joins the contract suite."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from app.catalog.config_store import SettingsView
from app.catalog.fee_rules import BandsRule, _Rule
from app.runtypes.base import (
    FormField,
    FormOption,
    FormSpec,
    LegSpec,
    Measures,
    Place,
    PricingContext,
    Quote,
    ReleasePlan,
    Requirements,
    RunType,
)

from . import quote as courier_quote
from .copy import COPY
from .intake import CourierIntakeV1


class CourierRunType(RunType):
    key = "courier"
    name = "Send a package"
    intake_version = 1
    Intake = CourierIntakeV1
    copy = COPY
    fee_rule_models: ClassVar[Mapping[str, type[_Rule]]] = {"courier.pickup_fee": BandsRule}
    fee_rule_defaults: ClassVar[Mapping[str, dict[str, Any]]] = {
        "courier.pickup_fee": {
            "kind": "bands",
            "unit": "kobo",  # banded on parcel weight in grams; the unit is only a label here
            "bands": [
                {"min": 0, "max": 10_000, "amount_kobo": 30_000},
                {"min": 10_000, "max": None, "amount_kobo": 60_000},
            ],
        }
    }

    def web_form(self) -> FormSpec:
        return FormSpec(
            fields=(
                FormField(key="pickup", kind="location", label=COPY.web["pickup"]),
                FormField(key="dropoff", kind="location", label=COPY.web["dropoff"]),
                FormField(
                    key="size",
                    kind="choice",
                    label="How big is it?",
                    options=tuple(FormOption(value=s, label=s.title()) for s in ("small", "medium", "large")),
                ),
                FormField(key="recipient_name", kind="text", label="Who receives it?"),
            )
        )

    def delivery_place(self, intake: Any) -> Place:
        return intake.dropoff  # type: ignore[no-any-return]

    def requirements(self, intake: Any, measures: Measures, settings: SettingsView) -> Requirements:
        return courier_quote.requirements(intake, measures)

    def quote(self, intake: Any, ctx: PricingContext) -> Quote:
        return courier_quote.build_quote(intake, ctx)

    def legs(self, intake: Any, vehicle: str) -> list[LegSpec]:
        return [LegSpec(1, "deliver", vehicle)]

    def release_plan(self, intake: Any, quote: Quote, settings: SettingsView) -> ReleasePlan:
        return ReleasePlan(tier="T0", tranches=())  # no item money changes hands

    def contract_sample(self) -> dict[str, Any]:
        return {
            "pickup": {"lat": 5.0450, "lng": 7.9010, "landmark": "Itam park"},
            "dropoff": {"lat": 5.0300, "lng": 7.9200},
            "size": "small",
            "recipient_name": "Ima",
        }
