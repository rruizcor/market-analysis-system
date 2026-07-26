"""The sourcing pipeline: buyer intent in, ranked buy options out.

    canonical items
        -> fan out across connectors (concurrent, per-connector timeout)
        -> deduplicate
        -> match and filter
        -> rank
        -> best options

Connector failures are isolated: one dead marketplace degrades the result set
and is reported in ``connector_errors``, it never fails the request.
"""
from __future__ import annotations

import asyncio

from config.settings import Settings, get_settings
from src.connectors.base import MarketplaceConnector, SearchQuery
from src.connectors.registry import ConnectorRegistry
from src.core.errors import ConnectorError, ConnectorTimeoutError
from src.core.logging import get_logger
from src.matching.matcher import ItemMatcher
from src.matching.normalize import normalize_text
from src.models.listing import Listing
from src.models.results import ItemSourcingResult, MatchResult, SourcingResponse
from src.models.wishlist import CanonicalItem
from src.ranking.ranker import Ranker

logger = get_logger(__name__)

DEFAULT_RESULT_LIMIT = 10


class SourcingService:
    """Finds and ranks the best way to buy each item a buyer wants."""

    def __init__(
        self,
        registry: ConnectorRegistry,
        *,
        settings: Settings | None = None,
        matcher: ItemMatcher | None = None,
        ranker: Ranker | None = None,
    ) -> None:
        self._registry = registry
        self._settings = settings or get_settings()
        self._matcher = matcher or ItemMatcher()
        self._ranker = ranker or Ranker(
            weight_match=self._settings.rank_weight_match,
            weight_price=self._settings.rank_weight_price,
            weight_seller=self._settings.rank_weight_seller,
        )

    async def source(
        self,
        items: list[CanonicalItem],
        *,
        connector_names: list[str] | None = None,
        limit: int = DEFAULT_RESULT_LIMIT,
    ) -> SourcingResponse:
        """Source every item concurrently against the enabled connectors."""
        names = connector_names or self._settings.enabled_connector_list
        connectors = self._registry.create_enabled(names)
        try:
            results = await asyncio.gather(
                *(self._source_item(item, connectors, limit) for item in items)
            )
        finally:
            await asyncio.gather(
                *(connector.aclose() for connector in connectors), return_exceptions=True
            )
        return SourcingResponse(items=list(results))

    async def _source_item(
        self,
        item: CanonicalItem,
        connectors: list[MarketplaceConnector],
        limit: int,
    ) -> ItemSourcingResult:
        query = SearchQuery(item=item, limit=self._settings.connector_max_results)
        gathered = await asyncio.gather(
            *(self._search_one(connector, query) for connector in connectors)
        )

        listings: list[Listing] = []
        errors: dict[str, str] = {}
        for connector, (found, error) in zip(connectors, gathered, strict=True):
            if error is not None:
                errors[connector.name] = error
            listings.extend(found)

        deduped = self._deduplicate(listings)
        matches = self._match_and_filter(item, deduped)
        ranked = self._ranker.rank(item, matches)

        return ItemSourcingResult(
            item=item,
            results=ranked[:limit],
            connectors_queried=[connector.name for connector in connectors],
            connector_errors=errors,
            listings_considered=len(deduped),
        )

    async def _search_one(
        self, connector: MarketplaceConnector, query: SearchQuery
    ) -> tuple[list[Listing], str | None]:
        """Run one connector under a time budget, converting failure to a report."""
        try:
            listings = await asyncio.wait_for(
                connector.search(query), timeout=self._settings.connector_timeout_seconds
            )
            return listings, None
        except TimeoutError:
            timeout = ConnectorTimeoutError(
                connector.name, self._settings.connector_timeout_seconds
            )
            logger.warning("%s", timeout)
            return [], str(timeout)
        except ConnectorError as exc:
            logger.warning("connector %s failed: %s", connector.name, exc)
            return [], str(exc)
        except Exception as exc:  # noqa: BLE001 - one bad connector must not fail sourcing
            logger.exception("connector %s raised unexpectedly", connector.name)
            return [], f"unexpected error: {exc}"

    @staticmethod
    def _deduplicate(listings: list[Listing]) -> list[Listing]:
        """Drop exact repeats and the same item relisted across connectors.

        Cross-connector duplicates are identified by normalized title plus
        landed cost, which is conservative: two genuinely different listings at
        an identical price with an identical title are interchangeable anyway.
        """
        seen_keys: set[str] = set()
        seen_fingerprints: set[tuple[str, int]] = set()
        unique: list[Listing] = []
        for listing in listings:
            if not listing.available or listing.key in seen_keys:
                continue
            fingerprint = (normalize_text(listing.title), listing.landed_cost.amount_cents)
            if fingerprint in seen_fingerprints:
                continue
            seen_keys.add(listing.key)
            seen_fingerprints.add(fingerprint)
            unique.append(listing)
        return unique

    def _match_and_filter(self, item: CanonicalItem, listings: list[Listing]) -> list[MatchResult]:
        """Score every candidate and keep the ones worth showing the buyer."""
        kept: list[MatchResult] = []
        for listing in listings:
            match = self._matcher.match(item, listing)
            if match.score < self._settings.min_match_score:
                continue
            if not match.signals.condition_ok:
                continue
            # Budget is measured against landed cost — what the buyer actually pays.
            if item.max_price and listing.landed_cost > item.max_price:
                continue
            kept.append(match)
        return kept
