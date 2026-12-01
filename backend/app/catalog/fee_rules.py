"""Typed shapes for `fee_rules.rule` JSON. Money is integer kobo; rates are basis points.

Every rule is validated against its code before it is written, so later phases
(pricing in Phase 2, payments in Phase 3) can trust what they read.
"""

from __future__ import annotations

import itertools
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Kobo = Annotated[int, Field(ge=0)]


class _Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class PercentCapRule(_Rule):
    """A percentage of an amount with an optional cap (e.g. DVA collection 1%, max ₦300)."""

    kind: Literal["percent_cap"] = "percent_cap"
    rate_bp: Annotated[int, Field(ge=0, le=10_000)]
    cap_kobo: Kobo | None = None


class Band(_Rule):
    """Inclusive lower bound, exclusive-or-open upper bound, in the rule's unit."""

    min: Annotated[int, Field(ge=0)]
    max: Annotated[int, Field(ge=0)] | None = None
    amount_kobo: Kobo


class BandsRule(_Rule):
    """A flat amount chosen by which band a measured value falls in."""

    kind: Literal["bands"] = "bands"
    unit: Literal["kobo", "items", "metres"]
    bands: Annotated[list[Band], Field(min_length=1)]

    @model_validator(mode="after")
    def _contiguous(self) -> BandsRule:
        ordered = sorted(self.bands, key=lambda b: b.min)
        for prev, nxt in itertools.pairwise(ordered):
            if prev.max is None or prev.max != nxt.min:
                raise ValueError("bands must be contiguous: each band's max equals the next band's min")
        if ordered[-1].max is not None:
            raise ValueError("the last band must be open-ended (max null)")
        return self

    def amount_for(self, value: int) -> int:
        for band in self.bands:
            if value >= band.min and (band.max is None or value < band.max):
                return band.amount_kobo
        raise ValueError(f"no band covers {value}")


class ThresholdRule(_Rule):
    """A flat amount charged when a value is at or above a threshold (e.g. stamp duty)."""

    kind: Literal["threshold"] = "threshold"
    threshold_kobo: Kobo
    amount_kobo: Kobo

    def amount_for(self, value_kobo: int) -> int:
        return self.amount_kobo if value_kobo >= self.threshold_kobo else 0


RULE_MODELS: dict[str, type[_Rule]] = {
    "collection_fee": PercentCapRule,
    "transfer_fee": BandsRule,
    "stamp_duty": ThresholdRule,
    "shopping_fee": BandsRule,
    "delivery_fee.bicycle": BandsRule,
    "delivery_fee.motorbike": BandsRule,
    "delivery_fee.walker_motorbike": BandsRule,
}


def register_rule_model(code: str, model: type[_Rule]) -> None:
    """Let a run type add its own fee-rule codes without editing this module."""
    existing = RULE_MODELS.get(code)
    if existing is not None and existing is not model:
        raise ValueError(f"fee rule code {code} is already registered with another shape")
    RULE_MODELS[code] = model


FeeRuleModel = PercentCapRule | BandsRule | ThresholdRule


def parse_rule(code: str, rule: dict[str, object]) -> _Rule:
    model = RULE_MODELS.get(code)
    if model is None:
        raise ValueError(f"unknown fee rule code: {code}")
    return model.model_validate(rule)


def validate_rule(code: str, rule: dict[str, object]) -> dict[str, object]:
    model = RULE_MODELS.get(code)
    if model is None:
        raise ValueError(f"unknown fee rule code: {code}")
    return model.model_validate(rule).model_dump(mode="json")
