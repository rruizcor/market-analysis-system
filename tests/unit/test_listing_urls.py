"""Recovering product titles from marketplace listing URLs, without fetching."""
from __future__ import annotations

import pytest

from src.wishlist.listing_urls import (
    ListingUrl,
    detect_platform,
    find_url,
    parse_listing_url,
    strip_urls,
    title_from_url,
)

POSHMARK = "https://poshmark.com/listing/Lululemon-Align-Leggings-Black-Size-6-5f3a1b2c3d4e5f6a7b8c9d0e"
MERCARI = "https://www.mercari.com/us/item/m12345678/"
DEPOP = "https://www.depop.com/products/coastalvtg-patagonia-better-sweater-fleece/"
EBAY = "https://www.ebay.com/itm/Levis-501-Original-Fit-Jeans-W32-L32/123456789012"
VINTED = "https://www.vinted.com/items/987654321-dr-martens-1460-boots-black"


class TestFindUrl:
    def test_finds_a_bare_url(self) -> None:
        assert find_url(POSHMARK) == POSHMARK

    def test_finds_a_url_inside_a_sentence(self) -> None:
        assert find_url(f"want this {POSHMARK} in size 6") == POSHMARK

    def test_trims_trailing_punctuation(self) -> None:
        """A link pasted mid-sentence drags punctuation along with it."""
        assert find_url(f"see {POSHMARK}, size 6") == POSHMARK

    def test_returns_none_without_a_url(self) -> None:
        assert find_url("Lululemon Align leggings size 6") is None

    def test_ignores_non_http_schemes(self) -> None:
        assert find_url("ftp://example.test/file") is None


class TestStripUrls:
    def test_removes_the_url(self) -> None:
        assert "poshmark" not in strip_urls(f"{POSHMARK} size 6")

    def test_keeps_surrounding_text(self) -> None:
        assert "size 6" in strip_urls(f"{POSHMARK} size 6")


class TestDetectPlatform:
    @pytest.mark.parametrize(
        ("url", "expected"),
        [
            (POSHMARK, "poshmark"),
            (MERCARI, "mercari"),
            (DEPOP, "depop"),
            (EBAY, "ebay"),
            (VINTED, "vinted"),
            ("https://www.grailed.com/listings/123-nike-hoodie", "grailed"),
        ],
    )
    def test_known_platforms(self, url: str, expected: str) -> None:
        assert detect_platform(url) == expected

    def test_unknown_host_is_none(self) -> None:
        assert detect_platform("https://example.test/listing/thing-here") is None


class TestTitleFromUrl:
    def test_poshmark_slug_yields_the_product_name(self) -> None:
        """The whole point: the title is already in the URL."""
        assert title_from_url(POSHMARK) == "Lululemon Align Leggings Black Size 6"

    def test_trailing_hex_id_is_dropped(self) -> None:
        assert "5f3a1b2c3d4e5f6a7b8c9d0e" not in (title_from_url(POSHMARK) or "")

    def test_leading_numeric_id_is_dropped(self) -> None:
        """Vinted prepends the id rather than appending it."""
        assert title_from_url(VINTED) == "dr martens 1460 boots black"

    def test_ebay_falls_back_to_the_previous_segment(self) -> None:
        """eBay's last segment is a bare item id, so the title sits one back."""
        assert title_from_url(EBAY) == "Levis 501 Original Fit Jeans W32 L32"

    def test_depop_slug_is_recovered(self) -> None:
        assert title_from_url(DEPOP) == "coastalvtg patagonia better sweater fleece"

    def test_mercari_opaque_id_yields_no_title(self) -> None:
        """Mercari ids carry no product name — this must fail cleanly, not guess."""
        assert title_from_url(MERCARI) is None

    def test_short_numbers_are_kept_as_part_of_the_name(self) -> None:
        """'Size-6' and '25' are product details, not identifiers."""
        title = title_from_url("https://poshmark.com/listing/Align-Pant-25-Size-6-abc123def4567")
        assert title == "Align Pant 25 Size 6"

    def test_percent_encoding_is_decoded(self) -> None:
        title = title_from_url("https://poshmark.com/listing/Levi%27s-501-Jeans-abc123def4567")
        assert title is not None
        assert "501" in title

    def test_route_only_path_yields_nothing(self) -> None:
        assert title_from_url("https://poshmark.com/listing/") is None

    def test_single_word_slug_is_rejected(self) -> None:
        """One word is not a product title; better to fall back to the buyer's text."""
        assert title_from_url("https://poshmark.com/listing/leggings") is None

    def test_homepage_yields_nothing(self) -> None:
        assert title_from_url("https://poshmark.com/") is None

    def test_unknown_marketplace_still_parses(self) -> None:
        """Extraction is generic, so a platform we've never seen still works."""
        title = title_from_url("https://newresale.test/p/Carhartt-Detroit-Jacket-Brown-Large")
        assert title == "Carhartt Detroit Jacket Brown Large"


class TestParseListingUrl:
    def test_returns_platform_and_title(self) -> None:
        parsed = parse_listing_url(POSHMARK)
        assert parsed == ListingUrl(
            url=POSHMARK,
            platform="poshmark",
            title="Lululemon Align Leggings Black Size 6",
        )
        assert parsed.has_title

    def test_titleless_url_still_parses(self) -> None:
        parsed = parse_listing_url(MERCARI)
        assert parsed is not None
        assert parsed.platform == "mercari"
        assert parsed.has_title is False

    @pytest.mark.parametrize("url", ["not-a-url", "ftp://example.test/x", "", "/listing/thing"])
    def test_non_http_input_is_rejected(self, url: str) -> None:
        assert parse_listing_url(url) is None
