"""Money arithmetic, condition ordering, and seller trust."""
from __future__ import annotations

from decimal import Decimal

import pytest

from src.models.common import (
    Condition,
    Money,
    SellerRef,
    condition_rank,
    meets_condition_floor,
)


class TestMoney:
    def test_from_dollars_is_exact(self) -> None:
        assert Money.from_dollars("19.99").amount_cents == 1999
        assert Money.from_dollars(20).amount_cents == 2000

    def test_from_dollars_avoids_float_drift(self) -> None:
        # 0.1 + 0.2 == 0.30000000000000004 in binary floating point.
        assert Money.from_dollars(0.1 + 0.2).amount_cents == 30

    def test_from_dollars_rounds_half_up(self) -> None:
        assert Money.from_dollars("1.005").amount_cents == 101

    def test_dollars_round_trips(self) -> None:
        assert Money(amount_cents=1234).dollars == Decimal("12.34")

    def test_addition_and_subtraction(self) -> None:
        assert (Money.from_dollars(10) + Money.from_dollars(5.5)).amount_cents == 1550
        assert (Money.from_dollars(10) - Money.from_dollars(4)).amount_cents == 600

    def test_subtraction_clamps_at_zero(self) -> None:
        """Amounts are non-negative, so a larger subtrahend yields zero, not a crash."""
        assert (Money.from_dollars(5) - Money.from_dollars(9)).amount_cents == 0

    def test_currency_mismatch_is_rejected(self) -> None:
        with pytest.raises(ValueError, match="currency mismatch"):
            Money.from_dollars(1, "USD") + Money.from_dollars(1, "EUR")

    def test_comparisons(self) -> None:
        assert Money.from_dollars(5) < Money.from_dollars(10)
        assert Money.from_dollars(10) >= Money.from_dollars(10)

    def test_currency_is_normalized_to_uppercase(self) -> None:
        assert Money(amount_cents=1, currency="usd").currency == "USD"

    def test_negative_amounts_are_rejected(self) -> None:
        with pytest.raises(ValueError):
            Money(amount_cents=-1)


class TestCondition:
    def test_ordering_places_new_above_used(self) -> None:
        assert condition_rank(Condition.NEW_WITH_TAGS) > condition_rank(Condition.GOOD)
        assert condition_rank(Condition.GOOD) > condition_rank(Condition.POOR)

    def test_floor_accepts_equal_or_better(self) -> None:
        assert meets_condition_floor(Condition.EXCELLENT, Condition.GOOD)
        assert meets_condition_floor(Condition.GOOD, Condition.GOOD)

    def test_floor_rejects_worse(self) -> None:
        assert not meets_condition_floor(Condition.POOR, Condition.FAIR)

    def test_unknown_passes_a_good_floor(self) -> None:
        """Unlabeled listings must not be silently discarded by a default floor."""
        assert meets_condition_floor(Condition.UNKNOWN, Condition.GOOD)


class TestSellerTrust:
    def test_unrated_seller_is_neutral(self) -> None:
        seller = SellerRef(id="s", display_name="S", platform="test")
        assert seller.trust_score == 0.5

    def test_high_rating_and_volume_beats_low(self) -> None:
        strong = SellerRef(
            id="a", display_name="A", platform="test", rating=4.9, sales_count=500
        )
        weak = SellerRef(id="b", display_name="B", platform="test", rating=3.2, sales_count=4)
        assert strong.trust_score > weak.trust_score

    def test_trust_score_stays_within_bounds(self) -> None:
        perfect = SellerRef(
            id="a",
            display_name="A",
            platform="test",
            rating=5.0,
            sales_count=10_000,
            verified=True,
        )
        assert 0.0 <= perfect.trust_score <= 1.0
