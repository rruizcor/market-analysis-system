"""An in-process payment provider for development and tests.

It moves no real money, but it is not a no-op: it enforces idempotency, and it
can be told to decline or to fail, so the escrow service's unhappy paths are
exercised rather than assumed. Every test of a refund, a decline, or a retry
runs against this.
"""
from __future__ import annotations

import uuid
from typing import ClassVar

from src.models.common import Money
from src.payments.base import (
    PaymentDeclinedError,
    PaymentError,
    PaymentProvider,
    PaymentResult,
    PayoutResult,
    RefundResult,
)


class SimulatedPaymentProvider(PaymentProvider):
    """Deterministic, in-memory, and honest about being a simulation."""

    name: ClassVar[str] = "simulated"
    requires_credentials: ClassVar[bool] = False

    def __init__(
        self,
        *,
        decline_buyers: set[str] | None = None,
        fail_with: Exception | None = None,
    ) -> None:
        # Results already returned, keyed by idempotency key. A repeat call
        # returns the original rather than moving money again.
        self._results: dict[str, PaymentResult | RefundResult | PayoutResult] = {}
        self._decline_buyers = decline_buyers or set()
        self._fail_with = fail_with
        self.captures: list[tuple[str, Money]] = []
        self.refunds: list[tuple[str, Money]] = []
        self.payouts: list[tuple[str, Money]] = []

    def _replay(self, key: str) -> PaymentResult | RefundResult | PayoutResult | None:
        return self._results.get(key)

    async def capture(
        self, *, amount: Money, buyer_id: str, idempotency_key: str
    ) -> PaymentResult:
        cached = self._replay(idempotency_key)
        if isinstance(cached, PaymentResult):
            return cached

        if self._fail_with is not None:
            raise self._fail_with
        if buyer_id in self._decline_buyers:
            raise PaymentDeclinedError("insufficient funds")
        if amount.amount_cents <= 0:
            raise PaymentError("cannot capture a zero amount")

        result = PaymentResult(
            reference=f"sim_pay_{uuid.uuid4().hex[:16]}", amount=amount, provider=self.name
        )
        self._results[idempotency_key] = result
        self.captures.append((buyer_id, amount))
        return result

    async def refund(
        self, *, payment_reference: str, amount: Money, idempotency_key: str
    ) -> RefundResult:
        cached = self._replay(idempotency_key)
        if isinstance(cached, RefundResult):
            return cached

        if not payment_reference:
            raise PaymentError("cannot refund without a payment reference")

        result = RefundResult(
            reference=f"sim_ref_{uuid.uuid4().hex[:16]}", amount=amount, provider=self.name
        )
        self._results[idempotency_key] = result
        self.refunds.append((payment_reference, amount))
        return result

    async def payout(
        self, *, amount: Money, seller_id: str, idempotency_key: str
    ) -> PayoutResult:
        cached = self._replay(idempotency_key)
        if isinstance(cached, PayoutResult):
            return cached

        result = PayoutResult(
            reference=f"sim_out_{uuid.uuid4().hex[:16]}", amount=amount, provider=self.name
        )
        self._results[idempotency_key] = result
        self.payouts.append((seller_id, amount))
        return result
