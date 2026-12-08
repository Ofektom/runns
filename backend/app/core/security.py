"""Password hashing, JWTs and column-level encryption."""

from __future__ import annotations

import base64
import hashlib
import hmac
import time
from functools import lru_cache
from typing import Any, Literal

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from cryptography.fernet import Fernet, MultiFernet

from app.core.config import Settings, get_settings
from app.core.ids import uuid7

# argon2id at the OWASP minimum (19 MiB, t=2, p=1). The library default (64 MiB, t=3, p=4)
# takes seconds and 64 MB per hash on a 0.1 vCPU instance. Parameters are stored in each
# hash, so they can be raised later and old hashes are upgraded on the next sign-in.
_hasher = PasswordHasher(time_cost=2, memory_cost=19 * 1024, parallelism=1)

# Agent tokens have their own purposes, so an agent token can never pass as an admin one.
TokenPurpose = Literal["access", "refresh", "challenge", "agent_access", "agent_refresh", "agent_call"]
_ALGORITHM = "HS256"


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# A real hash to verify against when the email is unknown, so timing does not reveal it.
DUMMY_PASSWORD_HASH = _hasher.hash("runns-dummy-password-for-timing")


def encode_token(
    purpose: TokenPurpose,
    subject: str,
    ttl_seconds: int,
    settings: Settings | None = None,
    **claims: Any,
) -> str:
    s = settings or get_settings()
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": subject,
        "purpose": purpose,
        "iat": now,
        "exp": now + ttl_seconds,
        "jti": str(uuid7()),
        **claims,
    }
    return jwt.encode(payload, s.jwt_secret.get_secret_value(), algorithm=_ALGORITHM)


def decode_token(token: str, purpose: TokenPurpose, settings: Settings | None = None) -> dict[str, Any]:
    """Decode and check purpose. Raises jwt.PyJWTError on any problem."""
    s = settings or get_settings()
    payload: dict[str, Any] = jwt.decode(
        token, s.jwt_secret.get_secret_value(), algorithms=[_ALGORITHM], options={"require": ["exp", "sub"]}
    )
    if payload.get("purpose") != purpose:
        raise jwt.InvalidTokenError("wrong token purpose")
    return payload


def keyed_digest(label: str, message: str, settings: Settings | None = None) -> str:
    """HMAC-SHA256 hex of `message` under a key derived from the first field-encryption key
    (dev: the dev key), separated by `label`. Used for the NIN duplicate check and the
    delivery PIN, so neither is ever stored in a form the database alone can reverse."""
    s = settings or get_settings()
    keys = [k.strip() for k in s.field_encryption_keys.get_secret_value().split(",") if k.strip()]
    base = keys[0].encode() if keys else _dev_key(s)
    key = hashlib.sha256(b"runns-keyed:" + label.encode() + b":" + base).digest()
    return hmac.new(key, message.encode(), hashlib.sha256).hexdigest()


def _dev_key(settings: Settings) -> bytes:
    # Deterministic key for dev/test only; check_production_secrets() refuses it elsewhere.
    digest = hashlib.sha256(("runns-dev-field-key:" + settings.jwt_secret.get_secret_value()).encode()).digest()
    return base64.urlsafe_b64encode(digest)


@lru_cache
def _fernet_for(keys: str, dev_key: bytes) -> MultiFernet:
    parts = [k.strip() for k in keys.split(",") if k.strip()]
    fernets = [Fernet(k.encode()) for k in parts] or [Fernet(dev_key)]
    return MultiFernet(fernets)


def _fernet(settings: Settings | None = None) -> MultiFernet:
    s = settings or get_settings()
    return _fernet_for(s.field_encryption_keys.get_secret_value(), _dev_key(s))


def encrypt_field(plaintext: str, settings: Settings | None = None) -> str:
    return _fernet(settings).encrypt(plaintext.encode()).decode()


def decrypt_field(ciphertext: str, settings: Settings | None = None) -> str:
    return _fernet(settings).decrypt(ciphertext.encode()).decode()
