"""Storage for buyer requests and seller offers.

An in-memory repository behind an explicit interface: the seller side needs a
working store to be testable now, and a database implementation can replace
this without touching the connector or API layers.
"""
from __future__ import annotations

from abc import ABC, abstractmethod

from src.models.offers import BuyerRequest, OfferStatus, SellerOffer


class OfferRepository(ABC):
    """Persistence contract for the seller side of the marketplace."""

    @abstractmethod
    def add_request(self, request: BuyerRequest) -> BuyerRequest: ...

    @abstractmethod
    def get_request(self, request_id: str) -> BuyerRequest | None: ...

    @abstractmethod
    def open_requests(self) -> list[BuyerRequest]: ...

    @abstractmethod
    def add_offer(self, offer: SellerOffer) -> SellerOffer: ...

    @abstractmethod
    def offers_for_request(self, request_id: str) -> list[SellerOffer]: ...

    @abstractmethod
    def live_offers(self) -> list[SellerOffer]: ...

    @abstractmethod
    def set_offer_status(self, offer_id: str, status: OfferStatus) -> SellerOffer | None: ...


class InMemoryOfferRepository(OfferRepository):
    """Process-local store. Fine for development and tests; not durable."""

    def __init__(self) -> None:
        self._requests: dict[str, BuyerRequest] = {}
        self._offers: dict[str, SellerOffer] = {}

    def add_request(self, request: BuyerRequest) -> BuyerRequest:
        self._requests[request.id] = request
        return request

    def get_request(self, request_id: str) -> BuyerRequest | None:
        return self._requests.get(request_id)

    def open_requests(self) -> list[BuyerRequest]:
        return [request for request in self._requests.values() if request.is_open()]

    def add_offer(self, offer: SellerOffer) -> SellerOffer:
        if offer.request_id not in self._requests:
            raise KeyError(f"unknown request: {offer.request_id}")
        self._offers[offer.id] = offer
        return offer

    def offers_for_request(self, request_id: str) -> list[SellerOffer]:
        return [offer for offer in self._offers.values() if offer.request_id == request_id]

    def live_offers(self) -> list[SellerOffer]:
        return [offer for offer in self._offers.values() if offer.is_live()]

    def set_offer_status(self, offer_id: str, status: OfferStatus) -> SellerOffer | None:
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
