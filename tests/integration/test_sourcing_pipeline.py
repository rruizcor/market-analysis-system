"""End-to-end sourcing: wishlist text in, ranked buy options out."""
from __future__ import annotations

import asyncio
from typing import ClassVar

import pytest

from config.settings import Settings
from src.connectors.base import MarketplaceConnector, SearchQuery
from src.connectors.registry import ConnectorRegistry
from src.models.common import Condition, Money, SellerRef
from src.models.listing import Listing
from src.models.offers import BuyerRequest, SellerOffer
from src.models.wishlist import CanonicalItem
from src.services.offers import InMemoryOfferRepository
from src.services.sourcing import SourcingService
from src.wishlist.text_parser import parse_item_text


class ExplodingConnector(MarketplaceConnector):
    name: ClassVar[str] = "exploding"
    display_name: ClassVar[str] = "Exploding"

    async def search(self, query: SearchQuery) -> list[Listing]:
        raise RuntimeError("upstream is down")


class HangingConnector(MarketplaceConnector):
    name: ClassVar[str] = "hanging"
    display_name: ClassVar[str] = "Hanging"

    async def search(self, query: SearchQuery) -> list[Listing]:
        await asyncio.sleep(10)
        return []


@pytest.fixture
def service(registry: ConnectorRegistry, settings: Settings) -> SourcingService:
    return SourcingService(registry, settings=settings)


class TestSourcingPipeline:
    async def test_sources_a_parsed_wishlist_line(self, service: SourcingService) -> None:
        item = parse_item_text("Lululemon Align leggings, size 6, black, under $60")
        assert item is not None

        response = await service.source([item], connector_names=["mock"], limit=5)
        result = response.items[0]

        assert result.results, "expected at least one buyable option"
        assert result.connector_errors == {}
        assert all(
            entry.landed_cost <= Money.from_dollars(60) for entry in result.results
        ), "budget applies to landed cost, not sticker price"

    async def test_exact_match_outranks_a_cheaper_alternative(
        self, service: SourcingService
    ) -> None:
        """The headline behavior: right brand and size beats a cheap near-miss."""
        item = parse_item_text("Lululemon Align leggings, size 6, black, under $60")
        assert item is not None

        response = await service.source([item], connector_names=["mock"], limit=5)
        best = response.items[0].best
        assert best is not None
        assert "lululemon" in best.listing.title.lower()
        assert best.listing.size == "6"

    async def test_similar_items_still_surface(self, service: SourcingService) -> None:
        """Buyers asked for 'those or similar', so alternatives must not vanish."""
        item = parse_item_text("Lululemon Align leggings, size 6, black, under $60")
        assert item is not None

        response = await service.source([item], connector_names=["mock"], limit=5)
        titles = [entry.listing.title.lower() for entry in response.items[0].results]
        assert any("athleta" in title for title in titles)

    async def test_wrong_size_is_excluded(self, service: SourcingService) -> None:
        item = parse_item_text("Lululemon Align leggings, size 6, black")
        assert item is not None

        response = await service.source([item], connector_names=["mock"], limit=10)
        sizes = {entry.listing.size for entry in response.items[0].results}
        assert "12" not in sizes

    async def test_condition_floor_filters_damaged_goods(
        self, service: SourcingService
    ) -> None:
        item = parse_item_text("Patagonia Better Sweater fleece jacket size M")
        assert item is not None

        response = await service.source([item], connector_names=["mock"], limit=10)
        conditions = {entry.listing.condition for entry in response.items[0].results}
        assert Condition.POOR not in conditions

    async def test_savings_are_reported_against_the_wishlist_price(
        self, service: SourcingService
    ) -> None:
        item = parse_item_text("Lululemon Align leggings size 6 black")
        assert item is not None
        item = item.model_copy(update={"reference_price": Money.from_dollars(98)})

        response = await service.source([item], connector_names=["mock"], limit=3)
        best = response.items[0].best
        assert best is not None
        assert best.savings_vs_reference is not None
        assert best.savings_vs_reference.amount_cents > 0

    async def test_multiple_items_are_sourced_together(
        self, service: SourcingService
    ) -> None:
        items = [
            parse_item_text("Lululemon Align leggings size 6 black"),
            parse_item_text("Dr Martens 1460 boots size 8 black"),
        ]
        resolved = [item for item in items if item is not None]

        response = await service.source(resolved, connector_names=["mock"], limit=3)
        assert len(response.items) == 2
        assert all(result.results for result in response.items)

    async def test_unmatchable_item_returns_empty_not_an_error(
        self, service: SourcingService
    ) -> None:
        item = parse_item_text("industrial forklift replacement tyre")
        assert item is not None

        response = await service.source([item], connector_names=["mock"])
        assert response.items[0].results == []
        assert response.items[0].connector_errors == {}


