"""Storage for orders and the ledger.

Same shape as the other repositories: one async interface, an in-memory
implementation, a SQL one, and a contract suite that holds both to identical
behavior.

Ledger entries are append-only. There is no update or delete on this interface,
deliberately — correcting a ledger means posting a reversing transaction, not
editing history.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime

from sqlalchemy import select

from src.database.mappers import (
    entry_to_row,
    order_to_row,
    row_to_entry,
    row_to_order,
)
from src.database.models import LedgerEntryRow, OrderRow
from src.database.session import SessionFactory
from src.models.ledger import LedgerEntry, LedgerTransaction
from src.models.orders import Order, OrderStatus


class OrderRepository(ABC):
    """Persistence contract for orders and their ledger."""

    @abstractmethod
    async def add_order(self, order: Order) -> Order: ...

    @abstractmethod
    async def save_order(self, order: Order) -> Order:
        """Persist a changed order. Status transitions are guarded upstream."""

    @abstractmethod
    async def get_order(self, order_id: str) -> Order | None: ...

    @abstractmethod
    async def orders_for_user(self, user_id: str) -> list[Order]:
        """Every order where the user is the buyer or the seller."""

    @abstractmethod
    async def order_for_offer(self, offer_id: str) -> Order | None:
        """The order created from a given accepted bid, if one exists.

        Backs the rule that a bid can only be bought once.
        """

    @abstractmethod
    async def orders_awaiting_release(self, before: datetime) -> list[Order]:
        """Shipped orders whose auto-release deadline has passed."""

    @abstractmethod
    async def post_transaction(self, transaction: LedgerTransaction) -> None:
        """Append a balanced transaction's entries. Append-only."""

    @abstractmethod
    async def ledger_for_order(self, order_id: str) -> list[LedgerEntry]: ...


class InMemoryOrderRepository(OrderRepository):
    """Process-local store. Not durable."""

    def __init__(self) -> None:
        self._orders: dict[str, Order] = {}
        self._entries: list[LedgerEntry] = []

    async def add_order(self, order: Order) -> Order:
        self._orders[order.id] = order
        return order

    async def save_order(self, order: Order) -> Order:
        self._orders[order.id] = order
        return order

    async def get_order(self, order_id: str) -> Order | None:
        return self._orders.get(order_id)

    async def orders_for_user(self, user_id: str) -> list[Order]:
        return sorted(
            (order for order in self._orders.values() if order.is_party(user_id)),
            key=lambda order: order.created_at,
            reverse=True,
        )

    async def order_for_offer(self, offer_id: str) -> Order | None:
        for order in self._orders.values():
            if order.offer_id == offer_id:
                return order
        return None

    async def orders_awaiting_release(self, before: datetime) -> list[Order]:
        return [
            order
            for order in self._orders.values()
            if order.status == OrderStatus.SHIPPED
            and order.auto_release_at is not None
            and order.auto_release_at <= before
        ]

    async def post_transaction(self, transaction: LedgerTransaction) -> None:
        self._entries.extend(transaction.entries)

    async def ledger_for_order(self, order_id: str) -> list[LedgerEntry]:
        return [entry for entry in self._entries if entry.order_id == order_id]

    def clear(self) -> None:
        self._orders.clear()
        self._entries.clear()


class SqlOrderRepository(OrderRepository):
    """SQLAlchemy-backed store."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def add_order(self, order: Order) -> Order:
        async with self._session_factory() as session, session.begin():
            session.add(order_to_row(order))
        return order

    async def save_order(self, order: Order) -> Order:
        async with self._session_factory() as session, session.begin():
            row = await session.get(OrderRow, order.id)
            if row is None:
                session.add(order_to_row(order))
            else:
                fresh = order_to_row(order)
                for column in OrderRow.__table__.columns.keys():
                    setattr(row, column, getattr(fresh, column))
        return order

    async def get_order(self, order_id: str) -> Order | None:
        async with self._session_factory() as session:
            row = await session.get(OrderRow, order_id)
            return row_to_order(row) if row is not None else None

    async def orders_for_user(self, user_id: str) -> list[Order]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(OrderRow)
                .where((OrderRow.buyer_id == user_id) | (OrderRow.seller_id == user_id))
                .order_by(OrderRow.created_at.desc())
            )
            return [row_to_order(row) for row in result.scalars().all()]

    async def order_for_offer(self, offer_id: str) -> Order | None:
        async with self._session_factory() as session:
            result = await session.execute(
                select(OrderRow).where(OrderRow.offer_id == offer_id)
            )
            row = result.scalars().first()
            return row_to_order(row) if row is not None else None

    async def orders_awaiting_release(self, before: datetime) -> list[Order]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(OrderRow).where(OrderRow.status == OrderStatus.SHIPPED.value)
            )
            orders = [row_to_order(row) for row in result.scalars().all()]
        # Deadline filtering happens here rather than in SQL: SQLite drops
        # timezone information, so mapping first is what makes the comparison
        # behave identically on both backends.
        return [
            order
            for order in orders
            if order.auto_release_at is not None and order.auto_release_at <= before
        ]

    async def post_transaction(self, transaction: LedgerTransaction) -> None:
        async with self._session_factory() as session, session.begin():
            for entry in transaction.entries:
                session.add(entry_to_row(entry, transaction.kind))

    async def ledger_for_order(self, order_id: str) -> list[LedgerEntry]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(LedgerEntryRow)
                .where(LedgerEntryRow.order_id == order_id)
                .order_by(LedgerEntryRow.occurred_at, LedgerEntryRow.id)
            )
            return [row_to_entry(row) for row in result.scalars().all()]
