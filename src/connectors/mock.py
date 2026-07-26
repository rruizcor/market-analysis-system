"""A deterministic, offline connector backed by JSON fixtures.

This is not a toy: it is the reference implementation of the connector
contract and the substrate for every pipeline test. It performs real keyword
retrieval over its catalog so the sourcing pipeline exercises the same
retrieve-then-match path it would against a live marketplace.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, ClassVar

from src.connectors.base import MarketplaceConnector, SearchQuery
from src.matching.normalize import tokenize
from src.matching.similarity import coverage
from src.models.common import Condition, Money, SellerRef
from src.models.listing import Listing

FIXTURES_PATH = Path(__file__).parent / "fixtures" / "listings.json"

# Retrieval floor: a listing must share this fraction of the query's tokens to
# be returned at all. Deliberately loose — precision is the matcher's job.
RETRIEVAL_THRESHOLD = 0.2


def _to_listing(raw: dict[str, Any], connector_name: str) -> Listing:
    seller_raw = raw.get("seller") or {}
    seller = (
        SellerRef(
            id=seller_raw["id"],
            display_name=seller_raw["display_name"],
            platform=raw["platform"],
            rating=seller_raw.get("rating"),
            sales_count=seller_raw.get("sales_count"),
            verified=bool(seller_raw.get("verified", False)),
        )
        if seller_raw
        else None
    )
    return Listing(
        connector=connector_name,
        external_id=raw["external_id"],
        title=raw["title"],
        url=raw["url"],
        price=Money.from_dollars(raw["price"]),
        shipping=Money.from_dollars(raw.get("shipping", 0)),
        brand=raw.get("brand"),
        size=raw.get("size"),
        color=raw.get("color"),
        category=raw.get("category"),
        condition=Condition(raw.get("condition", "unknown")),
        seller=seller,
        image_url=raw.get("image_url"),
    )


@lru_cache(maxsize=1)
def _load_catalog(path: str) -> tuple[dict[str, Any], ...]:
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    return tuple(data)


class MockConnector(MarketplaceConnector):
    """Fixture-backed marketplace search."""

    name: ClassVar[str] = "mock"
    display_name: ClassVar[str] = "Mock Marketplace (fixtures)"
    requires_credentials: ClassVar[bool] = False

    def __init__(self, fixtures_path: Path | None = None) -> None:
        self._path = fixtures_path or FIXTURES_PATH

    async def search(self, query: SearchQuery) -> list[Listing]:
        query_tokens = set(tokenize(query.terms))
        if not query_tokens:
            return []

        scored: list[tuple[float, Listing]] = []
        for raw in _load_catalog(str(self._path)):
            listing = _to_listing(dict(raw), self.name)
            listing_tokens = set(tokenize(listing.title))
            score = coverage(query_tokens, listing_tokens)
            if score >= RETRIEVAL_THRESHOLD:
                scored.append((score, listing))

        # Sort by retrieval score, then by id for a stable order.
        scored.sort(key=lambda pair: (-pair[0], pair[1].external_id))
        return [listing for _, listing in scored[: query.limit]]
