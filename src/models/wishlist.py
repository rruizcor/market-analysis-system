"""Buyer-intent models: raw wishlist captures and their normalized form."""
from __future__ import annotations

import uuid
from enum import StrEnum

from pydantic import BaseModel, Field

from src.models.common import Condition, Money


class WishlistSourceType(StrEnum):
    """Where a wishlist item came from.

    Only sources the buyer can share without handing over credentials are
    supported. See AGENTS.md for why live-cart scraping is out of scope.
    """

    AMAZON_PUBLIC = "amazon_public"
    MANUAL = "manual"
    CSV = "csv"


class WishlistItem(BaseModel):
    """A raw item as captured from a buyer's source, before normalization."""

    raw_title: str = Field(min_length=1)
    source: WishlistSourceType
    source_url: str | None = None
    listed_price: Money | None = Field(
        default=None, description="Price on the source site, used as the price to beat"
    )
    quantity: int = Field(default=1, ge=1)
    raw_metadata: dict[str, str] = Field(default_factory=dict)


class CanonicalItem(BaseModel):
    """A normalized 'what the buyer wants' record that drives sourcing.

    Every attribute except ``title`` is optional: wishlists are messy, and an
    unparsed attribute should widen the search rather than block it.
    """

    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    title: str = Field(min_length=1)
    keywords: list[str] = Field(default_factory=list)
    brand: str | None = None
    category: str | None = None
    size: str | None = None
    color: str | None = None
    condition_floor: Condition = Condition.FAIR
    max_price: Money | None = None
    reference_price: Money | None = Field(
        default=None, description="Retail/source price used to compute savings"
    )
    quantity: int = Field(default=1, ge=1)
    source: WishlistSourceType = WishlistSourceType.MANUAL
    source_url: str | None = None

    def search_terms(self) -> str:
        """The query string handed to marketplace connectors."""
        parts = [self.brand] if self.brand else []
        parts.extend(self.keywords or self.title.split())
        return " ".join(part for part in parts if part).strip() or self.title


class WishlistImportResult(BaseModel):
    """Outcome of importing one wishlist."""

    source: WishlistSourceType
    items: list[CanonicalItem]
    skipped: list[str] = Field(
        default_factory=list, description="Raw lines that could not be parsed"
    )

    @property
    def imported_count(self) -> int:
        return len(self.items)
