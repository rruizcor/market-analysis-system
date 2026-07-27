"""Fee arithmetic, the ledger's balance invariant, and the order state machine."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.models.common import Money
from src.models.ledger import (
    EntryDirection,
    LedgerAccount,
    LedgerEntry,
    LedgerEntryKind,
    LedgerTransaction,
    balance_of,
)
from src.models.orders import (
    Order,
    OrderStatus,
    OrderTransitionError,
    allowed_transitions,
    can_transition,
)
from src.payments.base import PaymentDeclinedError, capture_key, payout_key, refund_key
from src.payments.fees import split_fee
from src.payments.simulated import SimulatedPaymentProvider


class TestFeeSplit:
    def test_a_clean_percentage(self) -> None:
        split = split_fee(Money.from_dollars("100.00"), 850)
        assert split.platform_fee == Money.from_dollars("8.50")
        assert split.seller_payout == Money.from_dollars("91.50")

    @pytest.mark.parametrize(
        "cents", [1, 2, 3, 7, 33, 99, 101, 333, 1234, 3333, 9999, 100_00, 123_45]
    )
    def test_the_split_always_reconstructs_the_total(self, cents: int) -> None:
        """The invariant that matters: no cent is ever lost or invented.

        Computing fee and payout independently (8% and 92%) breaks this
        whenever rounding falls badly, and the discrepancy surfaces later as a
        ledger that will not balance.
        """
        split = split_fee(Money(amount_cents=cents), 850)
        assert split.is_balanced()
        assert split.platform_fee.amount_cents + split.seller_payout.amount_cents == cents

    @pytest.mark.parametrize("bps", [0, 1, 250, 850, 1000, 3333, 10_000])
    def test_it_holds_at_every_fee_rate(self, bps: int) -> None:
        split = split_fee(Money.from_dollars("33.33"), bps)
        assert split.is_balanced()

    def test_rounding_is_half_up(self) -> None:
        # 8.5% of $0.10 = 0.85 cents, which rounds to 1.
        split = split_fee(Money(amount_cents=10), 850)
        assert split.platform_fee.amount_cents == 1
        assert split.seller_payout.amount_cents == 9

    def test_a_zero_fee_pays_everything_out(self) -> None:
        split = split_fee(Money.from_dollars("40.00"), 0)
        assert split.platform_fee.amount_cents == 0
        assert split.seller_payout == Money.from_dollars("40.00")

    def test_a_zero_total_splits_to_zero(self) -> None:
        split = split_fee(Money.zero(), 850)
        assert split.is_balanced()
        assert split.seller_payout.amount_cents == 0

    def test_the_fee_never_exceeds_the_total(self) -> None:
        """One cent at 100% must not leave the seller owing money."""
        split = split_fee(Money(amount_cents=1), 10_000)
        assert split.seller_payout.amount_cents == 0
        assert split.is_balanced()

    def test_currency_is_preserved(self) -> None:
        split = split_fee(Money(amount_cents=5000, currency="EUR"), 850)
        assert split.platform_fee.currency == "EUR"
        assert split.seller_payout.currency == "EUR"

    @pytest.mark.parametrize("bps", [-1, 10_001])
    def test_impossible_fee_rates_are_rejected(self, bps: int) -> None:
        with pytest.raises(ValueError):
            split_fee(Money.from_dollars("10.00"), bps)


def _entry(
    account: LedgerAccount, direction: EntryDirection, cents: int, currency: str = "USD"
) -> LedgerEntry:
    return LedgerEntry(
        transaction_id="t1",
        order_id="o1",
        account=account,
        direction=direction,
        amount=Money(amount_cents=cents, currency=currency),
        kind=LedgerEntryKind.CAPTURE,
    )


class TestLedger:
    def test_a_balanced_transaction_is_accepted(self) -> None:
        transaction = LedgerTransaction(
            order_id="o1",
            kind=LedgerEntryKind.CAPTURE,
            entries=[
                _entry(LedgerAccount.ESCROW, EntryDirection.DEBIT, 3400),
                _entry(LedgerAccount.BUYER, EntryDirection.CREDIT, 3400),
            ],
        )
        assert len(transaction.entries) == 2

    def test_an_unbalanced_transaction_is_refused(self) -> None:
        """The whole point of double entry: it cannot be posted wrong quietly."""
        with pytest.raises(ValueError, match="unbalanced"):
            LedgerTransaction(
                order_id="o1",
                kind=LedgerEntryKind.CAPTURE,
                entries=[
                    _entry(LedgerAccount.ESCROW, EntryDirection.DEBIT, 3400),
                    _entry(LedgerAccount.BUYER, EntryDirection.CREDIT, 3399),
                ],
            )

    def test_a_three_way_split_balances(self) -> None:
        transaction = LedgerTransaction(
            order_id="o1",
            kind=LedgerEntryKind.RELEASE_PAYOUT,
            entries=[
                _entry(LedgerAccount.PLATFORM, EntryDirection.DEBIT, 289),
                _entry(LedgerAccount.SELLER, EntryDirection.DEBIT, 3111),
                _entry(LedgerAccount.ESCROW, EntryDirection.CREDIT, 3400),
            ],
        )
        assert len(transaction.entries) == 3

    def test_mixed_currencies_are_refused(self) -> None:
        with pytest.raises(ValueError, match="mixed currencies"):
            LedgerTransaction(
                order_id="o1",
                kind=LedgerEntryKind.CAPTURE,
                entries=[
                    _entry(LedgerAccount.ESCROW, EntryDirection.DEBIT, 3400),
                    _entry(LedgerAccount.BUYER, EntryDirection.CREDIT, 3400, "EUR"),
                ],
            )

    def test_a_single_entry_is_not_a_transaction(self) -> None:
        with pytest.raises(ValueError):
            LedgerTransaction(
                order_id="o1",
                kind=LedgerEntryKind.CAPTURE,
                entries=[_entry(LedgerAccount.ESCROW, EntryDirection.DEBIT, 3400)],
            )

    def test_balances_are_derived_by_replay(self) -> None:
        entries = [
            _entry(LedgerAccount.ESCROW, EntryDirection.DEBIT, 3400),
            _entry(LedgerAccount.BUYER, EntryDirection.CREDIT, 3400),
            _entry(LedgerAccount.ESCROW, EntryDirection.CREDIT, 3400),
            _entry(LedgerAccount.SELLER, EntryDirection.DEBIT, 3111),
            _entry(LedgerAccount.PLATFORM, EntryDirection.DEBIT, 289),
        ]
        assert balance_of(LedgerAccount.ESCROW, entries) == 0
        assert balance_of(LedgerAccount.SELLER, entries) == 3111
        assert balance_of(LedgerAccount.PLATFORM, entries) == 289
        assert balance_of(LedgerAccount.BUYER, entries) == -3400

    def test_entries_are_immutable(self) -> None:
        """A written ledger entry is history; correcting it means reversing it."""
        entry = _entry(LedgerAccount.ESCROW, EntryDirection.DEBIT, 100)
        with pytest.raises(ValueError):
            entry.amount = Money(amount_cents=1)  # type: ignore[misc]


def make_order(status: OrderStatus = OrderStatus.PENDING_PAYMENT, **overrides: object) -> Order:
    defaults: dict[str, object] = {
        "offer_id": "offer-1",
        "request_id": "request-1",
        "buyer_id": "buyer-1",
        "seller_id": "seller-1",
        "item_price": Money.from_dollars("30.00"),
        "shipping": Money.from_dollars("4.00"),
        "total": Money.from_dollars("34.00"),
        "platform_fee": Money.from_dollars("2.89"),
        "seller_payout": Money.from_dollars("31.11"),
        "status": status,
    }
    defaults.update(overrides)
    return Order(**defaults)  # type: ignore[arg-type]


class TestOrderStateMachine:
    def test_the_happy_path_is_reachable(self) -> None:
        path = [
            (OrderStatus.PENDING_PAYMENT, OrderStatus.HELD),
            (OrderStatus.HELD, OrderStatus.SHIPPED),
            (OrderStatus.SHIPPED, OrderStatus.DELIVERED),
            (OrderStatus.DELIVERED, OrderStatus.RELEASED),
        ]
        assert all(can_transition(current, target) for current, target in path)

    @pytest.mark.parametrize(
        "status",
        [
            OrderStatus.RELEASED,
            OrderStatus.REFUNDED,
            OrderStatus.CANCELLED,
            OrderStatus.FAILED,
        ],
    )
    def test_terminal_states_go_nowhere(self, status: OrderStatus) -> None:
        """Settled money must not be settled again."""
        assert allowed_transitions(status) == frozenset()
        assert make_order(status).is_terminal

    def test_an_unpaid_order_cannot_be_released(self) -> None:
        assert not can_transition(OrderStatus.PENDING_PAYMENT, OrderStatus.RELEASED)

    def test_a_released_order_cannot_be_refunded(self) -> None:
        """Otherwise a buyer could take the goods and the money back."""
        assert not can_transition(OrderStatus.RELEASED, OrderStatus.REFUNDED)

    def test_a_refunded_order_cannot_be_released(self) -> None:
        assert not can_transition(OrderStatus.REFUNDED, OrderStatus.RELEASED)

    def test_a_dispute_resolves_both_ways(self) -> None:
        assert can_transition(OrderStatus.DISPUTED, OrderStatus.REFUNDED)
        assert can_transition(OrderStatus.DISPUTED, OrderStatus.RELEASED)

    def test_held_money_can_only_ship_dispute_or_refund(self) -> None:
        assert allowed_transitions(OrderStatus.HELD) == frozenset(
            {OrderStatus.SHIPPED, OrderStatus.DISPUTED, OrderStatus.REFUNDED}
        )

    def test_every_status_has_a_transition_rule(self) -> None:
        """A status with no entry would raise a KeyError at runtime."""
        for status in OrderStatus:
            assert isinstance(allowed_transitions(status), frozenset)

    def test_the_error_names_what_was_allowed(self) -> None:
        error = OrderTransitionError(OrderStatus.RELEASED, OrderStatus.REFUNDED)
        assert "released" in str(error)
        assert "nothing" in str(error)


class TestAutoRelease:
    def test_a_shipped_order_past_its_deadline_is_due(self) -> None:
        order = make_order(
            OrderStatus.SHIPPED, auto_release_at=datetime.now(UTC) - timedelta(hours=1)
        )
        assert order.is_due_for_auto_release()

    def test_a_shipped_order_inside_its_window_is_not(self) -> None:
        order = make_order(
            OrderStatus.SHIPPED, auto_release_at=datetime.now(UTC) + timedelta(days=3)
        )
        assert not order.is_due_for_auto_release()

    def test_an_unshipped_order_is_never_due(self) -> None:
        order = make_order(
            OrderStatus.HELD, auto_release_at=datetime.now(UTC) - timedelta(days=30)
        )
        assert not order.is_due_for_auto_release()

    def test_a_disputed_order_is_never_due(self) -> None:
        """A dispute must freeze settlement, not race the timer."""
        order = make_order(
            OrderStatus.DISPUTED, auto_release_at=datetime.now(UTC) - timedelta(days=30)
        )
        assert not order.is_due_for_auto_release()


class TestIdempotencyKeys:
    def test_keys_are_stable_for_an_order(self) -> None:
        """A retry must reuse the key, or the provider cannot collapse it."""
        assert capture_key("order-1") == capture_key("order-1")
        assert capture_key("order-1") != capture_key("order-2")

    def test_operations_do_not_share_a_key(self) -> None:
        assert len({capture_key("o"), refund_key("o"), payout_key("o")}) == 3


class TestSimulatedProvider:
    async def test_capture_returns_a_reference(self) -> None:
        provider = SimulatedPaymentProvider()
        result = await provider.capture(
            amount=Money.from_dollars("34.00"), buyer_id="b1", idempotency_key="k1"
        )
        assert result.reference.startswith("sim_pay_")

    async def test_a_repeated_capture_does_not_charge_twice(self) -> None:
        """The behavior that makes a timed-out checkout safe to retry."""
        provider = SimulatedPaymentProvider()
        first = await provider.capture(
            amount=Money.from_dollars("34.00"), buyer_id="b1", idempotency_key="k1"
        )
        second = await provider.capture(
            amount=Money.from_dollars("34.00"), buyer_id="b1", idempotency_key="k1"
        )
        assert first.reference == second.reference
        assert len(provider.captures) == 1

    async def test_a_declined_buyer_raises(self) -> None:
        provider = SimulatedPaymentProvider(decline_buyers={"broke"})
        with pytest.raises(PaymentDeclinedError):
            await provider.capture(
                amount=Money.from_dollars("34.00"), buyer_id="broke", idempotency_key="k"
            )

    async def test_a_decline_is_not_retryable(self) -> None:
        provider = SimulatedPaymentProvider(decline_buyers={"broke"})
        with pytest.raises(PaymentDeclinedError) as caught:
            await provider.capture(
                amount=Money.from_dollars("1.00"), buyer_id="broke", idempotency_key="k"
            )
        assert caught.value.retryable is False

    async def test_refund_requires_a_payment_reference(self) -> None:
        provider = SimulatedPaymentProvider()
        with pytest.raises(Exception, match="payment reference"):
            await provider.refund(
                payment_reference="", amount=Money.from_dollars("1.00"), idempotency_key="k"
            )

    async def test_a_repeated_payout_does_not_pay_twice(self) -> None:
        provider = SimulatedPaymentProvider()
        for _ in range(2):
            await provider.payout(
                amount=Money.from_dollars("31.11"), seller_id="s1", idempotency_key="k"
            )
        assert len(provider.payouts) == 1
