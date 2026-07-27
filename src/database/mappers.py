"""Translation between ORM rows and domain models.

Kept in one place so the domain layer never imports SQLAlchemy and the ORM
never imports Pydantic. Both directions are total: every row maps to a valid
domain object, and vice versa.
"""
from __future__ import annotations

from datetime import UTC, datetime

from src.database.models import (
    BuyerRequestRow,
    LedgerEntryRow,
    OrderRow,
    SellerOfferRow,
    UserRow,
)
from src.models.common import Condition, Money, SellerRef
from src.models.ledger import (
    EntryDirection,
    LedgerAccount,
    LedgerEntry,
    LedgerEntryKind,
)
from src.models.offers import BuyerRequest, OfferStatus, SellerOffer
from src.models.orders import Order, OrderStatus
from src.models.users import User, UserAccount, UserRole
from src.models.wishlist import CanonicalItem, WishlistSourceType


def _aware(value: datetime) -> datetime:
    """Force UTC awareness on a timestamp read back from the database.

    SQLite drops timezone information even on a ``DateTime(timezone=True)``
    column, so a naive value here means UTC — comparing it against an aware
    ``datetime.now(UTC)`` would otherwise raise.
    """
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _money(cents: int | None, currency: str | None) -> Money | None:
    if cents is None:
        return None
    return Money(amount_cents=cents, currency=currency or "USD")


def account_to_row(account: UserAccount) -> UserRow:
    user = account.user
    return UserRow(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        password_hash=account.password_hash,
        roles=[role.value for role in user.roles],
        created_at=user.created_at,
        disabled=user.disabled,
    )


def row_to_account(row: UserRow) -> UserAccount:
    return UserAccount(
        user=User(
            id=row.id,
            email=row.email,
            display_name=row.display_name,
            roles=[UserRole(role) for role in (row.roles or [])],
            created_at=_aware(row.created_at),
            disabled=row.disabled,
        ),
        password_hash=row.password_hash,
    )


def request_to_row(request: BuyerRequest) -> BuyerRequestRow:
    item = request.item
    return BuyerRequestRow(
        id=request.id,
        buyer_id=request.buyer_id,
        created_at=request.created_at,
        expires_at=request.expires_at,
        fulfilled=request.fulfilled,
        item_id=item.id,
        item_title=item.title,
        item_keywords=list(item.keywords),
        item_brand=item.brand,
        item_category=item.category,
        item_size=item.size,
        item_color=item.color,
        item_condition_floor=item.condition_floor.value,
        item_max_price_cents=item.max_price.amount_cents if item.max_price else None,
        item_max_price_currency=item.max_price.currency if item.max_price else None,
        item_reference_price_cents=(
            item.reference_price.amount_cents if item.reference_price else None
        ),
        item_reference_price_currency=(
            item.reference_price.currency if item.reference_price else None
        ),
        item_quantity=item.quantity,
        item_source=item.source.value,
        item_source_url=item.source_url,
    )


def row_to_request(row: BuyerRequestRow) -> BuyerRequest:
    return BuyerRequest(
        id=row.id,
        buyer_id=row.buyer_id,
        created_at=_aware(row.created_at),
        expires_at=_aware(row.expires_at),
        fulfilled=row.fulfilled,
        item=CanonicalItem(
            id=row.item_id,
            title=row.item_title,
            keywords=list(row.item_keywords or []),
            brand=row.item_brand,
            category=row.item_category,
            size=row.item_size,
            color=row.item_color,
            condition_floor=Condition(row.item_condition_floor),
            max_price=_money(row.item_max_price_cents, row.item_max_price_currency),
            reference_price=_money(
                row.item_reference_price_cents, row.item_reference_price_currency
            ),
            quantity=row.item_quantity,
            source=WishlistSourceType(row.item_source),
            source_url=row.item_source_url,
        ),
    )


