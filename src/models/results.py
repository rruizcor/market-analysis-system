"""Matching and ranking outputs returned by the sourcing pipeline."""
from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from src.models.common import Money
from src.models.listing import Listing
from src.models.wishlist import CanonicalItem


class MatchSignals(BaseModel):
    """Per-attribute evidence behind a match score, kept for explainability."""

    title_similarity: float = Field(ge=0, le=1)
    brand_match: float = Field(ge=0, le=1)
    size_match: float = Field(ge=0, le=1)
    color_match: float = Field(ge=0, le=1)
    category_match: float = Field(ge=0, le=1)
    condition_ok: bool = True


class MatchResult(BaseModel):
    """How well one listing satisfies one canonical item."""

    item_id: str
    listing: Listing
    score: float = Field(ge=0, le=1)
    signals: MatchSignals
    reasons: list[str] = Field(default_factory=list)


class RankedListing(BaseModel):
    """A matched listing placed in buy-order, with its scoring breakdown."""

    listing: Listing
    match_score: float = Field(ge=0, le=1)
    price_score: float = Field(ge=0, le=1)
    seller_score: float = Field(ge=0, le=1)
    rank_score: float = Field(ge=0, le=1)
    landed_cost: Money
    savings_vs_reference: Money | None = None
    reasons: list[str] = Field(default_factory=list)


class ItemSourcingResult(BaseModel):
    """Everything found for a single wishlist item."""

    item: CanonicalItem
    results: list[RankedListing] = Field(default_factory=list)
    connectors_queried: list[str] = Field(default_factory=list)
    connector_errors: dict[str, str] = Field(
        default_factory=dict, description="Connector name -> failure reason"
    )
    listings_considered: int = 0

    @property
    def best(self) -> RankedListing | None:
        return self.results[0] if self.results else None


class SourcingResponse(BaseModel):
    """The full response for a sourcing run across one or more items."""

    items: list[ItemSourcingResult] = Field(default_factory=list)
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
