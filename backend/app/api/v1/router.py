"""API v1 router assembly.

Mission 003 exposes health and version only. Catalogue, layer, job and
analysis routers arrive in later phases; their contracts are already fixed
in docs/api-contracts.md.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.api.v1 import health

api_router = APIRouter()
api_router.include_router(health.router)
