"""Imports a *public* Amazon wishlist by URL.

Scope note (see AGENTS.md): this reads only a list the buyer has deliberately
made public and shared with us. It never handles Amazon credentials, never
touches a signed-in session, and never reads a cart. That boundary is a
product decision, not an oversight — it keeps the import path free of
credential custody and of terms-of-service exposure.

Amazon serves this markup without any guarantee of stability and may throttle
automated fetches, so the paste and CSV import paths are first-class
alternatives rather than fallbacks of last resort.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup, Tag

from src.core.errors import WishlistImportError
from src.core.logging import get_logger
from src.models.common import Money
from src.models.wishlist import WishlistItem, WishlistSourceType

logger = get_logger(__name__)

_PRICE_RE = re.compile(r"\$\s*([\d,]+(?:\.\d{2})?)")
_ALLOWED_PATH_MARKERS = ("/hz/wishlist/", "/registry/wishlist", "/gp/registry/wishlist")


def validate_wishlist_url(url: str) -> str:
    """Reject anything that is not a public Amazon wishlist URL.

    Doubles as an SSRF guard: this URL comes from user input and is fetched
    server-side, so the host and scheme must both be constrained.
    """
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        raise WishlistImportError("wishlist URL must be http(s)")

    host = (parsed.hostname or "").lower()
    if not (host == "amazon.com" or host.endswith(".amazon.com") or _is_amazon_locale(host)):
        raise WishlistImportError(f"not an Amazon host: {host or 'missing'}")

    if not any(marker in parsed.path for marker in _ALLOWED_PATH_MARKERS):
        raise WishlistImportError(
            "URL does not look like a wishlist (expected /hz/wishlist/ls/...)"
        )
    return url


def _is_amazon_locale(host: str) -> bool:
    """Accept country domains such as amazon.co.uk and amazon.de."""
    return bool(re.fullmatch(r"(?:[\w-]+\.)*amazon\.[a-z.]{2,6}", host))


def _text_of(node: Tag | None) -> str:
    return node.get_text(strip=True) if node is not None else ""


def _parse_price(container: Tag) -> Money | None:
    """Pull the item's price, preferring Amazon's screen-reader price span."""
    for selector in ("span.a-offscreen", "[id^=itemPrice_]", "span.a-price"):
        node = container.select_one(selector)
        text = _text_of(node)
        match = _PRICE_RE.search(text)
        if match:
            return Money.from_dollars(match.group(1).replace(",", ""))
    return None


def _parse_title(container: Tag) -> tuple[str, str | None]:
    """Return (title, item_url). Amazon puts the full title in an anchor's title attr."""
    anchor = container.select_one("h2 a, a[id^=itemName_], h3 a")
    if anchor is None:
        return "", None

    title = str(anchor.get("title") or "").strip() or anchor.get_text(strip=True)
    href = anchor.get("href")
    url = urljoin("https://www.amazon.com", str(href)) if href else None
    return title, url


def parse_wishlist_html(html: str, *, max_items: int = 100) -> list[WishlistItem]:
    """Extract wishlist items from Amazon wishlist markup.

    Selectors are layered because Amazon renders several list variants; an
    item missing a title is skipped rather than imported as an empty row.
    """
    soup = BeautifulSoup(html, "html.parser")
    containers = soup.select("li[data-itemid], li[data-id], li.g-item-sortable")
    if not containers:
        containers = soup.select("[id^=item_]")

    items: list[WishlistItem] = []
    seen: set[str] = set()
    for container in containers:
        if len(items) >= max_items:
            break
        title, url = _parse_title(container)
        if not title or title in seen:
            continue
        seen.add(title)
        items.append(
            WishlistItem(
                raw_title=title,
                source=WishlistSourceType.AMAZON_PUBLIC,
                source_url=url,
                listed_price=_parse_price(container),
            )
        )

    if not items:
        logger.warning("no wishlist items parsed; markup may have changed or list is private")
    return items


class AmazonPublicWishlistSource:
    """Fetches and parses a public Amazon wishlist."""

    source_type = WishlistSourceType.AMAZON_PUBLIC

    def __init__(
        self,
        *,
        user_agent: str,
        timeout: float = 10.0,
        max_items: int = 100,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._user_agent = user_agent
        self._timeout = timeout
        self._max_items = max_items
        self._client = client
        self._owns_client = client is None

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout, follow_redirects=True)
        return self._client

    async def fetch(self, url: str) -> list[WishlistItem]:
        validated = validate_wishlist_url(url)
        try:
            response = await self._http().get(
                validated,
                headers={"User-Agent": self._user_agent, "Accept-Language": "en-US,en;q=0.9"},
            )
        except httpx.HTTPError as exc:
            raise WishlistImportError(f"could not fetch wishlist: {exc}") from exc

        if response.status_code != httpx.codes.OK:
            raise WishlistImportError(
                f"wishlist fetch returned {response.status_code}; "
                "confirm the list is public, or paste the items instead"
            )
        return parse_wishlist_html(response.text, max_items=self._max_items)

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None
