"""Normalization and attribute extraction from messy listing text."""
from __future__ import annotations

import pytest

from src.matching.normalize import (
    extract_category,
    extract_color,
    extract_condition,
    extract_max_price,
    extract_size,
    normalize_brand,
    normalize_color,
    normalize_size,
    normalize_text,
    strip_noise,
    tokenize,
)
from src.models.common import Condition


class TestNormalizeText:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Lululemon Align 25\"", "lululemon align 25"),
            ("Levi's 501", "levis 501"),
            ("  Extra   spaces  ", "extra spaces"),
            ("Café Jacket", "cafe jacket"),
            ("Dr. Martens 1460", "dr martens 1460"),
        ],
    )
    def test_normalization(self, raw: str, expected: str) -> None:
        assert normalize_text(raw) == expected

    def test_tokenize_drops_stopwords(self) -> None:
        assert tokenize("Womens Nike Hoodie in Grey") == ["nike", "hoodie", "grey"]

    def test_tokenize_can_keep_stopwords(self) -> None:
        assert "womens" in tokenize("Womens Nike Hoodie", drop_stopwords=False)


class TestBrand:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Lululemon Align Leggings", "lululemon"),
            ("lulu lemon align", "lululemon"),
            ("Levi's 501 jeans", "levis"),
            ("The North Face Nuptse", "the north face"),
            ("north face puffer", "the north face"),
            ("Dr. Martens 1460", "doc martens"),
            ("Arc'teryx Beta LT", "arcteryx"),
        ],
    )
    def test_alias_resolution(self, raw: str, expected: str) -> None:
        assert normalize_brand(raw) == expected

    def test_unknown_brand_is_none(self) -> None:
        assert normalize_brand("Generic Brand Hoodie") is None

    def test_empty_input_is_none(self) -> None:
        assert normalize_brand("") is None
        assert normalize_brand(None) is None


class TestSize:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Medium", "m"),
            ("MED", "m"),
            ("extra large", "xl"),
            ("2XL", "xxl"),
            ("6", "6"),
            ("8.5", "8.5"),
            ("W32 L32", "32"),
        ],
    )
    def test_size_canonicalization(self, raw: str, expected: str) -> None:
        assert normalize_size(raw) == expected

    def test_extract_size_from_title(self) -> None:
        assert extract_size("Lululemon Align Leggings Size 6 Black") == "6"
        assert extract_size("Patagonia Fleece size Medium") == "m"

    def test_extract_size_absent(self) -> None:
        assert extract_size("Patagonia Better Sweater Fleece") is None


class TestColorAndCategory:
    def test_color_aliases_collapse(self) -> None:
        assert normalize_color("Gray") == "grey"
        assert normalize_color("Charcoal") == "grey"
        assert normalize_color("Beige") == "tan"

    def test_extract_color_from_title(self) -> None:
        assert extract_color("Nike Hoodie Navy Medium") == "navy"

    def test_unknown_color_is_none(self) -> None:
        assert extract_color("Nike Hoodie Medium") is None

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Lululemon Align Leggings", "leggings"),
            ("Patagonia Puffer Jacket", "jacket"),
            ("Levi's 501 Jeans", "jeans"),
            ("Madewell Transport Tote", "bag"),
            ("Dr Martens 1460 Boots", "shoes"),
        ],
    )
    def test_category_inference(self, raw: str, expected: str) -> None:
        assert extract_category(raw) == expected

    def test_longer_category_phrase_wins(self) -> None:
        """'yoga pants' must beat the shorter 'pants' match."""
        assert extract_category("Womens Yoga Pants Black") == "leggings"


class TestCondition:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("Lululemon Align NWT", Condition.NEW_WITH_TAGS),
            ("New with tags Patagonia", Condition.NEW_WITH_TAGS),
            ("NWOT Nike hoodie", Condition.NEW_WITHOUT_TAGS),
            ("Like new condition", Condition.EXCELLENT),
            ("EUC Patagonia fleece", Condition.EXCELLENT),
            ("gently used jeans", Condition.GOOD),
            ("well loved denim", Condition.FAIR),
            ("damaged zipper", Condition.POOR),
        ],
    )
    def test_condition_phrases(self, raw: str, expected: Condition) -> None:
        assert extract_condition(raw) == expected

    def test_longest_phrase_wins_over_substring(self) -> None:
        """'new with tags' must not be shadowed by the bare token 'new'."""
        assert extract_condition("Brand new with tags") == Condition.NEW_WITH_TAGS

    def test_no_signal_is_unknown(self) -> None:
        assert extract_condition("Lululemon Align Leggings") == Condition.UNKNOWN


class TestPriceExtraction:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("leggings under $60", 60.0),
            ("jacket below $120.50", 120.5),
            ("boots max $90", 90.0),
            ("dress up to $45", 45.0),
            ("hoodie $30", 30.0),
        ],
    )
    def test_budget_parsing(self, raw: str, expected: float) -> None:
        assert extract_max_price(raw) == expected

    def test_explicit_cap_wins_over_bare_price(self) -> None:
        assert extract_max_price("was $120, want it under $60") == 60.0

    def test_no_price_is_none(self) -> None:
        assert extract_max_price("Lululemon Align leggings") is None


class TestStripNoise:
    def test_extracted_attributes_are_removed_from_keywords(self) -> None:
        keywords = strip_noise(
            "Lululemon Align leggings black", brand="lululemon", size="6", color="black"
        )
        assert keywords == ["align", "leggings"]

    def test_budget_words_are_not_keywords(self) -> None:
        keywords = strip_noise("align leggings under 60", brand=None, size=None, color=None)
        assert "under" not in keywords
        assert "60" not in keywords
