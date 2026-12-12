"""Map layer read endpoints.

Read-only. The service applies the licence gate with the same rules as the
catalogue, so a caller cannot discover a layer for a dataset it may not see.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.v1.deps import get_optional_actor
from app.db.session import get_session
from app.modules.iam.policy import Actor
from app.modules.mapping import service
from app.modules.mapping.schemas import LayerDataOut, MapLayerOut

router = APIRouter(prefix="/layers", tags=["map"])


@router.get("", response_model=list[MapLayerOut], summary="List published map layers")
def list_layers(
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> list[MapLayerOut]:
    return service.list_layers(session, actor)


@router.get("/{slug}", response_model=MapLayerOut, summary="Get one published map layer")
def get_layer(
    slug: str,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> MapLayerOut:
    return service.get_layer(session, slug, actor)


@router.get(
    "/{slug}/data",
    response_model=LayerDataOut,
    summary="GeoJSON source for a dynamic vector layer",
)
def get_layer_data(
    slug: str,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> LayerDataOut:
    return service.get_layer_data(session, slug, actor)
