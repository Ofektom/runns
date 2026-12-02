"""The conversation engine: one step per event, no I/O.

    step(state, ctx, event, facts, cfg, run_type) -> Step(state, ctx, commands, replies)

Events are channel-neutral `InboundEvent`s or `Internal` results the runner feeds back
(parse done, timer fired, order confirmed). `Facts` are what the runner looked up
first (does the text hold items, is the pin in a zone, is a person handling the chat).
Commands tell the runner what to do (parse and quote, confirm, start a timer); replies
are what to send.

Message budget (CLAUDE.md rule 11): replies billed to the order are counted per run
(one run = one order attempt, from the welcome to payment or cancel), and never more
than `budget` (6) are sent. So that the messages that matter always fit, each kind
keeps some of the budget in reserve: side messages (pin request, voice rejection,
"working on it", prompts) leave 3 spare, quotes leave 1 for the confirmation, and the
welcome, confirmation and cancellation may use the last one. A refused reply becomes
`BudgetExceeded` (logged). Replies to "help" and "agent" are billed to Runns, outside
the budget, and always sent.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from app.catalog.config_store import SettingsView
from app.catalog.maps import MarketInfo
from app.conversation import templates as t
from app.conversation.messages import InboundEvent, Reply
from app.runtypes.base import IntakeContext, RunType

State = Literal["idle", "awaiting_list", "collecting", "need_pin", "parsing", "quoted", "awaiting_payment"]
Command_ = Literal["cancel", "help", "agent"]

COMMAND_WORDS: dict[str, Command_] = {
    "cancel": "cancel",
    "stop": "cancel",
    "cancel order": "cancel",
    "help": "help",
    "menu": "help",
    "agent": "agent",
    "human": "agent",
    "person": "agent",
    "customer care": "agent",
}


def command_word(event: InboundEvent) -> Command_ | None:
    if event.kind != "text":
        return None
    return COMMAND_WORDS.get((event.text or "").strip().lower().strip(".!?"))


InternalKind = Literal[
    "pin_timeout",  # the pin wait after a list ran out
    "parse_slow",  # parsing is taking longer than the ack threshold
    "quoted",  # a quote (or requote) is ready: data = quote view
    "parse_failed",  # nothing in the list could be used
    "voice_rejected",  # data = {"reason": ...}
    "confirmed",  # data = {"code", "vehicle_label", "total_kobo", "order_link", "payment_message"}
    "refreshed",  # the quote had expired at confirm: data = quote view
    "unavailable",  # SupplyCheck said no
    "order_closed",  # the order expired or was cancelled elsewhere
]


@dataclass(frozen=True)
class Internal:
    kind: InternalKind
    run_id: str
    data: dict[str, Any] = field(default_factory=dict)


Event = InboundEvent | Internal


@dataclass(frozen=True)
class Facts:
    has_items: bool = False  # the text holds at least one item or spend amount (rules only)
    in_zone: bool | None = None  # for a location pin
    handover_open: bool = False  # a person is handling this chat
    redirect_allowed: bool = True  # no off-topic redirect in the last 10 minutes


@dataclass(frozen=True)
class Config:
    welcome: t.WelcomeInfo
    settings: SettingsView
    markets: tuple[MarketInfo, ...]
    budget: int = 6
    pin_wait_seconds: int = 45
    ack_after_seconds: int = 25


# ---- commands ----


@dataclass(frozen=True)
class RecordConsent:
    pass


@dataclass(frozen=True)
class AddLead:
    lat: float
    lng: float
    landmark: str | None


@dataclass(frozen=True)
class StartTimer:
    kind: Literal["pin_timeout", "parse_slow"]
    seconds: int
    run_id: str


@dataclass(frozen=True)
class ParseAndQuote:
    """Parse the drafted list and create the order (draft -> quoted), or requote it."""

    run_id: str
    draft: dict[str, Any]
    changes: str | None = None  # text to merge into an existing order's list


@dataclass(frozen=True)
class Transcribe:
    run_id: str
    media_public_id: str


@dataclass(frozen=True)
class Confirm:
    run_id: str
    vehicle: str


@dataclass(frozen=True)
class CancelOrder:
    pass


@dataclass(frozen=True)
class Handover:
    pass


@dataclass(frozen=True)
class RecordRedirect:
    pass


@dataclass(frozen=True)
class BudgetExceeded:
    purpose: str


Command = (
    RecordConsent
    | AddLead
    | StartTimer
    | ParseAndQuote
    | Transcribe
    | Confirm
    | CancelOrder
    | Handover
    | RecordRedirect
    | BudgetExceeded
)


@dataclass(frozen=True)
class Outgoing:
    reply: Reply
    billed_to: str  # templates.ORDER (counts toward the budget) or templates.RUNNS
    run_id: str | None
    seq: int  # position in the run, for the outbox idempotency key


# Budget kept free when sending a reply of this purpose (see the module docstring).
RESERVE: dict[str, int] = {"welcome": 0, "confirmed": 0, "cancelled": 0, "quote": 1, "unavailable": 1}
SIDE_RESERVE = 3


@dataclass
class Step:
    state: State
    ctx: dict[str, Any]
    commands: list[Command] = field(default_factory=list)
    replies: list[Outgoing] = field(default_factory=list)

    def say(self, reply: Reply, budget: int, *, billed_to: str = t.ORDER) -> None:
        run = self.ctx.get("run_id")
        seq = int(self.ctx.get("seq", 0)) + 1
        self.ctx["seq"] = seq
        if billed_to == t.ORDER:
            used = int(self.ctx.get("sent", 0))
            if used + RESERVE.get(reply.purpose, SIDE_RESERVE) >= budget:
                self.commands.append(BudgetExceeded(reply.purpose))
                return
            self.ctx["sent"] = used + 1
        self.replies.append(Outgoing(reply, billed_to, run, seq))


def new_run(ctx: dict[str, Any]) -> dict[str, Any]:
    """A fresh order attempt. Consent survives; everything else starts over."""
    return {"run_id": uuid.uuid4().hex, "sent": 0, "seq": 0, "draft": {}, "consented": bool(ctx.get("consented"))}


def _missing(draft: dict[str, Any]) -> tuple[str, ...]:
    return tuple(name for name, key in (("list", "list_text"), ("pin", "delivery")) if not draft.get(key))


async def step(
    state: State,
    ctx: dict[str, Any],
    event: Event,
    facts: Facts,
    cfg: Config,
    run_type: RunType,
) -> Step:
    out = Step(state=state, ctx=dict(ctx))
    if isinstance(event, Internal):
        _internal(out, event, cfg, run_type)
        return out
    await _inbound(out, event, facts, cfg, run_type)
    return out


# ---- inbound ----


async def _inbound(out: Step, event: InboundEvent, facts: Facts, cfg: Config, rt: RunType) -> None:
    command = command_word(event)
    if command == "help":
        out.say(t.text(t.HELP, "help"), cfg.budget, billed_to=t.RUNNS)
        return
    if command == "agent":
        if not facts.handover_open:
            out.commands.append(Handover())
            out.say(t.text(t.HANDOVER, "handover"), cfg.budget, billed_to=t.RUNNS)
        return
    if command == "cancel":
        _cancel(out, cfg)
        return
    if facts.handover_open:
        return  # a person is handling the chat: the bot stays quiet except for "cancel"

    if out.state == "idle":
        out.ctx = new_run(out.ctx)
        out.say(t.welcome(cfg.welcome), cfg.budget)
        out.state = "awaiting_list"
        # The first message may already be the list or the pin: keep it.
        if event.kind == "location" or (event.kind in ("text", "transcript") and facts.has_items):
            await _collect(out, event, facts, cfg, rt)
        return

    if out.state in ("awaiting_list", "collecting", "need_pin"):
        if event.kind == "media" and event.media_public_id:
            out.commands.append(Transcribe(out.ctx["run_id"], event.media_public_id))
            return
        if event.kind in ("text", "transcript") and not facts.has_items:
            _redirect(out, facts, cfg)
            return
        await _collect(out, event, facts, cfg, rt)
        return

    if out.state == "parsing":
        return  # the list is being worked on; the quote answers whatever came in

    if out.state == "quoted":
        if event.kind == "choice" and (event.choice_id or "").startswith(t.OPTION_PREFIX):
            vehicle = (event.choice_id or "").removeprefix(t.OPTION_PREFIX)
            out.commands.append(Confirm(out.ctx["run_id"], vehicle))
            return
        if event.kind == "choice" and event.choice_id == t.EDIT_CHOICE:
            out.say(t.text(t.EDIT_PROMPT, "edit_prompt"), cfg.budget)
            return
        if event.kind == "media" and event.media_public_id:
            out.commands.append(Transcribe(out.ctx["run_id"], event.media_public_id))
            return
        if event.kind in ("text", "transcript") and facts.has_items:
            out.commands.append(ParseAndQuote(out.ctx["run_id"], dict(out.ctx.get("draft", {})), changes=event.text))
            out.commands.append(StartTimer("parse_slow", cfg.ack_after_seconds, out.ctx["run_id"]))
            out.state = "parsing"
            return
        if event.kind in ("text", "transcript"):
            _redirect(out, facts, cfg)
        return

    if out.state == "awaiting_payment" and event.kind in ("text", "transcript") and not facts.has_items:
        _redirect(out, facts, cfg)


async def _collect(out: Step, event: InboundEvent, facts: Facts, cfg: Config, rt: RunType) -> None:
    if event.kind == "location" and facts.in_zone is False:
        out.commands.append(AddLead(event.lat or 0.0, event.lng or 0.0, event.place_name))
        out.say(t.text(t.OUTSIDE_ZONE, "outside_zone"), cfg.budget)
        out.state = "idle"
        return
    intake_ctx = IntakeContext(settings=cfg.settings, draft=out.ctx.get("draft", {}), markets=cfg.markets)
    result = await rt.whatsapp_intake(intake_ctx, event)
    if result.cancelled:
        _cancel(out, cfg)
        return
    out.ctx["draft"] = result.draft
    if not out.ctx.get("consented"):
        out.ctx["consented"] = True
        out.commands.append(RecordConsent())
    missing = _missing(result.draft)
    if not missing:
        _start_parse(out, cfg)
    elif missing == ("pin",):
        if out.state == "need_pin":
            return  # already asked once; more list lines just wait for the pin
        if not out.ctx.get("pin_timer"):
            out.ctx["pin_timer"] = True
            out.commands.append(StartTimer("pin_timeout", cfg.pin_wait_seconds, out.ctx["run_id"]))
        out.state = "collecting"
    else:
        out.state = "collecting"


def _start_parse(out: Step, cfg: Config) -> None:
    out.commands.append(ParseAndQuote(out.ctx["run_id"], dict(out.ctx["draft"])))
    out.commands.append(StartTimer("parse_slow", cfg.ack_after_seconds, out.ctx["run_id"]))
    out.state = "parsing"


def _redirect(out: Step, facts: Facts, cfg: Config) -> None:
    if facts.redirect_allowed:
        out.commands.append(RecordRedirect())
        out.say(t.text(t.REDIRECT, "redirect"), cfg.budget, billed_to=t.RUNNS)


def _cancel(out: Step, cfg: Config) -> None:
    if out.state in ("parsing", "quoted", "awaiting_payment") or out.ctx.get("order_id"):
        out.commands.append(CancelOrder())
        out.say(t.text(t.CANCELLED, "cancelled"), cfg.budget)
    elif out.state in ("awaiting_list", "collecting", "need_pin"):
        out.say(t.text(t.CANCELLED, "cancelled"), cfg.budget)
    else:
        out.say(t.text(t.NOTHING_TO_CANCEL, "nothing_to_cancel"), cfg.budget, billed_to=t.RUNNS)
    out.state = "idle"
    out.ctx = {"consented": bool(out.ctx.get("consented"))}


# ---- results fed back by the runner ----


def _internal(out: Step, event: Internal, cfg: Config, rt: RunType) -> None:
    if event.run_id != out.ctx.get("run_id"):
        return  # a timer or job from an earlier run: ignore
    kind = event.kind
    if kind == "pin_timeout":
        if out.state == "collecting" and _missing(out.ctx.get("draft", {})) == ("pin",):
            out.say(t.text(rt.copy.whatsapp["ask_pin"], "ask_pin"), cfg.budget)
            out.state = "need_pin"
    elif kind == "parse_slow":
        if out.state == "parsing" and not out.ctx.get("ack_sent"):
            out.ctx["ack_sent"] = True
            out.say(t.text(t.PARSE_ACK, "parse_ack"), cfg.budget)
    elif kind in ("quoted", "refreshed"):
        if out.state in ("parsing", "quoted"):
            out.ctx["order_id"] = event.data.get("order_id")
            out.say(t.quote(event.data, refreshed=kind == "refreshed"), cfg.budget)
            out.state = "quoted"
    elif kind == "parse_failed":
        if out.state == "parsing":
            out.say(t.text(t.UNPARSEABLE, "unparseable"), cfg.budget)
            draft = dict(out.ctx.get("draft", {}))
            draft.pop("list_text", None)
            out.ctx["draft"] = draft
            out.state = "quoted" if out.ctx.get("order_id") else "collecting"
    elif kind == "voice_rejected":
        if not out.ctx.get("voice_reject_sent"):
            out.ctx["voice_reject_sent"] = True
            reason = str(event.data.get("reason", ""))
            out.say(t.text(t.VOICE_REJECTED.get(reason, t.VOICE_REJECTED_DEFAULT), "voice_rejected"), cfg.budget)
    elif kind == "confirmed":
        if out.state == "quoted":
            d = event.data
            reply = t.confirmed(d["code"], d["vehicle_label"], d["total_kobo"], d["order_link"], d["payment_message"])
            out.say(reply, cfg.budget)
            out.state = "awaiting_payment"
    elif kind == "unavailable":
        if out.state == "quoted":
            out.say(t.text(t.UNAVAILABLE, "unavailable"), cfg.budget)
    elif kind == "order_closed":
        if event.data.get("notify"):
            out.say(t.text(t.EXPIRED, "expired"), cfg.budget)
        out.state = "idle"
        out.ctx = {"consented": bool(out.ctx.get("consented"))}
