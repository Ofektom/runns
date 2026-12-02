"""OrderService: the one entry point both channels use to create, quote, confirm, cancel
and expire orders. It reaches run types only through the registry, prices through
`app.pricing`, and changes status only through `state_machine.transition()`.

Every method works inside the caller's session; the caller commits (one request or job
= one transaction).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

import structlog
from geoalchemy2 import WKTElement
from pydantic import BaseModel, ValidationError
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView, load_fee_rules, load_settings
from app.catalog.maps import GeoPoint, MapsProvider, StraightLineMaps, load_markets, zone_for
from app.catalog.price_index import get_index
from app.core.ids import uuid7
from app.orders import slots
from app.orders.agents import AgentCard, AgentDirectory, SampleAgentDirectory
from app.orders.models import Order, OrderAccessToken, OrderItem, OrderLeg, OrderQuote, OrderStatus
from app.orders.state_machine import (
    SYSTEM,
    Actor,
    DeferredJob,
    OrderEventName,
    TransitionError,
    lock_order,
    transition,
)
from app.orders.supply import StubSupplyCheck, SupplyCheck
from app.orders.tokens import hash_token, new_token
from app.payments.base import NotLiveProvider, PaymentProvider, PaymentStart
from app.pricing.quote import price_options
from app.pricing.service_fee import Channel
from app.runtypes import registry
from app.runtypes.base import PricingContext, RunType

log = structlog.get_logger(__name__)

EXPIRE_QUOTE_TASK = "orders.expire_quote"
EXPIRE_PAYMENT_TASK = "orders.expire_payment"
CHANNELS: tuple[str, ...] = ("web", "whatsapp")


class OrderError(Exception):
    """A refusal the channel shows to the customer. `code` is stable; channels map it to copy."""

    def __init__(self, code: str, message: str, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.extra = extra


@dataclass(frozen=True)
class QuoteResult:
    order: Order
    quote: OrderQuote
    quote_token: str  # for the read-only /q/{token} page
    draft_token: str | None = None  # only when the order was just created


@dataclass(frozen=True)
class ConfirmResult:
    outcome: Literal["confirmed", "refreshed", "unavailable"]
    order: Order
    order_token: str | None = None  # /o/{token}, when confirmed
    refreshed: QuoteResult | None = None  # the new quote, when the old one had expired
    reason: str | None = None


class OrderService:
    def __init__(
        self,
        session: AsyncSession,
        *,
        supply: SupplyCheck | None = None,
        agents: AgentDirectory | None = None,
        payments: PaymentProvider | None = None,
        maps: MapsProvider | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.session = session
        self.supply = supply or StubSupplyCheck()
        self.agents = agents or SampleAgentDirectory()
        self.payments = payments or NotLiveProvider()
        self._maps = maps
        self.now = clock or (lambda: datetime.now(UTC))
        self._settings: SettingsView | None = None

    # ---- helpers ----

    async def settings(self) -> SettingsView:
        if self._settings is None:
            self._settings = await load_settings(self.session)
        return self._settings

    async def _context(self, zone_id: uuid.UUID | None) -> PricingContext:
        settings = await self.settings()
        return PricingContext(
            settings=settings,
            rules=await load_fee_rules(self.session, zone_id, self.now()),
            index=await get_index(self.session, settings),
            markets=await load_markets(self.session),
            maps=self._maps or StraightLineMaps.from_settings(settings),
        )

    async def _run_type(self, key: str) -> RunType:
        if not registry.is_enabled(key, await self.settings()):
            raise OrderError("run_type_unavailable", f"{key} runs are not available")
        return registry.get(key)

    @staticmethod
    def _intake(rt: RunType, details: dict[str, Any], version: int | None = None) -> BaseModel:
        try:
            return rt.parse_details(details, version)
        except ValidationError as exc:
            errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
            raise OrderError("invalid_details", "the order details are not valid", errors=errors) from None

    async def _apply_details(self, order: Order, rt: RunType, intake: BaseModel) -> None:
        place = rt.delivery_place(intake)
        zone = await zone_for(self.session, GeoPoint(place.lat, place.lng))
        if zone is None:
            raise OrderError("outside_zone", "we don't deliver there yet", lat=place.lat, lng=place.lng)
        try:
            slot = slots.resolve_slot(rt.slot_key(intake), self.now(), await self.settings())
        except slots.UnknownSlot:
            raise OrderError("unknown_slot", "that delivery time isn't available") from None
        order.details = intake.model_dump(mode="json")
        order.details_version = rt.intake_version
        order.zone_id = zone
        order.delivery_point = WKTElement(f"POINT({place.lng} {place.lat})", srid=4326)
        order.landmark = place.landmark
        order.slot_key, order.slot_date = slot.key, slot.date

    async def _current_quote(self, order: Order) -> OrderQuote:
        if order.current_quote_id is None:
            raise OrderError("not_quoted", "this order has no quote yet")
        return await self.session.get_one(OrderQuote, order.current_quote_id)

    async def _get(self, order_id: uuid.UUID) -> Order:
        order = await self.session.get(Order, order_id)
        if order is None:
            raise OrderError("not_found", "order not found")
        return order

    async def _lock(self, order_id: uuid.UUID) -> Order:
        try:
            return await lock_order(self.session, order_id)
        except TransitionError:
            raise OrderError("not_found", "order not found") from None

    async def _issue_token(self, order: Order, kind: Literal["draft", "order"]) -> str:
        token, digest = new_token()
        self.session.add(OrderAccessToken(order_id=order.id, token_hash=digest, kind=kind))
        return token

    # ---- quoting ----

    async def create(
        self,
        run_type: str,
        details: dict[str, Any],
        channel: Channel,
        actor: Actor,
        *,
        customer_id: uuid.UUID | None = None,
    ) -> QuoteResult:
        """Create a draft and quote it (draft → quoted). Returns a draft token for the web cookie."""
        if channel not in CHANNELS:
            raise ValueError(f"unknown channel {channel}")
        rt = await self._run_type(run_type)
        intake = self._intake(rt, details)
        order = Order(id=uuid7(), run_type=rt.key, channel=channel, customer_id=customer_id, status=OrderStatus.draft)
        await self._apply_details(order, rt, intake)
        self.session.add(order)
        await self.session.flush()
        await self.session.refresh(order, ["code"])
        draft_token = await self._issue_token(order, "draft")
        result = await self._quote(order, rt, intake, OrderEventName.quote, actor)
        return QuoteResult(result.order, result.quote, result.quote_token, draft_token)

    async def update(self, order_id: uuid.UUID, actor: Actor, *, details: dict[str, Any] | None = None) -> QuoteResult:
        """New details (an edited list, a new pin), or a plain refresh: a new quote version."""
        order = await self._lock(order_id)
        if order.status != OrderStatus.quoted:
            raise OrderError("not_editable", f"an order that is {order.status} can't be changed", status=order.status)
        rt = registry.get(order.run_type)
        if details is not None:
            intake = self._intake(rt, details)
            await self._apply_details(order, rt, intake)
        else:
            intake = self._intake(rt, order.details, order.details_version)
        return await self._quote(order, rt, intake, OrderEventName.requote, actor)

    async def _quote(
        self, order: Order, rt: RunType, intake: BaseModel, event: OrderEventName, actor: Actor
    ) -> QuoteResult:
        ctx = await self._context(order.zone_id)
        quote = rt.quote(intake, ctx)
        priced = price_options(quote, cast(Channel, order.channel), ctx.settings, ctx.rules)
        offered = {p.vehicle: p for p in priced}
        keep = order.vehicle_class if order.vehicle_class in offered else None

        now = self.now()
        token, digest = new_token()
        version = order.quote_version + 1
        row = OrderQuote(
            id=uuid7(),
            order_id=order.id,
            version=version,
            channel=order.channel,
            options=[p.to_json() for p in priced],
            selected_option=keep,
            fee_rule_versions=ctx.rules.versions(),
            summary={
                "basket_kobo": quote.basket_kobo,
                "distance_m": quote.measures.distance_m,
                "weight_g": quote.measures.weight_g,
                "blockers": list(quote.blockers),
                "notes": list(quote.notes),
                "market_slug": quote.market_slug,
                "items": len(quote.lines),
            },
            is_sample=quote.is_sample,
            token_hash=digest,
            expires_at=now + timedelta(minutes=ctx.settings.get_int("orders.quote_ttl_minutes")),
        )
        self.session.add(row)

        await self.session.execute(delete(OrderItem).where(OrderItem.order_id == order.id))
        for line in quote.lines:
            self.session.add(
                OrderItem(
                    order_id=order.id,
                    position=line.position,
                    price_index_item_id=line.price_index_item_id,
                    raw_text=line.raw_text,
                    name=line.name[:160],
                    kind=line.kind,
                    cap_kobo=line.cap_kobo,
                    quantity_milli=line.quantity_milli,
                    unit=line.unit,
                    unit_price_kobo=line.unit_price_kobo,
                    buffer_kobo=line.buffer_kobo,
                    est_kobo=line.est_kobo,
                    est_weight_g=line.est_weight_g,
                )
            )
        order.market_id = quote.market_id
        order.market_choice = quote.market_choice
        order.distance_m = quote.measures.distance_m
        order.basket_kobo = quote.basket_kobo
        order.vehicle_class = keep
        order.total_kobo = offered[keep].total_kobo if keep else None
        order.quote_version = version
        order.is_sample = quote.is_sample
        await self.session.flush()
        order.current_quote_id = row.id

        expiry = DeferredJob(
            EXPIRE_QUOTE_TASK, {"order_id": str(order.id), "version": version}, scheduled_at=row.expires_at
        )
        await transition(self.session, order.id, event, actor, data={"quote_version": version}, jobs=(expiry,))
        if quote.is_sample:
            log.info("quote_built", tag="[SAMPLE]", order=order.code, version=version, basket=quote.basket_kobo)
        return QuoteResult(order, row, token)

    # ---- choices ----

    async def select(
        self,
        order_id: uuid.UUID,
        actor: Actor,
        *,
        vehicle: str | None = None,
        agent_ref: str | None = None,
    ) -> Order:
        """Choose a vehicle option and/or an agent. Prices don't change, so no new version."""
        order = await self._lock(order_id)
        if order.status != OrderStatus.quoted:
            raise OrderError("not_editable", f"an order that is {order.status} can't be changed", status=order.status)
        quote = await self._current_quote(order)
        options = {o["vehicle"]: o for o in quote.options}
        if vehicle is not None:
            if vehicle not in options:
                raise OrderError("unknown_option", "that option isn't offered for this order", vehicle=vehicle)
            order.vehicle_class = vehicle
            order.total_kobo = int(options[vehicle]["total_kobo"])
            quote.selected_option = vehicle
        if agent_ref is not None:
            if agent_ref == "best_match":
                order.agent_preference = {"kind": "best_match"}
            else:
                if order.vehicle_class is None:
                    raise OrderError("no_option", "choose how it gets to you first")
                cards = await self.agents.available(order, order.vehicle_class)
                if agent_ref not in {c.ref for c in cards}:
                    raise OrderError("unknown_agent", "that agent isn't available")
                order.agent_preference = {"kind": "agent", "ref": agent_ref}
        await self.session.flush()
        return order

    async def available_agents(self, order_id: uuid.UUID, vehicle: str | None = None) -> list[AgentCard]:
        order = await self._get(order_id)
        chosen = vehicle or order.vehicle_class
        if chosen is None:
            raise OrderError("no_option", "choose how it gets to you first")
        return await self.agents.available(order, chosen)

    # ---- confirm, cancel, expire ----

    async def confirm(
        self,
        order_id: uuid.UUID,
        actor: Actor,
        *,
        customer_id: uuid.UUID,
        vehicle: str | None = None,
    ) -> ConfirmResult:
        """quoted → awaiting_payment, or a refreshed quote when the old one expired."""
        order = await self._lock(order_id)
        if order.status != OrderStatus.quoted:
            raise OrderError("not_quoted", f"an order that is {order.status} can't be confirmed", status=order.status)
        if vehicle is not None:
            await self.select(order_id, actor, vehicle=vehicle)
        quote = await self._current_quote(order)
        if quote.expires_at <= self.now():
            rt = registry.get(order.run_type)
            refreshed = await self._quote(
                order, rt, self._intake(rt, order.details, order.details_version), OrderEventName.requote, actor
            )
            return ConfirmResult("refreshed", order, refreshed=refreshed)
        blockers = list(quote.summary.get("blockers", []))
        if blockers:
            raise OrderError("blocked", "this order can't be checked out yet", blockers=blockers)
        if order.vehicle_class is None:
            raise OrderError("no_option", "choose how it gets to you first")
        supply = await self.supply.check(order)
        if not supply.available:
            return ConfirmResult("unavailable", order, reason=supply.reason)

        settings = await self.settings()
        rt = registry.get(order.run_type)
        intake = self._intake(rt, order.details, order.details_version)
        await self.session.execute(delete(OrderLeg).where(OrderLeg.order_id == order.id))
        for leg in rt.legs(intake, order.vehicle_class):
            self.session.add(OrderLeg(order_id=order.id, seq=leg.seq, kind=leg.kind, vehicle_class=leg.vehicle))
        order.customer_id = customer_id
        order.payment_expires_at = self.now() + timedelta(minutes=settings.get_int("orders.payment_window_minutes"))
        token = await self._issue_token(order, "order")
        expiry = DeferredJob(EXPIRE_PAYMENT_TASK, {"order_id": str(order.id)}, scheduled_at=order.payment_expires_at)
        await transition(
            self.session,
            order.id,
            OrderEventName.confirm,
            actor,
            data={"quote_version": order.quote_version, "vehicle": order.vehicle_class, "total": order.total_kobo},
            jobs=(expiry,),
        )
        return ConfirmResult("confirmed", order, order_token=token)

    async def cancel(self, order_id: uuid.UUID, actor: Actor, *, reason: str | None = None) -> Order:
        await self._lock(order_id)
        try:
            return await transition(
                self.session, order_id, OrderEventName.cancel, actor, data={"reason": reason} if reason else {}
            )
        except TransitionError as exc:
            raise OrderError("not_cancellable", str(exc), status=exc.current) from None

    async def expire_quote(self, order_id: uuid.UUID, version: int) -> bool:
        """Timer job. Acts only if the order still sits on that quote version past its expiry."""
        try:
            order = await lock_order(self.session, order_id)
        except TransitionError:
            return False
        if order.status != OrderStatus.quoted or order.quote_version != version:
            return False
        quote = await self._current_quote(order)
        if quote.expires_at > self.now():
            return False
        await transition(self.session, order_id, OrderEventName.expire, SYSTEM, data={"reason": "quote_ttl"})
        return True

    async def expire_payment(self, order_id: uuid.UUID) -> bool:
        """Timer job. Acts only if the order is still unpaid past its payment window."""
        try:
            order = await lock_order(self.session, order_id)
        except TransitionError:
            return False
        if order.status != OrderStatus.awaiting_payment:
            return False
        if order.payment_expires_at is None or order.payment_expires_at > self.now():
            return False
        await transition(self.session, order_id, OrderEventName.expire, SYSTEM, data={"reason": "unpaid"})
        return True

    async def start_payment(self, order_id: uuid.UUID) -> PaymentStart:
        order = await self._get(order_id)
        if order.status != OrderStatus.awaiting_payment:
            raise OrderError("not_payable", f"an order that is {order.status} can't be paid", status=order.status)
        return await self.payments.start_payment(order)

    # ---- lookups ----

    async def by_token(self, token: str, kind: Literal["draft", "order"] | None = None) -> Order | None:
        stmt = select(OrderAccessToken).where(
            OrderAccessToken.token_hash == hash_token(token), OrderAccessToken.revoked_at.is_(None)
        )
        if kind is not None:
            stmt = stmt.where(OrderAccessToken.kind == kind)
        access = (await self.session.execute(stmt)).scalar_one_or_none()
        return await self.session.get(Order, access.order_id) if access else None

    async def quote_by_token(self, token: str) -> OrderQuote | None:
        stmt = select(OrderQuote).where(OrderQuote.token_hash == hash_token(token))
        quote = (await self.session.execute(stmt)).scalar_one_or_none()
        if quote is None or quote.expires_at <= self.now():
            return None
        return quote

    async def public_view(self, order_id: uuid.UUID) -> dict[str, Any]:
        """What the customer's order page shows. No phone numbers, no internal costs."""
        order = await self._get(order_id)
        items = (
            await self.session.execute(
                select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.position)
            )
        ).scalars()
        quote = await self.session.get(OrderQuote, order.current_quote_id) if order.current_quote_id else None
        public_option_keys = (
            "vehicle",
            "label",
            "shopping_fee_kobo",
            "delivery_fee_kobo",
            "service_fee_kobo",
            "fees_kobo",
            "total_kobo",
            "best",
        )
        return {
            "code": order.code,
            "status": order.status.value,
            "run_type": order.run_type,
            "channel": order.channel,
            "slot": {"key": order.slot_key, "date": order.slot_date.isoformat() if order.slot_date else None},
            "landmark": order.landmark,
            "vehicle": order.vehicle_class,
            "basket_kobo": order.basket_kobo,
            "total_kobo": order.total_kobo,
            "payment_expires_at": order.payment_expires_at.isoformat() if order.payment_expires_at else None,
            "is_sample": order.is_sample,
            "items": [
                {
                    "name": i.name,
                    "kind": i.kind,
                    "cap_kobo": i.cap_kobo,
                    "quantity_milli": i.quantity_milli,
                    "unit": i.unit,
                    "est_kobo": i.est_kobo,
                }
                for i in items
            ],
            "quote": None
            if quote is None
            else {
                "version": quote.version,
                "expires_at": quote.expires_at.isoformat(),
                "options": [{k: o[k] for k in public_option_keys} for o in quote.options],
                "blockers": quote.summary.get("blockers", []),
                "notes": quote.summary.get("notes", []),
                "distance_m": quote.summary.get("distance_m"),
            },
        }
