"""Agents shop wherever the price is right, inside the order's shopping area (Phase 2.1 rules;
Phase 4 agent screens call them).

- A price or quantity off the quote needs the customer's OK, except a small difference
  (≤ min(`approvals.auto_tolerance_bp`, `approvals.auto_tolerance_cap_kobo`)) which is
  approved automatically with a chat notice.
- Leaving the shopping area needs an approved `leave_area`; the delivery fee changes only
  through one.
- An approval not answered in `approvals.ttl_minutes` expires: the item is skipped and its
  money stays held for the refund. Nothing is ever bought without approval.
- Fraud flags (for admin review, never blocking on their own): a purchase outside the area
  without approval, outside the service area, or too fast from the last one for the vehicle.
  Fixes with accuracy worse than `fraud.max_accuracy_m` are ignored.

Approval decisions and expiry take the order's row lock (the same as `transition`).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from geoalchemy2.elements import WKTElement
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import SettingsView, load_settings
from app.catalog.maps import GeoPoint, MarketInfo, great_circle_m, load_markets, zone_for
from app.chat import service as chat
from app.orders.models import Order, OrderApproval, OrderFlag, OrderItem, OrderPurchase
from app.orders.state_machine import Actor, lock_order, record_event

PRICE_KINDS = ("price_over", "quantity_change")


class PurchaseRejected(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


# ---- pure rules ----


def item_quoted_kobo(item: OrderItem) -> int:
    """What the quote set aside for this item: the cap (spend up to) or the estimate."""
    return int(item.cap_kobo or item.est_kobo or 0)


def _naira(kobo: int) -> str:
    return f"₦{kobo / 100:,.0f}" if kobo % 100 == 0 or kobo >= 10_000 else f"₦{kobo / 100:,.2f}"


def _qty(milli: int) -> str:
    whole, frac = divmod(milli, 1000)
    return f"{whole:,}" if frac == 0 else f"{milli / 1000:,.3f}".rstrip("0").rstrip(".")


def implausible(item: OrderItem, price_kobo: int, quantity_milli: int | None, settings: SettingsView) -> str | None:
    """A question for the agent when a purchase looks mistyped (Phase 4B, 0.20: rice saved as
    ₦5 for 3,000 cups), else None. Compares the unit price with the index price, the quantity
    with what the limit buys, and, without either, the total with the limit."""
    low, high = settings.get_int("purchases.min_sane_bp"), settings.get_int("purchases.max_sane_bp")
    factor = settings.get_int("purchases.max_qty_factor")
    unit = f" {item.unit}" if item.unit else ""
    said = f"{_naira(price_kobo)} for {_qty(quantity_milli)}{unit}" if quantity_milli else _naira(price_kobo)
    question = f"Check this: {said} for {item.name}?"
    index = item.unit_price_kobo
    if quantity_milli and index:
        paid_per_unit = price_kobo * 1000 / quantity_milli
        if paid_per_unit < index * low / 10_000 or paid_per_unit > index * high / 10_000:
            return question
        limit_units_milli = item_quoted_kobo(item) * 1000 // index if item_quoted_kobo(item) else None
        if limit_units_milli and quantity_milli > limit_units_milli * factor:
            return question
        return None
    quoted = item_quoted_kobo(item)
    if quoted and price_kobo < quoted * low / 10_000:
        return question
    return None


def auto_tolerance_kobo(quoted_kobo: int, settings: SettingsView) -> int:
    by_share = quoted_kobo * settings.get_int("approvals.auto_tolerance_bp") // 10_000
    return min(by_share, settings.get_int("approvals.auto_tolerance_cap_kobo"))


def auto_approvable(delta_kobo: int, quoted_kobo: int, settings: SettingsView) -> bool:
    return abs(delta_kobo) <= auto_tolerance_kobo(quoted_kobo, settings)


def inside_area(point: GeoPoint, centre: GeoPoint, radius_m: int) -> bool:
    return great_circle_m(point, centre) <= radius_m


@dataclass(frozen=True)
class Fix:
    at: datetime
    point: GeoPoint
    accuracy_m: int | None


def usable(fix: Fix, settings: SettingsView) -> bool:
    return fix.accuracy_m is not None and fix.accuracy_m <= settings.get_int("fraud.max_accuracy_m")


def speed_kmh(a: Fix, b: Fix) -> float:
    seconds = abs((b.at - a.at).total_seconds())
    metres = great_circle_m(a.point, b.point)
    if seconds == 0:
        return float("inf") if metres > 0 else 0.0
    return metres / seconds * 3.6


def max_speed_kmh(settings: SettingsView, vehicle: str) -> float:
    limits = settings.get("fraud.max_speed_kmh")
    return float(limits.get(vehicle) or limits.get("walker") or 15)


def too_fast(previous: Fix, current: Fix, vehicle: str, settings: SettingsView) -> float | None:
    """The speed if it beats the vehicle's limit, else None. Inaccurate fixes never count."""
    if not (usable(previous, settings) and usable(current, settings)):
        return None
    speed = speed_kmh(previous, current)
    return speed if speed > max_speed_kmh(settings, vehicle) else None


