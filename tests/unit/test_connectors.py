"""Connector contract, the eBay adapter, and registry gating."""
from __future__ import annotations

import httpx
import pytest

from config.settings import Settings
from src.connectors.base import SearchQuery
from src.connectors.ebay import EbayBrowseConnector, map_condition
from src.connectors.mock import MockConnector
from src.connectors.registry import ConnectorRegistry, build_default_registry
from src.connectors.resale_partners import MercariConnector, PoshmarkConnector
from src.core.errors import ConnectorError, ConnectorNotConfiguredError
from src.models.common import Condition, Money
from src.models.wishlist import CanonicalItem
from src.services.offers import InMemoryOfferRepository

TOKEN_PATH = "/identity/v1/oauth2/token"
SEARCH_PATH = "/buy/browse/v1/item_summary/search"

EBAY_SUMMARY = {
    "itemSummaries": [
        {
            "itemId": "v1|1234|0",
            "title": "Patagonia Better Sweater Fleece Jacket Womens Medium Grey",
            "itemWebUrl": "https://www.ebay.com/itm/1234",
            "price": {"value": "62.00", "currency": "USD"},
            "shippingOptions": [{"shippingCost": {"value": "9.95", "currency": "USD"}}],
            "condition": "Pre-owned",
            "seller": {"username": "gear_recycle", "feedbackPercentage": "98.5", "feedbackScore": 1902},
            "image": {"imageUrl": "https://i.ebayimg.com/1234.jpg"},
        },
        {
            # No price: too incomplete to rank, must be skipped rather than crash.
            "itemId": "v1|9999|0",
            "title": "Broken record",
        },
    ]
}


class TestMockConnector:
    @pytest.fixture
    def connector(self) -> MockConnector:
        return MockConnector()

    async def test_retrieves_relevant_listings(self, connector: MockConnector) -> None:
        item = CanonicalItem(title="Lululemon Align leggings", brand="lululemon")
        results = await connector.search(SearchQuery(item=item))
        assert results
        assert all("align" in listing.title.lower() for listing in results[:3])

    async def test_irrelevant_query_returns_nothing(self, connector: MockConnector) -> None:
        item = CanonicalItem(title="industrial forklift tyre")
        assert await connector.search(SearchQuery(item=item)) == []

    async def test_respects_the_limit(self, connector: MockConnector) -> None:
        item = CanonicalItem(title="jacket")
        assert len(await connector.search(SearchQuery(item=item, limit=2))) <= 2

    async def test_results_are_deterministic(self, connector: MockConnector) -> None:
        item = CanonicalItem(title="Patagonia Better Sweater fleece")
        first = [listing.key for listing in await connector.search(SearchQuery(item=item))]
        second = [listing.key for listing in await connector.search(SearchQuery(item=item))]
        assert first == second

    async def test_listings_carry_landed_cost(self, connector: MockConnector) -> None:
        item = CanonicalItem(title="Lululemon Align leggings")
        listing = (await connector.search(SearchQuery(item=item)))[0]
        assert listing.landed_cost == listing.price + listing.shipping


class TestEbayConditionMapping:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("New with tags", Condition.NEW_WITH_TAGS),
            ("Pre-owned", Condition.GOOD),
            ("Very Good", Condition.EXCELLENT),
            ("For parts or not working", Condition.POOR),
            ("Something unheard of", Condition.UNKNOWN),
            (None, Condition.UNKNOWN),
        ],
    )
    def test_mapping(self, raw: str | None, expected: Condition) -> None:
        assert map_condition(raw) == expected


