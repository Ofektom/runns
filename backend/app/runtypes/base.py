"""The run-type contract. A new kind of run is a new package under `app/runtypes/` that
implements `RunType` and calls `registry.register()`; the ordering core, pricing and
channels never import a concrete run type.

Money is integer kobo throughout. Run types compute item lines, measures, allowed
vehicles and fee lines; the core adds the service fee (`app.pricing.quote`).
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.catalog.config_store import FeeRules, SettingsView
from app.catalog.fee_rules import _Rule
from app.catalog.maps import MapsProvider, MarketInfo
from app.catalog.price_index import PriceIndex
from app.conversation.messages import InboundEvent, Reply

FieldKind = Literal["location", "slot", "item_list", "text", "choice", "money"]
FIELD_KINDS: tuple[str, ...] = ("location", "slot", "item_list", "text", "choice", "money")
LegKind = Literal["shop", "deliver", "shop_deliver"]
ItemKind = Literal["A", "B", "unpriced"]

# Blockers a quote can carry; checkout is refused while any is present.
Blocker = Literal["no_items", "too_many_items", "unpriced_items", "min_basket", "no_vehicle"]


class Place(BaseModel):
    """A pin (the customer's own coordinates) plus a landmark ("opposite the church"), the
    address text the customer confirmed, and a Google place_id when they picked a suggestion.
    No other Google content is ever stored."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    landmark: str | None = Field(default=None, max_length=200)
    address_text: str | None = Field(default=None, max_length=200)
    place_id: str | None = Field(default=None, max_length=255)


# ---- forms (web) ----


class FormOption(BaseModel):
    model_config = ConfigDict(frozen=True)

    value: str
    label: str
    description: str | None = None


class FormField(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    kind: FieldKind
    label: str
    required: bool = True
    help: str | None = None
    options: tuple[FormOption, ...] = ()


class FormSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    fields: tuple[FormField, ...]


# ---- copy ----


@dataclass(frozen=True)
class CopyPack:
    """Customer-facing words for one run type. Scanned for banned words and Meta limits."""

    name: str  # "Market run" (≤ 24 characters: it is a WhatsApp list row title)
    description: str  # one line (≤ 72 characters)
    web: Mapping[str, str] = field(default_factory=dict)
    whatsapp: Mapping[str, str] = field(default_factory=dict)
    vehicles: Mapping[str, str] = field(default_factory=dict)  # vehicle class -> label

    def all_text(self) -> list[str]:
        return [self.name, self.description, *self.web.values(), *self.whatsapp.values(), *self.vehicles.values()]


# ---- quoting ----


@dataclass(frozen=True)
class PricingContext:
    settings: SettingsView
    rules: FeeRules
    index: PriceIndex
    markets: tuple[MarketInfo, ...]
    maps: MapsProvider


@dataclass(frozen=True)
class Measures:
    distance_m: int
    weight_g: int


@dataclass(frozen=True)
class Requirements:
    vehicles: tuple[str, ...]  # allowed vehicle classes, cheapest first
    capabilities: tuple[str, ...] = ()  # what the agent must be able to do (Phase 4 matching)
    hidden: Mapping[str, str] = field(default_factory=dict)  # vehicle class -> copy key saying why


@dataclass(frozen=True)
class ItemLine:
    """One line of the order; maps one-to-one onto `order_items`."""

    position: int
    name: str
    kind: ItemKind
    raw_text: str | None = None
    price_index_item_id: uuid.UUID | None = None
    cap_kobo: int | None = None  # Type A: the most the agent may spend
    quantity_milli: int | None = None  # Type B: quantity × 1000
    unit: str | None = None
    unit_price_kobo: int | None = None
    buffer_kobo: int | None = None
    est_kobo: int | None = None  # Type B: estimate including the buffer
    est_weight_g: int | None = None
    is_sample: bool = False
    stale_price: bool = False
    price_basis: str | None = None  # "market" | "uyo" | "stale" (None: no index price)

    @property
    def budget_kobo(self) -> int:
        """Money this line adds to the basket (released to the agent)."""
        return self.cap_kobo or self.est_kobo or 0


@dataclass(frozen=True)
class QuoteOption:
    """One way to do the run, before the service fee (the core adds it)."""

    vehicle: str
    label: str
    shopping_fee_kobo: int
    delivery_fee_kobo: int
    earners: int = 1


@dataclass(frozen=True)
class Quote:
    lines: tuple[ItemLine, ...]
    measures: Measures
    options: tuple[QuoteOption, ...]
    basket_kobo: int
    blockers: tuple[Blocker, ...] = ()
    notes: tuple[str, ...] = ()  # customer-facing notes (why a vehicle is not offered)
    market_id: uuid.UUID | None = None
    market_slug: str | None = None
    market_choice: str | None = None  # internal: "nearest" before matching, else the matched market
    is_sample: bool = False


@dataclass(frozen=True)
class LegSpec:
    seq: int
    kind: LegKind
    vehicle: str  # foot, bicycle, motorbike, or "open" (chosen at hand-off)


@dataclass(frozen=True)
class TrancheStep:
    amount_kobo: int
    unlocked_by: str  # milestone code: M1 (market check-in), M2 (photo + price proof)


@dataclass(frozen=True)
class ReleasePlan:
    """How item money is released to the agent; Phase 3 executes it."""

    tier: str
    tranches: tuple[TrancheStep, ...]

    @property
    def total_kobo(self) -> int:
        return sum(t.amount_kobo for t in self.tranches)


# ---- WhatsApp intake ----


@dataclass(frozen=True)
class IntakeContext:
    settings: SettingsView
    draft: Mapping[str, Any]  # what the conversation has gathered so far for this run type
    markets: tuple[MarketInfo, ...] = ()


@dataclass(frozen=True)
class IntakeResult:
    draft: dict[str, Any]
    missing: tuple[str, ...] = ()  # e.g. ("list", "pin"); empty when ready to parse and quote
    replies: tuple[Reply, ...] = ()
    cancelled: bool = False


# ---- the contract ----


class RunType(ABC):
    key: ClassVar[str]
    name: ClassVar[str]
    intake_version: ClassVar[int]
    Intake: ClassVar[type[BaseModel]]
    copy: ClassVar[CopyPack]
    # Fee-rule codes this type adds, with their shape; registered when the type is.
    fee_rule_models: ClassVar[Mapping[str, type[_Rule]]] = {}
    # Seed values for those codes (inserted as data, never read in production code).
    fee_rule_defaults: ClassVar[Mapping[str, dict[str, Any]]] = {}

    @abstractmethod
    def web_form(self) -> FormSpec: ...

    @abstractmethod
    def delivery_place(self, intake: Any) -> Place:
        """Where the order ends; the core finds the zone (and its fee rules) from it."""

    def slot_key(self, intake: Any) -> str | None:
        """The delivery slot asked for, if the intake has one (None: the first slot)."""
        slot = getattr(intake, "slot", None)
        return slot if isinstance(slot, str) else None

    @abstractmethod
    def requirements(self, intake: Any, measures: Measures, settings: SettingsView) -> Requirements: ...

    @abstractmethod
    def quote(self, intake: Any, ctx: PricingContext) -> Quote: ...

    @abstractmethod
    def legs(self, intake: Any, vehicle: str) -> list[LegSpec]: ...

    @abstractmethod
    def release_plan(self, intake: Any, quote: Quote, settings: SettingsView) -> ReleasePlan: ...

    @abstractmethod
    def contract_sample(self) -> dict[str, Any]:
        """A valid intake (current version) used by the contract suite."""

    async def whatsapp_intake(self, ctx: IntakeContext, event: InboundEvent) -> IntakeResult:
        """Consume one event. Default: the type isn't offered on WhatsApp yet."""
        if event.is_cancel:
            return IntakeResult(draft={}, cancelled=True)
        body = self.copy.whatsapp.get("not_on_whatsapp", f"{self.name} isn't available on WhatsApp yet.")
        return IntakeResult(draft=dict(ctx.draft), missing=("unsupported",), replies=(Reply(body=body),))

    def upgrade_details(self, details: dict[str, Any], from_version: int) -> dict[str, Any]:
        """Turn stored details of an older intake version into the current shape."""
        if from_version != self.intake_version:
            raise ValueError(f"{self.key}: no upgrade from intake version {from_version}")
        return details

    def parse_details(self, details: Mapping[str, Any], version: int | None = None) -> BaseModel:
        current = self.upgrade_details(dict(details), version or self.intake_version)
        return self.Intake.model_validate(current)
