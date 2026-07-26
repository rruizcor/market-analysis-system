"""Shared test fixtures."""
from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from config.settings import Settings
from src.connectors.registry import ConnectorRegistry, build_default_registry
from src.database.session import create_all, create_engine, create_session_factory
from src.models.common import Condition, Money, SellerRef
from src.models.listing import Listing
from src.models.wishlist import CanonicalItem
from src.services.offers import InMemoryOfferRepository, OfferRepository, SqlOfferRepository
from src.services.users import InMemoryUserRepository, SqlUserRepository, UserRepository

SQLITE_MEMORY_URL = "sqlite+aiosqlite:///:memory:"


@pytest.fixture
def settings() -> Settings:
    """Deterministic settings that never read a developer's .env."""
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        app_env="test",
        enabled_connectors="mock",
        jwt_secret_key="test-secret",
    )


@pytest.fixture
def repository() -> InMemoryOfferRepository:
    return InMemoryOfferRepository()


@pytest.fixture(params=["memory", "sqlite"])
async def repo(request: pytest.FixtureRequest) -> AsyncIterator[OfferRepository]:
    """Yields each repository implementation in turn.

    Contract tests using this fixture run twice, so the in-memory store and the
    database are held to identical behavior.
    """
    if request.param == "memory":
        yield InMemoryOfferRepository()
        return

    engine = create_engine(SQLITE_MEMORY_URL)
    await create_all(engine)
    try:
        yield SqlOfferRepository(create_session_factory(engine))
    finally:
        await engine.dispose()


@pytest.fixture(params=["memory", "sqlite"])
async def user_repo(request: pytest.FixtureRequest) -> AsyncIterator[UserRepository]:
    """Yields each user repository implementation in turn."""
    if request.param == "memory":
        yield InMemoryUserRepository()
        return

    engine = create_engine(SQLITE_MEMORY_URL)
    await create_all(engine)
    try:
        yield SqlUserRepository(create_session_factory(engine))
    finally:
        await engine.dispose()


@pytest.fixture
def registry(repository: InMemoryOfferRepository, settings: Settings) -> ConnectorRegistry:
    return build_default_registry(repository, settings)


@pytest.fixture
def align_item() -> CanonicalItem:
    """A fully specified buyer intent used across matching and ranking tests."""
    return CanonicalItem(
        title="Lululemon Align leggings",
        keywords=["align", "leggings"],
        brand="lululemon",
        category="leggings",
        size="6",
        color="black",
        max_price=Money.from_dollars(80),
        reference_price=Money.from_dollars(98),
    )


def make_listing(
    *,
    external_id: str = "test-1",
    title: str = "Lululemon Align Leggings Black Size 6",
    price: float = 50.0,
    shipping: float = 5.0,
    connector: str = "mock",
    brand: str | None = "lululemon",
    size: str | None = "6",
    color: str | None = "black",
    category: str | None = "leggings",
    condition: Condition = Condition.GOOD,
    rating: float | None = 4.5,
    sales_count: int | None = 100,
) -> Listing:
    """Build a listing with sensible defaults; override only what a test cares about."""
    return Listing(
        connector=connector,
        external_id=external_id,
        title=title,
        url=f"https://example.test/{external_id}",
        price=Money.from_dollars(price),
        shipping=Money.from_dollars(shipping),
        brand=brand,
        size=size,
        color=color,
        category=category,
        condition=condition,
        seller=SellerRef(
            id="seller-1",
            display_name="Test Seller",
            platform="test",
            rating=rating,
            sales_count=sales_count,
        ),
    )
