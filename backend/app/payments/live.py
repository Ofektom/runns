"""`PaymentProvider` once payments are live: the web pays in Paystack Checkout (started from
the order page), WhatsApp into the customer's dedicated account when that is switched on."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.catalog.config_store import load_settings
from app.core.config import Settings
from app.core.security import decrypt_field
from app.customers.models import Customer
from app.orders.models import Order
from app.payments.base import NOT_LIVE_MESSAGE, PaymentStart
from app.payments.dva import ensure_account
from app.payments.gateway import PaymentGateway

CHECKOUT_MESSAGE = "Pay on your order page: card, bank transfer or USSD."


class LiveProvider:
    def __init__(self, session: AsyncSession, gateway: PaymentGateway, settings: Settings) -> None:
        self.session, self.gateway, self.settings = session, gateway, settings

    async def start_payment(self, order: Order) -> PaymentStart:
        if order.channel == "web":
            return PaymentStart(status="redirect", message=CHECKOUT_MESSAGE)
        views = await load_settings(self.session)
        if not views.get_bool("features.whatsapp_dva") or order.customer_id is None:
            return PaymentStart(status="not_live", message=NOT_LIVE_MESSAGE)
        customer = await self.session.get_one(Customer, order.customer_id)
        if customer.payment_restriction == "card_only":
            # Repeated rejected disputes (4B §3.9): the card link only, never the dedicated account.
            return PaymentStart(status="redirect", message=CHECKOUT_MESSAGE)
        account = await ensure_account(self.session, customer, self.gateway, self.settings)
        if account is None or account.account_number_enc is None:
            return PaymentStart(status="not_live", message="We're setting up your Runns account. Try again shortly.")
        total = (order.total_kobo or 0) / 100
        number = decrypt_field(account.account_number_enc)
        return PaymentStart(
            status="account",
            message=(
                f"Pay ₦{total:,.0f} by bank transfer to your Runns account:\n"
                f"{account.bank_name} · {number}\n{account.account_name}"
            ),
        )
