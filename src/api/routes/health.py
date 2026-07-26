"""Health and capability endpoints."""
from __future__ import annotations

from fastapi import APIRouter

from config.settings import get_settings
from src.api.deps import get_connector_registry
from src.api.schemas import ConnectorInfo

router = APIRouter(tags=["health"])


@router.get("/")
async def root() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "healthy", "service": "rewear"}


@router.get("/health")
async def health() -> dict[str, object]:
    """Readiness detail, including which connectors can actually run."""
    settings = get_settings()
    registry = get_connector_registry()
    enabled = settings.enabled_connector_list
    described = {entry["name"]: entry for entry in registry.describe()}
    return {
        "status": "healthy",
        "version": "0.1.0",
        "environment": settings.app_env,
        "enabled_connectors": enabled,
        "active_connectors": [
            name for name in enabled if described.get(name, {}).get("configured")
        ],
        "insecure_defaults": settings.get_insecure_defaults(),
    }


@router.get("/api/connectors", response_model=list[ConnectorInfo])
async def list_connectors() -> list[ConnectorInfo]:
    """Every registered connector and whether its credentials are present."""
    return [ConnectorInfo(**entry) for entry in get_connector_registry().describe()]  # type: ignore[arg-type]