def market_at(point: GeoPoint, markets: Sequence[MarketInfo]) -> MarketInfo | None:
    inside = [m for m in markets if great_circle_m(point, m.point) <= m.radius_m]
    return min(inside, key=lambda m: great_circle_m(point, m.point)) if inside else None


# ---- database ----


def _point(p: GeoPoint) -> WKTElement:
    return WKTElement(f"POINT({p.lng} {p.lat})", srid=4326)


async def _area(session: AsyncSession, order: Order) -> tuple[GeoPoint, int] | None:
    if order.area_point is None or order.area_radius_m is None:
        return None
    row = (await session.execute(select(func.ST_Y(order.area_point), func.ST_X(order.area_point)))).one()
    return GeoPoint(float(row[0]), float(row[1])), int(order.area_radius_m)


async def _flag(session: AsyncSession, order: Order, kind: str, evidence: dict[str, object]) -> OrderFlag:
    flag = OrderFlag(order_id=order.id, kind=kind, evidence=evidence)
    session.add(flag)
    await session.flush()
    return flag


class Purchases:
    def __init__(self, session: AsyncSession, *, now: datetime) -> None:
        self.session = session
        self.now = now
        self._settings: SettingsView | None = None

    async def settings(self) -> SettingsView:
        if self._settings is None:
            self._settings = await load_settings(self.session)
        return self._settings

    # -- approvals --

    async def request(
        self,
        order_id: uuid.UUID,
        kind: str,
        actor: Actor,
        *,
        item_id: uuid.UUID | None = None,
        delta_kobo: int = 0,
        payload: dict[str, object] | None = None,
    ) -> OrderApproval:
        """Ask the customer, or auto-approve a small price/quantity difference."""
        order = await lock_order(self.session, order_id)
        settings = await self.settings()
        item = await self.session.get(OrderItem, item_id) if item_id else None
        if kind in PRICE_KINDS and item is not None and auto_approvable(delta_kobo, item_quoted_kobo(item), settings):
            approval = OrderApproval(
                order_id=order.id, kind=kind, order_item_id=item_id, delta_kobo=delta_kobo,
                payload=payload or {}, status="auto_approved", decided_at=self.now, decided_by="auto",
            )  # fmt: skip
            self.session.add(approval)
            await self.session.flush()
            more = "more" if delta_kobo >= 0 else "less"
            await chat.notice(
                self.session, order,
                f"{item.name} cost ₦{abs(delta_kobo) // 100:,} {more} than estimated. Approved automatically "
                f"(within {settings.get_int('approvals.auto_tolerance_bp') // 100}% / "
                f"₦{settings.get_int('approvals.auto_tolerance_cap_kobo') // 100:,}).",
                approval_id=approval.id,
            )  # fmt: skip
            await record_event(self.session, order, "approval_decided", actor,
                               data={"approval": str(approval.id), "status": "auto_approved"})  # fmt: skip
            return approval
        approval = OrderApproval(
            order_id=order.id, kind=kind, order_item_id=item_id, delta_kobo=delta_kobo, payload=payload or {},
            status="pending", expires_at=self.now + timedelta(minutes=settings.get_int("approvals.ttl_minutes")),
        )  # fmt: skip
        self.session.add(approval)
        await self.session.flush()
        await chat.post(self.session, order, role="system", kind="approval", approval_id=approval.id, check_open=False)
        await record_event(self.session, order, "approval_requested", actor, data={"approval": str(approval.id)})
        return approval

    async def decide(self, order_id: uuid.UUID, approval_id: uuid.UUID, approve: bool, actor: Actor) -> OrderApproval:
        order = await lock_order(self.session, order_id)
        approval = await self.session.get(OrderApproval, approval_id, with_for_update=True)
        if approval is None or approval.order_id != order.id:
            raise PurchaseRejected("not_found", "no such approval on this order")
        if approval.status != "pending":
            raise PurchaseRejected("already_decided", f"this approval is already {approval.status}")
        if approval.expires_at is not None and approval.expires_at <= self.now:
            await self._expire(order, approval)
            raise PurchaseRejected("expired", "this approval has expired; the item was skipped")
        approval.status = "approved" if approve else "declined"
        approval.decided_at = self.now
        approval.decided_by = actor.id or actor.type
        await record_event(self.session, order, "approval_decided", actor,
                           data={"approval": str(approval.id), "status": approval.status})  # fmt: skip
        if not approve and approval.order_item_id is not None:
            await record_event(self.session, order, "item_skipped", actor,
                               data={"item": str(approval.order_item_id), "reason": "declined"})  # fmt: skip
        return approval

    async def _expire(self, order: Order, approval: OrderApproval) -> None:
        approval.status = "expired"
        approval.decided_at = self.now
        approval.decided_by = "system"
        system = Actor("system")
        await record_event(self.session, order, "approval_expired", system, data={"approval": str(approval.id)})
        if approval.order_item_id is not None:
            item = await self.session.get(OrderItem, approval.order_item_id)
            await record_event(self.session, order, "item_skipped", system,
                               data={"item": str(approval.order_item_id), "reason": "no_answer"})  # fmt: skip
            name = item.name if item else "An item"
            await chat.notice(
                self.session, order,
                f"{name} was skipped: we didn't hear back in time. Its money stays held for your refund.",
                approval_id=approval.id,
            )  # fmt: skip

    async def expire_due(self) -> int:
        """Periodic job: expire unanswered approvals (item skipped, money kept for refund)."""
        due = (
            await self.session.execute(
                select(OrderApproval.id, OrderApproval.order_id).where(
                    OrderApproval.status == "pending", OrderApproval.expires_at <= self.now
                )
            )
        ).all()
        done = 0
        for approval_id, order_id in due:
            order = await lock_order(self.session, order_id)
            approval = await self.session.get(OrderApproval, approval_id, with_for_update=True)
            if approval is not None and approval.status == "pending":
                await self._expire(order, approval)
                done += 1
        return done

    # -- purchases --

    async def record(
        self,
        order_id: uuid.UUID,
        item_id: uuid.UUID,
        actor: Actor,
        *,
        price_kobo: int,
        vehicle: str,
        fix: Fix,
        quantity_milli: int | None = None,
        approval_id: uuid.UUID | None = None,
        photo_media_id: uuid.UUID | None = None,
    ) -> OrderPurchase:
        """Validate and store one purchase. Raises PurchaseRejected when it needs an approval
        that the customer hasn't given."""
        order = await lock_order(self.session, order_id)
        settings = await self.settings()
        item = await self.session.get(OrderItem, item_id)
        if item is None or item.order_id != order.id:
            raise PurchaseRejected("unknown_item", "that item isn't on this order")
        approvals = list(
            (await self.session.execute(select(OrderApproval).where(OrderApproval.order_id == order.id))).scalars()
        )
        for a in approvals:
            if (
                a.order_item_id == item_id
                and a.status in ("expired", "declined")
                and a.kind in (*PRICE_KINDS, "substitute", "skip")
            ):
                raise PurchaseRejected("skipped", "this item was skipped; it can't be bought now")

        # Price or quantity off the quote needs an OK (auto within the tolerance).
        delta = price_kobo - item_quoted_kobo(item)
        changed_qty = (
            quantity_milli is not None and item.quantity_milli is not None and quantity_milli != item.quantity_milli
        )
        if delta > 0 or changed_qty:
            ok = [a for a in approvals if a.order_item_id == item_id and a.kind in PRICE_KINDS
                  and a.status in ("approved", "auto_approved") and a.delta_kobo >= delta]  # fmt: skip
            if not ok and not (
                delta > 0 and not changed_qty and auto_approvable(delta, item_quoted_kobo(item), settings)
            ):
                raise PurchaseRejected("needs_approval", "the price or quantity differs from the quote: ask first")

        # Leaving the shopping area needs an approved leave_area.
        area = await _area(self.session, order)
        point_ok = usable(fix, settings)
        if area is not None and point_ok and not inside_area(fix.point, *area):
            left = [a for a in approvals if a.kind == "leave_area" and a.status == "approved"]
            if not left:
                await _flag(self.session, order, "outside_area_unapproved",
                            {"lat": fix.point.lat, "lng": fix.point.lng, "item": str(item_id)})  # fmt: skip
                raise PurchaseRejected("outside_area", "that's outside the shopping area: ask the customer first")
        if point_ok and await zone_for(self.session, fix.point) is None:
            await _flag(self.session, order, "outside_service_area", {"lat": fix.point.lat, "lng": fix.point.lng})

        # Too fast from the previous purchase for this vehicle.
        previous = (
            await self.session.execute(
                select(OrderPurchase, func.ST_Y(OrderPurchase.point), func.ST_X(OrderPurchase.point))
                .where(OrderPurchase.order_id == order.id, OrderPurchase.point.is_not(None))
                .order_by(OrderPurchase.recorded_at.desc())
                .limit(1)
            )
        ).first()
        if previous is not None:
            last, lat, lng = previous
            prior = Fix(last.recorded_at, GeoPoint(float(lat), float(lng)), last.accuracy_m)
            speed = too_fast(prior, fix, vehicle, settings)
            if speed is not None:
                await _flag(self.session, order, "impossible_speed",
                            {"kmh": round(speed, 1), "vehicle": vehicle, "from": str(last.id)})  # fmt: skip

        market = market_at(fix.point, await load_markets(self.session)) if point_ok else None
        purchase = OrderPurchase(
            order_id=order.id, order_item_id=item_id, price_kobo=price_kobo, quantity_milli=quantity_milli,
            photo_media_id=photo_media_id, point=_point(fix.point), accuracy_m=fix.accuracy_m,
            market_id=market.id if market else None, place_kind="market" if market else "shop",
            approval_id=approval_id, recorded_at=fix.at, recorded_by=actor.id,
        )  # fmt: skip
        self.session.add(purchase)
        await self.session.flush()
        await record_event(self.session, order, "item_bought", actor, data={"item": str(item_id), "price": price_kobo})
        return purchase


async def item_states(session: AsyncSession, order_id: uuid.UUID) -> dict[uuid.UUID, str]:
    """waiting | bought | needs_ok | auto_approved | skipped, per item (the Items sheet)."""
    items = (await session.execute(select(OrderItem.id).where(OrderItem.order_id == order_id))).scalars().all()
    state = dict.fromkeys(items, "waiting")
    for a in (await session.execute(select(OrderApproval).where(OrderApproval.order_id == order_id))).scalars():
        if a.order_item_id in state:
            if a.status == "pending":
                state[a.order_item_id] = "needs_ok"
            elif a.status in ("expired", "declined"):
                state[a.order_item_id] = "skipped"
            elif a.status == "auto_approved":
                state[a.order_item_id] = "auto_approved"
    bought = (
        await session.execute(select(OrderPurchase.order_item_id).where(OrderPurchase.order_id == order_id))
    ).scalars()
    for item_id in bought:
        state[item_id] = "bought"
    return state
