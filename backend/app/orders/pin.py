"""The 4-digit delivery PIN (Phase 4A; spec §3.11).

Made when the order is funded: a random salt is stored with `pin_hash` = SHA-256(salt + PIN),
and the PIN itself is HMAC(key, order id ‖ salt) mod 10⁴, so it can be shown to the customer
again without being stored. The agent types it at the gate; a match completes the order. Wrong
tries count, and at `delivery.pin_max_attempts` the PIN locks until ops unlock it.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets

from app.core.security import keyed_digest
from app.orders.models import Order


def _pin(order: Order, salt: str) -> str:
    return f"{int(keyed_digest('delivery_pin', f'{order.id}|{salt}'), 16) % 10_000:04d}"


def _hash(salt: str, pin: str) -> str:
    return hashlib.sha256(f"{salt}{pin}".encode()).hexdigest()


def ensure(order: Order) -> None:
    """Give the order its PIN once (idempotent)."""
    if order.pin_salt is None:
        salt = secrets.token_hex(8)
        order.pin_salt = salt
        order.pin_hash = _hash(salt, _pin(order, salt))
        order.pin_attempts = 0


def reveal(order: Order) -> str | None:
    if order.pin_salt is None:
        return None
    return _pin(order, order.pin_salt)


def matches(order: Order, typed: str) -> bool:
    if order.pin_salt is None or order.pin_hash is None:
        return False
    digits = "".join(ch for ch in typed if ch.isdigit())
    return hmac.compare_digest(_hash(order.pin_salt, digits), order.pin_hash)
