"""FastAPI dependency wiring.

The offer repository is a process singleton chosen by the ``PERSISTENCE``
setting. Both implementations satisfy the same async interface, so nothing
downstream — routes, the seller-offer connector, the sourcing pipeline — knows
or cares which one is in use.
"""
from __future__ import annotations

from datetime import timedelta
from functools import lru_cache

from config.settings import Settings, get_settings
from src.connectors.registry import ConnectorRegistry, build_default_registry
from src.core.logging import get_logger
from src.database.session import SessionFactory, create_session_factory, engine_from_settings
from src.payments.base import PaymentProvider
from src.payments.simulated import SimulatedPaymentProvider
from src.payments.stripe_provider import StripePaymentProvider
from src.services.escrow import EscrowService
from src.services.offers import InMemoryOfferRepository, OfferRepository, SqlOfferRepository
from src.services.orders import InMemoryOrderRepository, OrderRepository, SqlOrderRepository
from src.services.sourcing import SourcingService
from src.services.users import InMemoryUserRepository, SqlUserRepository, UserRepository
from src.wishlist.importer import WishlistImporter

logger = get_logger(__name__)


@lru_cache(maxsize=1)
def _session_factory() -> SessionFactory:
    """One engine and session factory shared by every repository."""
    return create_session_factory(engine_from_settings(get_settings()))


@lru_cache(maxsize=1)
def get_offer_repository() -> OfferRepository:
    settings = get_settings()
    if settings.uses_database:
        logger.info("using database persistence")
        return SqlOfferRepository(_session_factory())
    logger.warning("using in-memory persistence — state resets on restart")
    return InMemoryOfferRepository()


@lru_cache(maxsize=1)
def get_order_repository() -> OrderRepository:
    settings = get_settings()
    if settings.uses_database:
        return SqlOrderRepository(_session_factory())
    return InMemoryOrderRepository()


@lru_cache(maxsize=1)
def get_payment_provider() -> PaymentProvider:
    settings = get_settings()
    if settings.uses_real_payments:
        provider = StripePaymentProvider(secret_key=settings.stripe_secret_key)
        if not provider.is_configured():
            raise RuntimeError(
                "PAYMENT_PROVIDER=stripe but STRIPE_SECRET_KEY is not set"
            )
        logger.warning(
            "using the Stripe payment provider, which has never been verified "
            "against Stripe — see src/payments/stripe_provider.py"
        )
        return provider
    logger.warning("using the simulated payment provider — no real money moves")
    return SimulatedPaymentProvider()


def get_escrow_service() -> EscrowService:
    settings = get_settings()
    return EscrowService(
        get_order_repository(),
        get_payment_provider(),
        fee_basis_points=settings.platform_fee_basis_points,
        auto_release_after=timedelta(days=settings.escrow_auto_release_days),
    )


@lru_cache(maxsize=1)
def get_user_repository() -> UserRepository:
    settings = get_settings()
    if settings.uses_database:
        return SqlUserRepository(_session_factory())
    return InMemoryUserRepository()


@lru_cache(maxsize=1)
def get_connector_registry() -> ConnectorRegistry:
    return build_default_registry(get_offer_repository(), get_settings())


def get_sourcing_service(settings: Settings | None = None) -> SourcingService:
    return SourcingService(get_connector_registry(), settings=settings or get_settings())


def get_wishlist_importer(settings: Settings | None = None) -> WishlistImporter:
    return WishlistImporter(settings or get_settings())


def reset_dependencies() -> None:
    """Clear cached singletons. Used by tests to isolate state between cases."""
    offers = get_offer_repository()
    if isinstance(offers, InMemoryOfferRepository):
        offers.clear()
    users = get_user_repository()
    if isinstance(users, InMemoryUserRepository):
        users.clear()
    orders = get_order_repository()
    if isinstance(orders, InMemoryOrderRepository):
        orders.clear()
    get_connector_registry.cache_clear()
    get_offer_repository.cache_clear()
    get_user_repository.cache_clear()
    get_order_repository.cache_clear()
    get_payment_provider.cache_clear()
    _session_factory.cache_clear()
