"""API v1 router assembly."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import datasets, health, regions

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(regions.router)
api_router.include_router(datasets.router)
