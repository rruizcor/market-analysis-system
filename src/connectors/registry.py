"""Connector registration and construction.

Connectors are registered as factories so that building the active set is a
configuration decision (``ENABLED_CONNECTORS``) rather than an import-time one.
Connectors that need credentials they do not have are skipped with a warning
instead of failing the request — a missing eBay key should degrade the result
set, not break sourcing.
"""
from __future__ import annotations

from collections.abc import Callable

from config.settings import Settings, get_settings
from src.connectors.base import MarketplaceConnector
from src.connectors.ebay import EbayBrowseConnector
from src.connectors.mock import MockConnector
from src.connectors.resale_partners import MercariConnector, PoshmarkConnector
from src.connectors.seller_offers import SellerOfferConnector
from src.core.logging import get_logger
from src.services.offers import OfferRepository

logger = get_logger(__name__)

ConnectorFactory = Callable[[], MarketplaceConnector]


class ConnectorRegistry:
    """A name -> factory map for marketplace connectors."""

    def __init__(self) -> None:
        self._factories: dict[str, ConnectorFactory] = {}

    def register(self, name: str, factory: ConnectorFactory) -> None:
        self._factories[name] = factory

    def available(self) -> list[str]:
        return sorted(self._factories)

    def create(self, name: str) -> MarketplaceConnector:
        try:
            factory = self._factories[name]
        except KeyError:
            raise KeyError(f"unknown connector: {name}") from None
        return factory()

    def create_enabled(self, names: list[str]) -> list[MarketplaceConnector]:
        """Build the requested connectors, skipping unknown or unconfigured ones."""
        connectors: list[MarketplaceConnector] = []
        for name in names:
            if name not in self._factories:
                logger.warning("ignoring unknown connector %r", name)
                continue
            connector = self.create(name)
            if not connector.is_configured():
                logger.warning(
                    "skipping connector %r: credentials not configured", connector.name
                )
                continue
            connectors.append(connector)
        return connectors

    def describe(self) -> list[dict[str, object]]:
        """Report each connector's identity and readiness, for the API."""
        described: list[dict[str, object]] = []
        for name in self.available():
            connector = self.create(name)
            described.append(
                {
                    "name": connector.name,
                    "display_name": connector.display_name,
                    "requires_credentials": connector.requires_credentials,
                    "configured": connector.is_configured(),
                }
            )
        return described


def build_default_registry(
    repository: OfferRepository,
    settings: Settings | None = None,
) -> ConnectorRegistry:
    """Register every connector the application ships with."""
    resolved = settings or get_settings()
    registry = ConnectorRegistry()

    registry.register(MockConnector.name, MockConnector)
    registry.register(
        SellerOfferConnector.name, lambda: SellerOfferConnector(repository)
    )
    registry.register(
        EbayBrowseConnector.name,
        lambda: EbayBrowseConnector(
            client_id=resolved.ebay_client_id,
            client_secret=resolved.ebay_client_secret,
            marketplace_id=resolved.ebay_marketplace_id,
            api_base=resolved.ebay_api_base,
            timeout=resolved.connector_timeout_seconds,
        ),
    )
    registry.register(
        PoshmarkConnector.name,
        lambda: PoshmarkConnector(resolved.poshmark_partner_token),
    )
    registry.register(
        MercariConnector.name,
        lambda: MercariConnector(resolved.mercari_partner_token),
    )
    return registry
