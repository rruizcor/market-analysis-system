"""
Application Settings - All configuration loaded from environment variables.

IMPORTANT: Never hardcode API keys or secrets. Always use environment variables.
See AGENTS.md for the required patterns.
"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# RFC 7518 §3.2 minimum HMAC key length for HS256.
MIN_JWT_SECRET_BYTES = 32


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.

    All API keys and secrets MUST be loaded from a .env file or the environment.
    Never commit actual values to the repository.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ------------------------------------------------------------------
    # Application
    # ------------------------------------------------------------------
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:3000,http://localhost:5173"

    # ------------------------------------------------------------------
    # Database / cache
    # ------------------------------------------------------------------
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/rewear"
    redis_url: str = "redis://localhost:6379/0"

    # Where buyer requests and seller offers live: "memory" or "database".
    # Memory is the default so the app runs with no database at all; it is not
    # durable and resets on restart.
    persistence: str = "memory"

    @property
    def uses_database(self) -> bool:
        return self.persistence.strip().lower() == "database"

    # ------------------------------------------------------------------
    # Marketplace connectors
    # ------------------------------------------------------------------
    # Comma-separated connector names to query during sourcing.
    enabled_connectors: str = "mock,seller_offers"
    connector_timeout_seconds: float = 8.0
    connector_max_results: int = 25

    # eBay Browse API (OAuth2 client-credentials). Optional; connector is
    # skipped when these are unset.
    ebay_client_id: str = ""
    ebay_client_secret: str = ""
    ebay_marketplace_id: str = "EBAY_US"
    ebay_api_base: str = "https://api.ebay.com"

    # Poshmark / Mercari partner credentials. Neither platform offers a public
    # search API, so these connectors stay disabled until partner access exists.
    poshmark_partner_token: str = ""
    mercari_partner_token: str = ""

    # ------------------------------------------------------------------
    # Wishlist import
    # ------------------------------------------------------------------
    wishlist_fetch_timeout_seconds: float = 10.0
    wishlist_max_items: int = 100
    wishlist_user_agent: str = "RewearBot/0.1 (+https://github.com/rruizcor/rewear)"

    # ------------------------------------------------------------------
    # Matching and ranking
    # ------------------------------------------------------------------
    min_match_score: float = 0.35
    rank_weight_match: float = 0.50
    rank_weight_price: float = 0.35
    rank_weight_seller: float = 0.15

    # ------------------------------------------------------------------
    # Payments and escrow
    # ------------------------------------------------------------------
    # "simulated" moves no real money and is the default. "stripe" is written
    # but UNVERIFIED — see src/payments/stripe_provider.py before enabling it.
    payment_provider: str = "simulated"
    # Hundredths of a percent: 850 = 8.5%.
    platform_fee_basis_points: int = 850
    # How long a shipped order waits for the buyer before settling on its own,
    # so a silent buyer cannot withhold a seller's money indefinitely.
    escrow_auto_release_days: int = 7

    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""

    @property
    def uses_real_payments(self) -> bool:
        return self.payment_provider.strip().lower() != "simulated"

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------
    jwt_secret_key: str = "CHANGE-THIS-IN-PRODUCTION"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # ------------------------------------------------------------------
    # Derived helpers
    # ------------------------------------------------------------------
    @property
    def enabled_connector_list(self) -> list[str]:
        """Connector names requested via ENABLED_CONNECTORS, in order."""
        return [name.strip() for name in self.enabled_connectors.split(",") if name.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def credential_status(self) -> dict[str, bool]:
        """Report which optional integrations have credentials configured."""
        return {
            "ebay": bool(self.ebay_client_id and self.ebay_client_secret),
            "poshmark": bool(self.poshmark_partner_token),
            "mercari": bool(self.mercari_partner_token),
        }

    def is_production(self) -> bool:
        return self.app_env.lower() in {"production", "prod"}

    def get_insecure_defaults(self) -> list[str]:
        """Settings that must be changed before running in production.

        Startup fails on any of these when APP_ENV is production: a guessable
        signing key lets anyone mint a token for any account.
        """
        problems: list[str] = []
        if self.jwt_secret_key == "CHANGE-THIS-IN-PRODUCTION":
            problems.append("JWT_SECRET_KEY is still the default")
        elif len(self.jwt_secret_key.encode()) < MIN_JWT_SECRET_BYTES:
            # RFC 7518 §3.2: an HMAC key should be at least as long as the hash.
            problems.append(
                f"JWT_SECRET_KEY is shorter than {MIN_JWT_SECRET_BYTES} bytes"
            )
        if self.persistence.strip().lower() != "database":
            problems.append("PERSISTENCE is not 'database' (state would not survive)")
        if not self.uses_real_payments:
            problems.append("PAYMENT_PROVIDER is 'simulated' (no real money would move)")
        return problems


@lru_cache
def get_settings() -> Settings:
    """
    Get cached settings instance.

    Usage:
        from config.settings import get_settings
        settings = get_settings()
        client_id = settings.ebay_client_id
    """
    return Settings()
