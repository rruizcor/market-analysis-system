"""HTTP surface tests against the real application."""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from src.api.deps import reset_dependencies
from src.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    reset_dependencies()
    with TestClient(app) as test_client:
        yield test_client
    reset_dependencies()


class TestHealth:
    def test_root(self, client: TestClient) -> None:
        response = client.get("/")
        assert response.status_code == 200
        assert response.json()["status"] == "healthy"

    def test_health_reports_active_connectors(self, client: TestClient) -> None:
        body = client.get("/health").json()
        assert "mock" in body["enabled_connectors"]
        assert "mock" in body["active_connectors"]

    def test_connectors_endpoint_exposes_readiness(self, client: TestClient) -> None:
        entries = {entry["name"]: entry for entry in client.get("/api/connectors").json()}
        assert entries["mock"]["configured"] is True
        assert entries["ebay"]["configured"] is False


class TestWishlistImport:
    def test_manual_import(self, client: TestClient) -> None:
        response = client.post(
            "/api/wishlist/import",
            json={
                "source": "manual",
                "text": "Lululemon Align leggings, size 6, black, under $60",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["items"][0]["brand"] == "lululemon"
        assert body["items"][0]["size"] == "6"

    def test_csv_import(self, client: TestClient) -> None:
        response = client.post(
            "/api/wishlist/import",
            json={"source": "csv", "text": "title,price\nNike hoodie grey size M,45.00\n"},
        )
        assert response.status_code == 200
        assert response.json()["items"][0]["reference_price"]["amount_cents"] == 4500

    def test_amazon_import_without_url_is_rejected(self, client: TestClient) -> None:
        response = client.post("/api/wishlist/import", json={"source": "amazon_public"})
        assert response.status_code == 422

    def test_non_amazon_url_is_rejected(self, client: TestClient) -> None:
        response = client.post(
            "/api/wishlist/import",
            json={"source": "amazon_public", "url": "https://evil.test/hz/wishlist/ls/A"},
        )
        assert response.status_code == 400
        assert "not an Amazon host" in response.json()["detail"]


class TestSourcing:
    def test_search_by_free_text(self, client: TestClient) -> None:
        response = client.post(
            "/api/sourcing/search",
            json={
                "queries": ["Lululemon Align leggings, size 6, black, under $60"],
                "connectors": ["mock"],
                "limit": 5,
            },
        )
        assert response.status_code == 200
        results = response.json()["items"][0]["results"]
        assert results
        assert "lululemon" in results[0]["listing"]["title"].lower()

    def test_results_carry_their_reasoning(self, client: TestClient) -> None:
        response = client.post(
            "/api/sourcing/search",
            json={"queries": ["Dr Martens 1460 boots size 8 black"], "connectors": ["mock"]},
        )
        best = response.json()["items"][0]["results"][0]
        assert best["reasons"]
        assert best["landed_cost"]["amount_cents"] > 0

    def test_empty_request_is_rejected(self, client: TestClient) -> None:
        response = client.post("/api/sourcing/search", json={"queries": []})
        assert response.status_code == 422

    def test_unparseable_queries_are_rejected(self, client: TestClient) -> None:
        response = client.post("/api/sourcing/search", json={"queries": ["   "]})
        assert response.status_code == 400

    def test_end_to_end_wishlist_to_ranked_options(self, client: TestClient) -> None:
        """The product's core loop, exercised over HTTP in a single call."""
        response = client.post(
            "/api/sourcing/from-wishlist",
            json={
                "source": "manual",
                "text": (
                    "Lululemon Align leggings, size 6, black, under $60\n"
                    "Dr Martens 1460 boots size 8 black\n"
                ),
                "connectors": ["mock"],
                "limit": 3,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["imported"]["items"]
        assert len(body["sourcing"]["items"]) == 2
        assert all(entry["results"] for entry in body["sourcing"]["items"])


class TestMarketplaceFlow:
    def test_request_offer_and_accept(self, client: TestClient) -> None:
        created = client.post(
            "/api/requests",
            json={
                "buyer_id": "buyer-1",
                "query": "Lululemon Align leggings, size 6, black, under $60",
            },
        )
        assert created.status_code == 201
        request_id = created.json()["id"]

        offer = client.post(
            f"/api/requests/{request_id}/offers",
            json={
                "seller": {
                    "id": "reseller-1",
                    "display_name": "Sarah's Closet",
                    "platform": "rewear",
                    "rating": 4.9,
                    "sales_count": 400,
                },
                "title": "Lululemon Align Leggings Black Size 6",
                "price": {"amount_cents": 3000},
                "shipping": {"amount_cents": 400},
                "condition": "excellent",
            },
        )
        assert offer.status_code == 201
        offer_id = offer.json()["id"]

        detail = client.get(f"/api/requests/{request_id}").json()
        assert len(detail["offers"]) == 1

        accepted = client.post(f"/api/offers/{offer_id}/accept")
        assert accepted.status_code == 200
        assert accepted.json()["status"] == "accepted"

    def test_seller_bid_wins_the_ranked_results(self, client: TestClient) -> None:
        """A reseller undercutting the market surfaces above crawled listings."""
        query = "Lululemon Align leggings, size 6, black, under $60"
        created = client.post("/api/requests", json={"buyer_id": "buyer-1", "query": query})
        request_id = created.json()["id"]
        item = created.json()["item"]

        client.post(
            f"/api/requests/{request_id}/offers",
            json={
                "seller": {
                    "id": "reseller-1",
                    "display_name": "Sarah's Closet",
                    "platform": "rewear",
                    "rating": 4.9,
                    "sales_count": 400,
                },
                "title": "Lululemon Align Leggings Black Size 6",
                "price": {"amount_cents": 3000},
                "shipping": {"amount_cents": 400},
                "condition": "excellent",
            },
        )

        sourced = client.post(
            "/api/sourcing/search",
            json={"items": [item], "connectors": ["mock", "seller_offers"], "limit": 5},
        )
        best = sourced.json()["items"][0]["results"][0]
        assert best["listing"]["connector"] == "seller_offers"

    def test_offer_on_unknown_request_is_404(self, client: TestClient) -> None:
        response = client.post(
            "/api/requests/ghost/offers",
            json={
                "seller": {"id": "s", "display_name": "S", "platform": "rewear"},
                "title": "Anything",
                "price": {"amount_cents": 1000},
            },
        )
        assert response.status_code == 404

    def test_open_requests_are_listed(self, client: TestClient) -> None:
        client.post("/api/requests", json={"buyer_id": "buyer-1", "query": "Nike hoodie grey M"})
        assert len(client.get("/api/requests").json()) == 1

    def test_request_requires_item_or_query(self, client: TestClient) -> None:
        assert client.post("/api/requests", json={"buyer_id": "buyer-1"}).status_code == 422
