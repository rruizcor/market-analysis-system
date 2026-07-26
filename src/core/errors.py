"""Domain exceptions shared across the sourcing pipeline."""
from __future__ import annotations


class RewearError(Exception):
    """Base class for all application errors."""


class ConnectorError(RewearError):
    """A marketplace connector failed to return results."""

    def __init__(self, connector: str, message: str) -> None:
        self.connector = connector
        super().__init__(f"[{connector}] {message}")


class ConnectorTimeoutError(ConnectorError):
    """A connector exceeded its per-request time budget."""

    def __init__(self, connector: str, seconds: float) -> None:
        self.seconds = seconds
        super().__init__(connector, f"timed out after {seconds:.1f}s")


class ConnectorNotConfiguredError(ConnectorError):
    """A connector is registered but lacks the credentials it requires."""

    def __init__(self, connector: str, missing: str) -> None:
        self.missing = missing
        super().__init__(connector, f"not configured (missing {missing})")


class WishlistImportError(RewearError):
    """A wishlist could not be imported."""


class UnsupportedSourceError(WishlistImportError):
    """The requested wishlist source has no registered handler."""

    def __init__(self, source: str) -> None:
        self.source = source
        super().__init__(f"unsupported wishlist source: {source}")
