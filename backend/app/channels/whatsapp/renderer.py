"""Render a channel-neutral `Reply` as a Cloud API message payload, within Meta's limits."""

from __future__ import annotations

from typing import Any

from app.channels.whatsapp import limits as L
from app.conversation.messages import Reply


def render_template(name: str, params: tuple[str, ...], to: str, button_payload: str | None = None) -> dict[str, Any]:
    """A pre-approved template (English), for when the 24-hour window is closed."""
    components: list[dict[str, Any]] = [
        {"type": "body", "parameters": [{"type": "text", "text": p[: L.TEMPLATE_PARAM]} for p in params]}
    ]
    if button_payload:
        components.append(
            {"type": "button", "sub_type": "quick_reply", "index": "0",
             "parameters": [{"type": "payload", "payload": button_payload[: L.BUTTON_ID]}]}
        )  # fmt: skip
    return {
        "messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "template",
        "template": {"name": name, "language": {"code": "en"}, "components": components},
    }  # fmt: skip


def render(reply: Reply, to: str) -> dict[str, Any]:
    """`to` is the customer's number without "+" (Meta's wa_id)."""
    base: dict[str, Any] = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to}
    body = L.require(reply.body, "message body")
    if reply.kind == "text":
        L.check(body, L.TEXT_BODY, "text body")
        return {**base, "type": "text", "text": {"body": body, "preview_url": "http" in body}}

    L.check(body, L.INTERACTIVE_BODY, "interactive body")
    L.check(reply.header, L.HEADER, "header")
    interactive: dict[str, Any] = {"body": {"text": body}}
    if reply.header:
        interactive["header"] = {"type": "text", "text": reply.header}

    if reply.kind == "location_request":  # "Send location" button (agents in WhatsApp mode)
        interactive.update(type="location_request_message", action={"name": "send_location"})
        return {**base, "type": "interactive", "interactive": interactive}

    if reply.kind == "buttons":
        if not 1 <= len(reply.choices) <= L.BUTTONS:
            raise L.LimitError(f"{len(reply.choices)} reply buttons; WhatsApp allows 1 to {L.BUTTONS}")
        buttons = []
        for choice in reply.choices:
            L.check(L.require(choice.title, "button title"), L.BUTTON_TITLE, "button title")
            L.check(choice.id, L.BUTTON_ID, "button id")
            buttons.append({"type": "reply", "reply": {"id": choice.id, "title": choice.title}})
        interactive.update(type="button", action={"buttons": buttons})
        return {**base, "type": "interactive", "interactive": interactive}

    if reply.kind == "list":
        if not 1 <= len(reply.choices) <= L.LIST_ROWS:
            raise L.LimitError(f"{len(reply.choices)} list rows; WhatsApp allows 1 to {L.LIST_ROWS}")
        label = L.require(reply.button_label, "list button label")
        L.check(label, L.LIST_BUTTON, "list button label")
        rows = []
        for choice in reply.choices:
            L.check(L.require(choice.title, "row title"), L.ROW_TITLE, "row title")
            L.check(choice.description, L.ROW_DESCRIPTION, "row description")
            L.check(choice.id, L.ROW_ID, "row id")
            row = {"id": choice.id, "title": choice.title}
            if choice.description:
                row["description"] = choice.description
            rows.append(row)
        interactive.update(type="list", action={"button": label, "sections": [{"title": label[:24], "rows": rows}]})
        return {**base, "type": "interactive", "interactive": interactive}

    raise L.LimitError(f"unknown reply kind {reply.kind}")
