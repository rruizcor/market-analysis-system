"""FastAPI dependency wiring.

The offer repository is a process singleton chosen by the ``PERSISTENCE``
setting. Both implementations satisfy the same async interface, so nothing
downstream — routes, the seller-offer connector, the sourcing pipeline — knows
or cares which one is in use.
"""
from __future__ import annotations

from functools import lru_cache

from config.settings import Settings, get_settings
from src.connectors.registry import ConnectorRegistry, build_default_registry
from src.core.logging import get_logger
from src.database.session import create_session_factory, engine_from_settings
from src.services.offers import InMemoryOfferRepository, OfferRepository, SqlOfferRepository
from src.services.sourcing import SourcingService
from src.wishlist.importer import WishlistImporter

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def get_offer_repository() -> OfferRepository:
    settings = get_settings()
    if settings.uses_database:
        logger.info("using database persistence")
        return SqlOfferRepository(create_session_factory(engine_from_settings(settings)))
    logger.warning("using in-memory persistence — state resets on restart")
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
