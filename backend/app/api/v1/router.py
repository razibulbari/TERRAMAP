"""API v1 router assembly."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import assets, auth, curation, datasets, health, ingestion, layers, map_exports, processing, regions, temporal, vector, versions

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(regions.router)
api_router.include_router(datasets.router)
api_router.include_router(assets.router)
api_router.include_router(map_exports.router)
api_router.include_router(curation.router)
api_router.include_router(layers.router)
api_router.include_router(processing.router)
api_router.include_router(vector.router)
api_router.include_router(versions.router)
api_router.include_router(ingestion.router)
api_router.include_router(temporal.router)
