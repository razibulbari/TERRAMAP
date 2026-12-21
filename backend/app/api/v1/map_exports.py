"""Map export endpoint.

Exports a print-ready SVG composition from published, EPSG:4326 vector layers
that are licensed for the effective `public_download` permission. Restricted
layers are refused with a clear reason; they are never silently included.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.deps import get_optional_actor
from app.db.session import get_session
from app.modules.iam.policy import Actor
from app.modules.mapping.export import export_map

router = APIRouter(prefix="/map-exports", tags=["map"])


class MapExportIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    layers: list[str] = Field(min_length=1, max_length=20)
    bbox: list[float] = Field(min_length=4, max_length=4)


@router.post("/", summary="Export a licensed vector map composition as SVG")
def create_map_export(
    payload: MapExportIn,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> Response:
    result = export_map(
        session,
        title=payload.title,
        layer_slugs=payload.layers,
        bbox=payload.bbox,
        available_actors=actor,
    )
    return Response(
        content=result["content"],
        media_type=result["media_type"],
        headers=result["headers"],
    )


__all__ = ["router", "MapExportIn"]
