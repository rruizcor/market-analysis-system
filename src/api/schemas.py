"""Request and response bodies for the HTTP API."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, EmailStr, Field, model_validator

from src.models.common import Condition, Money
from src.models.ledger import LedgerEntry
from src.models.offers import BuyerRequest, SellerOffer
from src.models.results import SourcingResponse
from src.models.users import User, UserRole
from src.models.wishlist import CanonicalItem, WishlistImportResult, WishlistSourceType

# Long enough to matter, short enough not to annoy. Enforced at registration.
MIN_PASSWORD_LENGTH = 10


class WishlistImportRequest(BaseModel):
    """Import a wishlist from a public URL, pasted text, or CSV contents."""

    source: WishlistSourceType
    url: str | None = Field(default=None, description="Public Amazon wishlist URL")
    text: str | None = Field(default=None, description="Pasted lines or raw CSV contents")

    @model_validator(mode="after")
    def _require_matching_input(self) -> WishlistImportRequest:
        if self.source == WishlistSourceType.AMAZON_PUBLIC and not self.url:
            raise ValueError("url is required for amazon_public imports")
        if self.source != WishlistSourceType.AMAZON_PUBLIC and not self.text:
            raise ValueError("text is required for manual and csv imports")
        return self


class SourcingRequest(BaseModel):
    """Source already-canonical items, free-text queries, or both."""

    items: list[CanonicalItem] = Field(default_factory=list)
    queries: list[str] = Field(
        default_factory=list, description="Free-text wants, e.g. 'Lululemon Align leggings size 6'"
    )
    connectors: list[str] | None = Field(
        default=None, description="Override the configured connector set"
    )
    limit: int = Field(default=10, ge=1, le=50)

    @model_validator(mode="after")
    def _require_something_to_source(self) -> SourcingRequest:
        if not self.items and not self.queries:
            raise ValueError("provide at least one item or query")
        return self


class WishlistSourcingRequest(WishlistImportRequest):
    """Import a wishlist and immediately source it — the end-to-end path."""

    connectors: list[str] | None = None
    limit: int = Field(default=10, ge=1, le=50)


class WishlistSourcingResponse(BaseModel):
    imported: WishlistImportResult
    sourcing: SourcingResponse


class ConnectorInfo(BaseModel):
    name: str
    display_name: str
    requires_credentials: bool
    configured: bool


class RegisterRequest(BaseModel):
    """Create an account."""

    email: EmailStr
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)
    display_name: str = Field(min_length=1, max_length=128)
    roles: list[UserRole] = Field(default_factory=lambda: [UserRole.BUYER])


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: User


class BuyerRequestCreate(BaseModel):
    """Broadcast a want that resellers can bid against.

    The buyer is taken from the access token, never from the body — a
    client-supplied buyer id would let anyone post requests as anyone else.
    """

    item: CanonicalItem | None = None
    query: str | None = Field(default=None, description="Free text, parsed if item is omitted")

    @model_validator(mode="after")
    def _require_item_or_query(self) -> BuyerRequestCreate:
        if self.item is None and not self.query:
            raise ValueError("provide either item or query")
        return self


class SellerOfferCreate(BaseModel):
    """A reseller's bid on an open buyer request.

    The seller identity comes from the access token. Accepting a client-supplied
    ``SellerRef`` would let a bidder invent their own rating and sales history —
    both of which feed the ranking.
    """

    title: str = Field(min_length=1)
    price: Money
    shipping: Money = Field(default_factory=Money.zero)
    condition: Condition = Condition.GOOD
    brand: str | None = None
    size: str | None = None
    color: str | None = None
    url: str | None = None
    image_url: str | None = None
    message: str | None = None


class RequestView(BaseModel):
    """A buyer request as anyone other than its author sees it.

    The buyer's id is deliberately absent. A seller browsing the feed has no
    need for it, and including it would let them correlate separate requests
    back to one shopper.
    """

    id: str
    item: CanonicalItem
    created_at: datetime
    expires_at: datetime
    fulfilled: bool
    is_mine: bool = Field(
        default=False,
        description="Whether the caller posted this request. Lets a dual-role user "
        "be shown their own requests without being offered a bid they cannot place.",
    )
    offer_count: int = Field(default=0, description="Live bids already placed")
    my_offer: SellerOffer | None = Field(
        default=None, description="The caller's own bid on this request, if any"
    )

    @classmethod
    def of(
        cls,
        request: BuyerRequest,
        *,
        offer_count: int = 0,
        my_offer: SellerOffer | None = None,
        is_mine: bool = False,
    ) -> RequestView:
        return cls(
            id=request.id,
            item=request.item,
            created_at=request.created_at,
            expires_at=request.expires_at,
            fulfilled=request.fulfilled,
            is_mine=is_mine,
            offer_count=offer_count,
            my_offer=my_offer,
        )


class BuyerRequestWithOffers(BaseModel):
    request: RequestView
    offers: list[SellerOffer]


class SellerBid(BaseModel):
    """One of the caller's own bids, with what it was bid against."""

    offer: SellerOffer
    request: RequestView


class CheckoutRequest(BaseModel):
    """Buy an accepted bid."""

    offer_id: str = Field(min_length=1)


class ShipRequest(BaseModel):
    tracking: str | None = Field(default=None, max_length=128)


class DisputeRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=1000)


class LedgerView(BaseModel):
    """An order's audit trail plus the balance each account nets to."""

    order_id: str
    entries: list[LedgerEntry]
    balances: dict[str, int] = Field(
        description="Net cents per account, derived by replaying entries"
    )
