"""Typed configuration.

Rules (Phase 0 architecture, section 9):
- Settings come from environment variables with the prefix TERRAMAP_.
- Validation runs at startup and fails fast.
- No secret has a usable default outside the local environment.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["local", "ci", "staging", "production"]
StorageBackend = Literal["filesystem", "s3", "minio"]

MIN_SECRET_LENGTH = 32
PLACEHOLDER_SECRET = "change-me-local-development-only"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        env_prefix="TERRAMAP_",
        extra="forbid",
        case_sensitive=False,
    )

    app_name: str = "TERRAMAP"
    environment: Environment = "local"
    debug: bool = False
    api_v1_prefix: str = "/api/v1"

    host: str = "127.0.0.1"
    port: int = 8000

    # Database
    database_url: str = "postgresql+psycopg://terramap:terramap@127.0.0.1:5432/terramap"
    database_pool_size: int = 5
    database_echo: bool = False

    # Storage (ADR-003)
    storage_backend: StorageBackend = "filesystem"
    storage_root: Path = Path("./data")

    # Cache (ADR-002)
    cache_max_bytes: int = Field(default=20 * 1024**3, gt=0)
    cache_max_age_days: int = Field(default=30, gt=0)

    # Catalogue behaviour (ADR-005)
    vector_feature_threshold: int = Field(default=200_000, gt=0)
    api_feature_page_cap: int = Field(default=5_000, gt=0)

    # Raster statistics backend (ADR-013). `rust` requires the compiled
    # extension; a missing extension is an error, never a silent fallback.
    raster_statistics_backend: Literal["numpy", "rust"] = "numpy"

    # Processing pipeline (ADR-014)
    processing_window_size: int = Field(default=512, ge=16, le=4096)
    processing_memory_budget_mb: int = Field(default=256, ge=4, le=16_384)
    processing_max_concurrent_jobs: int = Field(default=2, ge=1, le=8)
    processing_max_attempts: int = Field(default=3, ge=1, le=9)
    processing_lock_timeout_seconds: int = Field(default=300, ge=30, le=86_400)

    # Vector processing (ADR-016)
    vector_staging_batch_size: int = Field(default=1_000, ge=1, le=10_000)
    vector_query_timeout_ms: int = Field(default=5_000, ge=100, le=120_000)
    vector_query_max_features: int = Field(default=1_000, ge=1, le=5_000)
    vector_join_max_pairs: int = Field(default=1_000, ge=1, le=10_000)
    # Candidate-pair budget for a spatial join. It bounds the work a join may do
    # before it is refused with a named limit, independently of the timeout.
    vector_join_max_candidates: int = Field(default=2_000_000, ge=1, le=100_000_000)

    # Vector tiles (ADR-017)
    vector_tile_extent: int = Field(default=4096, ge=256, le=8192)
    vector_tile_buffer: int = Field(default=64, ge=0, le=512)
    vector_tile_max_features: int = Field(default=20_000, ge=1, le=200_000)
    vector_tile_public_max_age_seconds: int = Field(default=3600, ge=0, le=86_400)

    # Raster tiles (Mission 023)
    raster_tile_size: Literal[256, 512] = 256
    raster_tile_cache_mb: int = Field(default=64, ge=0, le=4096)
    raster_tile_memory_budget_mb: int = Field(default=64, ge=4, le=1024)
    raster_tile_max_zoom: int = Field(default=22, ge=0, le=24)

    # Temporal GIS (Mission 024)
    temporal_max_observations: int = Field(default=24, ge=2, le=120)
    temporal_max_median_samples: int = Field(default=1_000_000, ge=1, le=50_000_000)
    temporal_trend_min_observations: int = Field(default=3, ge=3, le=12)

    # Licence-gated downloads and exports (Mission 026)
    export_max_bytes: int = Field(default=100 * 1024**2, ge=1, le=2 * 1024**3)
    export_max_features: int = Field(default=50_000, ge=1, le=1_000_000)
    map_export_max_features: int = Field(default=20_000, ge=1, le=200_000)

    # Security (ADR-004)
    session_secret: str = PLACEHOLDER_SECRET
    session_ttl_minutes: int = Field(default=720, gt=0)
    password_min_length: int = Field(default=12, ge=8)
    login_max_failures: int = Field(default=5, ge=1)
    login_lockout_minutes: int = Field(default=15, ge=1)

    # One-time bootstrap
    bootstrap_enabled: bool = False
    bootstrap_admin_email: str = "admin@terramap.local"

    # HTTP
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    ingestion_upload_max_bytes: int = Field(default=20 * 1024**2, ge=1, le=512 * 1024**2)

    @field_validator("storage_root", mode="after")
    @classmethod
    def _normalise_storage_root(cls, value: Path) -> Path:
        return value.expanduser()

    @property
    def is_production_like(self) -> bool:
        return self.environment in ("staging", "production")

    @property
    def cors_origin_list(self) -> list[str]:
        return [item.strip() for item in self.cors_origins.split(",") if item.strip()]

    @model_validator(mode="after")
    def _validate_security(self) -> "Settings":
        if self.is_production_like:
            if self.session_secret == PLACEHOLDER_SECRET:
                raise ValueError(
                    "TERRAMAP_SESSION_SECRET must be set outside the local environment"
                )
            if len(self.session_secret) < MIN_SECRET_LENGTH:
                raise ValueError(
                    f"TERRAMAP_SESSION_SECRET must be at least {MIN_SECRET_LENGTH} characters"
                )
            if self.debug:
                raise ValueError("TERRAMAP_DEBUG must be false outside the local environment")
            if self.bootstrap_enabled:
                raise ValueError("TERRAMAP_BOOTSTRAP_ENABLED must be false outside local runs")
        else:
            if len(self.session_secret) < MIN_SECRET_LENGTH:
                raise ValueError(
                    "TERRAMAP_SESSION_SECRET is too short; use at least "
                    f"{MIN_SECRET_LENGTH} characters even locally"
                )
        if self.storage_backend != "filesystem" and not self.storage_root:
            raise ValueError("storage_root is required when a remote backend is configured")
        return self

    def describe(self) -> dict[str, object]:
        """Non-secret view of the effective configuration."""
        return {
            "app_name": self.app_name,
            "environment": self.environment,
            "debug": self.debug,
            "api_v1_prefix": self.api_v1_prefix,
            "database_url": _redact_url(self.database_url),
            "storage_backend": self.storage_backend,
            "storage_root": str(self.storage_root),
            "cache_max_bytes": self.cache_max_bytes,
            "cache_max_age_days": self.cache_max_age_days,
            "vector_feature_threshold": self.vector_feature_threshold,
            "vector_query_max_features": self.vector_query_max_features,
            "vector_join_max_pairs": self.vector_join_max_pairs,
            "vector_join_max_candidates": self.vector_join_max_candidates,
            "vector_tile_max_features": self.vector_tile_max_features,
            "raster_tile_size": self.raster_tile_size,
            "raster_tile_cache_mb": self.raster_tile_cache_mb,
            "raster_tile_memory_budget_mb": self.raster_tile_memory_budget_mb,
            "raster_tile_max_zoom": self.raster_tile_max_zoom,
            "temporal_max_observations": self.temporal_max_observations,
            "temporal_max_median_samples": self.temporal_max_median_samples,
            "temporal_trend_min_observations": self.temporal_trend_min_observations,
            "export_max_bytes": self.export_max_bytes,
            "export_max_features": self.export_max_features,
            "map_export_max_features": self.map_export_max_features,
            "ingestion_upload_max_bytes": self.ingestion_upload_max_bytes,
            "bootstrap_enabled": self.bootstrap_enabled,
            "session_ttl_minutes": self.session_ttl_minutes,
        }


def _redact_url(url: str) -> str:
    if "@" not in url:
        return url
    scheme, _, rest = url.partition("://")
    _, _, host = rest.rpartition("@")
    return f"{scheme}://***@{host}"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
