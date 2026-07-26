"""Poshmark and Mercari connectors.

Neither platform publishes a public search API, and scraping either one to
harvest listings violates their terms of service. So these connectors are
real adapters with a deliberate gate: they stay unconfigured — and are
therefore skipped by the registry — until partner credentials exist.

Wiring them up is a business step (apply for partner/affiliate access), not a
code step. When those credentials arrive, implement ``_search_api`` against the
partner endpoint; everything downstream already handles the results.
"""
from __future__ import annotations

from typing import ClassVar

from src.connectors.base import MarketplaceConnector, SearchQuery
from src.core.errors import ConnectorNotConfiguredError
from src.models.listing import Listing


class PartnerApiConnector(MarketplaceConnector):
    """Shared behavior for resale platforms gated behind partner access."""

    requires_credentials: ClassVar[bool] = True
    credential_env_var: ClassVar[str]

    def __init__(self, partner_token: str = "") -> None:
        self._partner_token = partner_token

    def is_configured(self) -> bool:
        return bool(self._partner_token)

    async def search(self, query: SearchQuery) -> list[Listing]:
        if not self.is_configured():
            raise ConnectorNotConfiguredError(self.name, self.credential_env_var)
        return await self._search_api(query)

    async def _search_api(self, query: SearchQuery) -> list[Listing]:
        """Implement against the partner endpoint once access is granted."""
        raise NotImplementedError(
            f"{self.display_name} partner search is not implemented yet. "
            "Map the partner response onto src.models.listing.Listing here."
        )


class PoshmarkConnector(PartnerApiConnector):
    name: ClassVar[str] = "poshmark"
    display_name: ClassVar[str] = "Poshmark"
    credential_env_var: ClassVar[str] = "POSHMARK_PARTNER_TOKEN"


class MercariConnector(PartnerApiConnector):
    name: ClassVar[str] = "mercari"
    display_name: ClassVar[str] = "Mercari"
    credential_env_var: ClassVar[str] = "MERCARI_PARTNER_TOKEN"
