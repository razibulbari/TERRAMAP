"""Map layer read endpoints.

Read-only. The service applies the licence gate with the same rules as the
catalogue, so a caller cannot discover a layer for a dataset it may not see.

Mission 016 adds server-rendered vector tiles and the feature-detail routes that
back map selection. Both use the same layer visibility decision as the registry:
a tile request for a layer the caller may not see is a 404, exactly like the
layer record itself.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from app.api.v1.deps import get_actor, get_optional_actor, require_csrf
from app.db.session import get_session
from app.modules.iam.policy import Actor
from app.modules.mapping import service
from app.modules.mapping.schemas import (
    LayerDataOut,
    LayerFeatureListOut,
    LayerFeatureOut,
    MapLayerOut,
    RasterRenderIn,
)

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


def _tile_headers(result: service.TileResponse) -> dict[str, str]:
    headers = {
        "X-Tile-Features": str(result.feature_count),
        "X-Tile-Truncated": "true" if result.truncated else "false",
        "X-Tile-Zoom-Range": f"{result.min_zoom}-{result.max_zoom}",
        "Cache-Control": result.cache_control,
        "Server-Timing": f"tile;dur={result.duration_ms}",
    }
    if result.etag:
        headers["ETag"] = result.etag
    else:
        # An authenticated tile is never stored by a shared cache.
        headers["Vary"] = "Cookie"
    return headers


@router.get(
    "/{slug}/tiles/{z}/{x}/{y}.mvt",
    summary="Server-rendered Mapbox Vector Tile from PostGIS",
    response_class=Response,
    responses={
        200: {"content": {"application/vnd.mapbox-vector-tile": {}}},
        404: {
            "description": (
                "Empty tile: the view holds no feature of this layer. The MVT "
                "convention is 404 for 'no tile here', and MapLibre treats 404 as "
                "an empty tile; 204 is reported as a load error by the engine."
            )
        },
        304: {"description": "The cached tile is still current"},
    },
)
def get_layer_tile(
    slug: str,
    z: int,
    x: int,
    y: int,
    request: Request,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> Response:
    result = service.get_layer_tile(
        session,
        slug,
        z=z,
        x=x,
        y=y,
        actor=actor,
        if_none_match=request.headers.get("if-none-match"),
    )
    headers = _tile_headers(result)
    if result.not_modified:
        return Response(status_code=304, headers=headers)
    if result.feature_count == 0:
        # Not a 204: MapLibre treats 404 as an empty tile and reports 204 as a
        # load failure. The header states the meaning, and the layer itself is
        # still found (the permission check has already passed).
        return Response(status_code=404, headers=headers)
    return Response(
        content=result.body,
        media_type="application/vnd.mapbox-vector-tile",
        headers=headers,
    )


@router.get(
    "/{slug}/features",
    response_model=LayerFeatureListOut,
    summary="Bounded feature list for keyboard and text exploration",
)
def list_layer_features(
    slug: str,
    bbox: str | None = Query(
        default=None,
        description="Optional extent as minx,miny,maxx,maxy in the layer CRS",
    ),
    limit: int = Query(default=50, ge=1, le=service.FEATURE_LIST_LIMIT),
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> dict:
    parsed: list[float] | None = None
    if bbox is not None:
        try:
            parsed = [float(part) for part in bbox.split(",")]
        except ValueError:
            parsed = [0.0, 0.0, 0.0, 0.0]
    return service.list_layer_features(
        session, slug, actor=actor, bbox=parsed, limit=limit
    )


@router.get(
    "/{slug}/features/{feature_ref}",
    response_model=LayerFeatureOut,
    summary="Authoritative record for one feature",
)
def get_layer_feature(
    slug: str,
    feature_ref: str,
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> dict:
    return service.get_layer_feature(session, slug, feature_ref, actor=actor)


@router.get(
    "/{slug}/tiles/{z}/{x}/{y}.png",
    summary="On-demand XYZ raster tile rendered from the bound raster asset",
    response_class=Response,
    responses={
        200: {"content": {"image/png": {}}},
        304: {"description": "The cached raster tile is still current"},
        404: {
            "description": (
                "Empty tile: the view holds no part of the raster extent, or the layer "
                "is not visible to this caller."
            )
        },
    },
)
def get_layer_raster_tile(
    slug: str,
    z: int,
    x: int,
    y: int,
    request: Request,
    v: str | None = Query(
        default=None,
        description="Render key from the layer registry; a stale key is refused",
    ),
    actor: Actor | None = Depends(get_optional_actor),
    session: Session = Depends(get_session),
) -> Response:
    result = service.get_layer_raster_tile(
        session,
        slug,
        z=z,
        x=x,
        y=y,
        actor=actor,
        if_none_match=request.headers.get("if-none-match"),
        version_param=v,
    )
    headers: dict[str, str] = {
        "Cache-Control": result.cache_control,
        "X-Raster-Render-Key": result.render_key,
        "X-Raster-Config-Version": str(result.config_version),
    }
    if result.vary:
        headers["Vary"] = result.vary
    if result.etag:
        headers["ETag"] = result.etag
    if result.duration_ms is not None:
        headers["Server-Timing"] = f"tile;dur={result.duration_ms}"
    if result.cache_hit is not None:
        headers["X-Tile-Cache"] = "hit" if result.cache_hit else "miss"
    if result.source_level is not None:
        headers["X-Raster-Source-Level"] = str(result.source_level)
    if result.valid_pixels is not None:
        headers["X-Tile-Valid-Pixels"] = str(result.valid_pixels)
    if result.unmapped_pixels is not None:
        headers["X-Tile-Unmapped-Pixels"] = str(result.unmapped_pixels)
    if result.status == 304:
        return Response(status_code=304, headers=headers)
    if result.status == 404:
        return Response(status_code=404, headers=headers)
    return Response(content=result.body, media_type="image/png", headers=headers)


@router.put(
    "/{slug}/render",
    response_model=MapLayerOut,
    summary="Update the display configuration of a published raster layer",
    dependencies=[Depends(require_csrf)],
)
def update_raster_render(
    slug: str,
    payload: RasterRenderIn,
    request: Request,
    actor: Actor = Depends(get_actor),
    session: Session = Depends(get_session),
) -> MapLayerOut:
    result = service.update_raster_render(
        session,
        slug,
        actor=actor,
        raw_config=payload.config,
        ip=request.client.host if request.client else None,
    )
    session.commit()
    return result
