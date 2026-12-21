"""Licence-gated asset download endpoint.

The route never returns storage keys or filesystem paths. It streams the
original asset or a generated export only when the effective `public_download`
permission allows it for the asset's published version.
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from app.api.v1.deps import get_optional_actor
from app.db.session import get_session
from app.modules.catalog.downloads import EXPORT_FORMATS, download_asset
from app.modules.iam.policy import Actor

router = APIRouter(prefix="/assets", tags=["catalog"])


@router.get(
    "/{asset_id}/download",
    summary="Download an original asset or a licensed generated export",
    response_class=Response,
)
def download(
    asset_id: uuid.UUID,
    format: str = Query(
        default="original",
        description="original | geojson | csv (generated formats need a GeoJSON asset)",
    ),
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> Response:
    result = download_asset(session, asset_id, export_format=format, actor=actor)
    return Response(
        content=result.content,
        media_type=result.media_type,
        headers=result.headers,
    )


__all__ = ["router", "EXPORT_FORMATS"]
