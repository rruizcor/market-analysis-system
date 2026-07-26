"""FastAPI dependency wiring.

The offer repository is a process singleton so the seller side keeps state
across requests; swapping in a database implementation means changing this one
function.
"""
from __future__ import annotations

from functools import lru_cache

from config.settings import Settings, get_settings
from src.connectors.registry import ConnectorRegistry, build_default_registry
from src.services.offers import InMemoryOfferRepository, OfferRepository
from src.services.sourcing import SourcingService
from src.wishlist.importer import WishlistImporter


@lru_cache(maxsize=1)
def get_offer_repository() -> OfferRepository:
    return InMemoryOfferRepository()


@lru_cache(maxsize=1)
def get_connector_registry() -> ConnectorRegistry:
    return build_default_registry(get_offer_repository(), get_settings())


def get_sourcing_service(settings: Settings | None = None) -> SourcingService:
    return SourcingService(get_connector_registry(), settings=settings or get_settings())


def get_wishlist_importer(settings: Settings | None = None) -> WishlistImporter:
    return WishlistImporter(settings or get_settings())


def reset_dependencies() -> None:
    """Clear cached singletons. Used by tests to isolate state between cases."""
    repository = get_offer_repository()
    if isinstance(repository, InMemoryOfferRepository):
        repository.clear()
    get_connector_registry.cache_clear()
    get_offer_repository.cache_clear()
