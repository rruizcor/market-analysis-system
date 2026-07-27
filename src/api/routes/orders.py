"""Checkout, escrow, and settlement.

Who may do what follows the domain, not the role:

- the **buyer** checks out, confirms delivery, and opens a dispute
- the **seller** marks an order shipped
- either party reads the order and its ledger; nobody else can, and an order
  belonging to someone else returns 404 rather than 403
- refunds resolve a dispute and are an operator action, not a party's — a buyer
  who could refund themselves after delivery would be able to take the goods
  for free
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from src.api.deps import get_escrow_service, get_offer_repository, get_order_repository
from src.api.schemas import (
    CheckoutRequest,
    DisputeRequest,
    LedgerView,
    ShipRequest,
)
from src.auth.dependencies import BuyerUser, CurrentUser, SellerUser
from src.models.ledger import LedgerAccount, balance_of
from src.models.offers import OfferStatus
from src.models.orders import Order, OrderTransitionError
from src.models.users import User
from src.payments.base import PaymentDeclinedError, PaymentError

router = APIRouter(prefix="/api/orders", tags=["orders"])

_NOT_FOUND = HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="order not found")


async def _order_for(order_id: str, user: User) -> Order:
    """Load an order the caller is a party to, or 404."""
    order = await get_order_repository().get_order(order_id)
    if order is None or not order.is_party(user.id):
        raise _NOT_FOUND
    return order


@router.post("", response_model=Order, status_code=status.HTTP_201_CREATED)
async def checkout(payload: CheckoutRequest, buyer: BuyerUser) -> Order:
    """Buy an accepted bid: create the order and capture the funds into escrow."""
    offers = get_offer_repository()
    offer = await offers.get_offer(payload.offer_id)
    if offer is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="offer not found")

    request = await offers.get_request(offer.request_id)
    if request is None or request.buyer_id != buyer.id:
        # Not this buyer's request: do not confirm the offer exists.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="offer not found")

    if offer.status != OfferStatus.ACCEPTED:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="accept the bid before checking out",
        )

    orders = get_order_repository()
    existing = await orders.order_for_offer(offer.id)
    if existing is not None:
        # Checkout is idempotent at the offer level: a double-submitted form
        # must not charge twice or create a second order.
        return existing

    service = get_escrow_service()
    order = await service.create_order(
        offer_id=offer.id,
        request_id=offer.request_id,
        buyer_id=buyer.id,
        seller_id=offer.seller.id,
        item_price=offer.price,
        shipping=offer.shipping,
    )

    try:
        return await service.capture(order.id)
    except PaymentDeclinedError as exc:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED, detail=str(exc)
        ) from exc
    except PaymentError as exc:
        # 503 for a retryable provider failure, so the client knows to try again.
        raise HTTPException(
            status_code=(
                status.HTTP_503_SERVICE_UNAVAILABLE
                if exc.retryable
                else status.HTTP_402_PAYMENT_REQUIRED
            ),
            detail=str(exc),
        ) from exc


@router.get("", response_model=list[Order])
async def my_orders(user: CurrentUser) -> list[Order]:
    """Every order the caller is a party to, as buyer or seller."""
    return await get_order_repository().orders_for_user(user.id)


@router.get("/{order_id}", response_model=Order)
async def get_order(order_id: str, user: CurrentUser) -> Order:
    return await _order_for(order_id, user)


@router.post("/{order_id}/ship", response_model=Order)
async def ship(order_id: str, payload: ShipRequest, seller: SellerUser) -> Order:
    """The seller sent it. Starts the clock on automatic settlement."""
    order = await _order_for(order_id, seller)
    if order.seller_id != seller.id:
        raise _NOT_FOUND
    try:
        return await get_escrow_service().mark_shipped(order_id, payload.tracking)
    except OrderTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{order_id}/confirm", response_model=Order)
async def confirm(order_id: str, buyer: BuyerUser) -> Order:
    """The buyer confirms it arrived as described, and the seller is paid."""
    order = await _order_for(order_id, buyer)
    if order.buyer_id != buyer.id:
        raise _NOT_FOUND

    service = get_escrow_service()
    try:
        delivered = await service.confirm_delivery(order_id)
        return await service.release(delivered.id)
    except OrderTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.post("/{order_id}/dispute", response_model=Order)
async def dispute(order_id: str, payload: DisputeRequest, buyer: BuyerUser) -> Order:
    """The buyer raises a claim, which freezes settlement."""
    order = await _order_for(order_id, buyer)
    if order.buyer_id != buyer.id:
        raise _NOT_FOUND
    try:
        return await get_escrow_service().open_dispute(order_id, payload.reason)
    except OrderTransitionError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.get("/{order_id}/ledger", response_model=LedgerView)
async def ledger(order_id: str, user: CurrentUser) -> LedgerView:
    """The audit trail: every entry, and the balance each account nets to.

    Both parties can read it. Money that moved between two people should be
    inspectable by both of them.
    """
    order = await _order_for(order_id, user)
    entries = await get_order_repository().ledger_for_order(order.id)
    return LedgerView(
        order_id=order.id,
        entries=entries,
        balances={
            account.value: balance_of(account, entries) for account in LedgerAccount
        },
    )
