"""Marketplace endpoints: buyer requests and the offers bid against them.

Authorization rules, which follow the domain rather than the roles:

- a **buyer** posts requests, and accepts or declines bids on their own requests
- a **seller** bids on open requests, and withdraws their own bids
- a buyer sees every offer on their request; a seller sees only their own
- a request belonging to someone else returns 404, not 403, so the API does not
  confirm that an id exists to people who cannot see it
- the buyer's identity never appears in a request served to anyone else
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from src.api.deps import get_offer_repository
from src.api.schemas import (
    BuyerRequestCreate,
    BuyerRequestWithOffers,
    RequestView,
    SellerBid,
    SellerOfferCreate,
)
from src.auth.dependencies import BuyerUser, CurrentUser, SellerUser
from src.models.common import SellerRef
from src.models.offers import BuyerRequest, OfferStatus, SellerOffer
from src.models.users import User, UserRole
from src.services.offers import OfferRepository
from src.wishlist.text_parser import parse_item_text

router = APIRouter(prefix="/api", tags=["marketplace"])

_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="request not found")
_OFFER_NOT_FOUND = HTTPException(
    status_code=status.HTTP_404_NOT_FOUND, detail="offer not found"
)


def _seller_ref(user: User) -> SellerRef:
    """Build a seller reference from the authenticated user.

    Rating and sales count are left unset: they are earned from completed
    sales, not self-declared. ``SellerRef.trust_score`` scores an unrated
    seller at a neutral 0.5, so a new seller is not buried.
    """
    return SellerRef(id=user.id, display_name=user.display_name, platform="rewear")


async def _views_for(
    repository: OfferRepository, requests: list[BuyerRequest], viewer: User
) -> list[RequestView]:
    """Decorate requests with bid counts and the viewer's own bid.

    Two queries regardless of how many requests come back — counting or
    looking up per request would be an N+1 on the busiest screen in the app.
    """
    if not requests:
        return []

    counts = await repository.offer_counts([request.id for request in requests])
    mine: dict[str, SellerOffer] = {}
    if viewer.has_role(UserRole.SELLER):
        for offer in await repository.offers_by_seller(viewer.id):
            if offer.is_live():
                mine[offer.request_id] = offer

    return [
        RequestView.of(
            request,
            offer_count=counts.get(request.id, 0),
            my_offer=mine.get(request.id),
            is_mine=request.buyer_id == viewer.id,
        )
        for request in requests
    ]


@router.post("/requests", response_model=BuyerRequest, status_code=status.HTTP_201_CREATED)
async def create_request(payload: BuyerRequestCreate, buyer: BuyerUser) -> BuyerRequest:
    """Broadcast a buyer's want so resellers can bid on it."""
    item = payload.item
    if item is None:
        item = parse_item_text(payload.query or "")
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="could not parse an item from query"
        )

    return await get_offer_repository().add_request(
        BuyerRequest(buyer_id=buyer.id, item=item)
    )


@router.get("/requests", response_model=list[RequestView])
async def list_requests(user: CurrentUser) -> list[RequestView]:
    """Sellers get the open-request feed; buyers get their own requests."""
    repository = get_offer_repository()
    requests = await repository.open_requests()
    if not user.has_role(UserRole.SELLER):
        requests = [request for request in requests if request.buyer_id == user.id]
    return await _views_for(repository, requests, user)


@router.get("/requests/{request_id}", response_model=BuyerRequestWithOffers)
async def get_request(request_id: str, user: CurrentUser) -> BuyerRequestWithOffers:
    """A buyer sees every bid on their request; a seller sees only their own."""
    repository = get_offer_repository()
    request = await repository.get_request(request_id)
    if request is None:
        raise _NOT_FOUND

    offers = await repository.offers_for_request(request_id)
    if request.buyer_id == user.id:
        visible = offers
    elif user.has_role(UserRole.SELLER):
        visible = [offer for offer in offers if offer.seller.id == user.id]
    else:
        # Another buyer has no business knowing this request exists.
        raise _NOT_FOUND

    views = await _views_for(repository, [request], user)
    return BuyerRequestWithOffers(request=views[0], offers=visible)


