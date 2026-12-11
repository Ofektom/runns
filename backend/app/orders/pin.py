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


def code_for(purpose: str, ref: object, salt: str) -> str:
    """A 4-digit code shown again on demand, never stored: HMAC(key, ref ‖ salt) mod 10⁴. Used by
    the delivery PIN and the rider hand-off code (4B §3.5)."""
    return f"{int(keyed_digest(purpose, f'{ref}|{salt}'), 16) % 10_000:04d}"


def new_code(purpose: str, ref: object) -> tuple[str, str]:
    """(salt, hash) for a fresh code; only these are stored."""
    salt = secrets.token_hex(8)
    return salt, _hash(salt, code_for(purpose, ref, salt))


def code_matches(salt: str | None, stored_hash: str | None, typed: str) -> bool:
    if salt is None or stored_hash is None:
        return False
    digits = "".join(ch for ch in typed if ch.isdigit())
    return hmac.compare_digest(_hash(salt, digits), stored_hash)


def _pin(order: Order, salt: str) -> str:
    return code_for("delivery_pin", order.id, salt)


def _hash(salt: str, pin: str) -> str:
    return hashlib.sha256(f"{salt}{pin}".encode()).hexdigest()


def ensure(order: Order) -> None:
    """Give the order its PIN once (idempotent)."""
    if order.pin_salt is None:
        order.pin_salt, order.pin_hash = new_code("delivery_pin", order.id)
        order.pin_attempts = 0


def reveal(order: Order) -> str | None:
    if order.pin_salt is None:
        return None
    return _pin(order, order.pin_salt)


def matches(order: Order, typed: str) -> bool:
    return code_matches(order.pin_salt, order.pin_hash, typed)
