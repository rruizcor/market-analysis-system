"""Dispatches wishlist imports and canonicalizes the results."""
from __future__ import annotations

import httpx

from config.settings import Settings, get_settings
from src.core.errors import UnsupportedSourceError, WishlistImportError
from src.models.wishlist import CanonicalItem, WishlistImportResult, WishlistSourceType
from src.wishlist.amazon_public import AmazonPublicWishlistSource
from src.wishlist.manual import parse_csv, parse_pasted_text
from src.wishlist.text_parser import canonicalize


class WishlistImporter:
    """Imports a buyer's wishlist from any supported source."""

    def __init__(
        self,
        settings: Settings | None = None,
        *,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._amazon = AmazonPublicWishlistSource(
            user_agent=self._settings.wishlist_user_agent,
            timeout=self._settings.wishlist_fetch_timeout_seconds,
            max_items=self._settings.wishlist_max_items,
            client=http_client,
        )

    async def import_from(
        self,
        source: WishlistSourceType,
        *,
        url: str | None = None,
        text: str | None = None,
    ) -> WishlistImportResult:
        """Import from ``source``, requiring the input that source needs."""
        if source == WishlistSourceType.AMAZON_PUBLIC:
            if not url:
                raise WishlistImportError("amazon_public import requires a wishlist url")
            raw_items = await self._amazon.fetch(url)
        elif source == WishlistSourceType.MANUAL:
            if not text:
                raise WishlistImportError("manual import requires pasted text")
            raw_items = parse_pasted_text(text, max_items=self._settings.wishlist_max_items)
        elif source == WishlistSourceType.CSV:
            if not text:
                raise WishlistImportError("csv import requires file contents")
            raw_items = parse_csv(text, max_items=self._settings.wishlist_max_items)
        else:  # pragma: no cover - guarded by the enum
            raise UnsupportedSourceError(str(source))

        items: list[CanonicalItem] = []
        skipped: list[str] = []
        for raw in raw_items:
            canonical = canonicalize(raw)
            if canonical is None:
                skipped.append(raw.raw_title)
                continue
            items.append(canonical)

        return WishlistImportResult(source=source, items=items, skipped=skipped)

    async def aclose(self) -> None:
        await self._amazon.aclose()
