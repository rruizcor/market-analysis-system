"""Supply-side model: a single purchasable listing from any source."""
from __future__ import annotations

from datetime import UTC, datetime

from pydantic import BaseModel, Field

from src.models.common import Condition, Money, SellerRef


class Listing(BaseModel):
    """One item for sale, normalized across every connector.

    A seller's direct offer is also a ``Listing`` (with ``connector`` set to
    ``seller_offers``), which is what lets human bids compete against crawled
    inventory inside a single ranked list.
    """

    connector: str
    external_id: str
    title: str
    url: str
    price: Money
    shipping: Money = Field(default_factory=Money.zero)
    estimated_tax: Money = Field(default_factory=Money.zero)
    brand: str | None = None
    size: str | None = None
    color: str | None = None
    category: str | None = None
    condition: Condition = Condition.UNKNOWN
    seller: SellerRef | None = None
    image_url: str | None = None
    available: bool = True
    fetched_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def key(self) -> str:
        """Stable identity for deduplication within a search."""
        return f"{self.connector}:{self.external_id}"

    @property
    def landed_cost(self) -> Money:
        """What the buyer actually pays: price plus shipping plus tax."""
        return self.price + self.shipping + self.estimated_tax
