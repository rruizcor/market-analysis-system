"""Exposes human seller bids as a connector.

This is the hinge between the two sides of the marketplace. Because a seller's
offer is served through the same ``MarketplaceConnector`` interface as crawled
inventory, human bids are matched, scored, and ranked by exactly the same code
— a reseller who beats eBay on price surfaces above it automatically, with no
separate merge step to keep in sync.
"""
from __future__ import annotations

from typing import ClassVar

from src.connectors.base import MarketplaceConnector, SearchQuery
from src.models.listing import Listing
from src.models.offers import SELLER_OFFER_CONNECTOR
from src.services.offers import OfferRepository


class SellerOfferConnector(MarketplaceConnector):
    """Serves live seller offers that were bid against the buyer's request."""

    name: ClassVar[str] = SELLER_OFFER_CONNECTOR
    display_name: ClassVar[str] = "Seller offers"
    requires_credentials: ClassVar[bool] = False

    def __init__(self, repository: OfferRepository) -> None:
        self._repository = repository

    async def search(self, query: SearchQuery) -> list[Listing]:
        """Return offers bid against requests for this item.

        Offers are tied to a buyer request, and a request carries the canonical
        item, so we filter on the item id rather than re-running text search
        over the offer pool. The repository resolves this in a single query.
        """
        offers = await self._repository.live_offers_for_item(query.item.id)
        return [offer.to_listing() for offer in offers][: query.limit]
