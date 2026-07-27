"""The escrow lifecycle, and the ledger it leaves behind.

The assertion that matters most in this file: **escrow nets to zero on every
terminal order**, and the fee plus the payout equals what was captured. If
either breaks, money has been lost or invented.
"""
from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest

from src.database.session import create_all, create_engine, create_session_factory
from src.models.common import Money
from src.models.ledger import LedgerAccount, balance_of
from src.models.orders import OrderStatus, OrderTransitionError
from src.payments.base import PaymentDeclinedError, PaymentError
from src.payments.simulated import SimulatedPaymentProvider
from src.services.escrow import EscrowService
from src.services.orders import (
    InMemoryOrderRepository,
    OrderRepository,
    SqlOrderRepository,
)

SQLITE_MEMORY_URL = "sqlite+aiosqlite:///:memory:"

ITEM = Money.from_dollars("30.00")
SHIP = Money.from_dollars("4.00")
TOTAL = Money.from_dollars("34.00")


@pytest.fixture(params=["memory", "sqlite"])
async def order_repo(request: pytest.FixtureRequest) -> AsyncIterator[OrderRepository]:
    """Both implementations, held to the same behavior."""
    if request.param == "memory":
        yield InMemoryOrderRepository()
        return
    engine = create_engine(SQLITE_MEMORY_URL)
    await create_all(engine)
    try:
        yield SqlOrderRepository(create_session_factory(engine))
    finally:
        await engine.dispose()


@pytest.fixture
def provider() -> SimulatedPaymentProvider:
    return SimulatedPaymentProvider()


@pytest.fixture
def escrow(
    order_repo: OrderRepository, provider: SimulatedPaymentProvider
) -> EscrowService:
    return EscrowService(order_repo, provider, fee_basis_points=850)


async def _new_order(escrow: EscrowService) -> str:
    order = await escrow.create_order(
        offer_id="offer-1",
        request_id="request-1",
        buyer_id="buyer-1",
        seller_id="seller-1",
        item_price=ITEM,
        shipping=SHIP,
    )
    return order.id


class TestHappyPath:
    async def test_checkout_to_settlement(
        self,
        escrow: EscrowService,
        order_repo: OrderRepository,
        provider: SimulatedPaymentProvider,
    ) -> None:
        order_id = await _new_order(escrow)

        held = await escrow.capture(order_id)
        assert held.status == OrderStatus.HELD
        assert held.payment_reference is not None

        shipped = await escrow.mark_shipped(order_id, "1Z999")
        assert shipped.status == OrderStatus.SHIPPED
        assert shipped.auto_release_at is not None

        await escrow.confirm_delivery(order_id)
        released = await escrow.release(order_id)
        assert released.status == OrderStatus.RELEASED

        assert provider.captures == [("buyer-1", TOTAL)]
        assert provider.payouts == [("seller-1", released.seller_payout)]

    async def test_escrow_nets_to_zero_after_settlement(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        """The invariant. Money in equals money out, to the cent."""
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)
        await escrow.confirm_delivery(order_id)
        order = await escrow.release(order_id)

        entries = await order_repo.ledger_for_order(order_id)
        assert balance_of(LedgerAccount.ESCROW, entries) == 0
        assert balance_of(LedgerAccount.BUYER, entries) == -TOTAL.amount_cents
        assert (
            balance_of(LedgerAccount.PLATFORM, entries)
            + balance_of(LedgerAccount.SELLER, entries)
            == TOTAL.amount_cents
        )
        assert order.platform_fee.amount_cents == balance_of(LedgerAccount.PLATFORM, entries)
        assert order.seller_payout.amount_cents == balance_of(LedgerAccount.SELLER, entries)

    async def test_every_posted_transaction_balances(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)
        await escrow.confirm_delivery(order_id)
        await escrow.release(order_id)

        entries = await order_repo.ledger_for_order(order_id)
        by_transaction: dict[str, int] = {}
        for entry in entries:
            by_transaction[entry.transaction_id] = (
                by_transaction.get(entry.transaction_id, 0) + entry.signed_cents
            )
        assert by_transaction, "expected ledger entries"
        assert all(net == 0 for net in by_transaction.values()), by_transaction

    async def test_the_fee_matches_the_configured_rate(
        self, order_repo: OrderRepository, provider: SimulatedPaymentProvider
    ) -> None:
        service = EscrowService(order_repo, provider, fee_basis_points=1000)
        order = await service.create_order(
            offer_id="o",
            request_id="r",
            buyer_id="b",
            seller_id="s",
            item_price=Money.from_dollars("100.00"),
            shipping=Money.zero(),
        )
        assert order.platform_fee == Money.from_dollars("10.00")
        assert order.seller_payout == Money.from_dollars("90.00")


