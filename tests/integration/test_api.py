"""HTTP surface tests against the real application."""
from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from src.api.deps import reset_dependencies
from src.main import app


def register(
    client: TestClient,
    *,
    email: str,
    roles: list[str] | None = None,
    display_name: str = "Test User",
) -> dict[str, object]:
    """Register a user and return their auth header plus their record."""
    response = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "a good long password",
            "display_name": display_name,
            "roles": roles or ["buyer"],
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    return {
        "headers": {"Authorization": f"Bearer {body['access_token']}"},
        "user": body["user"],
    }


def auth(client: TestClient, **kwargs: object) -> dict[str, str]:
    """Just the Authorization header for a freshly registered user."""
    return register(client, **kwargs)["headers"]  # type: ignore[arg-type,return-value]


@pytest.fixture
def client() -> Iterator[TestClient]:
    reset_dependencies()
    with TestClient(app) as test_client:
        yield test_client
    reset_dependencies()


@pytest.fixture
def buyer_headers(client: TestClient) -> dict[str, str]:
    return auth(client, email="buyer@example.com", roles=["buyer"])


@pytest.fixture
def seller_headers(client: TestClient) -> dict[str, str]:
    return auth(client, email="seller@example.com", roles=["seller"])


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
    def test_manual_import(self, client: TestClient, buyer_headers: dict[str, str]) -> None:
        response = client.post(
            "/api/wishlist/import",
            headers=buyer_headers,
            json={
                "source": "manual",
                "text": "Lululemon Align leggings, size 6, black, under $60",
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["items"][0]["brand"] == "lululemon"
        assert body["items"][0]["size"] == "6"

    def test_csv_import(self, client: TestClient, buyer_headers: dict[str, str]) -> None:
        response = client.post(
            "/api/wishlist/import",
            headers=buyer_headers,
            json={"source": "csv", "text": "title,price\nNike hoodie grey size M,45.00\n"},
        )
        assert response.status_code == 200
        assert response.json()["items"][0]["reference_price"]["amount_cents"] == 4500

    def test_amazon_import_without_url_is_rejected(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        response = client.post(
            "/api/wishlist/import", headers=buyer_headers, json={"source": "amazon_public"}
        )
        assert response.status_code == 422

    def test_non_amazon_url_is_rejected(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        response = client.post(
            "/api/wishlist/import",
            headers=buyer_headers,
            json={"source": "amazon_public", "url": "https://evil.test/hz/wishlist/ls/A"},
        )
        assert response.status_code == 400
        assert "not an Amazon host" in response.json()["detail"]


class TestSourcing:
    def test_search_by_free_text(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        response = client.post(
            "/api/sourcing/search",
            headers=buyer_headers,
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

    def test_results_carry_their_reasoning(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        response = client.post(
            "/api/sourcing/search",
            headers=buyer_headers,
            json={"queries": ["Dr Martens 1460 boots size 8 black"], "connectors": ["mock"]},
        )
        best = response.json()["items"][0]["results"][0]
        assert best["reasons"]
        assert best["landed_cost"]["amount_cents"] > 0

    def test_empty_request_is_rejected(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        response = client.post(
            "/api/sourcing/search", headers=buyer_headers, json={"queries": []}
        )
        assert response.status_code == 422

    def test_unparseable_queries_are_rejected(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        response = client.post(
            "/api/sourcing/search", headers=buyer_headers, json={"queries": ["   "]}
        )
        assert response.status_code == 400

    def test_end_to_end_wishlist_to_ranked_options(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        """The product's core loop, exercised over HTTP in a single call."""
        response = client.post(
            "/api/sourcing/from-wishlist",
            headers=buyer_headers,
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
    OFFER = {
        "title": "Lululemon Align Leggings Black Size 6",
        "price": {"amount_cents": 3000},
        "shipping": {"amount_cents": 400},
        "condition": "excellent",
    }
    QUERY = "Lululemon Align leggings, size 6, black, under $60"

    def _request(self, client: TestClient, headers: dict[str, str]) -> dict[str, object]:
        created = client.post("/api/requests", headers=headers, json={"query": self.QUERY})
        assert created.status_code == 201, created.text
        return created.json()

    def test_request_offer_and_accept(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        request_id = self._request(client, buyer_headers)["id"]

        offer = client.post(
            f"/api/requests/{request_id}/offers", headers=seller_headers, json=self.OFFER
        )
        assert offer.status_code == 201, offer.text
        offer_id = offer.json()["id"]

        detail = client.get(f"/api/requests/{request_id}", headers=buyer_headers).json()
        assert len(detail["offers"]) == 1

        accepted = client.post(f"/api/offers/{offer_id}/accept", headers=buyer_headers)
        assert accepted.status_code == 200
        assert accepted.json()["status"] == "accepted"

    def test_the_buyer_is_taken_from_the_token(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        """Identity comes from the token, so a request cannot be posted as someone else."""
        registered = register(client, email="owner@example.com", roles=["buyer"])
        created = client.post(
            "/api/requests",
            headers=registered["headers"],  # type: ignore[arg-type]
            json={"query": self.QUERY, "buyer_id": "somebody-else"},
        )
        assert created.status_code == 201
        assert created.json()["buyer_id"] == registered["user"]["id"]  # type: ignore[index]

    def test_the_seller_is_taken_from_the_token(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        """A bidder cannot invent their own rating — trust feeds the ranking."""
        request_id = self._request(client, buyer_headers)["id"]
        offer = client.post(
            f"/api/requests/{request_id}/offers",
            headers=seller_headers,
            json={**self.OFFER, "seller": {"id": "fake", "display_name": "Fake",
                                           "platform": "rewear", "rating": 5.0,
                                           "sales_count": 99999}},
        )
        assert offer.status_code == 201
        seller = offer.json()["seller"]
        assert seller["id"] != "fake"
        assert seller["rating"] is None
        assert seller["sales_count"] is None

    def test_seller_bid_wins_the_ranked_results(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        """A reseller undercutting the market surfaces above crawled listings."""
        created = self._request(client, buyer_headers)
        client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        )

        sourced = client.post(
            "/api/sourcing/search",
            headers=buyer_headers,
            json={
                "items": [created["item"]],
                "connectors": ["mock", "seller_offers"],
                "limit": 5,
            },
        )
        best = sourced.json()["items"][0]["results"][0]
        assert best["listing"]["connector"] == "seller_offers"

    def test_offer_on_unknown_request_is_404(
        self, client: TestClient, seller_headers: dict[str, str]
    ) -> None:
        response = client.post(
            "/api/requests/ghost/offers", headers=seller_headers, json=self.OFFER
        )
        assert response.status_code == 404

    def test_request_requires_item_or_query(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        assert client.post("/api/requests", headers=buyer_headers, json={}).status_code == 422

    def test_sellers_see_the_open_request_feed(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        self._request(client, buyer_headers)
        assert len(client.get("/api/requests", headers=seller_headers).json()) == 1

    def test_buyers_only_see_their_own_requests(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        self._request(client, buyer_headers)
        other = auth(client, email="other@example.com", roles=["buyer"])
        assert client.get("/api/requests", headers=other).json() == []


class TestAuthentication:
    def test_register_returns_a_usable_token(self, client: TestClient) -> None:
        headers = auth(client, email="new@example.com")
        me = client.get("/api/auth/me", headers=headers)
        assert me.status_code == 200
        assert me.json()["email"] == "new@example.com"

    def test_login_returns_a_token(self, client: TestClient) -> None:
        auth(client, email="login@example.com")
        response = client.post(
            "/api/auth/login",
            json={"email": "login@example.com", "password": "a good long password"},
        )
        assert response.status_code == 200
        assert response.json()["token_type"] == "bearer"

    def test_login_with_a_wrong_password_fails(self, client: TestClient) -> None:
        auth(client, email="login2@example.com")
        response = client.post(
            "/api/auth/login",
            json={"email": "login2@example.com", "password": "not the password"},
        )
        assert response.status_code == 401

    def test_login_for_an_unknown_email_fails_identically(self, client: TestClient) -> None:
        """The error must not reveal whether an account exists."""
        response = client.post(
            "/api/auth/login",
            json={"email": "nobody@example.com", "password": "a good long password"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "incorrect email or password"

    def test_duplicate_registration_is_rejected(self, client: TestClient) -> None:
        auth(client, email="dupe@example.com")
        response = client.post(
            "/api/auth/register",
            json={
                "email": "dupe@example.com",
                "password": "a good long password",
                "display_name": "Dupe",
            },
        )
        assert response.status_code == 409

    def test_short_passwords_are_rejected(self, client: TestClient) -> None:
        response = client.post(
            "/api/auth/register",
            json={"email": "short@example.com", "password": "abc", "display_name": "S"},
        )
        assert response.status_code == 422

    def test_the_response_never_contains_a_password_hash(self, client: TestClient) -> None:
        response = client.post(
            "/api/auth/register",
            json={
                "email": "leak@example.com",
                "password": "a good long password",
                "display_name": "Leak",
            },
        )
        assert "password" not in response.text.lower().replace("access_token", "")

    def test_health_stays_public(self, client: TestClient) -> None:
        """Probes must not need credentials."""
        assert client.get("/health").status_code == 200
        assert client.get("/api/connectors").status_code == 200


class TestAuthorization:
    QUERY = "Lululemon Align leggings, size 6, black, under $60"
    OFFER = {
        "title": "Lululemon Align Leggings Black Size 6",
        "price": {"amount_cents": 3000},
        "shipping": {"amount_cents": 400},
        "condition": "excellent",
    }

    PROTECTED: tuple[tuple[str, str], ...] = (
        ("post", "/api/wishlist/import"),
        ("post", "/api/sourcing/search"),
        ("post", "/api/sourcing/from-wishlist"),
        ("post", "/api/requests"),
        ("get", "/api/requests"),
    )

    @pytest.mark.parametrize(("method", "path"), PROTECTED)
    def test_endpoints_require_authentication(
        self, client: TestClient, method: str, path: str
    ) -> None:
        # GET takes no body; only POST endpoints get one.
        kwargs = {"json": {}} if method == "post" else {}
        response = getattr(client, method)(path, **kwargs)
        assert response.status_code == 401, f"{method.upper()} {path} was not protected"

    def test_a_garbage_token_is_rejected(self, client: TestClient) -> None:
        response = client.get(
            "/api/auth/me", headers={"Authorization": "Bearer not-a-real-token"}
        )
        assert response.status_code == 401

    def test_a_buyer_cannot_bid(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        created = client.post(
            "/api/requests",
            headers=buyer_headers,
            json={"query": "Lululemon Align leggings size 6"},
        ).json()
        response = client.post(
            f"/api/requests/{created['id']}/offers",
            headers=buyer_headers,
            json={"title": "mine", "price": {"amount_cents": 100}},
        )
        assert response.status_code == 403

    def test_a_seller_cannot_post_a_request(
        self, client: TestClient, seller_headers: dict[str, str]
    ) -> None:
        response = client.post(
            "/api/requests", headers=seller_headers, json={"query": "Nike hoodie"}
        )
        assert response.status_code == 403

    def test_another_buyer_cannot_read_a_request(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        """404 rather than 403, so ids are not confirmed to people who cannot see them."""
        created = client.post(
            "/api/requests",
            headers=buyer_headers,
            json={"query": "Lululemon Align leggings size 6"},
        ).json()
        intruder = auth(client, email="intruder@example.com", roles=["buyer"])
        assert client.get(f"/api/requests/{created['id']}", headers=intruder).status_code == 404

    def test_a_buyer_cannot_accept_an_offer_on_someone_elses_request(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests",
            headers=buyer_headers,
            json={"query": "Lululemon Align leggings size 6"},
        ).json()
        offer = client.post(
            f"/api/requests/{created['id']}/offers",
            headers=seller_headers,
            json={"title": "Align Leggings", "price": {"amount_cents": 3000}},
        ).json()

        intruder = auth(client, email="thief@example.com", roles=["buyer"])
        assert client.post(f"/api/offers/{offer['id']}/accept", headers=intruder).status_code == 404

    def test_a_seller_only_sees_their_own_bids(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        """Competing sellers must not see each other's prices."""
        created = client.post(
            "/api/requests",
            headers=buyer_headers,
            json={"query": "Lululemon Align leggings size 6"},
        ).json()
        client.post(
            f"/api/requests/{created['id']}/offers",
            headers=seller_headers,
            json={"title": "First", "price": {"amount_cents": 3000}},
        )
        rival = auth(client, email="rival@example.com", roles=["seller"])
        client.post(
            f"/api/requests/{created['id']}/offers",
            headers=rival,
            json={"title": "Second", "price": {"amount_cents": 2500}},
        )

        seen = client.get(f"/api/requests/{created['id']}", headers=rival).json()["offers"]
        assert [offer["title"] for offer in seen] == ["Second"]

        owner_view = client.get(
            f"/api/requests/{created['id']}", headers=buyer_headers
        ).json()["offers"]
        assert len(owner_view) == 2

    def test_a_seller_can_withdraw_their_own_bid(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests",
            headers=buyer_headers,
            json={"query": "Lululemon Align leggings size 6"},
        ).json()
        offer = client.post(
            f"/api/requests/{created['id']}/offers",
            headers=seller_headers,
            json={"title": "Align Leggings", "price": {"amount_cents": 3000}},
        ).json()

        withdrawn = client.post(f"/api/offers/{offer['id']}/withdraw", headers=seller_headers)
        assert withdrawn.status_code == 200
        assert withdrawn.json()["status"] == "withdrawn"

    def test_a_seller_cannot_withdraw_someone_elses_bid(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests",
            headers=buyer_headers,
            json={"query": "Lululemon Align leggings size 6"},
        ).json()
        offer = client.post(
            f"/api/requests/{created['id']}/offers",
            headers=seller_headers,
            json={"title": "Align Leggings", "price": {"amount_cents": 3000}},
        ).json()

        rival = auth(client, email="rival2@example.com", roles=["seller"])
        assert client.post(
            f"/api/offers/{offer['id']}/withdraw", headers=rival
        ).status_code == 404

    def test_the_buyers_identity_is_never_served_to_a_seller(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        """A seller browsing the feed must not be able to correlate requests to a shopper."""
        client.post(
            "/api/requests",
            headers=buyer_headers,
            json={"query": "Lululemon Align leggings size 6"},
        )
        feed = client.get("/api/requests", headers=seller_headers)
        assert feed.status_code == 200
        assert "buyer_id" not in feed.text

        request_id = feed.json()[0]["id"]
        detail = client.get(f"/api/requests/{request_id}", headers=seller_headers)
        assert "buyer_id" not in detail.text

    def test_a_seller_cannot_bid_twice_on_one_request(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        """Otherwise a seller could stack bids and crowd out rivals."""
        created = client.post(
            "/api/requests", headers=buyer_headers, json={"query": self.QUERY}
        ).json()
        first = client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        )
        assert first.status_code == 201

        second = client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        )
        assert second.status_code == 409
        assert "withdraw it first" in second.json()["detail"]

    def test_withdrawing_frees_the_seller_to_rebid(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests", headers=buyer_headers, json={"query": self.QUERY}
        ).json()
        offer = client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        ).json()
        client.post(f"/api/offers/{offer['id']}/withdraw", headers=seller_headers)

        again = client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        )
        assert again.status_code == 201

    def test_a_dual_role_user_cannot_bid_on_their_own_request(
        self, client: TestClient
    ) -> None:
        """Buying and selling is one person here, so self-dealing needs blocking."""
        both = auth(client, email="both@example.com", roles=["buyer", "seller"])
        created = client.post("/api/requests", headers=both, json={"query": self.QUERY}).json()
        response = client.post(
            f"/api/requests/{created['id']}/offers", headers=both, json=self.OFFER
        )
        assert response.status_code == 409
        assert "your own request" in response.json()["detail"]

    def test_the_feed_shows_how_much_competition_a_request_has(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests", headers=buyer_headers, json={"query": self.QUERY}
        ).json()
        client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        )
        rival = auth(client, email="rival3@example.com", roles=["seller"])
        client.post(
            f"/api/requests/{created['id']}/offers",
            headers=rival,
            json={**self.OFFER, "price": {"amount_cents": 2800}},
        )

        feed = client.get("/api/requests", headers=rival).json()
        assert feed[0]["offer_count"] == 2

    def test_the_feed_marks_the_sellers_own_bid(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests", headers=buyer_headers, json={"query": self.QUERY}
        ).json()
        feed_before = client.get("/api/requests", headers=seller_headers).json()
        assert feed_before[0]["my_offer"] is None

        client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        )
        feed_after = client.get("/api/requests", headers=seller_headers).json()
        assert feed_after[0]["my_offer"]["price"]["amount_cents"] == 3000

    def test_my_offers_lists_the_sellers_bids(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests", headers=buyer_headers, json={"query": self.QUERY}
        ).json()
        client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        )

        mine = client.get("/api/offers/mine", headers=seller_headers)
        assert mine.status_code == 200
        body = mine.json()
        assert len(body) == 1
        assert body[0]["offer"]["title"] == self.OFFER["title"]
        assert body[0]["request"]["item"]["brand"] == "lululemon"

    def test_my_offers_shows_the_outcome_of_a_bid(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests", headers=buyer_headers, json={"query": self.QUERY}
        ).json()
        offer = client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        ).json()
        client.post(f"/api/offers/{offer['id']}/accept", headers=buyer_headers)

        mine = client.get("/api/offers/mine", headers=seller_headers).json()
        assert mine[0]["offer"]["status"] == "accepted"

    def test_my_offers_excludes_other_sellers_bids(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests", headers=buyer_headers, json={"query": self.QUERY}
        ).json()
        client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        )
        rival = auth(client, email="rival4@example.com", roles=["seller"])
        assert client.get("/api/offers/mine", headers=rival).json() == []

    def test_my_offers_requires_the_seller_role(
        self, client: TestClient, buyer_headers: dict[str, str]
    ) -> None:
        assert client.get("/api/offers/mine", headers=buyer_headers).status_code == 403

    def test_a_withdrawn_bid_leaves_the_buyers_results(
        self,
        client: TestClient,
        buyer_headers: dict[str, str],
        seller_headers: dict[str, str],
    ) -> None:
        created = client.post(
            "/api/requests",
            headers=buyer_headers,
            json={"query": "Lululemon Align leggings, size 6, black, under $60"},
        ).json()
        offer = client.post(
            f"/api/requests/{created['id']}/offers",
            headers=seller_headers,
            json={"title": "Lululemon Align Leggings Black Size 6",
                  "price": {"amount_cents": 3000}},
        ).json()
        client.post(f"/api/offers/{offer['id']}/withdraw", headers=seller_headers)

        sourced = client.post(
            "/api/sourcing/search",
            headers=buyer_headers,
            json={"items": [created["item"]], "connectors": ["seller_offers"]},
        )
        assert sourced.json()["items"][0]["results"] == []

    def test_a_dual_role_users_own_request_is_flagged(self, client: TestClient) -> None:
        """The UI needs to hide it, and buyer ids are never sent to sellers."""
        both = auth(client, email="both2@example.com", roles=["buyer", "seller"])
        client.post("/api/requests", headers=both, json={"query": self.QUERY})

        feed = client.get("/api/requests", headers=both).json()
        assert feed[0]["is_mine"] is True

    def test_another_sellers_request_is_not_flagged_as_mine(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        client.post("/api/requests", headers=buyer_headers, json={"query": self.QUERY})
        feed = client.get("/api/requests", headers=seller_headers).json()
        assert feed[0]["is_mine"] is False


class TestOrders:
    """Checkout, escrow, and settlement over HTTP."""

    QUERY = "Lululemon Align leggings, size 6, black, under $60"
    OFFER = {
        "title": "Lululemon Align Leggings Black Size 6",
        "price": {"amount_cents": 3000},
        "shipping": {"amount_cents": 400},
        "condition": "excellent",
    }

    def _accepted_offer(
        self, client: TestClient, buyer: dict[str, str], seller: dict[str, str]
    ) -> str:
        """Drive a request through to an accepted bid and return its offer id."""
        created = client.post("/api/requests", headers=buyer, json={"query": self.QUERY}).json()
        offer = client.post(
            f"/api/requests/{created['id']}/offers", headers=seller, json=self.OFFER
        ).json()
        accepted = client.post(f"/api/offers/{offer['id']}/accept", headers=buyer)
        assert accepted.status_code == 200, accepted.text
        return str(offer["id"])

    def test_checkout_captures_into_escrow(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        response = client.post("/api/orders", headers=buyer_headers, json={"offer_id": offer_id})

        assert response.status_code == 201, response.text
        order = response.json()
        assert order["status"] == "held"
        assert order["total"]["amount_cents"] == 3400
        # 8.5% of $34.00 = $2.89, and the split must reconstruct the total.
        assert order["platform_fee"]["amount_cents"] == 289
        assert order["seller_payout"]["amount_cents"] == 3111

    def test_checkout_is_idempotent_per_offer(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        """A double-submitted checkout must not charge twice."""
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        first = client.post("/api/orders", headers=buyer_headers, json={"offer_id": offer_id})
        second = client.post("/api/orders", headers=buyer_headers, json={"offer_id": offer_id})

        assert first.json()["id"] == second.json()["id"]

    def test_an_unaccepted_bid_cannot_be_bought(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        created = client.post(
            "/api/requests", headers=buyer_headers, json={"query": self.QUERY}
        ).json()
        offer = client.post(
            f"/api/requests/{created['id']}/offers", headers=seller_headers, json=self.OFFER
        ).json()

        response = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer["id"]}
        )
        assert response.status_code == 409
        assert "accept the bid" in response.json()["detail"]

    def test_a_stranger_cannot_buy_someone_elses_offer(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        intruder = auth(client, email="intruder-orders@example.com", roles=["buyer"])

        response = client.post("/api/orders", headers=intruder, json={"offer_id": offer_id})
        assert response.status_code == 404

    def test_the_full_settlement_flow(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        order = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer_id}
        ).json()

        shipped = client.post(
            f"/api/orders/{order['id']}/ship", headers=seller_headers, json={"tracking": "1Z9"}
        )
        assert shipped.status_code == 200
        assert shipped.json()["status"] == "shipped"

        confirmed = client.post(f"/api/orders/{order['id']}/confirm", headers=buyer_headers)
        assert confirmed.status_code == 200
        assert confirmed.json()["status"] == "released"

    def test_the_ledger_balances_after_settlement(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        """Escrow must net to zero, with the fee and payout accounted for."""
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        order = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer_id}
        ).json()
        client.post(f"/api/orders/{order['id']}/ship", headers=seller_headers, json={})
        client.post(f"/api/orders/{order['id']}/confirm", headers=buyer_headers)

        ledger = client.get(f"/api/orders/{order['id']}/ledger", headers=buyer_headers)
        assert ledger.status_code == 200
        balances = ledger.json()["balances"]
        assert balances["escrow"] == 0
        assert balances["buyer"] == -3400
        assert balances["platform"] + balances["seller"] == 3400

    def test_both_parties_can_read_the_ledger(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        order = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer_id}
        ).json()

        assert client.get(
            f"/api/orders/{order['id']}/ledger", headers=seller_headers
        ).status_code == 200

    def test_a_stranger_cannot_read_the_ledger(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        order = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer_id}
        ).json()
        intruder = auth(client, email="nosy@example.com", roles=["buyer"])

        assert client.get(
            f"/api/orders/{order['id']}/ledger", headers=intruder
        ).status_code == 404

    def test_only_the_seller_can_mark_shipped(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        order = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer_id}
        ).json()

        # The buyer lacks the seller role entirely.
        assert client.post(
            f"/api/orders/{order['id']}/ship", headers=buyer_headers, json={}
        ).status_code == 403

        rival = auth(client, email="rival-seller@example.com", roles=["seller"])
        assert client.post(
            f"/api/orders/{order['id']}/ship", headers=rival, json={}
        ).status_code == 404

    def test_only_the_buyer_can_confirm(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        """A seller confirming their own delivery would release escrow at will."""
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        order = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer_id}
        ).json()
        client.post(f"/api/orders/{order['id']}/ship", headers=seller_headers, json={})

        assert client.post(
            f"/api/orders/{order['id']}/confirm", headers=seller_headers
        ).status_code == 403

    def test_confirming_before_shipping_is_refused(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        order = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer_id}
        ).json()

        response = client.post(f"/api/orders/{order['id']}/confirm", headers=buyer_headers)
        assert response.status_code == 409

    def test_a_dispute_freezes_settlement(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        order = client.post(
            "/api/orders", headers=buyer_headers, json={"offer_id": offer_id}
        ).json()
        client.post(f"/api/orders/{order['id']}/ship", headers=seller_headers, json={})

        disputed = client.post(
            f"/api/orders/{order['id']}/dispute",
            headers=buyer_headers,
            json={"reason": "arrived with a hole"},
        )
        assert disputed.status_code == 200
        assert disputed.json()["status"] == "disputed"

        # Settlement is now blocked until the dispute resolves.
        assert client.post(
            f"/api/orders/{order['id']}/confirm", headers=buyer_headers
        ).status_code == 409

    def test_orders_are_listed_for_both_parties(
        self, client: TestClient, buyer_headers: dict[str, str], seller_headers: dict[str, str]
    ) -> None:
        offer_id = self._accepted_offer(client, buyer_headers, seller_headers)
        client.post("/api/orders", headers=buyer_headers, json={"offer_id": offer_id})

        assert len(client.get("/api/orders", headers=buyer_headers).json()) == 1
        assert len(client.get("/api/orders", headers=seller_headers).json()) == 1

    def test_orders_endpoints_require_authentication(self, client: TestClient) -> None:
        assert client.get("/api/orders").status_code == 401
        assert client.post("/api/orders", json={"offer_id": "x"}).status_code == 401
