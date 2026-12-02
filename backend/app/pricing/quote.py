"""Turn a run type's options into priced options: the service fee is added here, once,
for every run type (CLAUDE.md rule 17), and each option keeps its full cost breakdown
so profit per order can be audited from `order_quotes.options`.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from app.catalog.config_store import FeeRules, SettingsView
from app.pricing.service_fee import Channel, FeeInputs, service_fee
from app.runtypes.base import Quote


@dataclass(frozen=True)
class PricedOption:
    vehicle: str
    label: str
    earners: int
    shopping_fee_kobo: int
    delivery_fee_kobo: int
    service_fee_kobo: int
    fees_kobo: int  # shopping + delivery + service
    total_kobo: int  # basket + fees
    best: bool
    tier: str
    tranches_kobo: tuple[int, ...]
    costs: dict[str, int]  # every variable cost line, commission, profit

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data["tranches_kobo"] = list(self.tranches_kobo)
        return data


def price_options(quote: Quote, channel: Channel, settings: SettingsView, rules: FeeRules) -> tuple[PricedOption, ...]:
    priced: list[PricedOption] = []
    for option in quote.options:
        fee = service_fee(
            FeeInputs(
                basket_kobo=quote.basket_kobo,
                shopping_fee_kobo=option.shopping_fee_kobo,
                delivery_fee_kobo=option.delivery_fee_kobo,
                channel=channel,
                earners=option.earners,
            ),
            settings,
            rules,
        )
        fees = option.shopping_fee_kobo + option.delivery_fee_kobo + fee.service_fee_kobo
        costs = {
            **{k: v for k, v in fee.cost_lines.items() if k not in ("shopping_fee", "delivery_fee")},
            "variable_cost": fee.variable_cost_kobo,
            "commission": fee.commission_kobo,
            "profit": fee.profit_kobo,
        }
        priced.append(
            PricedOption(
                vehicle=option.vehicle,
                label=option.label,
                earners=option.earners,
                shopping_fee_kobo=option.shopping_fee_kobo,
                delivery_fee_kobo=option.delivery_fee_kobo,
                service_fee_kobo=fee.service_fee_kobo,
                fees_kobo=fees,
                total_kobo=quote.basket_kobo + fees,
                best=False,
                tier=fee.plan.tier,
                tranches_kobo=fee.plan.tranches_kobo,
                costs=costs,
            )
        )
    if priced:
        cheapest = min(range(len(priced)), key=lambda i: priced[i].total_kobo)  # first wins a tie
        priced[cheapest] = PricedOption(**{**asdict(priced[cheapest]), "best": True})
    return tuple(priced)
