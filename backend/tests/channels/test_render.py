"""Every chat template, rendered with worst-case data, fits Meta's limits; a breach fails."""

from __future__ import annotations

from typing import Any

import pytest

from app.channels.whatsapp import limits as L
from app.channels.whatsapp.renderer import render
from app.conversation import templates as t
from app.conversation.messages import Choice, Reply
from app.runtypes import registry

LONG_ITEM = "Crayfish, ground (blended, extra dry, from Oron)"
LONG_MARKET = "Akpan Andem Market, Uyo"
LINK = "https://runns.vercel.app/q/" + "x" * 43
MAX = 99_999_900  # ₦999,999


def _items(n: int) -> list[dict[str, Any]]:
    kinds = ["A", "B", "unpriced"]
    return [
        {
            "name": f"{LONG_ITEM} {i}",
            "kind": kinds[i % 3],
            "cap_kobo": MAX,
            "est_kobo": MAX,
            "quantity_milli": 12_500,
            "unit": "paint rubber",
        }
        for i in range(n)
    ]


def _view(items: int, options: int, blockers: list[str] | None = None) -> dict[str, Any]:
    labels = [("bicycle", "Bicycle"), ("walker", "Walker"), ("motorbike", "Motorbike")]
    return {
        "order_id": "o",
        "market": LONG_MARKET,
        "distance_m": 99_999,
        "items": _items(items),
        "basket_kobo": MAX * 40,
        "min_basket_kobo": 500_000,
        "blockers": blockers or [],
        "notes": ["Bicycle isn't offered for 99.9 km.", "Bicycle isn't offered for a list this heavy."],
        "slot_line": "Delivery Wednesday 30 December, by 12:30 pm.",
        "options": [
            {"vehicle": v, "label": label, "fees_kobo": MAX, "total_kobo": MAX * 41, "best": i == 0}
            for i, (v, label) in enumerate(labels[:options])
        ],
        "quote_link": LINK,
    }


def _all_replies() -> list[Reply]:
    welcome = t.WelcomeInfo(
        markets=(("itam", "Itam Market"), ("akpan-andem", "Akpan Andem Market")),
        slot_line="Delivered on Wednesday by 12:30 pm when you order by 9 pm.",
        privacy_url="https://runns.vercel.app/privacy",
        voice_enabled=True,
    )
    replies = [
        t.welcome(welcome),
        t.quote(_view(40, 3)),
        t.quote(_view(40, 2)),
        t.quote(_view(40, 1), refreshed=True),
        t.quote(_view(40, 3, ["unpriced_items", "min_basket", "too_many_items"])),
        t.quote(_view(1, 3)),
        t.confirmed("RN-99999999", "Walker", MAX * 41, LINK, "Payment is not live yet. We'll message you when it is."),
    ]
    replies += [
        t.text(body, "side")
        for body in (
            t.PARSE_ACK,
            t.UNPARSEABLE,
            t.OUTSIDE_ZONE,
            t.REDIRECT,
            t.HELP,
            t.HANDOVER,
            t.CANCELLED,
            t.NOTHING_TO_CANCEL,
            t.UNAVAILABLE,
            t.EXPIRED,
            t.EDIT_PROMPT,
            t.VOICE_REJECTED_DEFAULT,
            *t.VOICE_REJECTED.values(),
        )
    ]
    for run_type in registry.all_types():
        replies += [t.text(body, "run_type") for body in run_type.copy.whatsapp.values()]
    return replies


@pytest.mark.parametrize("reply", _all_replies(), ids=lambda r: r.purpose)
def test_every_template_fits_meta_limits(reply: Reply) -> None:
    payload = render(reply, "2348031234567")
    assert payload["to"] == "2348031234567"
    assert "escrow" not in str(payload).lower()


def test_long_quotes_are_cut_with_a_link() -> None:
    reply = t.quote(_view(40, 3))
    assert len(reply.body) <= L.INTERACTIVE_BODY
    assert f"more: {LINK}" in reply.body
    assert "held safe" in reply.body  # the tail always survives


def test_options_render_as_buttons_or_a_list() -> None:
    two = render(t.quote(_view(2, 2)), "234")
    assert two["interactive"]["type"] == "button"
    assert [b["reply"]["id"] for b in two["interactive"]["action"]["buttons"]] == ["opt:bicycle", "opt:walker", "edit"]
    three = render(t.quote(_view(2, 3)), "234")
    assert three["interactive"]["type"] == "list"


@pytest.mark.parametrize(
    "reply",
    [
        Reply("x" * 1025, kind="buttons", choices=(Choice("a", "A"),)),
        Reply("x" * 4097),
        Reply("body", kind="buttons", choices=tuple(Choice(str(i), str(i)) for i in range(4))),
        Reply("body", kind="buttons", choices=(Choice("a", "A button title too long"),)),
        Reply("body", kind="list", choices=(Choice("a", "A"),), button_label=None),
        Reply("body", kind="list", choices=tuple(Choice(str(i), str(i)) for i in range(11)), button_label="Pick"),
        Reply("body", kind="list", choices=(Choice("a", "x" * 25),), button_label="Pick"),
        Reply("body", kind="list", choices=(Choice("a", "A", "d" * 73),), button_label="Pick"),
        Reply("", kind="text"),
    ],
)
def test_a_breach_fails(reply: Reply) -> None:
    with pytest.raises(L.LimitError):
        render(reply, "234")
