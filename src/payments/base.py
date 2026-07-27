"""The contract every payment provider implements.

Every mutating call takes an **idempotency key**. Payment APIs are the one
place where a retry after a timeout can charge someone twice, and the network
guarantees nothing: the request may have succeeded even though the response
never arrived. The key lets the provider collapse a retry onto the original
result, and it is derived from the order rather than generated per attempt, so
a retry actually reuses it.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from pydantic import BaseModel, Field

from src.core.errors import RewearError
from src.models.common import Money


class PaymentError(RewearError):
    """A payment operation failed. Carries whether retrying could help."""

    def __init__(self, message: str, *, retryable: bool = False) -> None:
        self.retryable = retryable
        super().__init__(message)


class PaymentDeclinedError(PaymentError):
    """The instrument was refused. Retrying the same charge will not help."""

    def __init__(self, reason: str) -> None:
        super().__init__(f"payment declined: {reason}", retryable=False)


class PaymentResult(BaseModel):
    """What the provider gave back for a captured payment."""

    reference: str = Field(description="The provider's id, needed later to refund")
    amount: Money
    provider: str


class RefundResult(BaseModel):
    reference: str
    amount: Money
    provider: str


class PayoutResult(BaseModel):
    reference: str
    amount: Money
    provider: str


class PaymentProvider(ABC):
    """Moves money. Implementations must be idempotent on ``idempotency_key``."""

    name: ClassVar[str]
    requires_credentials: ClassVar[bool] = True

    def is_configured(self) -> bool:
        return True

    @abstractmethod
    async def capture(
        self, *, amount: Money, buyer_id: str, idempotency_key: str
    ) -> PaymentResult:
        """Take funds from the buyer into the platform's control.

        Raises ``PaymentDeclinedError`` when the instrument is refused, and
        ``PaymentError`` for anything else.
        """

    @abstractmethod
    async def refund(
        self, *, payment_reference: str, amount: Money, idempotency_key: str
    ) -> RefundResult:
        """Return captured funds to the buyer."""

    @abstractmethod
    async def payout(
        self, *, amount: Money, seller_id: str, idempotency_key: str
    ) -> PayoutResult:
        """Send the seller their share."""

    async def aclose(self) -> None:
        return None


def capture_key(order_id: str) -> str:
    """Idempotency key for capturing an order. Stable across retries."""
    return f"capture:{order_id}"


def refund_key(order_id: str) -> str:
    return f"refund:{order_id}"


def payout_key(order_id: str) -> str:
    return f"payout:{order_id}"