@router.post(
    "/requests/{request_id}/offers",
    response_model=SellerOffer,
    status_code=status.HTTP_201_CREATED,
)
async def create_offer(
    request_id: str, payload: SellerOfferCreate, seller: SellerUser
) -> SellerOffer:
    """Submit a reseller's bid.

    Bids enter the buyer's ranked results through the ``seller_offers``
    connector, competing directly with crawled listings.
    """
    repository = get_offer_repository()
    request = await repository.get_request(request_id)
    if request is None:
        raise _NOT_FOUND
    if not request.is_open():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="request is closed to new offers"
        )
    if request.buyer_id == seller.id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="you cannot bid on your own request"
        )

    existing = [
        offer
        for offer in await repository.offers_by_seller(seller.id)
        if offer.request_id == request_id and offer.is_live()
    ]
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="you already have a live bid on this request — withdraw it first",
        )

    offer = SellerOffer(
        request_id=request_id, seller=_seller_ref(seller), **payload.model_dump()
    )
    return await repository.add_offer(offer)


@router.get("/offers/mine", response_model=list[SellerBid])
async def my_offers(seller: SellerUser) -> list[SellerBid]:
    """Every bid the caller has placed, with what it was bid against.

    Includes accepted, declined, and withdrawn bids — a seller needs the
    outcome, not only what is still live.
    """
    repository = get_offer_repository()
    offers = await repository.offers_by_seller(seller.id)

    bids: list[SellerBid] = []
    for offer in offers:
        request = await repository.get_request(offer.request_id)
        if request is None:
            continue
        bids.append(
            SellerBid(
                offer=offer,
                request=RequestView.of(
                    request, my_offer=offer, is_mine=request.buyer_id == seller.id
                ),
            )
        )
    bids.sort(key=lambda bid: bid.offer.created_at, reverse=True)
    return bids


async def _set_status_as_buyer(offer_id: str, buyer: User, new: OfferStatus) -> SellerOffer:
    """Accept or decline: only the buyer who owns the underlying request may."""
    repository = get_offer_repository()
    offer = await repository.get_offer(offer_id)
    if offer is None:
        raise _OFFER_NOT_FOUND

    request = await repository.get_request(offer.request_id)
    if request is None or request.buyer_id != buyer.id:
        raise _OFFER_NOT_FOUND

    updated = await repository.set_offer_status(offer_id, new)
    if updated is None:
        raise _OFFER_NOT_FOUND
    return updated


@router.post("/offers/{offer_id}/accept", response_model=SellerOffer)
async def accept_offer(offer_id: str, buyer: BuyerUser) -> SellerOffer:
    """Accept a bid. Only the buyer who posted the request can."""
    return await _set_status_as_buyer(offer_id, buyer, OfferStatus.ACCEPTED)


@router.post("/offers/{offer_id}/decline", response_model=SellerOffer)
async def decline_offer(offer_id: str, buyer: BuyerUser) -> SellerOffer:
    """Decline a bid. Only the buyer who posted the request can."""
    return await _set_status_as_buyer(offer_id, buyer, OfferStatus.DECLINED)


@router.post("/offers/{offer_id}/withdraw", response_model=SellerOffer)
async def withdraw_offer(offer_id: str, seller: SellerUser) -> SellerOffer:
    """Withdraw a bid. Only the seller who made it can."""
    repository = get_offer_repository()
    offer = await repository.get_offer(offer_id)
    if offer is None or offer.seller.id != seller.id:
        raise _OFFER_NOT_FOUND

    updated = await repository.set_offer_status(offer_id, OfferStatus.WITHDRAWN)
    if updated is None:
        raise _OFFER_NOT_FOUND
    return updated
