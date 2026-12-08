"""Which payment gateway this server uses (PAYMENT_PROVIDER), with a seam for tests."""

from __future__ import annotations

from app.core.config import Settings, get_settings
from app.payments.gateway import PaymentGateway

_override: PaymentGateway | None = None
_fake: PaymentGateway | None = None


def use_gateway(gateway: PaymentGateway | None) -> None:
    """Tests install a FakeGateway here; None restores the configured one."""
    global _override
    _override = gateway


def get_gateway(settings: Settings | None = None) -> PaymentGateway | None:
    """The gateway, or None while payments are off."""
    if _override is not None:
        return _override
    s = settings or get_settings()
    if s.payment_provider == "paystack":
        from app.payments.paystack import PaystackClient

        assert s.paystack_secret_key is not None
        assert s.paystack_public_key is not None
        return PaystackClient(
            s.paystack_secret_key.get_secret_value(),
            s.paystack_public_key,
            base_url=s.paystack_base_url,
            timeout=s.paystack_timeout_seconds,
        )
    if s.payment_provider == "fake":
        global _fake
        if _fake is None:
            from app.payments.fake import FakeGateway

            _fake = FakeGateway()
        return _fake
    return None


def require_gateway(settings: Settings | None = None) -> PaymentGateway:
    gateway = get_gateway(settings)
    if gateway is None:
        raise RuntimeError("payments are off (PAYMENT_PROVIDER=off)")
    return gateway
