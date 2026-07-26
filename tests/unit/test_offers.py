"""Seller-side models and the offer repository."""
from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.models.common import Condition, Money, SellerRef
from src.models.offers import (
    SELLER_OFFER_CONNECTOR,
    BuyerRequest,
    OfferStatus,
    SellerOffer,
)
from src.models.wishlist import CanonicalItem
from src.services.offers import InMemoryOfferRepository


@pytest.fixture
def seller() -> SellerRef:
    return SellerRef(
        id="reseller-1",
        display_name="Sarah's Closet",
        platform="rewear",
        rating=4.8,
        sales_count=342,
    )


@pytest.fixture
def request_obj(align_item: CanonicalItem) -> BuyerRequest:
    return BuyerRequest(buyer_id="buyer-1", item=align_item)


def make_offer(request_id: str, seller: SellerRef, **overrides: object) -> SellerOffer:
    defaults: dict[str, object] = {
        "request_id": request_id,
        "seller": seller,
        "title": "Lululemon Align Leggings Black Size 6",
        "price": Money.from_dollars(42),
        "shipping": Money.from_dollars(5),
        "condition": Condition.EXCELLENT,
    }
    defaults.update(overrides)
    return SellerOffer(**defaults)  # type: ignore[arg-type]


class TestBuyerRequest:
    def test_new_requests_are_open(self, request_obj: BuyerRequest) -> None:
        assert request_obj.is_open()

    def test_fulfilled_requests_are_closed(self, request_obj: BuyerRequest) -> None:
        assert not request_obj.model_copy(update={"fulfilled": True}).is_open()

    def test_expired_requests_are_closed(self, request_obj: BuyerRequest) -> None:
        expired = request_obj.model_copy(
            update={"expires_at": datetime.now(UTC) - timedelta(days=1)}
        )
        assert not expired.is_open()


class TestSellerOffer:
    def test_pending_offers_are_live(self, request_obj: BuyerRequest, seller: SellerRef) -> None:
        assert make_offer(request_obj.id, seller).is_live()

    @pytest.mark.parametrize(
        "status", [OfferStatus.DECLINED, OfferStatus.WITHDRAWN, OfferStatus.EXPIRED]
    )
    def test_non_pending_offers_are_not_live(
        self, request_obj: BuyerRequest, seller: SellerRef, status: OfferStatus
    ) -> None:
        assert not make_offer(request_obj.id, seller, status=status).is_live()

    def test_expired_offers_are_not_live(
        self, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        offer = make_offer(
            request_obj.id, seller, expires_at=datetime.now(UTC) - timedelta(hours=1)
        )
        assert not offer.is_live()

    def test_converts_to_a_listing(self, request_obj: BuyerRequest, seller: SellerRef) -> None:
        """The conversion is what lets human bids rank beside crawled inventory."""
        listing = make_offer(request_obj.id, seller).to_listing()
        assert listing.connector == SELLER_OFFER_CONNECTOR
        assert listing.landed_cost == Money.from_dollars(47)
        assert listing.seller == seller

    def test_listing_falls_back_to_an_internal_url(
        self, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        offer = make_offer(request_obj.id, seller)
        assert offer.to_listing().url == f"/offers/{offer.id}"


class TestInMemoryRepository:
    @pytest.fixture
    def repo(self) -> InMemoryOfferRepository:
        return InMemoryOfferRepository()

    def test_round_trips_a_request(
        self, repo: InMemoryOfferRepository, request_obj: BuyerRequest
    ) -> None:
        repo.add_request(request_obj)
        assert repo.get_request(request_obj.id) == request_obj
        assert repo.open_requests() == [request_obj]

    def test_offers_require_a_known_request(
        self, repo: InMemoryOfferRepository, seller: SellerRef
    ) -> None:
        with pytest.raises(KeyError, match="unknown request"):
            repo.add_offer(make_offer("ghost-request", seller))

    def test_lists_offers_for_a_request(
        self, repo: InMemoryOfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        repo.add_request(request_obj)
        offer = repo.add_offer(make_offer(request_obj.id, seller))
        assert repo.offers_for_request(request_obj.id) == [offer]

    def test_declined_offers_drop_out_of_live(
        self, repo: InMemoryOfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        repo.add_request(request_obj)
        offer = repo.add_offer(make_offer(request_obj.id, seller))
        repo.set_offer_status(offer.id, OfferStatus.DECLINED)
        assert repo.live_offers() == []

    def test_status_update_on_unknown_offer_returns_none(
        self, repo: InMemoryOfferRepository
    ) -> None:
        assert repo.set_offer_status("ghost", OfferStatus.ACCEPTED) is None

    def test_expired_requests_leave_open_requests(
        self, repo: InMemoryOfferRepository, request_obj: BuyerRequest
    ) -> None:
        repo.add_request(
            request_obj.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(days=1)})
        )
        assert repo.open_requests() == []
