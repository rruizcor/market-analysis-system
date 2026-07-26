"""Seller-side endpoints: buyer requests and the offers bid against them.

Authorization rules, which follow the domain rather than the roles:

- a **buyer** posts requests, and accepts or declines bids on their own requests
- a **seller** bids on open requests, and withdraws their own bids
- a buyer sees every offer on their request; a seller sees only their own
- a request belonging to someone else returns 404, not 403, so the API does not
  confirm that an id exists to people who cannot see it
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from src.api.deps import get_offer_repository
from src.api.schemas import BuyerRequestCreate, BuyerRequestWithOffers, SellerOfferCreate
from src.auth.dependencies import BuyerUser, CurrentUser, SellerUser
from src.models.common import SellerRef
from src.models.offers import BuyerRequest, OfferStatus, SellerOffer
from src.models.users import User, UserRole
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
    seller at a neutral 0.5 rather than zero, so a new seller is not buried.
    """
    return SellerRef(id=user.id, display_name=user.display_name, platform="rewear")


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


@router.get("/requests", response_model=list[BuyerRequest])
async def list_requests(user: CurrentUser) -> list[BuyerRequest]:
    """Sellers get the open-request feed; buyers get their own requests."""
    requests = await get_offer_repository().open_requests()
    if user.has_role(UserRole.SELLER):
        return requests
    return [request for request in requests if request.buyer_id == user.id]


@router.get("/requests/{request_id}", response_model=BuyerRequestWithOffers)
async def get_request(request_id: str, user: CurrentUser) -> BuyerRequestWithOffers:
    """A buyer sees every bid on their request; a seller sees only their own."""
    repository = get_offer_repository()
    request = await repository.get_request(request_id)
    if request is None:
        raise _NOT_FOUND

    offers = await repository.offers_for_request(request_id)
    if request.buyer_id == user.id:
        return BuyerRequestWithOffers(request=request, offers=offers)

    if user.has_role(UserRole.SELLER):
        return BuyerRequestWithOffers(
            request=request,
            offers=[offer for offer in offers if offer.seller.id == user.id],
        )

    # Another buyer has no business knowing this request exists.
    raise _NOT_FOUND


@router.post(
    "/requests/{request_id}/offers",
    response_model=SellerOffer,
    status_code=status.HTTP_201_CREATED,
)
async def create_offer(
    request_id: str, payload: SellerOfferCreate, seller: SellerUser
) -> SellerOffer:
    """Submit a reseller's bid.

    Accepted offers enter the buyer's ranked results through the
    ``seller_offers`` connector, competing directly with crawled listings.
    """
    repository = get_offer_repository()
    request = await repository.get_request(request_id)
    if request is None:
        raise _NOT_FOUND
    if not request.is_open():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="request is closed to new offers"
        )

    offer = SellerOffer(
        request_id=request_id, seller=_seller_ref(seller), **payload.model_dump()
    )
    return await repository.add_offer(offer)


async def _resolve_offer(offer_id: str, request_id_hint: str | None = None) -> SellerOffer:
    """Find an offer by id.

    The repository indexes offers by request, so this walks live offers. It is
    the one place that does; a dedicated ``get_offer`` belongs here once offer
    lookup shows up on a hot path.
    """
    repository = get_offer_repository()
    for offer in await repository.live_offers():
        if offer.id == offer_id:
            return offer
    raise _OFFER_NOT_FOUND


async def _set_status_as_buyer(offer_id: str, buyer: User, new: OfferStatus) -> SellerOffer:
    """Accept or decline: only the buyer who owns the underlying request may."""
    repository = get_offer_repository()
    offer = await _resolve_offer(offer_id)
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
    offer = await _resolve_offer(offer_id)
    if offer.seller.id != seller.id:
        raise _OFFER_NOT_FOUND

    updated = await repository.set_offer_status(offer_id, OfferStatus.WITHDRAWN)
    if updated is None:
        raise _OFFER_NOT_FOUND
    return updated
