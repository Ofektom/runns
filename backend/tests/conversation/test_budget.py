"""Message budget per path (spec §3.6): 2 messages to the quote and 3 to awaiting payment
on the happy paths, never more than 6, and the confirmation always fits."""

from __future__ import annotations

from typing import Any

import pytest

from app.catalog.config_store import default_settings
from app.catalog.maps import sample_markets
from app.conversation import engine as e
from app.conversation import templates as t
from app.conversation.messages import InboundEvent
from app.runtypes import registry

RT = registry.get("market")
CFG = e.Config(
    welcome=t.WelcomeInfo(
        markets=(("itam", "Itam Market"), ("akpan-andem", "Akpan Andem Market")),
        slot_line="Delivered tomorrow by 1 pm when you order by 9 pm.",
        privacy_url="https://runns.example/privacy",
        voice_enabled=True,
    ),
    settings=default_settings(),
    markets=sample_markets(),
)

QUOTE_VIEW: dict[str, Any] = {
    "order_id": "o1",
    "market": "Itam Market",
    "distance_m": 2600,
    "items": [{"name": "Garri, white", "kind": "B", "quantity_milli": 2000, "unit": "paint", "est_kobo": 680_000}],
    "basket_kobo": 680_000,
    "min_basket_kobo": 500_000,
    "blockers": [],
    "notes": [],
    "slot_line": "Tomorrow morning, by 1 pm.",
    "options": [
        {"vehicle": "bicycle", "label": "Bicycle", "fees_kobo": 249_000, "total_kobo": 929_000, "best": True},
        {"vehicle": "walker", "label": "Walker", "fees_kobo": 269_000, "total_kobo": 949_000, "best": False},
        {"vehicle": "motorbike", "label": "Motorbike", "fees_kobo": 269_000, "total_kobo": 949_000, "best": False},
    ],
}
CONFIRMED = {
    "code": "RN-1001",
    "vehicle_label": "Bicycle",
    "total_kobo": 929_000,
    "order_link": "https://runns.example/o/tok",
    "payment_message": "Payment is not live yet. We'll message you when it is.",
}

HI = InboundEvent("text", text="Hi")
LIST = InboundEvent("text", text="garri 2 paint\nugwu 1000")
PIN = InboundEvent("location", lat=5.0377, lng=7.9128)
VOICE = InboundEvent("media", media_public_id="voice/1")
TRANSCRIPT = InboundEvent("transcript", text="two paint garri")
TAP = InboundEvent("choice", choice_id="opt:bicycle")
EDIT = InboundEvent("text", text="stockfish 2000")


class Chat:
    """Drives the engine the way the runner does, and counts what would be sent."""

    def __init__(self) -> None:
        self.state: e.State = "idle"
        self.ctx: dict[str, Any] = {}
        self.sent: list[str] = []
        self.commands: list[e.Command] = []

    async def send(self, event: e.Event, **facts: Any) -> e.Step:
        if isinstance(event, InboundEvent) and "has_items" not in facts:
            facts["has_items"] = event.kind in ("text", "transcript") and event.text not in ("Hi", "thanks")
        if isinstance(event, InboundEvent) and event.kind == "location" and "in_zone" not in facts:
            facts["in_zone"] = True
        result = await e.step(self.state, self.ctx, event, e.Facts(**facts), CFG, RT)
        self.state, self.ctx = result.state, result.ctx
        self.sent += [o.reply.purpose for o in result.replies if o.billed_to == t.ORDER]
        self.commands += result.commands
        return result

    def internal(self, kind: e.InternalKind, **data: Any) -> e.Internal:
        return e.Internal(kind, self.ctx["run_id"], data)

    async def quote(self) -> None:
        await self.send(self.internal("quoted", **QUOTE_VIEW))

    async def confirm(self) -> None:
        await self.send(TAP)
        assert isinstance(self.commands[-1], e.Confirm)
        await self.send(self.internal("confirmed", **CONFIRMED))


async def _typed(chat: Chat) -> tuple[int, int]:
    await chat.send(HI)
    await chat.send(LIST)
    await chat.send(PIN)
    await chat.quote()
    to_quote = len(chat.sent)
    await chat.confirm()
    return to_quote, len(chat.sent)


async def test_typed_happy_path() -> None:
    chat = Chat()
    assert await _typed(chat) == (2, 3)
    assert chat.sent == ["welcome", "quote", "confirmed"]
    assert chat.state == "awaiting_payment"


async def test_list_in_the_first_message() -> None:
    chat = Chat()
    await chat.send(LIST)
    assert chat.state == "collecting"
    await chat.send(PIN)
    assert chat.state == "parsing"
    await chat.quote()
    await chat.confirm()
    assert chat.sent == ["welcome", "quote", "confirmed"]


async def test_voice_happy_path() -> None:
    chat = Chat()
    await chat.send(HI)
    await chat.send(VOICE)
    assert isinstance(chat.commands[-1], e.Transcribe)
    await chat.send(TRANSCRIPT)
    await chat.send(PIN)
    await chat.quote()
    assert len(chat.sent) == 2
    await chat.confirm()
    assert len(chat.sent) == 3


async def test_list_then_pin_within_the_debounce() -> None:
    chat = Chat()
    await chat.send(HI)
    await chat.send(LIST)
    timer = chat.commands[-1]
    assert isinstance(timer, e.StartTimer)
    assert (timer.kind, timer.seconds) == ("pin_timeout", 45)
    await chat.send(PIN)
    await chat.send(chat.internal("pin_timeout"))  # fires late: nothing to ask
    await chat.quote()
    await chat.confirm()
    assert chat.sent == ["welcome", "quote", "confirmed"]