class TestRefunds:
    async def test_a_held_order_refunds_and_empties_escrow(
        self,
        escrow: EscrowService,
        order_repo: OrderRepository,
        provider: SimulatedPaymentProvider,
    ) -> None:
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        refunded = await escrow.refund(order_id, "seller never shipped")

        assert refunded.status == OrderStatus.REFUNDED
        assert len(provider.refunds) == 1

        entries = await order_repo.ledger_for_order(order_id)
        assert balance_of(LedgerAccount.ESCROW, entries) == 0
        # The buyer is whole again: out and back in.
        assert balance_of(LedgerAccount.BUYER, entries) == 0
        assert balance_of(LedgerAccount.SELLER, entries) == 0

    async def test_a_dispute_can_resolve_to_a_refund(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)
        disputed = await escrow.open_dispute(order_id, "not as described")
        assert disputed.status == OrderStatus.DISPUTED

        refunded = await escrow.refund(order_id)
        assert refunded.status == OrderStatus.REFUNDED
        entries = await order_repo.ledger_for_order(order_id)
        assert balance_of(LedgerAccount.ESCROW, entries) == 0

    async def test_a_dispute_can_resolve_in_the_sellers_favour(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)
        await escrow.open_dispute(order_id, "late")
        released = await escrow.release(order_id)

        assert released.status == OrderStatus.RELEASED
        entries = await order_repo.ledger_for_order(order_id)
        assert balance_of(LedgerAccount.ESCROW, entries) == 0

    async def test_a_settled_order_cannot_be_refunded(
        self, escrow: EscrowService
    ) -> None:
        """Otherwise a buyer keeps the goods and gets the money back."""
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)
        await escrow.confirm_delivery(order_id)
        await escrow.release(order_id)

        with pytest.raises(OrderTransitionError):
            await escrow.refund(order_id)

    async def test_an_uncaptured_order_cannot_be_refunded(
        self, escrow: EscrowService
    ) -> None:
        order_id = await _new_order(escrow)
        with pytest.raises(OrderTransitionError):
            await escrow.refund(order_id)


