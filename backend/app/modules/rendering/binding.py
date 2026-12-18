"""Resolve a published raster layer to its immutable asset and render config.

The layer row binds the delivery to one asset. The asset belongs to one dataset
version; the request never picks an arbitrary "latest" version. The binding is
resolved from the database only, without opening the asset file, so a layer
registry request cannot read pixels or expose storage keys.

Errors use stable codes. ``RenderConfigError`` is shared with the renderer; the
mapping service converts it to an API error or to an unavailable reason.
"""

from __future__ import annotations

import math
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from app.modules.catalog.derived_validation import product_for_asset
from app.modules.catalog.models import Asset, DatasetVersion, RasterProfile
from app.modules.publication.models import Layer, Style
from app.modules.rendering.config import (
    RenderConfigError,
    RenderKeyMaterial,
    RasterRenderConfig,
    style_from_document,
)

RENDER_DTYPES = ("uint8", "uint16", "int16", "uint32", "int32", "float32", "float64")
RASTER_FORMATS = ("GEOTIFF", "COG", "TIFF")


@dataclass(slots=True)
class RasterBinding:
    layer_id: str
    layer_slug: str
    version_id: str
    version_label: str
    asset_id: str
    asset_sha256: str
    asset_format: str
    storage_key: str
    asset_role: str
    crs_srid: int
    width: int
    height: int
    bands: int
    dtype: str
    nodata: float | None
    origin: tuple[float, float]
    pixel_size: tuple[float, float]
    style_id: str
    style_version: int
    config: RasterRenderConfig
    derived: dict[str, Any] | None = None

    def key_material(self, *, tile_size: int) -> RenderKeyMaterial:
        return RenderKeyMaterial(
            layer_id=self.layer_id,
            version_id=self.version_id,
            asset_sha256=self.asset_sha256,
            style_id=self.style_id,
            style_version=self.style_version,
            config_hash=self.config.config_hash(),
            tile_size=tile_size,
        )

    def render_key(self, *, tile_size: int) -> str:
        return self.key_material(tile_size=tile_size).render_key()

    def describe_raster(self) -> dict[str, Any]:
        """Public metadata for the layer registry. No path or storage key."""
        return {
            "width": self.width,
            "height": self.height,
            "bands": self.bands,
            "dtype": self.dtype,
            "nodata": self.nodata,
            "crs": f"EPSG:{self.crs_srid}",
            "origin": [self.origin[0], self.origin[1]],
            "pixel_size": [self.pixel_size[0], self.pixel_size[1]],
            "resolution_x": abs(self.pixel_size[0]),
            "resolution_y": abs(self.pixel_size[1]),
            "source_role": self.asset_role,
            "derived": self.derived,
        }


def _fail(code: str, message: str, **details: Any) -> RenderConfigError:
    return RenderConfigError(code, message, details or None)


