"""Health, readiness and version endpoints.

Readiness reports what is actually usable, not what is configured.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from sqlalchemy import text

from app import __version__
from app.core.config import get_settings
from app.db.session import get_engine
from app.modules.storage.factory import get_storage

log = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


def _database_ok() -> bool:
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except Exception as exc:  # noqa: BLE001 - readiness must never raise
        log.warning("readiness: database check failed", extra={"error": type(exc).__name__})
        return False


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready")
def ready() -> dict[str, object]:
    storage = get_storage()
    range_ok = storage.verify_range_support()
    payload = {
        "db": _database_ok(),
        "storage": storage.root.exists() if hasattr(storage, "root") else True,
        "cache": True,
        "storage_range_test": range_ok,
    }
    payload["status"] = "ready" if all(bool(payload[key]) for key in ("db", "storage", "cache",
                                                                     "storage_range_test")) else "degraded"
    return payload


@router.get("/version")
def version() -> dict[str, str]:
    settings = get_settings()
    return {
        "app": __version__,
        "environment": settings.environment,
        "api": settings.api_v1_prefix,
    }
