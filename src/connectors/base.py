"""The contract every supply source implements.

Crawled marketplaces, partner APIs, and human seller bids all satisfy this one
interface, which is what allows the sourcing service to treat them uniformly.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import ClassVar

from pydantic import BaseModel, Field

from src.models.listing import Listing
from src.models.wishlist import CanonicalItem


class SearchQuery(BaseModel):
    """A single item's search, as handed to a connector."""

    item: CanonicalItem
    limit: int = Field(default=25, ge=1, le=200)

    @property
    def terms(self) -> str:
        return self.item.search_terms()


class MarketplaceConnector(ABC):
    """A source of listings.

    Subclasses set ``name`` (stable identifier used in config and results) and
    implement ``search``. Connectors must not raise for empty results — return
    an empty list. Raise ``ConnectorError`` subclasses for genuine failures;
    the sourcing service isolates them per-connector.
    """

    name: ClassVar[str]
    display_name: ClassVar[str]
    requires_credentials: ClassVar[bool] = False

    def is_configured(self) -> bool:
        """Whether this connector has what it needs to run."""
        return True

    @abstractmethod
    async def search(self, query: SearchQuery) -> list[Listing]:
        """Return listings matching the query, best-effort."""

    async def aclose(self) -> None:
        """Release any held resources. Safe to call multiple times."""
        return None
