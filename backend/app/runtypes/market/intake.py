"""What a customer tells us for a market run (stored in `orders.details`, version 1)."""

from __future__ import annotations

import uuid
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.runtypes.base import Place

NEAREST = "nearest"


class BuyFrom(BaseModel):
    """A place the customer wants the items bought from (4B §3.17). Optional: without it the
    agent buys wherever the list and budget are met. Later, a courier's pickup."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    label: Annotated[str, Field(min_length=2, max_length=120)]
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    place_id: Annotated[str, Field(max_length=255)] | None = None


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

    # Before 4B §3.17 the system set a shopping market here; it is ignored now (old orders keep it).
    market: Annotated[str, Field(min_length=1, max_length=64)] = NEAREST
    delivery: Place
    buy_from: BuyFrom | None = None
    items: Annotated[list[ItemRequest], Field(max_length=100)] = []
    slot: Annotated[str, Field(max_length=32)] | None = None


class WhatsAppDraft(BaseModel):
    """What the WhatsApp conversation has gathered before the list is parsed."""

    model_config = ConfigDict(extra="ignore")

    list_text: str | None = None
    delivery: Place | None = None
