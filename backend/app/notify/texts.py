"""Words for push notifications and SMS (user-facing: scanned by the copy test, so never the
internal money words). SMS stays under 160 characters with the link, and uses "N" for naira:
the naira sign is outside the GSM alphabet and would halve the SMS length."""

from __future__ import annotations

from typing import Any

# kind -> (push title, push body, SMS text without the link)
CUSTOMER: dict[str, tuple[str, str, str]] = {
    "agent_accepted": (
        "Your agent is on it",
        "{agent} accepted your order {code} and is heading to shop.",
        "Runns: {agent} accepted your order {code}.",
    ),
    "approval_needed": (
        "Your OK is needed",
        "{agent} needs your OK on {item}. No answer in {minutes} minutes and it's skipped.",
        "Runns: {agent} needs your OK on {item} for order {code}.",
    ),
    "agent_arrived": (
        "Your agent is at your gate",
        "{agent} has arrived with order {code}. Check your items, then give your PIN.",
        "Runns: {agent} is at your gate with order {code}.",
    ),
    "refund_sent": (
        "Money on its way back",
        "₦{amount} for order {code} is on its way back to you.",
        "Runns: N{amount} for order {code} is on its way back to you.",
    ),
    "rider_on_way": (
        "Your order is on the way",
        "{agent} picked up order {code} and is bringing it to you.",
        "Runns: {agent} picked up order {code} and is bringing it to you.",
    ),
    "no_agent": (
        "No agent was free",
        "No agent was free for order {code}. Your money is on its way back.",
        "Runns: no agent was free for order {code}. Your money is on its way back.",
    ),
    "dispute_decided": (
        "About the problem you reported",
        "{outcome} on order {code}. Open your order page to see why.",
        "Runns: {outcome} on the problem with order {code}. See your order page.",
    ),
}

AGENT: dict[str, tuple[str, str, str]] = {
    "offer": (
        "New order · {vehicle}",
        "Near {near}. You earn ₦{earn} for {items} items. Open Runns within {seconds} seconds.",
        "Runns: new order, you earn N{earn}. Open the Runns app within {seconds} seconds to accept.",
    ),
    "no_rider": (
        "No rider yet",
        "No rider yet for order {code}. Stay with the bags; Runns is on it.",
        "Runns: no rider yet for order {code}. Stay with the bags; Runns is on it.",
    ),
    "rider_found": (
        "A rider is coming",
        "{rider} is coming to {place} for order {code}. Give them the hand-off code {handoff_code} with the bags.",
        "Runns: a rider is coming for order {code}. Open the Runns app.",
    ),
    "dispute_opened": (
        "The customer reported a problem",
        "Order {code}: send your side within 10 minutes. Runns decides.",
        "Runns: the customer reported a problem with order {code}. Open the Runns app.",
    ),
    "dispute_decided": (
        "Runns decided a problem report",
        "Order {code}: open Runns to see the decision.",
        "Runns: we decided the problem report on order {code}. Open the Runns app.",
    ),
    "suspended": (
        "Your account is paused",
        "Problems on your orders were found to be your fault. Chat with Runns ops.",
        "Runns: your agent account is paused. Chat with Runns ops.",
    ),
    "approved": (
        "You're approved",
        "Welcome to Runns. Go online to get orders.",
        "Runns: you're approved as an agent. Open the Runns agent app and go online to get orders.",
    ),
    "rejected": (
        "About your application",
        "Open Runns to see what to fix.",
        "Runns: we couldn't approve your application yet. Open the Runns agent app to see why.",
    ),
}


# Values a notice queued before a field existed falls back to (an offer queued before 11 Dec
# 2026 has no `near`): never the customer's area or the city.
FALLBACKS: dict[str, str] = {"near": "the market"}


class _Values(dict[str, Any]):
    def __missing__(self, key: str) -> str:
        if key in FALLBACKS:
            return FALLBACKS[key]
        raise KeyError(key)


def render(table: dict[str, tuple[str, str, str]], kind: str, data: dict[str, Any]) -> tuple[str, str, str]:
    title, body, sms = table[kind]
    safe = _Values({k: v for k, v in data.items() if isinstance(v, str | int)})
    return title.format_map(safe), body.format_map(safe), sms.format_map(safe)
