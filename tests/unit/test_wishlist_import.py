"""Wishlist import: free-text parsing, CSV, and public Amazon lists."""
from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from config.settings import Settings
from src.core.errors import WishlistImportError
from src.models.common import Condition, Money
from src.models.wishlist import WishlistItem, WishlistSourceType
from src.wishlist.amazon_public import (
    AmazonPublicWishlistSource,
    parse_wishlist_html,
    validate_wishlist_url,
)
from src.wishlist.importer import WishlistImporter
from src.wishlist.manual import parse_csv, parse_pasted_text
from src.wishlist.text_parser import canonicalize, clean_title, parse_item_text

FIXTURE = Path(__file__).parent.parent / "fixtures" / "amazon_wishlist.html"
WISHLIST_URL = "https://www.amazon.com/hz/wishlist/ls/ABC123"


class TestTextParser:
    def test_parses_every_attribute(self) -> None:
        item = parse_item_text("Lululemon Align leggings, size 6, black, under $60")
        assert item is not None
        assert item.brand == "lululemon"
        assert item.size == "6"
        assert item.color == "black"
        assert item.category == "leggings"
        assert item.max_price == Money.from_dollars(60)

    def test_title_excludes_budget_and_size_clauses(self) -> None:
        assert clean_title("Nike hoodie, size M, under $40") == "Nike hoodie"

    def test_keywords_exclude_already_scored_attributes(self) -> None:
        item = parse_item_text("Lululemon Align leggings size 6 black")
        assert item is not None
        assert item.keywords == ["align", "leggings"]

    def test_stated_condition_becomes_the_floor(self) -> None:
        item = parse_item_text("Patagonia Better Sweater like new")
        assert item is not None
        assert item.condition_floor == Condition.EXCELLENT

    def test_default_condition_floor_is_permissive(self) -> None:
        item = parse_item_text("Patagonia Better Sweater")
        assert item is not None
        assert item.condition_floor == Condition.FAIR

    def test_unparseable_attributes_survive_as_keywords(self) -> None:
        """An unrecognized descriptor widens the search instead of breaking it."""
        item = parse_item_text("Obscurebrand cropped ribbed cardigan")
        assert item is not None
        assert item.brand is None
        assert "cardigan" in item.keywords

    @pytest.mark.parametrize("text", ["", "   ", "\n"])
    def test_empty_input_yields_nothing(self, text: str) -> None:
        assert parse_item_text(text) is None

    def test_search_terms_lead_with_the_brand(self) -> None:
        item = parse_item_text("Lululemon Align leggings size 6")
        assert item is not None
        assert item.search_terms().startswith("lululemon")

    def test_canonicalize_carries_the_source_price_as_reference(self) -> None:
        """Importing a wishlist is only useful if we know the price to beat."""
        raw = WishlistItem(
            raw_title="Lululemon Align Pant Size 6 Black",
            source=WishlistSourceType.AMAZON_PUBLIC,
            source_url="https://www.amazon.com/dp/B0AAA111",
            listed_price=Money.from_dollars(98),
        )
        item = canonicalize(raw)
        assert item is not None
        assert item.reference_price == Money.from_dollars(98)
        assert item.source == WishlistSourceType.AMAZON_PUBLIC


class TestPastedText:
    def test_one_item_per_line(self) -> None:
        items = parse_pasted_text("Lululemon Align leggings size 6\nNike hoodie grey M")
        assert len(items) == 2

    def test_blank_lines_and_comments_are_ignored(self) -> None:
        items = parse_pasted_text("# my list\n\nNike hoodie\n\n")
        assert len(items) == 1
        assert items[0].raw_title == "Nike hoodie"

    def test_respects_the_item_cap(self) -> None:
        items = parse_pasted_text("\n".join(f"item {n}" for n in range(50)), max_items=10)
        assert len(items) == 10


