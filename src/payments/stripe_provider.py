"""Stripe adapter.

**Unverified.** This is written against Stripe's documented REST API but has
never run against Stripe — there are no credentials in this project and no way
to test it here. Treat it as a starting point that needs a real integration
pass, not as working payment code. Do not point it at live keys before then.

Before it is used for real money, at minimum:

- **Move to Stripe Connect.** These calls capture into the platform's own
  balance, which likely makes the platform a money transmitter and needs
  licensing in most US states. Connect's separate charges and transfers keep
  funds off the platform balance, which is the whole reason it exists.
- **Take the card details through Stripe.js or Checkout.** Any flow where card
  numbers touch this server drags the whole application into PCI DSS scope.
  ``capture`` here assumes a PaymentMethod the client already tokenized.
- **Verify webhook signatures** and drive state from webhooks. A capture can
  succeed while the HTTP response is lost, and only the webhook will tell you.
- **Reconcile.** Compare the ledger against Stripe's balance transactions on a
  schedule; a payments system without reconciliation hides its own bugs.
"""
from __future__ import annotations

from typing import Any, ClassVar

import httpx

from src.core.logging import get_logger
from src.models.common import Money
from src.payments.base import (
    PaymentDeclinedError,
    PaymentError,
    PaymentProvider,
    PaymentResult,
    PayoutResult,
    RefundResult,
)

logger = get_logger(__name__)

API_BASE = "https://api.stripe.com/v1"


class StripePaymentProvider(PaymentProvider):
    """Captures, refunds, and pays out through Stripe."""

    name: ClassVar[str] = "stripe"
    requires_credentials: ClassVar[bool] = True

    def __init__(
        self,
        *,
        secret_key: str,
        api_base: str = API_BASE,
        client: httpx.AsyncClient | None = None,
        timeout: float = 20.0,
    ) -> None:
        self._secret_key = secret_key
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None

    def is_configured(self) -> bool:
        return bool(self._secret_key)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def _post(
        self, path: str, data: dict[str, Any], idempotency_key: str
    ) -> dict[str, Any]:
        if not self.is_configured():
            raise PaymentError("STRIPE_SECRET_KEY is not configured")

        response = await self._http().post(
            f"{self._api_base}{path}",
            data=data,
            headers={
                "Authorization": f"Bearer {self._secret_key}",
                # Stripe collapses a retry with the same key onto the original
                # result, which is what makes a timeout safe to retry.
                "Idempotency-Key": idempotency_key,
            },
        )
        payload: dict[str, Any] = response.json()

        if response.status_code >= 400:
            error = payload.get("error", {})
            message = error.get("message", "unknown Stripe error")
            if error.get("type") == "card_error":
                raise PaymentDeclinedError(message)
            # 409 and 5xx are worth retrying; a 4xx from bad parameters is not.
            raise PaymentError(
                f"stripe {response.status_code}: {message}",
                retryable=response.status_code >= 500 or response.status_code == 409,
            )
        return payload

    async def capture(
        self, *, amount: Money, buyer_id: str, idempotency_key: str
    ) -> PaymentResult:
        payload = await self._post(
            "/payment_intents",
            {
                "amount": amount.amount_cents,
                "currency": amount.currency.lower(),
                "confirm": "true",
                # Assumes the client already tokenized a payment method and it
                # is attached to this customer.
                "customer": buyer_id,
                "capture_method": "automatic",
            },
            idempotency_key,
        )
        return PaymentResult(
            reference=str(payload["id"]), amount=amount, provider=self.name
        )

    async def refund(
        self, *, payment_reference: str, amount: Money, idempotency_key: str
    ) -> RefundResult:
        payload = await self._post(
            "/refunds",
            {"payment_intent": payment_reference, "amount": amount.amount_cents},
            idempotency_key,
        )
        return RefundResult(
            reference=str(payload["id"]), amount=amount, provider=self.name
        )

    async def payout(
        self, *, amount: Money, seller_id: str, idempotency_key: str
    ) -> PayoutResult:
        payload = await self._post(
            "/transfers",
            {
                "amount": amount.amount_cents,
                "currency": amount.currency.lower(),
                "destination": seller_id,
            },
            idempotency_key,
        )
        return PayoutResult(
            reference=str(payload["id"]), amount=amount, provider=self.name
        )

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None