async def test_list_without_pin() -> None:
    chat = Chat()
    await chat.send(HI)
    await chat.send(LIST)
    await chat.send(chat.internal("pin_timeout"))
    assert chat.state == "need_pin"
    await chat.send(InboundEvent("text", text="tomatoes 2000"))  # more list, still no pin: no second ask
    await chat.send(PIN)
    await chat.quote()
    assert len(chat.sent) == 3
    await chat.confirm()
    assert chat.sent == ["welcome", "ask_pin", "quote", "confirmed"]


async def test_slow_parse_sends_one_ack() -> None:
    chat = Chat()
    await chat.send(HI)
    await chat.send(LIST)
    await chat.send(PIN)
    await chat.send(chat.internal("parse_slow"))
    await chat.send(chat.internal("parse_slow"))
    await chat.quote()
    assert len(chat.sent) == 3
    await chat.confirm()
    assert chat.sent == ["welcome", "parse_ack", "quote", "confirmed"]


async def test_worst_path_stays_within_six_and_still_confirms() -> None:
    chat = Chat()
    await chat.send(HI)
    await chat.send(VOICE)
    await chat.send(chat.internal("voice_rejected", reason="not_english"))
    await chat.send(chat.internal("voice_rejected", reason="not_english"))  # once per run
    await chat.send(LIST)
    await chat.send(chat.internal("pin_timeout"))
    await chat.send(PIN)
    await chat.send(chat.internal("parse_slow"))  # refused: would crowd out the quote and confirmation
    await chat.quote()
    await chat.send(EDIT)
    await chat.send(chat.internal("quoted", **QUOTE_VIEW))
    await chat.confirm()
    assert chat.sent == ["welcome", "voice_rejected", "ask_pin", "quote", "quote", "confirmed"]
    assert any(isinstance(c, e.BudgetExceeded) for c in chat.commands)
    assert chat.state == "awaiting_payment"


async def test_requotes_never_crowd_out_the_confirmation() -> None:
    chat = Chat()
    await _typed_to_quote(chat)
    for _ in range(6):
        await chat.send(EDIT)
        await chat.send(chat.internal("quoted", **QUOTE_VIEW))
    await chat.confirm()
    assert len(chat.sent) == 6
    assert chat.sent[-1] == "confirmed"


async def _typed_to_quote(chat: Chat) -> None:
    await chat.send(HI)
    await chat.send(LIST)
    await chat.send(PIN)
    await chat.quote()


async def test_help_and_agent_are_outside_the_budget_and_handover_silences_the_bot() -> None:
    chat = Chat()
    result = await chat.send(InboundEvent("text", text="help"))
    assert [o.billed_to for o in result.replies] == [t.RUNNS]
    result = await chat.send(InboundEvent("text", text="Agent"))
    assert isinstance(result.commands[0], e.Handover)
    assert result.replies[0].reply.body == t.HANDOVER
    quiet = await chat.send(LIST, handover_open=True)
    assert (quiet.replies, quiet.commands) == ([], [])
    again = await chat.send(InboundEvent("text", text="agent"), handover_open=True)
    assert again.replies == []  # asked once already
    assert chat.sent == []


async def test_off_topic_gets_one_redirect_without_spending_the_budget() -> None:
    chat = Chat()
    await chat.send(HI)
    off = await chat.send(InboundEvent("text", text="who won the match?"), has_items=False)
    assert off.replies[0].reply.body == t.REDIRECT
    assert off.replies[0].billed_to == t.RUNNS
    assert isinstance(off.commands[0], e.RecordRedirect)
    again = await chat.send(InboundEvent("text", text="tell me a joke"), has_items=False, redirect_allowed=False)
    assert again.replies == []
    assert chat.sent == ["welcome"]


async def test_pin_outside_the_zone() -> None:
    chat = Chat()
    await chat.send(HI)
    result = await chat.send(InboundEvent("location", lat=6.45, lng=3.39), in_zone=False)
    assert isinstance(result.commands[0], e.AddLead)
    assert chat.sent == ["welcome", "outside_zone"]
    assert chat.state == "idle"


@pytest.mark.parametrize("state_events", ["collecting", "quoted", "awaiting_payment"])
async def test_cancel_works_in_every_state(state_events: str) -> None:
    chat = Chat()
    await chat.send(HI)
    await chat.send(LIST)
    if state_events in ("quoted", "awaiting_payment"):
        await chat.send(PIN)
        await chat.quote()
    if state_events == "awaiting_payment":
        await chat.confirm()
    result = await chat.send(InboundEvent("text", text="cancel"))
    assert chat.state == "idle"
    assert result.replies[0].reply.body == t.CANCELLED
    has_order = state_events != "collecting"
    assert any(isinstance(c, e.CancelOrder) for c in result.commands) == has_order


async def test_stale_timers_and_results_are_ignored() -> None:
    chat = Chat()
    await chat.send(HI)
    old_run = chat.ctx["run_id"]
    await chat.send(InboundEvent("text", text="cancel"))
    await chat.send(HI)
    result = await chat.send(e.Internal("quoted", old_run, QUOTE_VIEW))
    assert result.replies == []
    assert chat.state == "awaiting_list"


async def test_refreshed_quote_on_an_expired_tap() -> None:
    chat = Chat()
    await _typed_to_quote(chat)
    await chat.send(TAP)
    result = await chat.send(chat.internal("refreshed", **QUOTE_VIEW))
    assert result.replies[0].reply.body.startswith("Prices were updated.")
    assert chat.state == "quoted"
