"""Seller-side endpoints: buyer requests and the offers bid against them."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from src.api.deps import get_offer_repository
from src.api.schemas import BuyerRequestCreate, BuyerRequestWithOffers, SellerOfferCreate
from src.models.offers import BuyerRequest, OfferStatus, SellerOffer
from src.wishlist.text_parser import parse_item_text

router = APIRouter(prefix="/api", tags=["marketplace"])


@router.post("/requests", response_model=BuyerRequest, status_code=status.HTTP_201_CREATED)
async def create_request(payload: BuyerRequestCreate) -> BuyerRequest:
    """Broadcast a buyer's want so resellers can bid on it."""
    item = payload.item
    if item is None:
        item = parse_item_text(payload.query or "")
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="could not parse an item from query"
        )

    repository = get_offer_repository()
    return await repository.add_request(BuyerRequest(buyer_id=payload.buyer_id, item=item))


@router.get("/requests", response_model=list[BuyerRequest])
async def list_open_requests() -> list[BuyerRequest]:
    """Open requests a reseller can bid against."""
    return await get_offer_repository().open_requests()


@router.get("/requests/{request_id}", response_model=BuyerRequestWithOffers)
async def get_request(request_id: str) -> BuyerRequestWithOffers:
    repository = get_offer_repository()
    request = await repository.get_request(request_id)
    if request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="request not found")
    return BuyerRequestWithOffers(
        request=request, offers=await repository.offers_for_request(request_id)
    )


@router.post(
    "/requests/{request_id}/offers",
    response_model=SellerOffer,
    status_code=status.HTTP_201_CREATED,
)
async def create_offer(request_id: str, payload: SellerOfferCreate) -> SellerOffer:
    """Submit a reseller's bid.

    Accepted offers enter the buyer's ranked results through the
    ``seller_offers`` connector, competing directly with crawled listings.
    """
    repository = get_offer_repository()
    request = await repository.get_request(request_id)
    if request is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="request not found")
    if not request.is_open():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="request is closed to new offers"
        )

    offer = SellerOffer(request_id=request_id, **payload.model_dump())
    return await repository.add_offer(offer)


@router.post("/offers/{offer_id}/accept", response_model=SellerOffer)
async def accept_offer(offer_id: str) -> SellerOffer:
    repository = get_offer_repository()
    offer = await repository.set_offer_status(offer_id, OfferStatus.ACCEPTED)
    if offer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="offer not found")
    return offer


@router.post("/offers/{offer_id}/decline", response_model=SellerOffer)
async def decline_offer(offer_id: str) -> SellerOffer:
    repository = get_offer_repository()
    offer = await repository.set_offer_status(offer_id, OfferStatus.DECLINED)
    if offer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="offer not found")
    return offer
