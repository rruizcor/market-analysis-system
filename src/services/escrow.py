"""The escrow lifecycle: charge, hold, settle or refund.

Every method here does two things together — move money through the provider,
and post the matching balanced ledger transaction. They are written so the
ledger is only written *after* the provider confirms, because a ledger entry
for money that never moved is worse than a missing one: the first is silently
wrong, the second is visibly incomplete and reconcilable.

The state machine in ``src/models/orders.py`` guards the order of operations,
so escrow cannot be released twice or refunded after settlement.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

from src.core.logging import get_logger
from src.models.common import Money
from src.models.ledger import (
    EntryDirection,
    LedgerAccount,
    LedgerEntry,
    LedgerEntryKind,
    LedgerTransaction,
)
from src.models.orders import (
    Order,
    OrderStatus,
    OrderTransitionError,
    can_transition,
)
from src.payments.base import (
    PaymentDeclinedError,
    PaymentError,
    PaymentProvider,
    capture_key,
    payout_key,
    refund_key,
)
from src.payments.fees import split_fee
from src.services.orders import OrderRepository

logger = get_logger(__name__)


def _entry(
    transaction_id: str,
    order_id: str,
    account: LedgerAccount,
    direction: EntryDirection,
    amount: Money,
    kind: LedgerEntryKind,
) -> LedgerEntry:
    return LedgerEntry(
        transaction_id=transaction_id,
        order_id=order_id,
        account=account,
        direction=direction,
        amount=amount,
        kind=kind,
    )


class EscrowService:
    """Drives an order from checkout through to settlement."""

    def __init__(
        self,
        repository: OrderRepository,
        provider: PaymentProvider,
        *,
        fee_basis_points: int = 850,
        auto_release_after: timedelta = timedelta(days=7),
    ) -> None:
        self._repository = repository
        self._provider = provider
        self._fee_basis_points = fee_basis_points
        self._auto_release_after = auto_release_after

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    async def _move(self, order: Order, target: OrderStatus, **updates: object) -> Order:
        """Apply a status change, refusing any the state machine forbids."""
        if not can_transition(order.status, target):
            raise OrderTransitionError(order.status, target)
        updated = order.model_copy(
            update={"status": target, "updated_at": datetime.now(UTC), **updates}
        )
        return await self._repository.save_order(updated)

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------
    async def create_order(
        self,
        *,
        offer_id: str,
        request_id: str,
        buyer_id: str,
        seller_id: str,
        item_price: Money,
        shipping: Money,
    ) -> Order:
        """Record an intent to buy. No money moves yet.

        The fee split is computed here and frozen onto the order, so a later
        change to the platform fee cannot rewrite what this seller is owed.
        """
        total = item_price + shipping
        split = split_fee(total, self._fee_basis_points)
        if not split.is_balanced():  # pragma: no cover - guarded by split_fee
            raise ValueError("fee split does not reconstruct the total")

        order = Order(
            offer_id=offer_id,
            request_id=request_id,
            buyer_id=buyer_id,
            seller_id=seller_id,
            item_price=item_price,
            shipping=shipping,
            total=total,
            platform_fee=split.platform_fee,
            seller_payout=split.seller_payout,
        )
        return await self._repository.add_order(order)

    async def capture(self, order_id: str) -> Order:
        """Charge the buyer and hold the funds in escrow."""
        order = await self._require(order_id)
        if order.status == OrderStatus.HELD:
            # Already captured. Returning the order rather than raising keeps a
            # retried checkout from looking like a failure to the caller.
            return order
        if not can_transition(order.status, OrderStatus.HELD):
            raise OrderTransitionError(order.status, OrderStatus.HELD)

        try:
            payment = await self._provider.capture(
                amount=order.total,
                buyer_id=order.buyer_id,
                idempotency_key=capture_key(order.id),
            )
        except PaymentDeclinedError as exc:
            logger.warning("capture declined for order %s: %s", order.id, exc)
            await self._move(order, OrderStatus.FAILED, failure_reason=str(exc))
            raise
        except PaymentError as exc:
            # A retryable failure leaves the order where it was, so checkout can
            # be tried again; only a definitive failure is recorded as FAILED.
            if exc.retryable:
                logger.warning("capture failed retryably for order %s: %s", order.id, exc)
                raise
            await self._move(order, OrderStatus.FAILED, failure_reason=str(exc))
            raise

        held = await self._move(
            order, OrderStatus.HELD, payment_reference=payment.reference
        )

        transaction = LedgerTransaction(
            order_id=held.id,
            kind=LedgerEntryKind.CAPTURE,
            entries=[
                _entry(
                    "", held.id, LedgerAccount.ESCROW, EntryDirection.DEBIT,
                    held.total, LedgerEntryKind.CAPTURE,
                ),
                _entry(
                    "", held.id, LedgerAccount.BUYER, EntryDirection.CREDIT,
                    held.total, LedgerEntryKind.CAPTURE,
                ),
            ],
        )
        await self._post(transaction)
        return held

    async def mark_shipped(self, order_id: str, tracking: str | None = None) -> Order:
        """The seller has sent the item. Starts the auto-release clock."""
        order = await self._require(order_id)
        return await self._move(
            order,
            OrderStatus.SHIPPED,
            tracking_reference=tracking,
            auto_release_at=datetime.now(UTC) + self._auto_release_after,
        )

    async def confirm_delivery(self, order_id: str) -> Order:
        """The buyer confirms the item arrived as described."""
        order = await self._require(order_id)
        return await self._move(order, OrderStatus.DELIVERED)

    async def release(self, order_id: str) -> Order:
        """Settle: pay the seller and take the platform fee."""
        order = await self._require(order_id)
        if order.status == OrderStatus.RELEASED:
            return order
        if not can_transition(order.status, OrderStatus.RELEASED):
            raise OrderTransitionError(order.status, OrderStatus.RELEASED)

        await self._provider.payout(
            amount=order.seller_payout,
            seller_id=order.seller_id,
            idempotency_key=payout_key(order.id),
        )
        released = await self._move(order, OrderStatus.RELEASED)

        # Escrow empties exactly: fee plus payout equals the captured total, so
        # this transaction balances by construction.
        transaction = LedgerTransaction(
            order_id=released.id,
            kind=LedgerEntryKind.RELEASE_PAYOUT,
            entries=[
                _entry(
                    "", released.id, LedgerAccount.PLATFORM, EntryDirection.DEBIT,
                    released.platform_fee, LedgerEntryKind.RELEASE_FEE,
                ),
                _entry(
                    "", released.id, LedgerAccount.SELLER, EntryDirection.DEBIT,
                    released.seller_payout, LedgerEntryKind.RELEASE_PAYOUT,
                ),
                _entry(
                    "", released.id, LedgerAccount.ESCROW, EntryDirection.CREDIT,
                    released.total, LedgerEntryKind.RELEASE_PAYOUT,
                ),
            ],
        )
        await self._post(transaction)
        return released

    async def open_dispute(self, order_id: str, reason: str) -> Order:
        """The buyer says something is wrong. Freezes settlement."""
        order = await self._require(order_id)
        return await self._move(order, OrderStatus.DISPUTED, dispute_reason=reason)

    async def refund(self, order_id: str, reason: str | None = None) -> Order:
        """Return the full amount to the buyer and empty escrow."""
        order = await self._require(order_id)
        if order.status == OrderStatus.REFUNDED:
            return order
        if not can_transition(order.status, OrderStatus.REFUNDED):
            raise OrderTransitionError(order.status, OrderStatus.REFUNDED)
        if order.payment_reference is None:
            raise PaymentError("cannot refund an order that was never captured")

        await self._provider.refund(
            payment_reference=order.payment_reference,
            amount=order.total,
            idempotency_key=refund_key(order.id),
        )
        refunded = await self._move(
            order, OrderStatus.REFUNDED, dispute_reason=reason or order.dispute_reason
        )

        transaction = LedgerTransaction(
            order_id=refunded.id,
            kind=LedgerEntryKind.REFUND,
            entries=[
                _entry(
                    "", refunded.id, LedgerAccount.BUYER, EntryDirection.DEBIT,
                    refunded.total, LedgerEntryKind.REFUND,
                ),
                _entry(
                    "", refunded.id, LedgerAccount.ESCROW, EntryDirection.CREDIT,
                    refunded.total, LedgerEntryKind.REFUND,
                ),
            ],
        )
        await self._post(transaction)
        return refunded

    async def release_due_orders(self, now: datetime | None = None) -> list[Order]:
        """Settle shipped orders whose confirmation window has passed.

        A buyer who never confirms must not be able to withhold a seller's
        money forever. Called by a scheduled job.
        """
        moment = now or datetime.now(UTC)
        released: list[Order] = []
        for order in await self._repository.orders_awaiting_release(moment):
            if not order.is_due_for_auto_release(moment):
                continue
            released.append(await self.release(order.id))
        return released

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------
    async def _require(self, order_id: str) -> Order:
        order = await self._repository.get_order(order_id)
        if order is None:
            raise KeyError(f"unknown order: {order_id}")
        return order

    async def _post(self, transaction: LedgerTransaction) -> None:
        """Persist a balanced transaction, stamping its id onto every entry."""
        stamped = transaction.model_copy(
            update={
                "entries": [
                    entry.model_copy(update={"transaction_id": transaction.id})
                    for entry in transaction.entries
                ]
            }
        )
        await self._repository.post_transaction(stamped)