def offer_to_row(offer: SellerOffer) -> SellerOfferRow:
    return SellerOfferRow(
        id=offer.id,
        request_id=offer.request_id,
        status=offer.status.value,
        created_at=offer.created_at,
        expires_at=offer.expires_at,
        seller_id=offer.seller.id,
        seller_display_name=offer.seller.display_name,
        seller_platform=offer.seller.platform,
        seller_rating=offer.seller.rating,
        seller_sales_count=offer.seller.sales_count,
        seller_verified=offer.seller.verified,
        title=offer.title,
        price_cents=offer.price.amount_cents,
        price_currency=offer.price.currency,
        shipping_cents=offer.shipping.amount_cents,
        shipping_currency=offer.shipping.currency,
        condition=offer.condition.value,
        brand=offer.brand,
        size=offer.size,
        color=offer.color,
        url=offer.url,
        image_url=offer.image_url,
        message=offer.message,
    )


def row_to_offer(row: SellerOfferRow) -> SellerOffer:
    return SellerOffer(
        id=row.id,
        request_id=row.request_id,
        status=OfferStatus(row.status),
        created_at=_aware(row.created_at),
        expires_at=_aware(row.expires_at),
        seller=SellerRef(
            id=row.seller_id,
            display_name=row.seller_display_name,
            platform=row.seller_platform,
            rating=row.seller_rating,
            sales_count=row.seller_sales_count,
            verified=row.seller_verified,
        ),
        title=row.title,
        price=Money(amount_cents=row.price_cents, currency=row.price_currency),
        shipping=Money(amount_cents=row.shipping_cents, currency=row.shipping_currency),
        condition=Condition(row.condition),
        brand=row.brand,
        size=row.size,
        color=row.color,
        url=row.url,
        image_url=row.image_url,
        message=row.message,
    )


def order_to_row(order: Order) -> OrderRow:
    return OrderRow(
        id=order.id,
        offer_id=order.offer_id,
        request_id=order.request_id,
        buyer_id=order.buyer_id,
        seller_id=order.seller_id,
        item_price_cents=order.item_price.amount_cents,
        shipping_cents=order.shipping.amount_cents,
        total_cents=order.total.amount_cents,
        platform_fee_cents=order.platform_fee.amount_cents,
        seller_payout_cents=order.seller_payout.amount_cents,
        currency=order.total.currency,
        status=order.status.value,
        payment_reference=order.payment_reference,
        failure_reason=order.failure_reason,
        dispute_reason=order.dispute_reason,
        tracking_reference=order.tracking_reference,
        created_at=order.created_at,
        updated_at=order.updated_at,
        auto_release_at=order.auto_release_at,
    )


def row_to_order(row: OrderRow) -> Order:
    currency = row.currency
    return Order(
        id=row.id,
        offer_id=row.offer_id,
        request_id=row.request_id,
        buyer_id=row.buyer_id,
        seller_id=row.seller_id,
        item_price=Money(amount_cents=row.item_price_cents, currency=currency),
        shipping=Money(amount_cents=row.shipping_cents, currency=currency),
        total=Money(amount_cents=row.total_cents, currency=currency),
        platform_fee=Money(amount_cents=row.platform_fee_cents, currency=currency),
        seller_payout=Money(amount_cents=row.seller_payout_cents, currency=currency),
        status=OrderStatus(row.status),
        payment_reference=row.payment_reference,
        failure_reason=row.failure_reason,
        dispute_reason=row.dispute_reason,
        tracking_reference=row.tracking_reference,
        created_at=_aware(row.created_at),
        updated_at=_aware(row.updated_at),
        auto_release_at=_aware(row.auto_release_at) if row.auto_release_at else None,
    )


def entry_to_row(entry: LedgerEntry, kind: LedgerEntryKind) -> LedgerEntryRow:
    """Persist one ledger entry. ``kind`` defaults to the transaction's."""
    return LedgerEntryRow(
        id=entry.id,
        transaction_id=entry.transaction_id,
        order_id=entry.order_id,
        account=entry.account.value,
        direction=entry.direction.value,
        amount_cents=entry.amount.amount_cents,
        currency=entry.amount.currency,
        kind=(entry.kind or kind).value,
        occurred_at=entry.occurred_at,
    )


def row_to_entry(row: LedgerEntryRow) -> LedgerEntry:
    return LedgerEntry(
        id=row.id,
        transaction_id=row.transaction_id,
        order_id=row.order_id,
        account=LedgerAccount(row.account),
        direction=EntryDirection(row.direction),
        amount=Money(amount_cents=row.amount_cents, currency=row.currency),
        kind=LedgerEntryKind(row.kind),
        occurred_at=_aware(row.occurred_at),
    )
