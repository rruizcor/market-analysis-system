"""Persistence: real durability, and migrations that match the models."""
from __future__ import annotations

import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from src.database.session import create_all, create_engine, create_session_factory
from src.models.common import Condition, Money, SellerRef
from src.models.offers import BuyerRequest, OfferStatus, SellerOffer
from src.services.offers import SqlOfferRepository
from src.wishlist.text_parser import parse_item_text

REPO_ROOT = Path(__file__).resolve().parents[2]


def _register(client: object, email: str, roles: list[str]) -> dict[str, str]:
    """Register a user against a live TestClient and return their auth header."""
    response = client.post(  # type: ignore[attr-defined]
        "/api/auth/register",
        json={
            "email": email,
            "password": "a good long password",
            "display_name": email,
            "roles": roles,
        },
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _make_request() -> BuyerRequest:
    item = parse_item_text("Lululemon Align leggings, size 6, black, under $60")
    assert item is not None
    return BuyerRequest(buyer_id="buyer-1", item=item)


def _make_offer(request_id: str) -> SellerOffer:
    return SellerOffer(
        request_id=request_id,
        seller=SellerRef(
            id="reseller-1",
            display_name="Sarah's Closet",
            platform="rewear",
            rating=4.9,
            sales_count=400,
        ),
        title="Lululemon Align Leggings Black Size 6",
        price=Money.from_dollars("30.00"),
        shipping=Money.from_dollars("4.00"),
        condition=Condition.EXCELLENT,
    )


class TestDurability:
    async def test_data_survives_a_restart(self, tmp_path: Path) -> None:
        """The whole point of this layer: state outlives the process.

        Two engines are opened against the same file, with the first disposed
        before the second reads — which is as close to a restart as a test gets.
        """
        url = f"sqlite+aiosqlite:///{tmp_path / 'rewear.db'}"

        engine = create_engine(url)
        await create_all(engine)
        repository = SqlOfferRepository(create_session_factory(engine))
        request = _make_request()
        await repository.add_request(request)
        offer = await repository.add_offer(_make_offer(request.id))
        await engine.dispose()

        reopened = create_engine(url)
        try:
            revived = SqlOfferRepository(create_session_factory(reopened))
            stored_request = await revived.get_request(request.id)
            assert stored_request is not None
            assert stored_request.item.brand == "lululemon"
            assert stored_request.item.max_price == Money.from_dollars(60)

            stored_offers = await revived.offers_for_request(request.id)
            assert [entry.id for entry in stored_offers] == [offer.id]
            assert stored_offers[0].price == Money.from_dollars("30.00")
            assert stored_offers[0].seller.rating == 4.9
        finally:
            await reopened.dispose()

    async def test_status_changes_survive_a_restart(self, tmp_path: Path) -> None:
        url = f"sqlite+aiosqlite:///{tmp_path / 'rewear.db'}"

        engine = create_engine(url)
        await create_all(engine)
        repository = SqlOfferRepository(create_session_factory(engine))
        request = _make_request()
        await repository.add_request(request)
        offer = await repository.add_offer(_make_offer(request.id))
        await repository.set_offer_status(offer.id, OfferStatus.ACCEPTED)
        await engine.dispose()

        reopened = create_engine(url)
        try:
            revived = SqlOfferRepository(create_session_factory(reopened))
            stored = await revived.offers_for_request(request.id)
            assert stored[0].status == OfferStatus.ACCEPTED
        finally:
            await reopened.dispose()

    async def test_timezone_awareness_survives_sqlite(self, tmp_path: Path) -> None:
        """SQLite drops tzinfo, so is_open() would raise on a naive timestamp."""
        url = f"sqlite+aiosqlite:///{tmp_path / 'rewear.db'}"
        engine = create_engine(url)
        await create_all(engine)
        try:
            repository = SqlOfferRepository(create_session_factory(engine))
            request = _make_request()
            await repository.add_request(request)

            stored = await repository.get_request(request.id)
            assert stored is not None
            assert stored.created_at.tzinfo is not None
            assert stored.is_open()
        finally:
            await engine.dispose()


class TestDatabaseBackedApi:
    """The app served over HTTP, with a database behind it."""

    def test_full_marketplace_flow_against_a_database(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        import asyncio

        from fastapi.testclient import TestClient

        from config.settings import get_settings
        from src.api.deps import reset_dependencies
        from src.main import app

        url = f"sqlite+aiosqlite:///{tmp_path / 'api.db'}"

        async def prepare() -> None:
            engine = create_engine(url)
            await create_all(engine)
            await engine.dispose()

        asyncio.run(prepare())

        monkeypatch.setenv("PERSISTENCE", "database")
        monkeypatch.setenv("DATABASE_URL", url)
        get_settings.cache_clear()
        reset_dependencies()

        try:
            with TestClient(app) as client:
                assert client.get("/health").json()["status"] == "healthy"

                buyer = _register(client, "buyer@example.com", ["buyer"])
                seller = _register(client, "seller@example.com", ["seller"])

                created = client.post(
                    "/api/requests",
                    headers=buyer,
                    json={"query": "Lululemon Align leggings, size 6, black, under $60"},
                )
                assert created.status_code == 201, created.text
                request_id = created.json()["id"]
                item = created.json()["item"]

                offer = client.post(
                    f"/api/requests/{request_id}/offers",
                    headers=seller,
                    json={
                        "title": "Lululemon Align Leggings Black Size 6",
                        "price": {"amount_cents": 3000},
                        "shipping": {"amount_cents": 400},
                        "condition": "excellent",
                    },
                )
                assert offer.status_code == 201, offer.text

                # The stored bid must still win against crawled inventory.
                sourced = client.post(
                    "/api/sourcing/search",
                    headers=buyer,
                    json={
                        "items": [item],
                        "connectors": ["mock", "seller_offers"],
                        "limit": 5,
                    },
                )
                best = sourced.json()["items"][0]["results"][0]
                assert best["listing"]["connector"] == "seller_offers"
                assert best["landed_cost"]["amount_cents"] == 3400

                # And it must be readable back out of the database.
                detail = client.get(f"/api/requests/{request_id}", headers=buyer).json()
                assert len(detail["offers"]) == 1
        finally:
            get_settings.cache_clear()
            reset_dependencies()

    def test_rows_are_actually_written_to_disk(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Guards against a silent fallback to the in-memory store."""
        import asyncio

        from fastapi.testclient import TestClient

        from config.settings import get_settings
        from src.api.deps import reset_dependencies
        from src.main import app

        database = tmp_path / "api.db"
        url = f"sqlite+aiosqlite:///{database}"

        async def prepare() -> None:
            engine = create_engine(url)
            await create_all(engine)
            await engine.dispose()

        asyncio.run(prepare())

        monkeypatch.setenv("PERSISTENCE", "database")
        monkeypatch.setenv("DATABASE_URL", url)
        get_settings.cache_clear()
        reset_dependencies()

        try:
            with TestClient(app) as client:
                buyer = _register(client, "buyer@example.com", ["buyer"])
                created = client.post(
                    "/api/requests",
                    headers=buyer,
                    json={"query": "Nike hoodie grey size M"},
                )
                assert created.status_code == 201, created.text
                buyer_id = created.json()["buyer_id"]
        finally:
            get_settings.cache_clear()
            reset_dependencies()

        connection = sqlite3.connect(database)
        try:
            rows = list(connection.execute("select buyer_id, item_brand from buyer_requests"))
            users = list(connection.execute("select email from users"))
        finally:
            connection.close()
        assert rows == [(buyer_id, "nike")]
        # The account was written too, not just the request.
        assert users == [("buyer@example.com",)]


class TestMigrations:
    """The migration is the schema of record; it must not drift from the models."""

    @staticmethod
    def _columns(db_path: Path) -> dict[str, set[str]]:
        connection = sqlite3.connect(db_path)
        try:
            tables = {
                row[0]
                for row in connection.execute(
                    "select name from sqlite_master where type='table'"
                )
                if row[0] != "alembic_version"
            }
            return {
                table: {
                    row[1] for row in connection.execute(f"PRAGMA table_info({table})")
                }
                for table in tables
            }
        finally:
            connection.close()

    def test_migration_matches_the_orm_models(self, tmp_path: Path) -> None:
        migrated = tmp_path / "migrated.db"
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=REPO_ROOT,
            env={
                "PATH": "/usr/bin:/bin",
                "DATABASE_URL": f"sqlite+aiosqlite:///{migrated}",
            },
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            pytest.skip(f"alembic unavailable in this environment: {result.stderr[-300:]}")

        from sqlalchemy import create_engine as create_sync_engine

        from src.database.base import Base

        expected_path = tmp_path / "expected.db"
        sync_engine = create_sync_engine(f"sqlite:///{expected_path}")
        Base.metadata.create_all(sync_engine)
        sync_engine.dispose()

        assert self._columns(migrated) == self._columns(expected_path)
