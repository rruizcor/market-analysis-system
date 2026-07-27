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
from src.services.offers import OfferRepository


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


class TestOfferRepositoryContract:
    """One suite, both implementations.

    Every case runs against the in-memory store and against SQLite. That is the
    point of the interface: swapping persistence must not change behavior, and
    the only way to know is to hold both to the same tests.
    """

    async def test_round_trips_a_request(
        self, repo: OfferRepository, request_obj: BuyerRequest
    ) -> None:
        await repo.add_request(request_obj)
        assert await repo.get_request(request_obj.id) == request_obj
        assert await repo.open_requests() == [request_obj]

    async def test_unknown_request_is_none(self, repo: OfferRepository) -> None:
        assert await repo.get_request("ghost") is None

    async def test_offers_require_a_known_request(
        self, repo: OfferRepository, seller: SellerRef
    ) -> None:
        with pytest.raises(KeyError, match="unknown request"):
            await repo.add_offer(make_offer("ghost-request", seller))

    async def test_lists_offers_for_a_request(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        assert await repo.offers_for_request(request_obj.id) == [offer]

    async def test_declined_offers_drop_out_of_live(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        await repo.set_offer_status(offer.id, OfferStatus.DECLINED)
        assert await repo.live_offers() == []

    async def test_accepting_an_offer_persists_the_status(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        updated = await repo.set_offer_status(offer.id, OfferStatus.ACCEPTED)
        assert updated is not None
        assert updated.status == OfferStatus.ACCEPTED
        stored = await repo.offers_for_request(request_obj.id)
        assert stored[0].status == OfferStatus.ACCEPTED

    async def test_status_update_on_unknown_offer_returns_none(
        self, repo: OfferRepository
    ) -> None:
        assert await repo.set_offer_status("ghost", OfferStatus.ACCEPTED) is None

    async def test_expired_requests_leave_open_requests(
        self, repo: OfferRepository, request_obj: BuyerRequest
    ) -> None:
        await repo.add_request(
            request_obj.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(days=1)})
        )
        assert await repo.open_requests() == []

    async def test_fulfilled_requests_leave_open_requests(
        self, repo: OfferRepository, request_obj: BuyerRequest
    ) -> None:
        await repo.add_request(request_obj.model_copy(update={"fulfilled": True}))
        assert await repo.open_requests() == []

    async def test_live_offers_for_item_finds_matching_bids(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        found = await repo.live_offers_for_item(request_obj.item.id)
        assert [entry.id for entry in found] == [offer.id]

    async def test_live_offers_for_item_excludes_other_items(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        await repo.add_offer(make_offer(request_obj.id, seller))
        assert await repo.live_offers_for_item("some-other-item") == []

    async def test_live_offers_for_item_excludes_declined_bids(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        await repo.set_offer_status(offer.id, OfferStatus.DECLINED)
        assert await repo.live_offers_for_item(request_obj.item.id) == []

    async def test_expired_offers_are_not_live(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        await repo.add_offer(
            make_offer(
                request_obj.id, seller, expires_at=datetime.now(UTC) - timedelta(hours=1)
            )
        )
        assert await repo.live_offers() == []

    async def test_money_survives_the_round_trip_exactly(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        """Prices are stored as minor units, so nothing drifts through the DB."""
        await repo.add_request(request_obj)
        await repo.add_offer(
            make_offer(
                request_obj.id,
                seller,
                price=Money.from_dollars("19.99"),
                shipping=Money.from_dollars("7.97"),
            )
        )
        stored = (await repo.offers_for_request(request_obj.id))[0]
        assert stored.price == Money.from_dollars("19.99")
        assert stored.shipping == Money.from_dollars("7.97")
        assert stored.to_listing().landed_cost == Money.from_dollars("27.96")

    async def test_canonical_item_survives_the_round_trip(
        self, repo: OfferRepository, request_obj: BuyerRequest
    ) -> None:
        """The buyer's whole intent must come back intact, not just its id."""
        await repo.add_request(request_obj)
        stored = await repo.get_request(request_obj.id)
        assert stored is not None
        assert stored.item == request_obj.item

    async def test_get_offer_by_id(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        found = await repo.get_offer(offer.id)
        assert found is not None
        assert found.id == offer.id

    async def test_get_offer_finds_non_live_offers(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        """Withdrawn bids must still be fetchable, or ownership checks break."""
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        await repo.set_offer_status(offer.id, OfferStatus.WITHDRAWN)
        assert await repo.get_offer(offer.id) is not None

    async def test_get_unknown_offer_is_none(self, repo: OfferRepository) -> None:
        assert await repo.get_offer("ghost") is None

    async def test_offers_by_seller_includes_every_status(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        """A seller needs the outcome of a bid, not only whether it is live."""
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        await repo.set_offer_status(offer.id, OfferStatus.DECLINED)

        mine = await repo.offers_by_seller(seller.id)
        assert [entry.status for entry in mine] == [OfferStatus.DECLINED]

    async def test_offers_by_seller_excludes_other_sellers(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        await repo.add_offer(make_offer(request_obj.id, seller))
        rival = SellerRef(id="rival", display_name="Rival", platform="rewear")
        await repo.add_offer(make_offer(request_obj.id, rival))

        assert [entry.seller.id for entry in await repo.offers_by_seller("rival")] == ["rival"]

    async def test_offers_by_seller_is_empty_for_a_new_seller(
        self, repo: OfferRepository
    ) -> None:
        assert await repo.offers_by_seller("nobody") == []

    async def test_offer_counts_counts_live_bids(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        await repo.add_offer(make_offer(request_obj.id, seller))
        rival = SellerRef(id="rival", display_name="Rival", platform="rewear")
        await repo.add_offer(make_offer(request_obj.id, rival))

        counts = await repo.offer_counts([request_obj.id])
        assert counts == {request_obj.id: 2}

    async def test_offer_counts_excludes_withdrawn_bids(
        self, repo: OfferRepository, request_obj: BuyerRequest, seller: SellerRef
    ) -> None:
        await repo.add_request(request_obj)
        offer = await repo.add_offer(make_offer(request_obj.id, seller))
        await repo.set_offer_status(offer.id, OfferStatus.WITHDRAWN)
        assert await repo.offer_counts([request_obj.id]) == {request_obj.id: 0}

    async def test_offer_counts_reports_zero_for_unbid_requests(
        self, repo: OfferRepository, request_obj: BuyerRequest
    ) -> None:
        """A request with no bids must appear with 0, not be missing."""
        await repo.add_request(request_obj)
        assert await repo.offer_counts([request_obj.id]) == {request_obj.id: 0}

    async def test_offer_counts_handles_an_empty_list(self, repo: OfferRepository) -> None:
        assert await repo.offer_counts([]) == {}
