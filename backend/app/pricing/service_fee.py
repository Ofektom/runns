"""Cost-plus service fee (CLAUDE.md rule 17). Every rate comes from `settings` and `fee_rules`.

    service fee = collection fee (by payment channel) + tranche transfer fees + stamp duty + payout share × earners
                + channel comms cost + AI cost − commission × (shopping fee + delivery fee)
                + target margin, rounded half up to the nearest ₦10, never below ₦0.

The collection fee is charged on everything the customer pays, the service fee included,
so it is solved by iterating to a fixed point (two or three steps at 1%).

Tranches are planned on the worst case the dispatch rule allows: a basket up to
2 × the T0 cap is priced on T0 tranches, up to 2 × the T1 cap on T1, else T2. A
higher-tier agent therefore only ever raises the margin.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from app.catalog.config_store import FeeRules, SettingsView

Channel = Literal["web", "whatsapp"]
CollectionChannel = Literal["web_checkout", "dva"]
# How each order channel pays: the web through Paystack Checkout, WhatsApp into the
# customer's dedicated account. A card link sent on WhatsApp would pass "web_checkout".
COLLECTION_FOR: dict[str, CollectionChannel] = {"web": "web_checkout", "whatsapp": "dva"}
TIERS = ("T0", "T1", "T2")
MAX_ITERATIONS = 10


@dataclass(frozen=True)
class FeeInputs:
    basket_kobo: int  # Type A caps + Type B estimates (the money released to the agent)
    shopping_fee_kobo: int
    delivery_fee_kobo: int
    channel: Channel
    earners: int = 1  # agents paid on the order (priced at 2 for walker: it may hand delivery to a rider)
    collection_channel: CollectionChannel | None = None  # None: the order channel's usual one

    @property
    def collection(self) -> CollectionChannel:
        return self.collection_channel or COLLECTION_FOR[self.channel]


@dataclass(frozen=True)
class TranchePlan:
    tier: str
    tranches_kobo: tuple[int, ...]


@dataclass(frozen=True)
class ServiceFee:
    service_fee_kobo: int
    variable_cost_kobo: int
    commission_kobo: int
    profit_kobo: int
    plan: TranchePlan
    cost_lines: dict[str, int] = field(default_factory=dict)

    @property
    def customer_extra_kobo(self) -> int:
        """What the customer pays on top of the food budget."""
        return self.cost_lines["shopping_fee"] + self.cost_lines["delivery_fee"] + self.service_fee_kobo


def plan_tranches(basket_kobo: int, settings: SettingsView) -> TranchePlan:
    caps: dict[str, int] = settings.get("escrow.tranche_cap_kobo")
    multiplier = settings.get_int("escrow.dispatch_cap_multiplier")
    tier = next((t for t in TIERS[:-1] if basket_kobo <= multiplier * caps[t]), TIERS[-1])
    cap = caps[tier]
    tranches: list[int] = []
    left = basket_kobo
    while left > 0:
        tranches.append(min(cap, left))
        left -= tranches[-1]
    return TranchePlan(tier, tuple(tranches))


def comms_cost_kobo(channel: Channel, settings: SettingsView) -> int:
    message = settings.get_int("pricing.message_cost_kobo")
    if channel == "whatsapp":
        if not settings.get_bool("pricing.include_message_cost_in_free_tier"):
            return 0
        return settings.get_int("pricing.customer_messages_per_order") * message
    sms = settings.get_int("pricing.sms_cost_kobo")
    return (
        settings.get_int("pricing.web.otp_sms_per_order") * sms
        + settings.get_int("pricing.web.sms_fallbacks_per_order") * sms
        + settings.get_int("pricing.web.agent_relays_per_order") * message
    )


def round_half_up(kobo: int, step: int) -> int:
    return ((kobo + step // 2) // step) * step


def service_fee(inputs: FeeInputs, settings: SettingsView, rules: FeeRules) -> ServiceFee:
    plan = plan_tranches(inputs.basket_kobo, settings)
    transfer = rules.bands("transfer_fee")
    stamp = rules.threshold("stamp_duty")
    collection = rules.collection(inputs.collection)

    lines: dict[str, int] = {
        "shopping_fee": inputs.shopping_fee_kobo,
        "delivery_fee": inputs.delivery_fee_kobo,
        "transfer_fees": sum(transfer.amount_for(t) for t in plan.tranches_kobo),
        "stamp_duty": sum(stamp.amount_for(t) for t in plan.tranches_kobo),
        "payout_share": settings.get_int("pricing.payout_share_kobo") * inputs.earners,
        "comms": comms_cost_kobo(inputs.channel, settings),
        "ai": settings.get_int("pricing.ai_cost_kobo"),
        "maps": settings.get_int("pricing.maps_cost_kobo"),
    }
    commission = settings.get_int("pricing.commission_bp") * (inputs.shopping_fee_kobo + inputs.delivery_fee_kobo)
    commission //= 10_000
    margin = settings.get_int("pricing.target_margin_kobo")
    step = settings.get_int("pricing.service_fee_rounding_kobo")
    fixed_costs = sum(v for k, v in lines.items() if k not in ("shopping_fee", "delivery_fee"))

    fee = 0
    for _ in range(MAX_ITERATIONS):
        collected = inputs.basket_kobo + inputs.shopping_fee_kobo + inputs.delivery_fee_kobo + fee
        coll = collection.amount_for(collected)
        new_fee = max(0, round_half_up(fixed_costs + coll - commission + margin, step))
        lines["collection_fee"] = coll  # always the fee for the `fee` this pass assumed
        if new_fee == fee:
            break
        fee = new_fee
    variable = fixed_costs + lines["collection_fee"]
    return ServiceFee(
        service_fee_kobo=fee,
        variable_cost_kobo=variable,
        commission_kobo=commission,
        profit_kobo=fee + commission - variable,
        plan=plan,
        cost_lines=lines,
    )