class TestPastedListingUrls:
    """Pasting a marketplace link, which is how buyers actually shop."""

    POSHMARK = (
        "https://poshmark.com/listing/"
        "Lululemon-Align-Leggings-Black-Size-6-5f3a1b2c3d4e5f6a7b8c9d0e"
    )
    MERCARI = "https://www.mercari.com/us/item/m12345678/"

    def test_a_pasted_link_becomes_a_titled_item(self) -> None:
        items = parse_pasted_text(self.POSHMARK)
        assert len(items) == 1
        assert items[0].raw_title == "Lululemon Align Leggings Black Size 6"
        assert items[0].source_url == self.POSHMARK

    def test_a_pasted_link_parses_into_attributes(self) -> None:
        """End of the point: a bare URL yields a fully structured search intent."""
        item = canonicalize(parse_pasted_text(self.POSHMARK)[0])
        assert item is not None
        assert item.brand == "lululemon"
        assert item.size == "6"
        assert item.color == "black"
        assert item.category == "leggings"

    def test_buyer_constraints_after_a_link_are_kept(self) -> None:
        items = parse_pasted_text(f"{self.POSHMARK} under $50")
        item = canonicalize(items[0])
        assert item is not None
        assert item.brand == "lululemon"
        assert item.max_price == Money.from_dollars(50)

    def test_constraints_survive_a_titleless_link(self) -> None:
        """Mercari carries no title, so the buyer's own words carry the item."""
        items = parse_pasted_text(f"{self.MERCARI} lululemon align leggings size 6")
        item = canonicalize(items[0])
        assert item is not None
        assert item.brand == "lululemon"
        assert item.size == "6"
        assert item.source_url == self.MERCARI

    def test_a_bare_titleless_link_is_not_imported_as_a_product(self) -> None:
        """A raw URL must never become a wishlist item with a URL for a name."""
        assert canonicalize(parse_pasted_text(self.MERCARI)[0]) is None

    def test_url_tokens_never_leak_into_keywords(self) -> None:
        item = canonicalize(parse_pasted_text(f"{self.POSHMARK} under $50")[0])
        assert item is not None
        assert not any(
            token in item.keywords for token in ("https", "poshmark", "com", "listing")
        )

    REAL_POSHMARK = (
        "https://poshmark.com/listing/Black-White-2x-18W-20W-Plus-Size-Knit-top-"
        "Sleepwear-Coffee-Shopping-681543436cb777201a8a7a9a"
    )

    def test_a_real_poshmark_listing_parses_correctly(self) -> None:
        """Anchored on an actual live listing, not a hand-written fixture.

        This link is what exposed the 'Plus Size Knit' size bug, the missing
        plus-size vocabulary, and the missing top/sleepwear categories.
        """
        item = canonicalize(parse_pasted_text(self.REAL_POSHMARK)[0])
        assert item is not None
        assert item.title == (
            "Black White 2x 18W 20W Plus Size Knit top Sleepwear Coffee Shopping"
        )
        assert item.size == "2x"
        assert item.color == "black"
        assert item.category == "sleepwear"

    def test_a_real_listing_keeps_its_full_title(self) -> None:
        """The garment name must survive; stripping 'Size Knit' would gut it."""
        item = canonicalize(parse_pasted_text(self.REAL_POSHMARK)[0])
        assert item is not None
        assert "Knit" in item.title
        assert "Sleepwear" in item.title

    def test_mixed_links_and_free_text_import_together(self) -> None:
        items = parse_pasted_text(f"{self.POSHMARK}\nNike hoodie grey size M\n")
        assert len(items) == 2
        assert items[1].source_url is None


class TestCsvImport:
    def test_parses_standard_headers(self) -> None:
        items = parse_csv("title,price,quantity\nNike hoodie grey M,45.00,2\n")
        assert len(items) == 1
        assert items[0].listed_price == Money.from_dollars(45)
        assert items[0].quantity == 2

    def test_accepts_header_aliases(self) -> None:
        items = parse_csv("Product Name,Cost,Link\nNike hoodie,$45.00,https://example.test/x\n")
        assert len(items) == 1
        assert items[0].listed_price == Money.from_dollars(45)
        assert items[0].source_url == "https://example.test/x"

    def test_missing_title_column_yields_nothing(self) -> None:
        assert parse_csv("sku,price\nABC,10.00\n") == []

    def test_rows_without_a_title_are_skipped(self) -> None:
        items = parse_csv("title,price\n,10.00\nNike hoodie,20.00\n")
        assert len(items) == 1

    def test_malformed_numbers_fall_back_safely(self) -> None:
        items = parse_csv("title,price,quantity\nNike hoodie,not-a-price,many\n")
        assert items[0].listed_price is None
        assert items[0].quantity == 1


class TestAmazonUrlValidation:
    @pytest.mark.parametrize(
        "url",
        [
            "https://www.amazon.com/hz/wishlist/ls/ABC123",
            "https://amazon.co.uk/hz/wishlist/ls/XYZ",
            "https://www.amazon.com/gp/registry/wishlist/ABC",
        ],
    )
    def test_accepts_public_wishlist_urls(self, url: str) -> None:
        assert validate_wishlist_url(url) == url

    @pytest.mark.parametrize(
        ("url", "reason"),
        [
            ("https://evil.test/hz/wishlist/ls/ABC", "not an Amazon host"),
            ("https://www.amazon.com/dp/B0AAA111", "does not look like a wishlist"),
            ("file:///etc/passwd", "http"),
            ("http://169.254.169.254/hz/wishlist/ls/x", "not an Amazon host"),
        ],
    )
    def test_rejects_anything_else(self, url: str, reason: str) -> None:
        """This URL is user-supplied and fetched server-side, so it is an SSRF surface."""
        with pytest.raises(WishlistImportError, match=reason):
            validate_wishlist_url(url)


