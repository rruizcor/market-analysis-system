"""Seller-side models: buyer requests and the offers resellers bid against them.

This is the layer that turns agent sourcing into a two-sided marketplace. A
``SellerOffer`` converts to a plain ``Listing``, so human bids flow through the
same matching and ranking pipeline as crawled inventory instead of living in a
parallel code path.
"""
from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field

from src.models.common import Condition, Money, SellerRef
from src.models.listing import Listing
from src.models.wishlist import CanonicalItem

SELLER_OFFER_CONNECTOR = "seller_offers"

DEFAULT_REQUEST_TTL = timedelta(days=7)
DEFAULT_OFFER_TTL = timedelta(days=3)


def _now() -> datetime:
    return datetime.now(UTC)


class OfferStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    WITHDRAWN = "withdrawn"
    EXPIRED = "expired"


class BuyerRequest(BaseModel):
    """An open 'I want this' broadcast that sellers can bid against."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    buyer_id: str
    item: CanonicalItem
    created_at: datetime = Field(default_factory=_now)
    expires_at: datetime = Field(default_factory=lambda: _now() + DEFAULT_REQUEST_TTL)
    fulfilled: bool = False

    def is_open(self, now: datetime | None = None) -> bool:
        return not self.fulfilled and (now or _now()) < self.expires_at


class SellerOffer(BaseModel):
    """A reseller's bid on a buyer request."""

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    request_id: str
    seller: SellerRef
    title: str = Field(min_length=1)
    price: Money
    shipping: Money = Field(default_factory=Money.zero)
    condition: Condition = Condition.GOOD
    brand: str | None = None
    size: str | None = None
    color: str | None = None
    url: str | None = None
    image_url: str | None = None
    message: str | None = None
    status: OfferStatus = OfferStatus.PENDING
    created_at: datetime = Field(default_factory=_now)
    expires_at: datetime = Field(default_factory=lambda: _now() + DEFAULT_OFFER_TTL)

    def is_live(self, now: datetime | None = None) -> bool:
        """Only pending, unexpired offers should reach a buyer's results."""
        return self.status == OfferStatus.PENDING and (now or _now()) < self.expires_at

    def to_listing(self) -> Listing:
        """Render this offer as a Listing so it ranks beside crawled results."""
        return Listing(
            connector=SELLER_OFFER_CONNECTOR,
            external_id=self.id,
            title=self.title,
            url=self.url or f"/offers/{self.id}",
            price=self.price,
            shipping=self.shipping,
            brand=self.brand,
            size=self.size,
            color=self.color,
            condition=self.condition,
            seller=self.seller,
            image_url=self.image_url,
            available=True,
            fetched_at=self.created_at,
        )