class TestFailureIsolation:
    async def test_a_broken_connector_does_not_fail_the_request(
        self, registry: ConnectorRegistry, settings: Settings
    ) -> None:
        registry.register("exploding", ExplodingConnector)
        service = SourcingService(registry, settings=settings)
        item = parse_item_text("Lululemon Align leggings size 6 black")
        assert item is not None

        response = await service.source([item], connector_names=["mock", "exploding"])
        result = response.items[0]

        assert result.results, "healthy connector results must survive"
        assert "upstream is down" in result.connector_errors["exploding"]

    async def test_a_hanging_connector_is_timed_out(
        self, registry: ConnectorRegistry, settings: Settings
    ) -> None:
        registry.register("hanging", HangingConnector)
        impatient = settings.model_copy(update={"connector_timeout_seconds": 0.05})
        service = SourcingService(registry, settings=impatient)
        item = parse_item_text("Lululemon Align leggings size 6 black")
        assert item is not None

        response = await service.source([item], connector_names=["mock", "hanging"])
        result = response.items[0]

        assert result.results
        assert "timed out" in result.connector_errors["hanging"]


class TestDeduplication:
    async def test_same_item_relisted_across_connectors_appears_once(
        self, registry: ConnectorRegistry, settings: Settings
    ) -> None:
        listing_payload = {
            "title": "Lululemon Align Leggings Black Size 6",
            "url": "https://example.test/x",
            "price": Money.from_dollars(45),
            "shipping": Money.from_dollars(5),
            "brand": "lululemon",
            "size": "6",
            "color": "black",
            "condition": Condition.GOOD,
        }

        class ConnectorA(MarketplaceConnector):
            name: ClassVar[str] = "dup-a"
            display_name: ClassVar[str] = "Dup A"

            async def search(self, query: SearchQuery) -> list[Listing]:
                return [Listing(connector="dup-a", external_id="1", **listing_payload)]

        class ConnectorB(MarketplaceConnector):
            name: ClassVar[str] = "dup-b"
            display_name: ClassVar[str] = "Dup B"

            async def search(self, query: SearchQuery) -> list[Listing]:
                return [Listing(connector="dup-b", external_id="2", **listing_payload)]

        registry.register("dup-a", ConnectorA)
        registry.register("dup-b", ConnectorB)
        service = SourcingService(registry, settings=settings)
        item = parse_item_text("Lululemon Align leggings size 6 black")
        assert item is not None

        response = await service.source([item], connector_names=["dup-a", "dup-b"])
        assert response.items[0].listings_considered == 1


class TestSellerOffersCompete:
    async def test_a_winning_seller_bid_outranks_crawled_inventory(
        self, repository: InMemoryOfferRepository, registry: ConnectorRegistry, settings: Settings
    ) -> None:
        """The two-sided payoff: a reseller who beats the market ranks first.

        The offer travels through the same matcher and ranker as every crawled
        listing — there is no separate merge path that could drift.
        """
        item = parse_item_text("Lululemon Align leggings, size 6, black, under $60")
        assert item is not None

        await repository.add_request(BuyerRequest(buyer_id="buyer-1", item=item))
        request = (await repository.open_requests())[0]
        await repository.add_offer(
            SellerOffer(
                request_id=request.id,
                seller=SellerRef(
                    id="reseller-1",
                    display_name="Sarah's Closet",
                    platform="rewear",
                    rating=4.9,
                    sales_count=400,
                ),
                title="Lululemon Align Leggings Black Size 6",
                price=Money.from_dollars(30),
                shipping=Money.from_dollars(4),
                condition=Condition.EXCELLENT,
            )
        )

        service = SourcingService(registry, settings=settings)
        response = await service.source(
            [item], connector_names=["mock", "seller_offers"], limit=5
        )
        best = response.items[0].best

        assert best is not None
        assert best.listing.connector == "seller_offers"
        assert best.landed_cost == Money.from_dollars(34)

    async def test_offers_for_other_requests_do_not_leak(
        self, repository: InMemoryOfferRepository, registry: ConnectorRegistry, settings: Settings
    ) -> None:
        wanted = parse_item_text("Lululemon Align leggings size 6 black")
        other = CanonicalItem(title="Carhartt Detroit jacket", brand="carhartt", size="l")
        assert wanted is not None

        await repository.add_request(BuyerRequest(buyer_id="buyer-1", item=other))
        other_request = (await repository.open_requests())[0]
        await repository.add_offer(
            SellerOffer(
                request_id=other_request.id,
                seller=SellerRef(id="s", display_name="S", platform="rewear"),
                title="Lululemon Align Leggings Black Size 6",
                price=Money.from_dollars(1),
            )
        )

        service = SourcingService(registry, settings=settings)
        response = await service.source([wanted], connector_names=["seller_offers"])
        assert response.items[0].results == []
