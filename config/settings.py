"""
Application Settings - All configuration loaded from environment variables.

IMPORTANT: Never hardcode API keys or secrets. Always use environment variables.
"""
from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application settings loaded from environment variables.

    All API keys and secrets MUST be loaded from .env file or environment.
    Never commit actual values to the repository.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_env: str = "development"
    debug: bool = False
    log_level: str = "INFO"

    # Database
    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/market_analysis"
    database_host: str = "localhost"
    database_port: int = 5432
    database_name: str = "market_analysis"
    database_user: str = "postgres"
    database_password: str = "postgres"

    # API Keys - Data Sources (REQUIRED - set in .env)
    alpha_vantage_api_key: str = ""
    fred_api_key: str = ""
    news_api_key: str = ""

    # Authentication
    jwt_secret_key: str = "CHANGE-THIS-IN-PRODUCTION"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30

    # Redis (optional)
    redis_url: str = "redis://localhost:6379/0"

    def validate_api_keys(self) -> dict[str, bool]:
        """Check which API keys are configured."""
        return {
            "alpha_vantage": bool(self.alpha_vantage_api_key),
            "fred": bool(self.fred_api_key),
            "news_api": bool(self.news_api_key),
        }

    def get_missing_api_keys(self) -> list[str]:
        """Return list of missing required API keys."""
        missing = []
        if not self.alpha_vantage_api_key:
            missing.append("ALPHA_VANTAGE_API_KEY")
        if not self.fred_api_key:
            missing.append("FRED_API_KEY")
        if not self.news_api_key:
            missing.append("NEWS_API_KEY")
        return missing


@lru_cache
def get_settings() -> Settings:
    """
    Get cached settings instance.

    Usage:
        from config.settings import get_settings
        settings = get_settings()
        api_key = settings.alpha_vantage_api_key
    """
    return Settings()
