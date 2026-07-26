"""Wishlist import endpoints."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from src.api.deps import get_wishlist_importer
from src.api.schemas import WishlistImportRequest
from src.auth.dependencies import CurrentUser
from src.core.errors import WishlistImportError
from src.models.wishlist import WishlistImportResult

router = APIRouter(prefix="/api/wishlist", tags=["wishlist"])


@router.post("/import", response_model=WishlistImportResult)
async def import_wishlist(
    payload: WishlistImportRequest, user: CurrentUser
) -> WishlistImportResult:
    """Import a buyer's wishlist and normalize it into canonical search intents."""
    importer = get_wishlist_importer()
    try:
        return await importer.import_from(
            payload.source, url=payload.url, text=payload.text
        )
    except WishlistImportError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    finally:
        await importer.aclose()
