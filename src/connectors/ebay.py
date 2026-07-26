"""eBay Browse API connector.

eBay is the one large resale marketplace with a documented public search API,
so it is the reference implementation for a *live* connector: OAuth2
client-credentials, token caching, and response mapping onto our domain model.

Credentials come from the environment via ``config.settings`` (never
hardcoded). Without them the connector reports itself unconfigured and the
registry skips it.
"""
from __future__ import annotations

import base64
import time
from typing import Any, ClassVar

import httpx

from src.connectors.base import MarketplaceConnector, SearchQuery
from src.core.errors import ConnectorError, ConnectorNotConfiguredError
from src.core.logging import get_logger
from src.models.common import Condition, Money, SellerRef
from src.models.listing import Listing

logger = get_logger(__name__)

OAUTH_PATH = "/identity/v1/oauth2/token"
SEARCH_PATH = "/buy/browse/v1/item_summary/search"
OAUTH_SCOPE = "https://api.ebay.com/oauth/api_scope"

# Refresh slightly before expiry so an in-flight request never uses a dead token.
TOKEN_EXPIRY_MARGIN_SECONDS = 60

_CONDITION_MAP: dict[str, Condition] = {
    "new with tags": Condition.NEW_WITH_TAGS,
    "new with box": Condition.NEW_WITH_TAGS,
    "new": Condition.NEW_WITHOUT_TAGS,
    "new without tags": Condition.NEW_WITHOUT_TAGS,
    "new without box": Condition.NEW_WITHOUT_TAGS,
    "open box": Condition.NEW_WITHOUT_TAGS,
    "like new": Condition.EXCELLENT,
    "excellent": Condition.EXCELLENT,
    "very good": Condition.EXCELLENT,
    "pre-owned": Condition.GOOD,
    "pre-owned - good": Condition.GOOD,
    "used": Condition.GOOD,
    "good": Condition.GOOD,
    "acceptable": Condition.FAIR,
    "for parts or not working": Condition.POOR,
}


def map_condition(raw: str | None) -> Condition:
    """Map an eBay condition label onto our grade scale."""
    if not raw:
        return Condition.UNKNOWN
    return _CONDITION_MAP.get(raw.strip().lower(), Condition.UNKNOWN)


def _money(node: dict[str, Any] | None, default_currency: str = "USD") -> Money:
    if not node or node.get("value") is None:
        return Money.zero(default_currency)
    return Money.from_dollars(node["value"], node.get("currency", default_currency))


class EbayBrowseConnector(MarketplaceConnector):
    """Search eBay's live inventory through the Browse API."""

    name: ClassVar[str] = "ebay"
    display_name: ClassVar[str] = "eBay"
    requires_credentials: ClassVar[bool] = True

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        marketplace_id: str = "EBAY_US",
        api_base: str = "https://api.ebay.com",
        client: httpx.AsyncClient | None = None,
        timeout: float = 8.0,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._marketplace_id = marketplace_id
        self._api_base = api_base.rstrip("/")
        self._timeout = timeout
        self._client = client
        self._owns_client = client is None
        self._token: str | None = None
        self._token_expires_at: float = 0.0

    def is_configured(self) -> bool:
        return bool(self._client_id and self._client_secret)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self._timeout)
        return self._client

    async def _access_token(self) -> str:
        """Return a cached client-credentials token, fetching one if needed."""
        now = time.monotonic()
        if self._token and now < self._token_expires_at:
            return self._token

        basic = base64.b64encode(
            f"{self._client_id}:{self._client_secret}".encode()
        ).decode()
        response = await self._http().post(
            f"{self._api_base}{OAUTH_PATH}",
            headers={
                "Authorization": f"Basic {basic}",
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={"grant_type": "client_credentials", "scope": OAUTH_SCOPE},
        )
        if response.status_code != httpx.codes.OK:
            raise ConnectorError(self.name, f"token request failed ({response.status_code})")

        payload = response.json()
        token = payload.get("access_token")
        if not token:
            raise ConnectorError(self.name, "token response contained no access_token")

        expires_in = int(payload.get("expires_in", 7200))
        self._token = str(token)
        self._token_expires_at = now + max(0, expires_in - TOKEN_EXPIRY_MARGIN_SECONDS)
        return self._token

    async def search(self, query: SearchQuery) -> list[Listing]:
        if not self.is_configured():
            raise ConnectorNotConfiguredError(self.name, "EBAY_CLIENT_ID / EBAY_CLIENT_SECRET")

        token = await self._access_token()
        params: dict[str, str | int] = {"q": query.terms, "limit": query.limit}
        if query.item.max_price:
            # eBay filter syntax expects major units.
            params["filter"] = f"price:[..{query.item.max_price.dollars}],priceCurrency:USD"

        response = await self._http().get(
            f"{self._api_base}{SEARCH_PATH}",
            params=params,
            headers={
                "Authorization": f"Bearer {token}",
                "X-EBAY-C-MARKETPLACE-ID": self._marketplace_id,
            },
        )
        if response.status_code != httpx.codes.OK:
            raise ConnectorError(self.name, f"search failed ({response.status_code})")

        summaries = response.json().get("itemSummaries") or []
        listings: list[Listing] = []
        for summary in summaries:
            listing = self._to_listing(summary)
            if listing is not None:
                listings.append(listing)
        return listings

    def _to_listing(self, summary: dict[str, Any]) -> Listing | None:
        """Map one itemSummary, skipping records too incomplete to rank."""
        item_id = summary.get("itemId")
        title = summary.get("title")
        price_node = summary.get("price")
        if not item_id or not title or not price_node:
            logger.debug("skipping incomplete eBay summary: %s", item_id)
            return None

        shipping_options = summary.get("shippingOptions") or []
        shipping = _money(shipping_options[0].get("shippingCost") if shipping_options else None)

        seller_node = summary.get("seller") or {}
        seller = (
            SellerRef(
                id=str(seller_node.get("username", "unknown")),
                display_name=str(seller_node.get("username", "unknown")),
                platform="ebay",
                # eBay reports feedback as a 0-100 percentage; our scale is 0-5.
                rating=(
                    round(float(seller_node["feedbackPercentage"]) / 20, 2)
                    if seller_node.get("feedbackPercentage") is not None
                    else None
                ),
                sales_count=(
                    int(seller_node["feedbackScore"])
                    if seller_node.get("feedbackScore") is not None
                    else None
                ),
            )
            if seller_node
            else None
        )

        image = summary.get("image") or {}
        return Listing(
            connector=self.name,
            external_id=str(item_id),
            title=str(title),
            url=str(summary.get("itemWebUrl") or f"https://www.ebay.com/itm/{item_id}"),
            price=_money(price_node),
            shipping=shipping,
            brand=summary.get("brand"),
            condition=map_condition(summary.get("condition")),
            seller=seller,
            image_url=image.get("imageUrl"),
        )

    async def aclose(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None
