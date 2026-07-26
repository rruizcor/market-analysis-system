"""Async engine and session factory."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool

from config.settings import Settings, get_settings
from src.database.base import Base

SessionFactory = async_sessionmaker[AsyncSession]


def create_engine(url: str, *, echo: bool = False) -> AsyncEngine:
    """Build an async engine, with the pooling an in-memory SQLite needs.

    ``sqlite+aiosqlite:///:memory:`` gives every new connection its own blank
    database, so tests must pin a single connection via ``StaticPool`` or the
    schema vanishes between statements.
    """
    if url.startswith("sqlite") and ":memory:" in url:
        return create_async_engine(
            url,
            echo=echo,
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        )
    return create_async_engine(url, echo=echo)


def create_session_factory(engine: AsyncEngine) -> SessionFactory:
    """Sessions do not expire attributes on commit, so mapped rows stay usable."""
    return async_sessionmaker(engine, expire_on_commit=False)


def engine_from_settings(settings: Settings | None = None) -> AsyncEngine:
    resolved = settings or get_settings()
    return create_engine(resolved.database_url, echo=resolved.debug)


async def create_all(engine: AsyncEngine) -> None:
    """Create the schema directly.

    Alembic owns the schema in any real deployment; this exists for tests and
    for a first local run before migrations have been applied.
    """
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)


async def drop_all(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
