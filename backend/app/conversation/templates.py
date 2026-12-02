"""Customer-facing chat messages, built as channel-neutral `Reply` objects.

Money is formatted to naira only here (CLAUDE.md rule 1). Never the word "escrow"
(rule 14): "Your money is held safe until you confirm delivery."
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.conversation.messages import Choice, Reply

HELD_SAFE = "Your money is held safe until you confirm delivery."
BODY_LIMIT = 1024
EDIT_CHOICE = "edit"
OPTION_PREFIX = "opt:"
MARKET_PREFIX = "market:"

# billed_to values: customer_order counts toward the per-order message budget.
ORDER = "customer_order"
RUNNS = "runns"


def naira(kobo: int) -> str:
    sign = "-" if kobo < 0 else ""
    return f"{sign}₦{abs(kobo) // 100:,}"


def quantity(milli: int | None) -> str:
    if not milli:
        return "1"
    whole, part = divmod(milli, 1000)
    if part == 0:
        return str(whole)
    if part == 500 and whole == 0:
        return "half"
    return f"{milli / 1000:g}"


@dataclass(frozen=True)
class WelcomeInfo:
    markets: tuple[tuple[str, str], ...]  # (slug, name)
    slot_line: str  # "Delivered tomorrow by 1 pm when you order by 9 pm."
    privacy_url: str
    voice_enabled: bool


def welcome(info: WelcomeInfo) -> Reply:
    how = "type it, or send a voice note in English" if info.voice_enabled else "type it, one item per line"
    body = (
        "Welcome to Runns 👋 We shop Itam or Akpan Andem market for you and bring it to your door.\n\n"
        f"Send your list ({how}) and your location pin (tap 📎 then Location). "
        "Choose a market below, or we'll pick the nearest.\n\n"
        f"{info.slot_line}\n\n"
        f"By continuing you agree to our privacy notice: {info.privacy_url}"
    )
    rows = tuple(Choice(f"{MARKET_PREFIX}{slug}", name[:24]) for slug, name in info.markets)
    rows += (Choice(f"{MARKET_PREFIX}nearest", "Nearest", "We choose the closest market"),)
    return Reply(body=body, kind="list", choices=rows, button_label="Choose market", purpose="welcome")


def _item_line(item: dict[str, Any]) -> str:
    name = item["name"]
    if item["kind"] == "A":
        return f"• {name} · up to {naira(item['cap_kobo'])}"
    if item["kind"] == "B":
        unit = f" {item['unit']}" if item.get("unit") else ""
        return f"• {name} × {quantity(item.get('quantity_milli'))}{unit} · about {naira(item['est_kobo'])}"
    return f'• Not priced: {name}. Reply "{name.lower()} 2000" to set the most to spend'


def quote(view: dict[str, Any], *, refreshed: bool = False) -> Reply:
    """M2: the whole quote in one message, with the options as buttons or a list."""
    head = "Prices were updated. " if refreshed else ""
    km = f"{view['distance_m'] / 1000:.1f}"
    top = f"{head}Your list at {view['market']} ({km} km):"
    items = [_item_line(i) for i in view["items"]]
    blockers = set(view.get("blockers", []))
    tail: list[str] = [f"Food budget: {naira(view['basket_kobo'])}", view["slot_line"], ""]
    if blockers:
        if "unpriced_items" in blockers:
            tail.append("Set the most to spend on each item that isn't priced, then I'll show the fees.")
        if "min_basket" in blockers:
            tail.append(
                f"The food budget must be at least {naira(view['min_basket_kobo'])}. Send more items to continue."
            )
        if "too_many_items" in blockers:
            tail.append("That's more items than one order can take. Please split it into two orders.")
    else:
        tail.append("Fees by how it gets to you:")
        for o in view["options"]:
            best = " (best for this list)" if o["best"] else ""
            tail.append(f"{o['label']}: {naira(o['fees_kobo'])}, total {naira(o['total_kobo'])}{best}")
        tail.extend(view.get("notes", []))
        tail += ["", HELD_SAFE, "Tap an option to order, or send changes."]
    body = _fit(top, items, tail, view.get("quote_link"))
    if blockers:
        return Reply(body=body, purpose="quote")
    options = view["options"]
    if len(options) <= 2:
        choices = tuple(
            Choice(f"{OPTION_PREFIX}{o['vehicle']}", f"{o['label']} {naira(o['fees_kobo'])}"[:20]) for o in options
        )
        return Reply(body=body, kind="buttons", choices=(*choices, Choice(EDIT_CHOICE, "Edit list")), purpose="quote")
    rows = tuple(
        Choice(
            f"{OPTION_PREFIX}{o['vehicle']}",
            f"{o['label']} {naira(o['fees_kobo'])}"[:24],
            f"Total {naira(o['total_kobo'])}",
        )
        for o in options
    )
    return Reply(
        body=body,
        kind="list",
        choices=(*rows, Choice(EDIT_CHOICE, "Edit list", "Change items or spends")),
        button_label="Choose option",
        purpose="quote",
    )


def _fit(top: str, items: list[str], tail: list[str], link: str | None) -> str:
    def build(shown: list[str], hidden: int) -> str:
        more = [f"…and {hidden} more: {link}"] if hidden else []
        return "\n".join([top, *shown, *more, "", *tail]).strip()

    body = build(items, 0)
    shown = list(items)
    while len(body) > BODY_LIMIT and shown:
        shown.pop()
        body = build(shown, len(items) - len(shown))
    return body


def confirmed(code: str, vehicle_label: str, total_kobo: int, order_link: str, payment_message: str) -> Reply:
    body = (
        f"Order {code}: {vehicle_label}, total {naira(total_kobo)}.\n\n"
        f"{payment_message}\n\n{HELD_SAFE}\nYour order: {order_link}"
    )
    return Reply(body=body, purpose="confirmed", link=order_link)


def text(body: str, purpose: str) -> Reply:
    return Reply(body=body, purpose=purpose)


PARSE_ACK = "Got your list, working out prices now…"
UNPARSEABLE = "I couldn't find market items in that. Please type one item per line, like:\ngarri 2 paint\nugwu 1000"
VOICE_REJECTED = {
    "too_long": "That voice note is longer than 2 minutes. Please type your list, one item per line.",
    "not_english": "I can only understand voice notes in English. Please type your list, one item per line.",
    "unavailable": "I couldn't listen to voice notes just now. Please type your list, one item per line.",
}
VOICE_REJECTED_DEFAULT = "I couldn't make out that voice note. Please type your list, one item per line."
OUTSIDE_ZONE = "Sorry, we don't deliver there yet. We'll tell you when we reach you."
REDIRECT = "I can help with market runs and your Runns orders. Send your list and your location pin to start."
HELP = (
    "Send your list and your location pin to get prices for each option. "
    'Reply "cancel" to cancel an order, or "agent" to talk to a person.'
)
HANDOVER = "A person from Runns will reply here soon."
CANCELLED = "Your order is cancelled. Send a new list any time."
NOTHING_TO_CANCEL = "There's no order to cancel. Send your list and location pin to start."
UNAVAILABLE = "No agent is free for that right now. Please try another option, or try again later."
EXPIRED = "That quote has expired. Send your list again for fresh prices."
EDIT_PROMPT = 'Send your changes, e.g. "stockfish 2000" to set a spend, or "2 cups egusi" to add an item.'
