"""On-demand XYZ raster tiles in Web Mercator (Mission 023).

Architecture: an immutable raster asset (raw GeoTIFF or adopted derived
product) is read through the existing windowed TIFF reader, explicitly
reprojected to the Web Mercator tile grid by ``processing.resample``, mapped
through a display configuration and encoded as a PNG. The tile is a display
artifact, never an analytical surface.

CRS rules:

- the tile grid is the standard Web Mercator XYZ grid (EPSG:3857), 256 or 512
  pixels per tile;
- the source CRS comes from the asset declaration and is never assumed;
- the transformation is planned by ``crs.service``; missing grids, ballpark
  fallbacks, vertical and compound CRSs are refused;
- pixel centres of destination pixels are transformed back to the source grid
  and sampled by the chosen method; NoData and NoData-neighbour handling is
  explicit;
- datasets extending beyond the Web Mercator world limits are clipped to the
  world grid; tiles outside the raster extent return no tile (404).

Resource rules:

- a tile reads only the source window that the tile needs, through an
  overview level when the full-resolution window would exceed the configured
  source memory budget;
- a raster with no suitable overview and a window above the budget is refused
  with a named error instead of allocating an unbounded array;
- the in-process tile cache is bounded by bytes and keyed by layer, version,
  asset checksum, style version, configuration hash, tile size, target CRS and
  tile coordinate;
- authorization and publication checks always run before a cache lookup.
"""

from __future__ import annotations

import math
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import numpy as np

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.modules.crs.service import IDENTITY, identify, plan_transformation
from app.modules.ingestion.pixels import PixelAccessError, RasterPixels, open_raster_stream
from app.modules.processing.operations import ProcessingError  # noqa: F401 - re-exported error type
from app.modules.processing.resample import (
    ReprojectionError,
    plan_reprojection,
    reproject_window,
)
from app.modules.rendering.binding import RasterBinding
from app.modules.rendering.config import RenderConfigError
from app.modules.rendering.png import encode_rgba
from app.modules.rendering.render import render_rgba
from app.modules.storage.base import StorageBackend
from pyproj import CRS

TILE_CRS_SRID = 3857
WEB_MERCATOR_HALF = 20037508.342789244
MAX_TILE_ZOOM = 22
CACHE_KEY_VERSION = "v1"


# ---------------------------------------------------------------------------
# XYZ geometry
# ---------------------------------------------------------------------------


def validate_coordinates(z: int, x: int, y: int, *, max_zoom: int = MAX_TILE_ZOOM) -> None:
    """Raise a structured error for a coordinate outside the XYZ grid."""
    problems: list[dict[str, Any]] = []
    limit_zoom = max(0, min(int(max_zoom), MAX_TILE_ZOOM))
    if not isinstance(z, int) or isinstance(z, bool) or z < 0 or z > limit_zoom:
        problems.append({"field": "z", "message": f"0..{limit_zoom}"})
    else:
        limit = 1 << z
        if not isinstance(x, int) or isinstance(x, bool) or not 0 <= x < limit:
            problems.append({"field": "x", "message": f"0..{limit - 1} at z={z}"})
        if not isinstance(y, int) or isinstance(y, bool) or not 0 <= y < limit:
            problems.append({"field": "y", "message": f"0..{limit - 1} at z={z}"})
    if problems:
        raise AppError(
            code="TILE_COORDINATES_INVALID",
            message="the tile coordinate is not a valid XYZ address",
            status=422,
            errors=problems,
        )


