"""Ranking behavior, including the regression that motivated ratio pricing."""
from __future__ import annotations

import pytest

from src.matching.matcher import ItemMatcher
from src.models.common import Money
from src.models.wishlist import CanonicalItem
from src.ranking.ranker import Ranker
from tests.conftest import make_listing


@pytest.fixture
def ranker() -> Ranker:
    return Ranker(weight_match=0.5, weight_price=0.35, weight_seller=0.15)


@pytest.fixture
def matcher() -> ItemMatcher:
    return ItemMatcher()


class TestRanker:
    def test_empty_input_returns_empty(self, ranker: Ranker, align_item: CanonicalItem) -> None:
        assert ranker.rank(align_item, []) == []

    def test_weights_are_normalized(self) -> None:
        """Weights are interpretable regardless of the scale they're configured at."""
        ranker = Ranker(weight_match=5, weight_price=3.5, weight_seller=1.5)
        assert ranker.weight_match == pytest.approx(0.5)
        assert ranker.weight_price == pytest.approx(0.35)

    def test_zero_weights_are_rejected(self) -> None:
        with pytest.raises(ValueError, match="positive"):
            Ranker(weight_match=0, weight_price=0, weight_seller=0)

    def test_cheaper_wins_when_match_is_equal(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        cheap = make_listing(external_id="cheap", price=40.0, shipping=0.0)
        dear = make_listing(external_id="dear", price=70.0, shipping=0.0)
        ranked = ranker.rank(
            align_item, [matcher.match(align_item, dear), matcher.match(align_item, cheap)]
        )
        assert ranked[0].listing.external_id == "cheap"

    def test_exact_match_beats_a_slightly_cheaper_near_miss(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        """Regression: min-max price scoring let a $10 gap outweigh a brand match.

        Ratio-based pricing keeps the price penalty proportional, so the exact
        Lululemon in the right size wins over an off-brand alternative.
        """
        exact = make_listing(
            external_id="exact",
            title="Lululemon Align Leggings Black Size 6",
            price=45.0,
            shipping=5.0,
        )
        near_miss = make_listing(
            external_id="near",
            title="Athleta Salutation Leggings Black Size 6",
            brand=None,
            price=32.0,
            shipping=7.97,
        )
        ranked = ranker.rank(
            align_item,
            [matcher.match(align_item, near_miss), matcher.match(align_item, exact)],
        )
        assert ranked[0].listing.external_id == "exact"
        # The alternative still surfaces — buyers asked for "these or similar".
        assert ranked[1].listing.external_id == "near"

    def test_price_score_is_a_ratio(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        cheap = make_listing(external_id="a", price=25.0, shipping=0.0)
        double = make_listing(external_id="b", price=50.0, shipping=0.0)
        ranked = {
            entry.listing.external_id: entry
            for entry in ranker.rank(
                align_item, [matcher.match(align_item, cheap), matcher.match(align_item, double)]
            )
        }
        assert ranked["a"].price_score == pytest.approx(1.0)
        assert ranked["b"].price_score == pytest.approx(0.5)

    def test_landed_cost_includes_shipping(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        """A cheap item with punishing shipping must not look like a bargain."""
        sneaky = make_listing(external_id="sneaky", price=30.0, shipping=25.0)
        honest = make_listing(external_id="honest", price=45.0, shipping=0.0)
        ranked = ranker.rank(
            align_item,
            [matcher.match(align_item, sneaky), matcher.match(align_item, honest)],
        )
        assert ranked[0].listing.external_id == "honest"
        assert ranked[0].landed_cost == Money.from_dollars(45)

    def test_seller_trust_breaks_a_tie(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        trusted = make_listing(external_id="trusted", rating=4.9, sales_count=800)
        risky = make_listing(external_id="risky", rating=3.0, sales_count=2)
        ranked = ranker.rank(
            align_item, [matcher.match(align_item, risky), matcher.match(align_item, trusted)]
        )
        assert ranked[0].listing.external_id == "trusted"

    def test_savings_are_computed_against_the_reference_price(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        """The wishlist's own price is what makes a saving meaningful."""
        assert align_item.reference_price == Money.from_dollars(98)
        listing = make_listing(price=50.0, shipping=5.0)
        ranked = ranker.rank(align_item, [matcher.match(align_item, listing)])
        assert ranked[0].savings_vs_reference == Money.from_dollars(43)

    def test_no_savings_when_more_expensive_than_reference(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        listing = make_listing(price=150.0, shipping=0.0)
        ranked = ranker.rank(align_item, [matcher.match(align_item, listing)])
        assert ranked[0].savings_vs_reference is None

    def test_no_savings_without_a_reference_price(
        self, ranker: Ranker, matcher: ItemMatcher
    ) -> None:
        item = CanonicalItem(title="Lululemon Align leggings", brand="lululemon")
        ranked = ranker.rank(item, [matcher.match(item, make_listing())])
        assert ranked[0].savings_vs_reference is None

    def test_results_are_deterministically_ordered(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        """Identical listings must not shuffle between runs."""
        listings = [make_listing(external_id=f"id-{index}") for index in range(5)]
        matches = [matcher.match(align_item, listing) for listing in listings]
        first = [entry.listing.key for entry in ranker.rank(align_item, matches)]
        second = [entry.listing.key for entry in ranker.rank(align_item, list(reversed(matches)))]
        assert first == second

    def test_reasons_explain_the_winner(
        self, ranker: Ranker, matcher: ItemMatcher, align_item: CanonicalItem
    ) -> None:
        ranked = ranker.rank(align_item, [matcher.match(align_item, make_listing())])
        assert any("best overall" in reason for reason in ranked[0].reasons)
        assert any("lowest landed cost" in reason for reason in ranked[0].reasons)
