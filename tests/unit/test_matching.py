"""Similarity primitives and the item matcher."""
from __future__ import annotations

from src.matching.matcher import ItemMatcher
from src.matching.similarity import coverage, jaccard, sequence_ratio, title_similarity
from src.models.common import Condition, Money
from src.models.wishlist import CanonicalItem
from tests.conftest import make_listing


class TestSimilarityPrimitives:
    def test_jaccard_bounds(self) -> None:
        assert jaccard({"a", "b"}, {"a", "b"}) == 1.0
        assert jaccard({"a"}, {"b"}) == 0.0
        assert jaccard(set(), {"a"}) == 0.0

    def test_coverage_is_asymmetric(self) -> None:
        """A verbose listing that contains every query token scores 1.0."""
        assert coverage({"align", "leggings"}, {"lululemon", "align", "leggings", "black"}) == 1.0
        assert coverage({"lululemon", "align", "leggings", "black"}, {"align", "leggings"}) == 0.5

    def test_sequence_ratio_handles_empty(self) -> None:
        assert sequence_ratio("", "anything") == 0.0

    def test_title_similarity_rewards_containment(self) -> None:
        contained = title_similarity(
            "Lululemon Align leggings", "Lululemon Align High-Rise Leggings 25 Black Size 6"
        )
        unrelated = title_similarity("Lululemon Align leggings", "Carhartt Detroit Work Jacket")
        assert contained > 0.6
        assert unrelated < 0.3


class TestItemMatcher:
    def setup_method(self) -> None:
        self.matcher = ItemMatcher()

    def test_exact_match_scores_high(self, align_item: CanonicalItem) -> None:
        result = self.matcher.match(align_item, make_listing())
        assert result.score > 0.85
        assert result.signals.brand_match == 1.0
        assert result.signals.size_match == 1.0

    def test_size_mismatch_is_near_fatal(self, align_item: CanonicalItem) -> None:
        """Wrong size is unwearable, so it must not survive on other signals."""
        right = self.matcher.match(align_item, make_listing(size="6"))
        wrong = self.matcher.match(
            align_item,
            make_listing(
                external_id="t2", title="Lululemon Align Leggings Black Size 12", size="12"
            ),
        )
        assert wrong.score < right.score * 0.4
        assert any("size mismatch" in reason for reason in wrong.reasons)

    def test_brand_mismatch_is_a_haircut_not_a_kill(self, align_item: CanonicalItem) -> None:
        """Buyers asked for 'these or similar', so another label still ranks."""
        similar = self.matcher.match(
            align_item,
            make_listing(
                external_id="t3",
                title="Athleta Salutation Leggings Black Size 6",
                brand=None,
            ),
        )
        assert 0.3 < similar.score < 0.85

    def test_unstated_attribute_is_neutral_not_zero(self, align_item: CanonicalItem) -> None:
        """A listing that omits size should beat one that states the wrong size."""
        silent = self.matcher.match(
            align_item,
            make_listing(external_id="t4", title="Lululemon Align Leggings Black", size=None),
        )
        wrong = self.matcher.match(
            align_item,
            make_listing(
                external_id="t5", title="Lululemon Align Leggings Black Size 12", size="12"
            ),
        )
        assert silent.score > wrong.score
        assert any("not stated" in reason for reason in silent.reasons)

    def test_condition_below_floor_is_flagged(self) -> None:
        item = CanonicalItem(
            title="Patagonia Better Sweater",
            brand="patagonia",
            condition_floor=Condition.GOOD,
        )
        result = self.matcher.match(
            item,
            make_listing(
                external_id="t6",
                title="Patagonia Better Sweater damaged",
                brand="patagonia",
                size=None,
                color=None,
                category="jacket",
                condition=Condition.POOR,
            ),
        )
        assert result.signals.condition_ok is False

    def test_attributes_fall_back_to_the_title(self) -> None:
        """Marketplaces often leave structured fields blank; the title still carries them."""
        item = CanonicalItem(title="Nike hoodie", brand="nike", size="m", color="grey")
        result = self.matcher.match(
            item,
            make_listing(
                external_id="t7",
                title="Nike Sportswear Club Fleece Hoodie Grey Size Medium",
                brand=None,
                size=None,
                color=None,
                category=None,
            ),
        )
        assert result.signals.brand_match == 1.0
        assert result.signals.size_match == 1.0
        assert result.signals.color_match == 1.0

    def test_unspecified_buyer_attributes_do_not_penalize(self) -> None:
        """An item with no color preference must not lose points for color."""
        item = CanonicalItem(title="Lululemon Align leggings", brand="lululemon")
        result = self.matcher.match(item, make_listing(color="purple"))
        assert result.score > 0.7

    def test_score_stays_within_bounds(self, align_item: CanonicalItem) -> None:
        result = self.matcher.match(align_item, make_listing(title="totally unrelated object"))
        assert 0.0 <= result.score <= 1.0

    def test_budget_is_not_applied_by_the_matcher(self, align_item: CanonicalItem) -> None:
        """Filtering is the service's job; the matcher only judges fit."""
        assert align_item.max_price == Money.from_dollars(80)
        result = self.matcher.match(align_item, make_listing(price=500.0))
        assert result.score > 0.85
