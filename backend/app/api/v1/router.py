"""API v1 router assembly."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import auth, curation, datasets, health, ingestion, layers, processing, regions, temporal, vector, versions

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(regions.router)
api_router.include_router(datasets.router)
api_router.include_router(curation.router)
api_router.include_router(layers.router)
api_router.include_router(processing.router)
api_router.include_router(vector.router)
api_router.include_router(versions.router)
api_router.include_router(ingestion.router)
api_router.include_router(temporal.router)
