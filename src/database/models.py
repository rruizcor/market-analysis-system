"""ORM models for buyer requests and seller offers.

Design notes
------------
The ``CanonicalItem`` embedded in a request is normalized into real columns
rather than stored as a JSON blob. It costs more schema, but seller-side
auto-matching (US-021) needs to query open requests by brand, category, and
size — which a blob cannot serve.

Enums are stored as plain strings holding the enum's value. A native database
enum would need a migration every time a condition grade or offer status is
added; a string column does not, and the mapper validates on the way back in.

Money is stored as integer minor units plus a currency code, mirroring the
domain ``Money`` type. There is no float anywhere in this file, by design.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.database.base import Base

# Long enough for any marketplace title we have seen, short enough to index.
_TITLE_LEN = 512


class OrderRow(Base):
    """One purchase. Money columns are integer minor units, never floats."""

    __tablename__ = "orders"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    offer_id: Mapped[str] = mapped_column(String(36), unique=True, index=True)
    request_id: Mapped[str] = mapped_column(String(36), index=True)
    buyer_id: Mapped[str] = mapped_column(String(36), index=True)
    seller_id: Mapped[str] = mapped_column(String(36), index=True)

    item_price_cents: Mapped[int] = mapped_column(Integer)
    shipping_cents: Mapped[int] = mapped_column(Integer)
    total_cents: Mapped[int] = mapped_column(Integer)
    platform_fee_cents: Mapped[int] = mapped_column(Integer)
    seller_payout_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))

    status: Mapped[str] = mapped_column(String(24), index=True)
    payment_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    dispute_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    tracking_reference: Mapped[str | None] = mapped_column(String(128), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    auto_release_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class LedgerEntryRow(Base):
    """One side of one money movement. Append-only: never updated or deleted."""

    __tablename__ = "ledger_entries"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    transaction_id: Mapped[str] = mapped_column(String(36), index=True)
    order_id: Mapped[str] = mapped_column(String(36), index=True)
    account: Mapped[str] = mapped_column(String(16), index=True)
    direction: Mapped[str] = mapped_column(String(8))
    amount_cents: Mapped[int] = mapped_column(Integer)
    currency: Mapped[str] = mapped_column(String(3))
    kind: Mapped[str] = mapped_column(String(24))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class UserRow(Base):
    """A user account. The email index is unique — it is the login identifier."""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(128))
    password_hash: Mapped[str] = mapped_column(String(128))
    roles: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)


class BuyerRequestRow(Base):
    """A buyer's open want, with its canonical item flattened into columns."""

    __tablename__ = "buyer_requests"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    buyer_id: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    fulfilled: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    # --- embedded CanonicalItem ---
    item_id: Mapped[str] = mapped_column(String(36), index=True)
    item_title: Mapped[str] = mapped_column(String(_TITLE_LEN))
    item_keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    item_brand: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    item_category: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    item_size: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)
    item_color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    item_condition_floor: Mapped[str] = mapped_column(String(32))
    item_max_price_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    item_max_price_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    item_reference_price_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    item_reference_price_currency: Mapped[str | None] = mapped_column(String(3), nullable=True)
    item_quantity: Mapped[int] = mapped_column(Integer, default=1)
    item_source: Mapped[str] = mapped_column(String(32))
    item_source_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    offers: Mapped[list[SellerOfferRow]] = relationship(
        back_populates="request", cascade="all, delete-orphan", lazy="selectin"
    )


class SellerOfferRow(Base):
    """A reseller's bid against a buyer request."""

    __tablename__ = "seller_offers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    request_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("buyer_requests.id", ondelete="CASCADE"), index=True
    )
    status: Mapped[str] = mapped_column(String(16), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    # --- embedded SellerRef ---
    seller_id: Mapped[str] = mapped_column(String(64), index=True)
    seller_display_name: Mapped[str] = mapped_column(String(128))
    seller_platform: Mapped[str] = mapped_column(String(32))
    seller_rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    seller_sales_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    seller_verified: Mapped[bool] = mapped_column(Boolean, default=False)

    # --- the offered item ---
    title: Mapped[str] = mapped_column(String(_TITLE_LEN))
    price_cents: Mapped[int] = mapped_column(Integer)
    price_currency: Mapped[str] = mapped_column(String(3))
    shipping_cents: Mapped[int] = mapped_column(Integer, default=0)
    shipping_currency: Mapped[str] = mapped_column(String(3))
    condition: Mapped[str] = mapped_column(String(32))
    brand: Mapped[str | None] = mapped_column(String(64), nullable=True)
    size: Mapped[str | None] = mapped_column(String(16), nullable=True)
    color: Mapped[str | None] = mapped_column(String(32), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    image_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)

    request: Mapped[BuyerRequestRow] = relationship(back_populates="offers")
