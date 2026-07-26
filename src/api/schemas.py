"""Request and response bodies for the HTTP API."""
from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from src.models.common import Condition, Money, SellerRef
from src.models.offers import BuyerRequest, SellerOffer
from src.models.results import SourcingResponse
from src.models.wishlist import CanonicalItem, WishlistImportResult, WishlistSourceType


class WishlistImportRequest(BaseModel):
    """Import a wishlist from a public URL, pasted text, or CSV contents."""

    source: WishlistSourceType
    url: str | None = Field(default=None, description="Public Amazon wishlist URL")
    text: str | None = Field(default=None, description="Pasted lines or raw CSV contents")

    @model_validator(mode="after")
    def _require_matching_input(self) -> WishlistImportRequest:
        if self.source == WishlistSourceType.AMAZON_PUBLIC and not self.url:
            raise ValueError("url is required for amazon_public imports")
        if self.source != WishlistSourceType.AMAZON_PUBLIC and not self.text:
            raise ValueError("text is required for manual and csv imports")
        return self


class SourcingRequest(BaseModel):
    """Source already-canonical items, free-text queries, or both."""

    items: list[CanonicalItem] = Field(default_factory=list)
    queries: list[str] = Field(
        default_factory=list, description="Free-text wants, e.g. 'Lululemon Align leggings size 6'"
    )
    connectors: list[str] | None = Field(
        default=None, description="Override the configured connector set"
    )
    limit: int = Field(default=10, ge=1, le=50)

    @model_validator(mode="after")
    def _require_something_to_source(self) -> SourcingRequest:
        if not self.items and not self.queries:
            raise ValueError("provide at least one item or query")
        return self


class WishlistSourcingRequest(WishlistImportRequest):
    """Import a wishlist and immediately source it — the end-to-end path."""

    connectors: list[str] | None = None
    limit: int = Field(default=10, ge=1, le=50)


class WishlistSourcingResponse(BaseModel):
    imported: WishlistImportResult
    sourcing: SourcingResponse


class ConnectorInfo(BaseModel):
    name: str
    display_name: str
    requires_credentials: bool
    configured: bool


class BuyerRequestCreate(BaseModel):
    """Broadcast a want that resellers can bid against."""

    buyer_id: str = Field(min_length=1)
    item: CanonicalItem | None = None
    query: str | None = Field(default=None, description="Free text, parsed if item is omitted")

    @model_validator(mode="after")
    def _require_item_or_query(self) -> BuyerRequestCreate:
        if self.item is None and not self.query:
            raise ValueError("provide either item or query")
        return self


class SellerOfferCreate(BaseModel):
    """A reseller's bid on an open buyer request."""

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


class BuyerRequestWithOffers(BaseModel):
    request: BuyerRequest
    offers: list[SellerOffer]
