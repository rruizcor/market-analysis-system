"""Storage for buyer requests and seller offers.

The interface is async because the application and its driver are: a sync
interface would force blocking database calls inside async request handlers.
Two implementations satisfy it — an in-memory store for tests and local runs,
and a SQLAlchemy-backed one for real deployments — and the same contract test
suite runs against both.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from sqlalchemy import func, select

from src.database.mappers import offer_to_row, request_to_row, row_to_offer, row_to_request
from src.database.models import BuyerRequestRow, SellerOfferRow
from src.database.session import SessionFactory
from src.models.offers import BuyerRequest, OfferStatus, SellerOffer


class OfferRepository(ABC):
    """Persistence contract for the seller side of the marketplace."""

    @abstractmethod
    async def add_request(self, request: BuyerRequest) -> BuyerRequest: ...

    @abstractmethod
    async def get_request(self, request_id: str) -> BuyerRequest | None: ...

    @abstractmethod
    async def open_requests(self) -> list[BuyerRequest]: ...

    @abstractmethod
    async def add_offer(self, offer: SellerOffer) -> SellerOffer: ...

    @abstractmethod
    async def offers_for_request(self, request_id: str) -> list[SellerOffer]: ...

    @abstractmethod
    async def live_offers(self) -> list[SellerOffer]: ...

    @abstractmethod
    async def live_offers_for_item(self, item_id: str) -> list[SellerOffer]:
        """Live offers bid against requests for a given canonical item.

        Exists so the seller-offer connector resolves a buyer's competing bids
        in one query. Walking every live offer and fetching its request would
        be an N+1 against a database.
        """

    @abstractmethod
    async def offers_by_seller(self, seller_id: str) -> list[SellerOffer]:
        """Every offer a seller has made, in any state.

        Backs the seller's own bid list, so it deliberately includes accepted,
        declined, and withdrawn offers — a seller needs to see what happened,
        not only what is still live.
        """

    @abstractmethod
    async def get_offer(self, offer_id: str) -> SellerOffer | None:
        """Fetch one offer regardless of status."""

    @abstractmethod
    async def offer_counts(self, request_ids: list[str]) -> dict[str, int]:
        """Live offer count per request, resolved in a single query.

        The seller feed shows how much competition a request already has, and
        the buyer's list shows how many bids came in. Counting per request
        would be an N+1 on both.
        """

    @abstractmethod
    async def set_offer_status(
        self, offer_id: str, status: OfferStatus
    ) -> SellerOffer | None: ...


class InMemoryOfferRepository(OfferRepository):
    """Process-local store. Fine for development and tests; not durable."""

    def __init__(self) -> None:
        self._requests: dict[str, BuyerRequest] = {}
        self._offers: dict[str, SellerOffer] = {}

    async def add_request(self, request: BuyerRequest) -> BuyerRequest:
        self._requests[request.id] = request
        return request

    async def get_request(self, request_id: str) -> BuyerRequest | None:
        return self._requests.get(request_id)

    async def open_requests(self) -> list[BuyerRequest]:
        return [request for request in self._requests.values() if request.is_open()]

    async def add_offer(self, offer: SellerOffer) -> SellerOffer:
        if offer.request_id not in self._requests:
            raise KeyError(f"unknown request: {offer.request_id}")
        self._offers[offer.id] = offer
        return offer

    async def offers_for_request(self, request_id: str) -> list[SellerOffer]:
        return [offer for offer in self._offers.values() if offer.request_id == request_id]

    async def live_offers(self) -> list[SellerOffer]:
        return [offer for offer in self._offers.values() if offer.is_live()]

    async def live_offers_for_item(self, item_id: str) -> list[SellerOffer]:
        matching = {
            request.id
            for request in self._requests.values()
            if request.item.id == item_id
        }
        return [
            offer
            for offer in self._offers.values()
            if offer.request_id in matching and offer.is_live()
        ]

    async def offers_by_seller(self, seller_id: str) -> list[SellerOffer]:
        return [offer for offer in self._offers.values() if offer.seller.id == seller_id]

    async def get_offer(self, offer_id: str) -> SellerOffer | None:
        return self._offers.get(offer_id)

    async def offer_counts(self, request_ids: list[str]) -> dict[str, int]:
        wanted = set(request_ids)
        counts = dict.fromkeys(wanted, 0)
        for offer in self._offers.values():
            if offer.request_id in wanted and offer.is_live():
                counts[offer.request_id] += 1
        return counts

    async def set_offer_status(self, offer_id: str, status: OfferStatus) -> SellerOffer | None:
        offer = self._offers.get(offer_id)
        if offer is None:
            return None
        updated = offer.model_copy(update={"status": status})
        self._offers[offer_id] = updated
        return updated

    def clear(self) -> None:
        """Reset the store. Used by tests and local development resets."""
        self._requests.clear()
        self._offers.clear()


class SqlOfferRepository(OfferRepository):
    """SQLAlchemy-backed store.

    Expiry is filtered in Python rather than SQL. SQLite does not preserve
    timezone information, so comparing a stored timestamp against an aware
    ``now`` inside the query behaves differently per backend; mapping first
    normalizes every timestamp to UTC, which makes ``is_live()`` consistent.
    Status *is* filtered in SQL, so the rows loaded stay bounded.
    """

    def __init__(self, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def add_request(self, request: BuyerRequest) -> BuyerRequest:
        async with self._session_factory() as session, session.begin():
            session.add(request_to_row(request))
        return request

    async def get_request(self, request_id: str) -> BuyerRequest | None:
        async with self._session_factory() as session:
            row = await session.get(BuyerRequestRow, request_id)
            return row_to_request(row) if row is not None else None

    async def open_requests(self) -> list[BuyerRequest]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(BuyerRequestRow).where(BuyerRequestRow.fulfilled.is_(False))
            )
            requests = [row_to_request(row) for row in result.scalars().all()]
        return [request for request in requests if request.is_open()]

    async def add_offer(self, offer: SellerOffer) -> SellerOffer:
        async with self._session_factory() as session, session.begin():
            request = await session.get(BuyerRequestRow, offer.request_id)
            if request is None:
                raise KeyError(f"unknown request: {offer.request_id}")
            session.add(offer_to_row(offer))
        return offer

    async def offers_for_request(self, request_id: str) -> list[SellerOffer]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(SellerOfferRow).where(SellerOfferRow.request_id == request_id)
            )
            return [row_to_offer(row) for row in result.scalars().all()]

    async def live_offers(self) -> list[SellerOffer]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(SellerOfferRow).where(
                    SellerOfferRow.status == OfferStatus.PENDING.value
                )
            )
            offers = [row_to_offer(row) for row in result.scalars().all()]
        return [offer for offer in offers if offer.is_live()]

    async def live_offers_for_item(self, item_id: str) -> list[SellerOffer]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(SellerOfferRow)
                .join(BuyerRequestRow, SellerOfferRow.request_id == BuyerRequestRow.id)
                .where(
                    BuyerRequestRow.item_id == item_id,
                    SellerOfferRow.status == OfferStatus.PENDING.value,
                )
            )
            offers = [row_to_offer(row) for row in result.scalars().all()]
        return [offer for offer in offers if offer.is_live()]

    async def offers_by_seller(self, seller_id: str) -> list[SellerOffer]:
        async with self._session_factory() as session:
            result = await session.execute(
                select(SellerOfferRow)
                .where(SellerOfferRow.seller_id == seller_id)
                .order_by(SellerOfferRow.created_at.desc())
            )
            return [row_to_offer(row) for row in result.scalars().all()]

    async def get_offer(self, offer_id: str) -> SellerOffer | None:
        async with self._session_factory() as session:
            row = await session.get(SellerOfferRow, offer_id)
            return row_to_offer(row) if row is not None else None

    async def offer_counts(self, request_ids: list[str]) -> dict[str, int]:
        if not request_ids:
            return {}
        counts = dict.fromkeys(request_ids, 0)
        async with self._session_factory() as session:
            result = await session.execute(
                select(SellerOfferRow.request_id, func.count())
                .where(
                    SellerOfferRow.request_id.in_(request_ids),
                    SellerOfferRow.status == OfferStatus.PENDING.value,
                )
                .group_by(SellerOfferRow.request_id)
            )
            for request_id, count in result.all():
                counts[request_id] = int(count)
        return counts

    async def set_offer_status(self, offer_id: str, status: OfferStatus) -> SellerOffer | None:
        async with self._session_factory() as session, session.begin():
            row = await session.get(SellerOfferRow, offer_id)
            if row is None:
                return None
            row.status = status.value
            updated = row_to_offer(row)
        return updated
