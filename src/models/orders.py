"""Orders and the escrow state machine.

An order is the record of one accepted bid being paid for, held, delivered,
and settled. Its status is the single source of truth for what may happen next;
``can_transition`` is the only place that knowledge lives, so a new state
cannot quietly become reachable from somewhere it should not be.

The fee split is computed and frozen **at capture**, not at release. Changing
the platform fee tomorrow must not retroactively alter what a seller is owed
for a sale that already happened.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field

from src.models.common import Money

# How long a shipped order waits for the buyer before settling automatically.
DEFAULT_AUTO_RELEASE = timedelta(days=7)


class OrderStatus(StrEnum):
    PENDING_PAYMENT = "pending_payment"
    HELD = "held"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    RELEASED = "released"
    REFUNDED = "refunded"
    DISPUTED = "disputed"
    CANCELLED = "cancelled"
    FAILED = "failed"


TERMINAL_STATUSES: frozenset[OrderStatus] = frozenset(
    {
        OrderStatus.RELEASED,
        OrderStatus.REFUNDED,
        OrderStatus.CANCELLED,
        OrderStatus.FAILED,
    }
)

# The whole state machine, in one place.
_ALLOWED: dict[OrderStatus, frozenset[OrderStatus]] = {
    OrderStatus.PENDING_PAYMENT: frozenset(
        {OrderStatus.HELD, OrderStatus.FAILED, OrderStatus.CANCELLED}
    ),
    # Money is in escrow. It can only leave by shipping through to settlement,
    # or by going back to the buyer.
    OrderStatus.HELD: frozenset(
        {OrderStatus.SHIPPED, OrderStatus.DISPUTED, OrderStatus.REFUNDED}
    ),
    OrderStatus.SHIPPED: frozenset(
        {OrderStatus.DELIVERED, OrderStatus.DISPUTED, OrderStatus.RELEASED}
    ),
    OrderStatus.DELIVERED: frozenset({OrderStatus.RELEASED, OrderStatus.DISPUTED}),
    # A dispute resolves one way or the other; it is never a dead end.
    OrderStatus.DISPUTED: frozenset({OrderStatus.REFUNDED, OrderStatus.RELEASED}),
    OrderStatus.RELEASED: frozenset(),
    OrderStatus.REFUNDED: frozenset(),
    OrderStatus.CANCELLED: frozenset(),
    OrderStatus.FAILED: frozenset(),
}


def can_transition(current: OrderStatus, target: OrderStatus) -> bool:
    return target in _ALLOWED[current]


def allowed_transitions(current: OrderStatus) -> frozenset[OrderStatus]:
    return _ALLOWED[current]


class Order(BaseModel):
    """One purchase, from checkout to settlement."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    offer_id: str
    request_id: str
    buyer_id: str
    seller_id: str

    item_price: Money
    shipping: Money
    total: Money
    # Frozen at capture so a later fee change cannot rewrite history.
    platform_fee: Money
    seller_payout: Money

    status: OrderStatus = OrderStatus.PENDING_PAYMENT
    payment_reference: str | None = Field(
        default=None, description="The provider's id for the captured payment"
    )
    failure_reason: str | None = None
    dispute_reason: str | None = None
    tracking_reference: str | None = None

    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    auto_release_at: datetime | None = Field(
        default=None, description="When a shipped order settles without buyer action"
    )

    @property
    def is_terminal(self) -> bool:
        return self.status in TERMINAL_STATUSES

    def is_party(self, user_id: str) -> bool:
        """Whether a user is the buyer or the seller on this order."""
        return user_id in {self.buyer_id, self.seller_id}

    def is_due_for_auto_release(self, now: datetime | None = None) -> bool:
        """A shipped order the buyer never confirmed, past its deadline.

        Without this a seller could be left unpaid indefinitely by a buyer who
        simply stops responding.
        """
        if self.status != OrderStatus.SHIPPED or self.auto_release_at is None:
            return False
        return (now or datetime.now(UTC)) >= self.auto_release_at


class OrderTransitionError(Exception):
    """An attempt to move an order somewhere the state machine forbids."""

    def __init__(self, current: OrderStatus, target: OrderStatus) -> None:
        self.current = current
        self.target = target
        allowed = ", ".join(sorted(allowed_transitions(current))) or "nothing"
        super().__init__(
            f"cannot move an order from {current.value} to {target.value}; "
            f"allowed from {current.value}: {allowed}"
        )