class TestFailures:
    async def test_a_declined_capture_fails_the_order(
        self, order_repo: OrderRepository
    ) -> None:
        service = EscrowService(
            order_repo, SimulatedPaymentProvider(decline_buyers={"buyer-1"})
        )
        order_id = await _new_order(service)

        with pytest.raises(PaymentDeclinedError):
            await service.capture(order_id)

        order = await order_repo.get_order(order_id)
        assert order is not None
        assert order.status == OrderStatus.FAILED
        assert order.failure_reason is not None

    async def test_a_declined_capture_writes_no_ledger_entries(
        self, order_repo: OrderRepository
    ) -> None:
        """No money moved, so the ledger must stay silent about it."""
        service = EscrowService(
            order_repo, SimulatedPaymentProvider(decline_buyers={"buyer-1"})
        )
        order_id = await _new_order(service)
        with pytest.raises(PaymentDeclinedError):
            await service.capture(order_id)

        assert await order_repo.ledger_for_order(order_id) == []

    async def test_a_retryable_failure_leaves_the_order_payable(
        self, order_repo: OrderRepository
    ) -> None:
        """A provider outage must not permanently fail a legitimate checkout."""
        flaky = SimulatedPaymentProvider(
            fail_with=PaymentError("provider unavailable", retryable=True)
        )
        service = EscrowService(order_repo, flaky)
        order_id = await _new_order(service)

        with pytest.raises(PaymentError):
            await service.capture(order_id)

        order = await order_repo.get_order(order_id)
        assert order is not None
        assert order.status == OrderStatus.PENDING_PAYMENT

    async def test_a_repeated_capture_is_a_no_op(
        self, escrow: EscrowService, provider: SimulatedPaymentProvider
    ) -> None:
        order_id = await _new_order(escrow)
        first = await escrow.capture(order_id)
        second = await escrow.capture(order_id)

        assert first.id == second.id
        assert len(provider.captures) == 1

    async def test_a_repeated_release_does_not_pay_twice(
        self,
        escrow: EscrowService,
        order_repo: OrderRepository,
        provider: SimulatedPaymentProvider,
    ) -> None:
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)
        await escrow.confirm_delivery(order_id)
        await escrow.release(order_id)
        await escrow.release(order_id)

        assert len(provider.payouts) == 1
        entries = await order_repo.ledger_for_order(order_id)
        assert balance_of(LedgerAccount.ESCROW, entries) == 0

    async def test_shipping_before_payment_is_refused(
        self, escrow: EscrowService
    ) -> None:
        order_id = await _new_order(escrow)
        with pytest.raises(OrderTransitionError):
            await escrow.mark_shipped(order_id)

    async def test_an_unknown_order_raises(self, escrow: EscrowService) -> None:
        with pytest.raises(KeyError, match="unknown order"):
            await escrow.capture("ghost")


class TestAutoRelease:
    async def test_a_stale_shipped_order_settles_itself(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        """A silent buyer must not be able to withhold a seller's money."""
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)

        # Pretend the confirmation window has passed.
        order = await order_repo.get_order(order_id)
        assert order is not None
        await order_repo.save_order(
            order.model_copy(update={"auto_release_at": datetime.now(UTC) - timedelta(days=1)})
        )

        released = await escrow.release_due_orders()
        assert [entry.id for entry in released] == [order_id]

        entries = await order_repo.ledger_for_order(order_id)
        assert balance_of(LedgerAccount.ESCROW, entries) == 0

    async def test_an_order_inside_its_window_is_left_alone(
        self, escrow: EscrowService
    ) -> None:
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)
        assert await escrow.release_due_orders() == []

    async def test_a_disputed_order_never_auto_releases(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        """A dispute freezes settlement; the timer must not override it."""
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)
        await escrow.mark_shipped(order_id)
        order = await order_repo.get_order(order_id)
        assert order is not None
        await order_repo.save_order(
            order.model_copy(update={"auto_release_at": datetime.now(UTC) - timedelta(days=1)})
        )
        await escrow.open_dispute(order_id, "not as described")

        assert await escrow.release_due_orders() == []


class TestPersistence:
    async def test_an_order_survives_the_round_trip(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        order_id = await _new_order(escrow)
        await escrow.capture(order_id)

        stored = await order_repo.get_order(order_id)
        assert stored is not None
        assert stored.total == TOTAL
        assert stored.platform_fee.amount_cents + stored.seller_payout.amount_cents == (
            TOTAL.amount_cents
        )

    async def test_orders_are_listed_for_both_parties(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        order_id = await _new_order(escrow)
        assert [entry.id for entry in await order_repo.orders_for_user("buyer-1")] == [order_id]
        assert [entry.id for entry in await order_repo.orders_for_user("seller-1")] == [order_id]
        assert await order_repo.orders_for_user("stranger") == []

    async def test_an_offer_maps_to_its_order(
        self, escrow: EscrowService, order_repo: OrderRepository
    ) -> None:
        """Backs the rule that an accepted bid can only be bought once."""
        order_id = await _new_order(escrow)
        found = await order_repo.order_for_offer("offer-1")
        assert found is not None
        assert found.id == order_id
        assert await order_repo.order_for_offer("other") is None
