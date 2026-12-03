"""What a customer tells us for a market run (stored in `orders.details`, version 1)."""

from __future__ import annotations

import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.runtypes.base import Place

NEAREST = "nearest"


class ItemRequest(BaseModel):
    """One requested item. `cap_kobo` makes it Type A (spend up to); otherwise Type B by quantity."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    text: Annotated[str, Field(min_length=1, max_length=160)]
    item_id: uuid.UUID | None = None  # price-index item, when matched
    quantity_milli: Annotated[int, Field(gt=0, le=1_000_000)] | None = None
    unit: Annotated[str, Field(max_length=40)] | None = None
    cap_kobo: Annotated[int, Field(gt=0, le=100_000_000)] | None = None

    @model_validator(mode="after")
    def _one_kind(self) -> ItemRequest:
        if self.cap_kobo is not None and self.quantity_milli is not None:
            raise ValueError("an item has either a spend cap or a quantity, not both")
        return self


class MarketIntakeV1(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # Internal, set by the system only: "nearest" until an agent is matched, then that
    # agent's nearest market (the shopping area). Customers never send or see it.
    market: Annotated[str, Field(min_length=1, max_length=64)] = NEAREST
    delivery: Place
    items: Annotated[list[ItemRequest], Field(max_length=100)] = []
    slot: Annotated[str, Field(max_length=32)] | None = None


class WhatsAppDraft(BaseModel):
    """What the WhatsApp conversation has gathered before the list is parsed."""

    model_config = ConfigDict(extra="ignore")

    list_text: str | None = None
    delivery: Place | None = None