def _pair(value: Any, name: str) -> tuple[float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise _fail(
            "RASTER_GEOREFERENCE_MISSING",
            f"the raster profile has no valid {name}",
        )
    try:
        first, second = float(value[0]), float(value[1])
    except (TypeError, ValueError):
        raise _fail(
            "RASTER_GEOREFERENCE_MISSING", f"the raster profile has a non-numeric {name}"
        ) from None
    if not (math.isfinite(first) and math.isfinite(second)):
        raise _fail(
            "RASTER_GEOREFERENCE_MISSING", f"the raster profile has a non-finite {name}"
        )
    return first, second


def load_binding(session: Session, layer: Layer, version: DatasetVersion) -> RasterBinding:
    """Build the immutable binding for a raster layer and its version."""
    if layer.kind != "raster":
        raise _fail("LAYER_NOT_RENDERABLE", "the layer is not a raster layer")
    if layer.asset_id is None:
        raise _fail(
            "RASTER_ASSET_NOT_BOUND",
            "the raster layer is not bound to an asset, so no exact version can be resolved",
        )
    asset = session.get(Asset, layer.asset_id)
    if asset is None:
        raise _fail("RASTER_ASSET_NOT_BOUND", "the raster layer asset no longer exists")
    if asset.dataset_version_id != version.id:
        raise _fail(
            "RASTER_VERSION_MISMATCH",
            "the layer asset does not belong to its resolved dataset version",
        )
    if str(asset.format).upper() not in RASTER_FORMATS:
        raise _fail(
            "RASTER_FORMAT_UNSUPPORTED",
            f"raster delivery does not read {asset.format} assets",
            format=asset.format,
        )
    if asset.role not in ("raw", "derived", "primary"):
        raise _fail(
            "RASTER_ASSET_ROLE_UNSUPPORTED",
            f"asset role {asset.role!r} is not a raster source for map delivery",
        )
    if asset.crs_srid is None or int(asset.crs_srid) <= 0:
        raise _fail(
            "CRS_UNKNOWN",
            "the raster asset has no declared CRS; delivery never assumes one",
        )
    profile = session.get(RasterProfile, asset.id)
    if profile is None:
        raise _fail(
            "RASTER_PROFILE_MISSING",
            "the raster asset has no raster profile and cannot be rendered",
        )
    dtype = str(profile.dtype or "").lower()
    if dtype not in RENDER_DTYPES:
        raise _fail(
            "RASTER_DTYPE_UNSUPPORTED",
            f"raster delivery does not support {profile.dtype or 'unknown'} samples",
            dtype=profile.dtype,
        )
    bands = int(asset.band_count or 0)
    if bands <= 0:
        raise _fail(
            "RASTER_PROFILE_INCOMPLETE",
            "the raster asset records no band count and cannot be rendered",
        )
    origin = _pair(profile.transform.get("origin") if profile.transform else None, "origin")
    pixel_size = _pair(
        profile.transform.get("pixel_size") if profile.transform else None, "pixel_size"
    )
    if pixel_size[0] <= 0 or pixel_size[1] >= 0:
        raise _fail(
            "RASTER_ORIENTATION_UNSUPPORTED",
            "raster delivery requires a north-up raster with positive x and negative y pixel size",
        )
    width, height = int(profile.width), int(profile.height)
    if width <= 0 or height <= 0:
        raise _fail("RASTER_PROFILE_INCOMPLETE", "the raster profile has no positive dimensions")
    if layer.default_style_id is None:
        raise _fail(
            "RASTER_RENDER_CONFIG_MISSING",
            "the raster layer has no default style row, so it has no display configuration",
        )
    style = session.get(Style, layer.default_style_id)
    config = style_from_document(style)
    try:
        config.validate_against(bands=bands, dtype=dtype)
    except RenderConfigError:
        raise
    except Exception as error:  # noqa: BLE001 - defensive conversion
        raise _fail("RASTER_RENDER_CONFIG_INVALID", str(error)) from None

    derived: dict[str, Any] | None = None
    if asset.role == "derived":
        product = product_for_asset(session, asset.id)
        if product is not None:
            derived = {
                "operation": product.operation,
                "operation_version": product.operation_version,
                "job_id": str(product.job_id),
                "validation_passed": bool((product.validation or {}).get("passed", False)),
            }
        else:
            derived = {
                "operation": None,
                "operation_version": None,
                "job_id": None,
                "validation_passed": False,
            }

    nodata = profile.nodata if profile.nodata is not None else None
    return RasterBinding(
        layer_id=str(layer.id),
        layer_slug=layer.slug,
        version_id=str(version.id),
        version_label=version.version_label,
        asset_id=str(asset.id),
        asset_sha256=asset.sha256,
        asset_format=str(asset.format),
        storage_key=asset.storage_key,
        asset_role=asset.role,
        crs_srid=int(asset.crs_srid),
        width=width,
        height=height,
        bands=bands,
        dtype=dtype,
        nodata=float(nodata) if nodata is not None else None,
        origin=origin,
        pixel_size=pixel_size,
        style_id=str(style.id),
        style_version=int(getattr(style, "version", 1) or 1),
        config=config,
        derived=derived,
    )


__all__ = [
    "RASTER_FORMATS",
    "RENDER_DTYPES",
    "RasterBinding",
    "load_binding",
]
