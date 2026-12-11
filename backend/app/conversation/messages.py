"""Channel-neutral inbound events and replies.

Channels turn what they receive into `InboundEvent`s and render `Reply` objects in their
own format (the WhatsApp renderer enforces Meta's limits). Run types and the
conversation engine see only these, never a channel's payloads.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

EventKind = Literal["text", "transcript", "location", "choice", "media"]
ReplyKind = Literal["text", "buttons", "list", "location_request"]

CANCEL_WORDS = frozenset({"cancel", "stop", "cancel order"})


@dataclass(frozen=True)
class InboundEvent:
    kind: EventKind
    text: str | None = None  # typed text, or a voice-note transcript
    lat: float | None = None
    lng: float | None = None
    place_name: str | None = None  # name or address sent with a location pin
    choice_id: str | None = None  # id of a tapped button or list row
    media_public_id: str | None = None

    @property
    def is_cancel(self) -> bool:
        return self.kind == "text" and (self.text or "").strip().lower() in CANCEL_WORDS


@dataclass(frozen=True)
class Choice:
    id: str
    title: str
    description: str | None = None


@dataclass(frozen=True)
class Reply:
    body: str
    kind: ReplyKind = "text"
    choices: tuple[Choice, ...] = ()
    header: str | None = None
    button_label: str | None = None  # the button that opens a list message
    link: str | None = None
    purpose: str = "reply"  # used in the outbox idempotency key and message logs
    data: dict[str, str] = field(default_factory=dict)