class TestEbayConnector:
    @staticmethod
    def _connector(handler: object, **kwargs: object) -> EbayBrowseConnector:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))  # type: ignore[arg-type]
        return EbayBrowseConnector(
            client_id="id",
            client_secret="secret",
            client=client,
            **kwargs,  # type: ignore[arg-type]
        )

    @staticmethod
    def _ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == TOKEN_PATH:
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 7200})
        return httpx.Response(200, json=EBAY_SUMMARY)

    def test_unconfigured_without_credentials(self) -> None:
        connector = EbayBrowseConnector(client_id="", client_secret="")
        assert connector.is_configured() is False

    async def test_unconfigured_search_raises(self) -> None:
        connector = EbayBrowseConnector(client_id="", client_secret="")
        with pytest.raises(ConnectorNotConfiguredError):
            await connector.search(SearchQuery(item=CanonicalItem(title="anything")))

    async def test_maps_summaries_onto_listings(self) -> None:
        connector = self._connector(self._ok_handler)
        listings = await connector.search(
            SearchQuery(item=CanonicalItem(title="Patagonia Better Sweater"))
        )
        assert len(listings) == 1
        listing = listings[0]
        assert listing.price == Money.from_dollars(62)
        assert listing.shipping == Money.from_dollars(9.95)
        assert listing.condition == Condition.GOOD
        assert listing.seller is not None
        # eBay reports feedback out of 100; our scale is out of 5.
        assert listing.seller.rating == pytest.approx(4.93, abs=0.01)

    async def test_incomplete_summaries_are_skipped(self) -> None:
        connector = self._connector(self._ok_handler)
        listings = await connector.search(SearchQuery(item=CanonicalItem(title="anything")))
        assert all(listing.external_id != "v1|9999|0" for listing in listings)

    async def test_token_is_cached_across_searches(self) -> None:
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            if request.url.path == TOKEN_PATH:
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 7200})
            return httpx.Response(200, json=EBAY_SUMMARY)

        connector = self._connector(handler)
        query = SearchQuery(item=CanonicalItem(title="Patagonia"))
        await connector.search(query)
        await connector.search(query)
        assert calls.count(TOKEN_PATH) == 1

    async def test_expired_token_is_refetched(self) -> None:
        calls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            calls.append(request.url.path)
            if request.url.path == TOKEN_PATH:
                # Shorter than the refresh margin, so it is always stale.
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 1})
            return httpx.Response(200, json=EBAY_SUMMARY)

        connector = self._connector(handler)
        query = SearchQuery(item=CanonicalItem(title="Patagonia"))
        await connector.search(query)
        await connector.search(query)
        assert calls.count(TOKEN_PATH) == 2

    async def test_budget_is_pushed_into_the_api_filter(self) -> None:
        """Filtering server-side keeps us inside eBay's result limits."""
        seen: dict[str, str] = {}

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == TOKEN_PATH:
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 7200})
            seen["filter"] = request.url.params.get("filter", "")
            return httpx.Response(200, json=EBAY_SUMMARY)

        connector = self._connector(handler)
        item = CanonicalItem(title="Patagonia", max_price=Money.from_dollars(75))
        await connector.search(SearchQuery(item=item))
        assert "75.00" in seen["filter"]

    async def test_token_failure_is_a_connector_error(self) -> None:
        connector = self._connector(lambda request: httpx.Response(401, json={}))
        with pytest.raises(ConnectorError, match="token request failed"):
            await connector.search(SearchQuery(item=CanonicalItem(title="x")))

    async def test_search_failure_is_a_connector_error(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.path == TOKEN_PATH:
                return httpx.Response(200, json={"access_token": "tok", "expires_in": 7200})
            return httpx.Response(500, json={})

        connector = self._connector(handler)
        with pytest.raises(ConnectorError, match="search failed"):
            await connector.search(SearchQuery(item=CanonicalItem(title="x")))


class TestPartnerConnectors:
    @pytest.mark.parametrize("connector_cls", [PoshmarkConnector, MercariConnector])
    def test_disabled_without_partner_credentials(self, connector_cls: type) -> None:
        """No public API exists, so these stay gated until partner access lands."""
        assert connector_cls().is_configured() is False

    async def test_search_without_credentials_raises(self) -> None:
        with pytest.raises(ConnectorNotConfiguredError, match="POSHMARK_PARTNER_TOKEN"):
            await PoshmarkConnector().search(SearchQuery(item=CanonicalItem(title="x")))

    async def test_configured_but_unimplemented_is_explicit(self) -> None:
        with pytest.raises(NotImplementedError, match="partner search"):
            await PoshmarkConnector("token").search(SearchQuery(item=CanonicalItem(title="x")))


class TestRegistry:
    def test_registers_every_shipped_connector(
        self, repository: InMemoryOfferRepository, settings: Settings
    ) -> None:
        registry = build_default_registry(repository, settings)
        assert set(registry.available()) == {
            "mock",
            "ebay",
            "poshmark",
            "mercari",
            "seller_offers",
        }

    def test_unknown_connector_raises(self, registry: ConnectorRegistry) -> None:
        with pytest.raises(KeyError, match="unknown connector"):
            registry.create("nope")

    def test_unconfigured_connectors_are_skipped_not_fatal(
        self, registry: ConnectorRegistry
    ) -> None:
        """A missing eBay key should shrink the result set, not break sourcing."""
        built = registry.create_enabled(["mock", "ebay", "poshmark"])
        assert [connector.name for connector in built] == ["mock"]

    def test_unknown_names_are_ignored(self, registry: ConnectorRegistry) -> None:
        built = registry.create_enabled(["mock", "does-not-exist"])
        assert [connector.name for connector in built] == ["mock"]

    def test_describe_reports_readiness(self, registry: ConnectorRegistry) -> None:
        described = {entry["name"]: entry for entry in registry.describe()}
        assert described["mock"]["configured"] is True
        assert described["ebay"]["configured"] is False
        assert described["ebay"]["requires_credentials"] is True