class TestAmazonHtmlParsing:
    def setup_method(self) -> None:
        self.html = FIXTURE.read_text(encoding="utf-8")

    def test_extracts_titles_and_prices(self) -> None:
        items = parse_wishlist_html(self.html)
        titles = [item.raw_title for item in items]
        assert 'Lululemon Align High-Rise Pant 25" Black Size 6' in titles
        assert items[0].listed_price == Money.from_dollars(98)

    def test_parses_thousands_separators(self) -> None:
        items = parse_wishlist_html(self.html)
        assert items[1].listed_price == Money.from_dollars(1139)

    def test_items_without_a_price_still_import(self) -> None:
        items = parse_wishlist_html(self.html)
        boots = next(item for item in items if "Martens" in item.raw_title)
        assert boots.listed_price is None

    def test_items_without_a_title_are_skipped(self) -> None:
        assert len(parse_wishlist_html(self.html)) == 3

    def test_relative_links_become_absolute(self) -> None:
        items = parse_wishlist_html(self.html)
        assert items[0].source_url is not None
        assert items[0].source_url.startswith("https://www.amazon.com/dp/")

    def test_unrecognized_markup_yields_no_items(self) -> None:
        assert parse_wishlist_html("<html><body>Sign in to continue</body></html>") == []

    def test_respects_the_item_cap(self) -> None:
        assert len(parse_wishlist_html(self.html, max_items=2)) == 2


class TestAmazonFetch:
    @staticmethod
    def _client(handler: object) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]

    async def test_fetches_and_parses(self) -> None:
        html = FIXTURE.read_text(encoding="utf-8")
        client = self._client(lambda request: httpx.Response(200, text=html))
        source = AmazonPublicWishlistSource(user_agent="test-agent", client=client)
        items = await source.fetch(WISHLIST_URL)
        assert len(items) == 3

    async def test_sends_the_configured_user_agent(self) -> None:
        seen: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            seen["ua"] = request.headers["User-Agent"]
            return httpx.Response(200, text="<html></html>")

        source = AmazonPublicWishlistSource(
            user_agent="RewearBot/test", client=self._client(handler)
        )
        await source.fetch(WISHLIST_URL)
        assert seen["ua"] == "RewearBot/test"

    async def test_non_200_explains_the_fallback(self) -> None:
        """A private list or a throttle should point the buyer at pasting."""
        client = self._client(lambda request: httpx.Response(404))
        source = AmazonPublicWishlistSource(user_agent="test", client=client)
        with pytest.raises(WishlistImportError, match="paste the items instead"):
            await source.fetch(WISHLIST_URL)

    async def test_transport_errors_are_wrapped(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("boom")

        source = AmazonPublicWishlistSource(user_agent="test", client=self._client(handler))
        with pytest.raises(WishlistImportError, match="could not fetch"):
            await source.fetch(WISHLIST_URL)


class TestWishlistImporter:
    @pytest.fixture
    def importer(self, settings: Settings) -> WishlistImporter:
        return WishlistImporter(settings)

    async def test_manual_import_canonicalizes(self, importer: WishlistImporter) -> None:
        result = await importer.import_from(
            WishlistSourceType.MANUAL, text="Lululemon Align leggings size 6 black under $60"
        )
        assert result.imported_count == 1
        assert result.items[0].brand == "lululemon"

    async def test_csv_import_canonicalizes(self, importer: WishlistImporter) -> None:
        result = await importer.import_from(
            WishlistSourceType.CSV, text="title,price\nNike hoodie grey size M,45.00\n"
        )
        assert result.items[0].reference_price == Money.from_dollars(45)

    async def test_amazon_import_requires_a_url(self, importer: WishlistImporter) -> None:
        with pytest.raises(WishlistImportError, match="requires a wishlist url"):
            await importer.import_from(WishlistSourceType.AMAZON_PUBLIC)

    async def test_manual_import_requires_text(self, importer: WishlistImporter) -> None:
        with pytest.raises(WishlistImportError, match="requires pasted text"):
            await importer.import_from(WishlistSourceType.MANUAL)

    async def test_unparseable_lines_are_reported_not_dropped(
        self, importer: WishlistImporter
    ) -> None:
        result = await importer.import_from(
            WishlistSourceType.MANUAL, text="Nike hoodie\n$$$\n"
        )
        assert result.imported_count == 1
        assert result.skipped == ["$$$"]
