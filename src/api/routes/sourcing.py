"""Sourcing endpoints: turn buyer intent into ranked buy options."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from src.api.deps import get_sourcing_service, get_wishlist_importer
from src.api.schemas import (
    SourcingRequest,
    WishlistSourcingRequest,
    WishlistSourcingResponse,
)
from src.auth.dependencies import CurrentUser
from src.core.errors import WishlistImportError
from src.models.results import SourcingResponse
from src.models.wishlist import CanonicalItem
from src.wishlist.text_parser import parse_item_text

router = APIRouter(prefix="/api/sourcing", tags=["sourcing"])


@router.post("/search", response_model=SourcingResponse)
async def search(payload: SourcingRequest, user: CurrentUser) -> SourcingResponse:
    """Source canonical items and/or free-text queries across every connector."""
    items: list[CanonicalItem] = list(payload.items)
    for query in payload.queries:
        parsed = parse_item_text(query)
        if parsed is not None:
            items.append(parsed)

    if not items:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="no usable items — every query was empty after parsing",
        )

    service = get_sourcing_service()
    return await service.source(items, connector_names=payload.connectors, limit=payload.limit)


@router.post("/from-wishlist", response_model=WishlistSourcingResponse)
async def source_from_wishlist(
    payload: WishlistSourcingRequest, user: CurrentUser
) -> WishlistSourcingResponse:
    """Import a wishlist and source every item in one call.

    This is the product's core loop: the buyer hands over a list, and gets back
    the cheapest trustworthy way to buy each thing on it.
    """
    importer = get_wishlist_importer()
    try:
        imported = await importer.import_from(
            payload.source, url=payload.url, text=payload.text
        )
    except WishlistImportError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        await importer.aclose()

    service = get_sourcing_service()
    sourcing = await service.source(
        imported.items, connector_names=payload.connectors, limit=payload.limit
    )
    return WishlistSourcingResponse(imported=imported, sourcing=sourcing)