def tile_bounds_mercator(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """XYZ tile bounds in EPSG:3857 as (minx, miny, maxx, maxy)."""
    span = (2.0 * WEB_MERCATOR_HALF) / (1 << z)
    minx = -WEB_MERCATOR_HALF + x * span
    maxy = WEB_MERCATOR_HALF - y * span
    return minx, maxy - span, minx + span, maxy


def tile_bounds_4326(z: int, x: int, y: int) -> tuple[float, float, float, float]:
    """XYZ tile bounds in EPSG:4326 (used by documentation and validation)."""
    minx, miny, maxx, maxy = tile_bounds_mercator(z, x, y)
    lat = math.degrees(math.atan(math.sinh(miny / 6378137.0)))
    lat_top = math.degrees(math.atan(math.sinh(maxy / 6378137.0)))
    lon = math.degrees(minx / 6378137.0)
    lon_right = math.degrees(maxx / 6378137.0)
    return lon, lat, lon_right, lat_top


# ---------------------------------------------------------------------------
# Bounded tile cache
# ---------------------------------------------------------------------------


class TileCache:
    """A bounded in-memory LRU cache of rendered tile bytes."""

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max(0, int(max_bytes))
        self._items: OrderedDict[str, bytes] = OrderedDict()
        self._bytes = 0
        self._lock = threading.RLock()
        self.hits = 0
        self.misses = 0
        self.puts = 0
        self.evictions = 0
        self.rejected = 0

    @property
    def bytes(self) -> int:
        with self._lock:
            return self._bytes

    @property
    def entries(self) -> int:
        with self._lock:
            return len(self._items)

    def get(self, key: str) -> bytes | None:
        with self._lock:
            payload = self._items.get(key)
            if payload is None:
                self.misses += 1
                return None
            self._items.move_to_end(key)
            self.hits += 1
            return payload

    def put(self, key: str, payload: bytes) -> None:
        if self.max_bytes <= 0 or len(payload) > self.max_bytes:
            with self._lock:
                self.rejected += 1
            return
        with self._lock:
            previous = self._items.pop(key, None)
            if previous is not None:
                self._bytes -= len(previous)
            self._items[key] = payload
            self._bytes += len(payload)
            self.puts += 1
            while self._bytes > self.max_bytes and self._items:
                _oldest_key, oldest = self._items.popitem(last=False)
                self._bytes -= len(oldest)
                self.evictions += 1

    def clear(self) -> None:
        with self._lock:
            self._items.clear()
            self._bytes = 0

    def stats(self) -> dict[str, Any]:
        with self._lock:
            lookups = self.hits + self.misses
            return {
                "max_bytes": self.max_bytes,
                "bytes": self._bytes,
                "entries": len(self._items),
                "hits": self.hits,
                "misses": self.misses,
                "puts": self.puts,
                "evictions": self.evictions,
                "rejected": self.rejected,
                "hit_rate": round(self.hits / lookups, 6) if lookups else None,
            }


_CACHE_LOCK = threading.Lock()
_CACHE: TileCache | None = None


def get_tile_cache(settings: Settings) -> TileCache:
    """Return the process tile cache, sized from settings."""
    global _CACHE
    wanted = int(settings.raster_tile_cache_mb) * 1024 * 1024
    with _CACHE_LOCK:
        if _CACHE is None or _CACHE.max_bytes != wanted:
            _CACHE = TileCache(wanted)
        return _CACHE


def reset_tile_cache() -> None:
    global _CACHE
    with _CACHE_LOCK:
        _CACHE = None


# ---------------------------------------------------------------------------
# Raster access and overview selection
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class DeliveryRaster:
    reader: RasterPixels
    handle: Any
    crs_srid: int
    origin: tuple[float, float]
    pixel_size: tuple[float, float]
    declared_nodata: float | None

    @property
    def width(self) -> int:
        return self.reader.width

    @property
    def height(self) -> int:
        return self.reader.height

    @property
    def bands(self) -> int:
        return self.reader.bands

    @property
    def dtype(self) -> str:
        return str(self.reader.dtype)

    @property
    def nodata(self) -> float | None:
        if self.reader.nodata is not None:
            return float(self.reader.nodata)
        return self.declared_nodata

    @property
    def bytes_read(self) -> int:
        return int(getattr(self.reader.source, "bytes_read", 0) or 0)

    def close(self) -> None:
        try:
            self.reader.source.close()
        finally:
            try:
                self.handle.close()
            except Exception:  # noqa: BLE001 - cleanup must not hide a result
                pass


class LevelSource:
    """A view of one overview level with scaled georeferencing.

    Overviews are aligned to the top-left corner of the full image. When the
    overview dimensions are not exact halves, the pixel size is scaled by the
    dimension ratio so the overview still covers the full image extent; this is
    the same convention GDAL uses for an internal overview.
    """

    def __init__(self, base: DeliveryRaster, level: int) -> None:
        if level < 0 or level >= len(base.reader.levels):
            raise AppError(
                code="RASTER_LEVEL_NOT_FOUND", message="the overview level does not exist", status=422
            )
        self.base = base
        self.level = level
        entry = base.reader.levels[level]
        self.width = int(entry.width)
        self.height = int(entry.height)
        self.bands = base.bands
        self.dtype = base.dtype
        self.crs_srid = base.crs_srid
        self.nodata = base.nodata
        self.origin = base.origin
        self.pixel_size = (
            base.pixel_size[0] * base.width / max(1, self.width),
            base.pixel_size[1] * base.height / max(1, self.height),
        )

    @property
    def bytes_read(self) -> int:
        return self.base.bytes_read

    def read(
        self,
        column: int,
        row: int,
        width: int,
        height: int,
        *,
        level: int | None = None,
        bands: tuple[int, ...] | None = None,
    ) -> Any:
        return self.base.reader.read_window(
            column, row, width, height, level=self.level, bands=bands
        )


def _storage_error() -> AppError:
    return AppError(
        code=ErrorCode.STORAGE_ERROR,
        message="the raster asset could not be read from storage",
        status=502,
    )


def _pixel_error(error: PixelAccessError) -> AppError:
    code = getattr(error, "situation", None) or getattr(error, "code", None) or "RASTER_ERROR"
    message = getattr(error, "message", None) or str(error)
    if code.startswith("REPROJECTION_VERTICAL"):
        return AppError(
            code=error.situation,
            message=message,
            status=422,
        )
    status = 422 if code in {
        "RASTER_WINDOW_OUT_OF_BOUNDS",
        "RASTER_WINDOW_INVALID",
        "RASTER_LEVEL_NOT_FOUND",
    } else 409
    return AppError(code=code, message=message, status=status)


def open_delivery_raster(storage: StorageBackend, binding: RasterBinding) -> DeliveryRaster:
    try:
        handle = storage.get(binding.storage_key)
    except Exception as error:  # noqa: BLE001 - never leak a storage key
        raise _storage_error() from error
    try:
        reader = open_raster_stream(handle)
    except PixelAccessError as error:
        handle.close()
        raise _pixel_error(error) from None
    except Exception as error:  # noqa: BLE001 - corrupt container / unexpected reader fault
        handle.close()
        raise AppError(
            code="RASTER_READ_FAILED",
            message=f"the raster asset could not be opened: {type(error).__name__}",
            status=409,
        ) from error
    base = DeliveryRaster(
        reader=reader,
        handle=handle,
        crs_srid=binding.crs_srid,
        origin=binding.origin,
        pixel_size=binding.pixel_size,
        declared_nodata=binding.nodata,
    )
    # The stored profile is the contract. If the file disagrees, refuse rather
    # than render a mismatched grid.
    mismatch: list[str] = []
    if base.width != binding.width or base.height != binding.height:
        mismatch.append("dimensions")
    if base.bands != binding.bands:
        mismatch.append("bands")
    if str(base.dtype) != binding.dtype:
        mismatch.append("dtype")
    if mismatch:
        base.close()
        raise AppError(
            code="RASTER_PROFILE_MISMATCH",
            message=(
                "the raster file does not match its stored profile ("
                + ", ".join(mismatch)
                + "); delivery refuses to guess which is correct"
            ),
            status=409,
        )
    return base


# ---------------------------------------------------------------------------
# CRS helpers
# ---------------------------------------------------------------------------


@lru_cache(maxsize=64)
def _mercator_plan(source_srid: int):
    if source_srid == TILE_CRS_SRID:
        return None, None
    info = identify(source_srid)
    if not info.identified:
        return None, (ErrorCode.CRS_UNKNOWN, info.reason or "the source CRS is unknown")
    plan = plan_transformation(info, TILE_CRS_SRID)
    if not plan.executable:
        return None, (
            plan.reason_code or ErrorCode.CRS_TRANSFORM_REFUSED,
            plan.reason or "the transformation to Web Mercator is refused",
        )
    if plan.status == IDENTITY:
        return None, None
    return plan.transformer, None


def _source_mercator_bounds(binding: RasterBinding) -> tuple[float, float, float, float] | None:
    """Transformed source extent in EPSG:3857, or None when unbounded."""
    left = binding.origin[0]
    top = binding.origin[1]
    right = left + binding.width * binding.pixel_size[0]
    bottom = top + binding.height * binding.pixel_size[1]
    transformer, problem = _mercator_plan(binding.crs_srid)
    if problem is not None:
        code, message = problem
        raise AppError(code=code, message=message, status=409)
    if transformer is None:
        return (min(left, right), min(bottom, top), max(left, right), max(bottom, top))
    try:
        minx, miny, maxx, maxy = transformer.transform_bounds(
            left, bottom, right, top, densify_pts=21
        )
    except Exception:  # noqa: BLE001 - an extent beyond the projection domain
        return None
    if not all(math.isfinite(value) for value in (minx, miny, maxx, maxy)):
        # The dataset extends beyond the Web Mercator domain; tiles inside the
        # world grid may still intersect it, so do not exclude them here.
        return None
    return (
        max(min(minx, maxx), -WEB_MERCATOR_HALF),
        max(min(miny, maxy), -WEB_MERCATOR_HALF),
        min(max(minx, maxx), WEB_MERCATOR_HALF),
        min(max(miny, maxy), WEB_MERCATOR_HALF),
    )


def _has_vertical_component(srid: int) -> bool:
    try:
        crs = CRS.from_epsg(int(srid))
    except Exception:  # noqa: BLE001 - an unknown CRS is refused by the plan lookup
        return False
    if crs.is_vertical:
        return True
    try:
        return any(sub.is_vertical for sub in crs.sub_crs_list)
    except Exception:  # noqa: BLE001
        return False


def source_transform_problem(binding: RasterBinding) -> str | None:
    """Return a refusal code when the source cannot be drawn to Web Mercator."""
    if _has_vertical_component(binding.crs_srid):
        return "REPROJECTION_VERTICAL_NOT_SUPPORTED"
    try:
        _source_mercator_bounds(binding)
    except AppError as error:
        return error.code
    return None


def _intersects(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def _choose_level(
    base: DeliveryRaster,
    plan,
    *,
    tile_bounds: tuple[float, float, float, float],
    memory_budget_bytes: int,
) -> int:
    """Pick the most detailed overview whose source window fits the budget."""
    bands = max(1, base.bands)
    itemsize = base.reader.dtype.itemsize
    cap_pixels = max(1, memory_budget_bytes // (bands * itemsize))
    # Estimate the full-resolution source window the tile needs.
    minx, miny, maxx, maxy = tile_bounds
    inverse = plan.inverse
    corners_x = np.array([minx, maxx, maxx, minx], dtype=np.float64)
    corners_y = np.array([miny, miny, maxy, maxy], dtype=np.float64)
    if inverse is None:
        tx, ty = corners_x, corners_y
    else:
        tx, ty = inverse.transform(corners_x, corners_y)
    tx = np.asarray(tx, dtype=np.float64)
    ty = np.asarray(ty, dtype=np.float64)
    finite = np.isfinite(tx) & np.isfinite(ty)
    if not finite.any():
        return 0
    tx = tx[finite]
    ty = ty[finite]
    col_min = (float(tx.min()) - base.origin[0]) / base.pixel_size[0] - 1.0
    col_max = (float(tx.max()) - base.origin[0]) / base.pixel_size[0] + 1.0
    row_min = (float(ty.max()) - base.origin[1]) / base.pixel_size[1] - 1.0
    row_max = (float(ty.min()) - base.origin[1]) / base.pixel_size[1] + 1.0
    base_cols = max(1.0, min(float(base.width), col_max) - max(0.0, col_min))
    base_rows = max(1.0, min(float(base.height), row_max) - max(0.0, row_min))
    base_area = base_cols * base_rows
    if base_area <= cap_pixels:
        return 0
    for index, level in enumerate(base.reader.levels[1:], start=1):
        scale = (level.width / base.width) * (level.height / base.height)
        if base_area * scale <= cap_pixels:
            return index
    last_index = len(base.reader.levels) - 1
    last = base.reader.levels[last_index]
    scale = (last.width / base.width) * (last.height / base.height)
    if base_area * scale > cap_pixels:
        raise AppError(
            code="RASTER_TILE_SOURCE_LIMIT",
            message=(
                f"the tile needs about {int(base_area * scale)} source pixels, above the "
                f"{cap_pixels}-pixel configured memory budget, and no smaller overview exists"
            ),
            status=422,
        )
    return last_index


# ---------------------------------------------------------------------------
# Tile rendering
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class RasterTileResult:
    body: bytes
    width: int
    height: int
    z: int
    x: int
    y: int
    etag: str
    render_key: str
    cache_key: str
    cache_hit: bool
    duration_ms: float
    bytes_read: int
    source_level: int
    overview_count: int
    valid_pixels: int
    transparent_pixels: int
    unmapped_pixels: int
    bands: int
    dtype: str
    nodata: float | None
    source_crs: str
    target_crs: str
    render_mode: str
    resampling: str
    config_hash: str

    def describe(self) -> dict[str, Any]:
        return {
            "z": self.z,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "etag": self.etag,
            "render_key": self.render_key,
            "cache_hit": self.cache_hit,
            "duration_ms": self.duration_ms,
            "bytes_read": self.bytes_read,
            "source_level": self.source_level,
            "overview_count": self.overview_count,
            "valid_pixels": self.valid_pixels,
            "transparent_pixels": self.transparent_pixels,
            "unmapped_pixels": self.unmapped_pixels,
            "bands": self.bands,
            "dtype": self.dtype,
            "nodata": self.nodata,
            "source_crs": self.source_crs,
            "target_crs": self.target_crs,
            "render_mode": self.render_mode,
            "resampling": self.resampling,
            "config_hash": self.config_hash,
        }


def _render_tile_uncached(
    storage: StorageBackend,
    binding: RasterBinding,
    *,
    z: int,
    x: int,
    y: int,
    tile_size: int,
    memory_budget_bytes: int,
    material,
    cache_key: str,
    etag: str,
    render_key: str,
) -> tuple[bytes, dict[str, Any]]:
    started = time.perf_counter()
    bounds = tile_bounds_mercator(z, x, y)
    source_bounds = _source_mercator_bounds(binding)
    if source_bounds is not None and not _intersects(source_bounds, bounds):
        raise _OutsideTile()

    base = open_delivery_raster(storage, binding)
    try:
        minx, miny, maxx, maxy = bounds
        resolution = ((maxx - minx) / tile_size, (maxy - miny) / tile_size)
        method = "nearest" if binding.config.categorical else binding.config.resampling
        nodata = base.nodata if base.nodata is not None else 0.0
        extent = (minx, miny, minx + resolution[0] * tile_size, miny + resolution[1] * tile_size)

        level_zero = LevelSource(base, 0)
        try:
            plan_zero = plan_reprojection(
                level_zero,
                target_srid=TILE_CRS_SRID,
                resolution=resolution,
                extent=extent,
                method=method,
                categorical=binding.config.categorical,
                output_nodata=nodata,
            )
        except ReprojectionError as error:
            raise _pixel_error(error) from None
        level_index = _choose_level(
            base, plan_zero, tile_bounds=bounds, memory_budget_bytes=memory_budget_bytes
        )
        if level_index == 0:
            source: Any = level_zero
            plan = plan_zero
        else:
            source = LevelSource(base, level_index)
            try:
                plan = plan_reprojection(
                    source,
                    target_srid=TILE_CRS_SRID,
                    resolution=resolution,
                    extent=extent,
                    method=method,
                    categorical=binding.config.categorical,
                    output_nodata=nodata,
                )
            except ReprojectionError as error:
                raise _pixel_error(error) from None
        if plan.width != tile_size or plan.height != tile_size:
            raise AppError(
                code="RASTER_TILE_GRID_INVALID",
                message=(
                    f"the reprojected tile grid is {plan.width}x{plan.height}, not "
                    f"{tile_size}x{tile_size}"
                ),
                status=500,
            )
        try:
            values, valid = reproject_window(
                plan,
                source,
                column=0,
                row=0,
                width=tile_size,
                height=tile_size,
                return_mask=True,
            )
        except ReprojectionError as error:
            raise _pixel_error(error) from None
        try:
            outcome = render_rgba(values, valid, binding.config, dtype=binding.dtype)
        except RenderConfigError as error:
            raise AppError(code=error.code, message=error.message, status=422) from None
        body = encode_rgba(outcome.rgba)
        duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
        describe = {
            "duration_ms": duration_ms,
            "bytes_read": base.bytes_read,
            "source_level": level_index,
            "overview_count": max(0, len(base.reader.levels) - 1),
            "valid_pixels": outcome.valid_pixels,
            "transparent_pixels": outcome.transparent_pixels,
            "unmapped_pixels": outcome.unmapped_pixels,
        }
        return body, describe
    finally:
        base.close()


class _OutsideTile(Exception):
    """The tile lies outside the raster extent; the API answers 404."""


def render_raster_tile(
    storage: StorageBackend,
    binding: RasterBinding,
    *,
    z: int,
    x: int,
    y: int,
    settings: Settings,
    cache: TileCache | None = None,
) -> RasterTileResult | None:
    """Render one tile, or return None when the tile is outside the extent."""
    tile_size = int(settings.raster_tile_size)
    validate_coordinates(z, x, y, max_zoom=MAX_TILE_ZOOM)
    material = binding.key_material(tile_size=tile_size)
    render_key = material.render_key()
    tile_key = material.tile_key(z, x, y)
    etag = material.etag(z, x, y)
    tile_cache = cache if cache is not None else get_tile_cache(settings)

    started = time.perf_counter()
    cached = tile_cache.get(tile_key)
    if cached is not None:
        duration_ms = round((time.perf_counter() - started) * 1000.0, 3)
        return RasterTileResult(
            body=cached,
            width=tile_size,
            height=tile_size,
            z=z,
            x=x,
            y=y,
            etag=etag,
            render_key=render_key,
            cache_key=tile_key,
            cache_hit=True,
            duration_ms=duration_ms,
            bytes_read=0,
            source_level=-1,
            overview_count=0,
            valid_pixels=-1,
            transparent_pixels=-1,
            unmapped_pixels=0,
            bands=binding.bands,
            dtype=binding.dtype,
            nodata=binding.nodata,
            source_crs=f"EPSG:{binding.crs_srid}",
            target_crs=f"EPSG:{TILE_CRS_SRID}",
            render_mode=binding.config.mode,
            resampling="nearest" if binding.config.categorical else binding.config.resampling,
            config_hash=binding.config.config_hash(),
        )

    try:
        body, info = _render_tile_uncached(
            storage,
            binding,
            z=z,
            x=x,
            y=y,
            tile_size=tile_size,
            memory_budget_bytes=int(settings.raster_tile_memory_budget_mb) * 1024 * 1024,
            material=material,
            cache_key=tile_key,
            etag=etag,
            render_key=render_key,
        )
    except _OutsideTile:
        return None
    tile_cache.put(tile_key, body)
    return RasterTileResult(
        body=body,
        width=tile_size,
        height=tile_size,
        z=z,
        x=x,
        y=y,
        etag=etag,
        render_key=render_key,
        cache_key=tile_key,
        cache_hit=False,
        duration_ms=info["duration_ms"],
        bytes_read=info["bytes_read"],
        source_level=info["source_level"],
        overview_count=info["overview_count"],
        valid_pixels=info["valid_pixels"],
        transparent_pixels=info["transparent_pixels"],
        unmapped_pixels=info["unmapped_pixels"],
        bands=binding.bands,
        dtype=binding.dtype,
        nodata=binding.nodata,
        source_crs=f"EPSG:{binding.crs_srid}",
        target_crs=f"EPSG:{TILE_CRS_SRID}",
        render_mode=binding.config.mode,
        resampling="nearest" if binding.config.categorical else binding.config.resampling,
        config_hash=binding.config.config_hash(),
    )


__all__ = [
    "MAX_TILE_ZOOM",
    "TILE_CRS_SRID",
    "TileCache",
    "DeliveryRaster",
    "LevelSource",
    "RasterTileResult",
    "WEB_MERCATOR_HALF",
    "get_tile_cache",
    "open_delivery_raster",
    "render_raster_tile",
    "reset_tile_cache",
    "source_transform_problem",
    "tile_bounds_4326",
    "tile_bounds_mercator",
    "validate_coordinates",
]
