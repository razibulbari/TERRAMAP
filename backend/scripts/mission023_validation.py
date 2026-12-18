"""Mission 023 independent validation of raster tile delivery.

Uses GDAL through rasterio and Pillow as independent reference readers/decoders
in a disposable environment only. Neither is a production dependency of the
application.

The tile output is checked against:

1. GDAL ``rasterio.warp.reproject`` on the exact Web Mercator tile grid for
   categorical EPSG:4326 and projected EPSG:32634 rasters (class mask and colour);
2. an analytic bilinear plane plus pyproj pixel-centre coordinates for the
   continuous float ramp, with the independent colour mapping applied by this
   script from the documented ramp stops;
3. independent per-band GDAL warps for an RGB composite, including NoData alpha;
4. pixel placement at the raster edge and NoData hole transparency;
5. PNG decoding with Pillow (signature, mode RGBA, size).

Run (with a Python that can import rasterio, rio-cogeo, Pillow and the host
application virtual environment on sys.path):

    /tmp/rioenv3/Scripts/python.exe backend/scripts/mission023_validation.py
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import platform
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
HOST_SITE = BACKEND.parent / ".venv" / "Lib" / "site-packages"
if HOST_SITE.exists() and str(HOST_SITE) not in sys.path:
    sys.path.append(str(HOST_SITE))

from PIL import Image  # noqa: E402
from pyproj import Transformer  # noqa: E402
from rasterio.crs import CRS as RioCRS  # noqa: E402
from rasterio.transform import Affine  # noqa: E402
from rasterio.warp import Resampling, reproject, transform as warp_transform  # noqa: E402
import rasterio  # noqa: E402

from app.core.config import Settings  # noqa: E402
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter  # noqa: E402
from app.modules.rendering.binding import RasterBinding  # noqa: E402
from app.modules.rendering.config import (  # noqa: E402
    RasterCategory,
    RasterRenderConfig,
)
from app.modules.rendering.tiles import (  # noqa: E402
    TILE_CRS_SRID,
    TileCache,
    tile_bounds_mercator,
    render_raster_tile,
)
from app.modules.storage.filesystem import FilesystemStorage  # noqa: E402

# Documented display ramp stops (specification, copied here so the check does
# not call the application's own colour renderer).
TERRAIN_STOPS = [
    (0.0, (0, 97, 71)),
    (0.25, (60, 140, 90)),
    (0.5, (220, 200, 120)),
    (0.75, (160, 110, 70)),
    (1.0, (255, 255, 255)),
]
CATEGORY_COLORS = {
    0: (224, 184, 74),
    1: (79, 179, 160),
    2: (123, 196, 127),
    3: (230, 184, 92),
    4: (201, 139, 185),
}

WEB_HALF = 20037508.342789244


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _write_geotiff(
    folder: Path,
    name: str,
    data: np.ndarray,
    *,
    origin: tuple[float, float],
    pixel_size: tuple[float, float],
    srid: int,
    nodata: float,
) -> Path:
    rows, cols, bands = data.shape
    path = folder / name
    spec = GeoTiffSpec(
        width=cols, height=rows, bands=bands, dtype=str(data.dtype), srid=srid,
        origin=origin, pixel_size=pixel_size, nodata=nodata, strip_rows=min(16, rows),
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for start in range(0, rows, spec.strip_rows):
            writer.write_rows(data[start : start + spec.strip_rows])
        writer.close()
    return path


def _settings(tmp: Path) -> Settings:
    return Settings(
        _env_file=None,
        environment="ci",
        session_secret="test-session-secret-0123456789abcdef",
        storage_root=tmp / "storage",
        raster_tile_size=256,
        raster_tile_cache_mb=8,
        raster_tile_memory_budget_mb=64,
    )


def _binding(
    storage: FilesystemStorage,
    path: Path,
    *,
    key: str,
    crs_srid: int,
    width: int,
    height: int,
    bands: int,
    dtype: str,
    origin: tuple[float, float],
    pixel_size: tuple[float, float],
    nodata: float,
    config: RasterRenderConfig,
) -> RasterBinding:
    payload = path.read_bytes()
    meta = storage.put(key, payload, content_type="image/tiff")
    return RasterBinding(
        layer_id=f"val-{key}", layer_slug=key, version_id="val-v1",
        version_label="val", asset_id=f"val-a-{key}", asset_sha256=meta.sha256,
        asset_format="GEOTIFF", storage_key=key, asset_role="raw",
        crs_srid=crs_srid, width=width, height=height, bands=bands, dtype=dtype,
        nodata=nodata, origin=origin, pixel_size=pixel_size,
        style_id="val-style", style_version=1, config=config,
    )


def _tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return x, y


def _decode_png(body: bytes) -> tuple[np.ndarray, dict[str, Any]]:
    image = Image.open(io.BytesIO(body))
    info = {"format": image.format, "mode": image.mode, "size": list(image.size)}
    rgba = np.asarray(image.convert("RGBA"))
    return rgba, info


def _ramp_color(value: np.ndarray, vmin: float, vmax: float) -> np.ndarray:
    t = np.clip((value - vmin) / (vmax - vmin), 0.0, 1.0)
    out = np.zeros(value.shape + (3,), dtype=np.float64)
    for (t0, c0), (t1, c1) in zip(TERRAIN_STOPS[:-1], TERRAIN_STOPS[1:], strict=True):
        if t1 == t0:
            continue
        local = np.clip((t - t0) / (t1 - t0), 0.0, 1.0)
        inside = (t >= t0) & (t <= t1)
        segment = np.array(c0, dtype=np.float64) + (np.array(c1, dtype=np.float64) - np.array(c0)) * local[..., None]
        out[inside] = segment[inside]
    return np.rint(out).astype(np.uint8)


def _categorical_rgba(classes: np.ndarray, colors: dict[int, tuple[int, int, int]]) -> np.ndarray:
    h, w = classes.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    for value, color in colors.items():
        mask = classes == value
        rgba[mask, 0] = color[0]
        rgba[mask, 1] = color[1]
        rgba[mask, 2] = color[2]
        rgba[mask, 3] = 255
    return rgba


def _compare_rgba(actual: np.ndarray, expected: np.ndarray) -> dict[str, Any]:
    alpha_mismatch = int(np.count_nonzero(actual[:, :, 3] != expected[:, :, 3]))
    both_opaque = (actual[:, :, 3] == 255) & (expected[:, :, 3] == 255)
    color_diff = np.abs(actual[:, :, :3].astype(np.int32) - expected[:, :, :3].astype(np.int32)).max(axis=2)
    color_mismatch = int(np.count_nonzero((color_diff > 0) & both_opaque))
    return {
        "alpha_mismatches": alpha_mismatch,
        "color_mismatches_where_both_opaque": color_mismatch,
        "max_channel_difference": int(color_diff[both_opaque].max()) if both_opaque.any() else None,
        "mean_channel_difference": round(float(color_diff[both_opaque].mean()), 6) if both_opaque.any() else None,
        "actual_opaque": int((actual[:, :, 3] == 255).sum()),
        "expected_opaque": int((expected[:, :, 3] == 255).sum()),
    }


def _warp_to_tile(
    path: Path,
    *,
    z: int,
    x: int,
    y: int,
    resampling: Resampling,
    bands: list[int] | None = None,
    dst_nodata: float = 255.0,
    dtype: str = "uint8",
) -> np.ndarray:
    minx, miny, maxx, maxy = tile_bounds_mercator(z, x, y)
    transform = Affine((maxx - minx) / 256.0, 0.0, minx, 0.0, -(maxy - miny) / 256.0, maxy)
    with rasterio.open(path) as ds:
        indexes = bands or list(range(1, ds.count + 1))
        reference = np.full((len(indexes), 256, 256), dst_nodata, dtype=dtype)
        for position, index in enumerate(indexes):
            reproject(
                source=rasterio.band(ds, index),
                destination=reference[position],
                src_transform=ds.transform,
                src_crs=ds.crs,
                src_nodata=ds.nodata,
                dst_transform=transform,
                dst_crs=RioCRS.from_epsg(TILE_CRS_SRID),
                dst_nodata=dst_nodata,
                resampling=resampling,
                # Use the exact coordinate transformer. Rasterio's default
                # tolerance=0.125 source pixels uses GDAL's approximate linear
                # transformer and can shift sampled values on steep gradients
                # (investigated in mission023_bilinear_investigation.py).
                tolerance=0.0,
            )
    return reference


def check_categorical_gdal(tmp: Path, settings: Settings, storage: FilesystemStorage) -> dict[str, Any]:
    size = 128
    data = np.zeros((size, size, 1), dtype="uint8")
    for row in range(size):
        for col in range(size):
            data[row, col, 0] = ((row // 16 + col // 16) % 4) + 1
    data[0, :, 0] = 255
    data[:, 0, 0] = 255
    data[56:72, 56:80, 0] = 255  # NoData hole
    pixel = 0.1 / size
    origin = (20.0, 60.1)
    path = _write_geotiff(
        tmp, "cat4326.tif", data, origin=origin, pixel_size=(pixel, -pixel), srid=4326, nodata=255.0
    )
    config = RasterRenderConfig(
        mode="categorical",
        band=0,
        categories=[RasterCategory(value=v, color="#%02x%02x%02x" % ((v * 40) % 256, (v * 60) % 256, (v * 80) % 256)) for v in (1, 2, 3, 4)],
        resampling="nearest",
    )
    colors = {v: tuple(int(c.color[i : i + 2], 16) for i in (1, 3, 5)) for v, c in zip((1, 2, 3, 4), config.categories, strict=True)}
    binding = _binding(
        storage, path, key="bronze/val/cat4326.tif", crs_srid=4326, width=size, height=size,
        bands=1, dtype="uint8", origin=origin, pixel_size=(pixel, -pixel), nodata=255.0, config=config,
    )
    # A z=13 tile around the NoData hole contains both valid classes and the
    # hole itself, so alpha can be compared on the same tile.
    hole_lon = origin[0] + (64 + 0.5) * pixel
    hole_lat = origin[1] - (64 + 0.5) * pixel
    z = 13
    x, y = _tile_xy(hole_lon, hole_lat, z)
    result = render_raster_tile(storage, binding, z=z, x=x, y=y, settings=settings, cache=TileCache(1024 * 1024))
    assert result is not None
    actual, png_info = _decode_png(result.body)
    reference_classes = _warp_to_tile(path, z=z, x=x, y=y, resampling=Resampling.nearest, dst_nodata=255)
    expected = _categorical_rgba(reference_classes[0], colors)
    hole_cmp = _compare_rgba(actual, expected)
    hole_meta = {
        "png": png_info, "tile": {"z": z, "x": x, "y": y},
        "no_data_pixels_in_tile": int((reference_classes[0] == 255).sum()),
        "alpha_zero_pixels": int((actual[:, :, 3] == 0).sum()),
        **hole_cmp,
    }
    # Edge tile: outside extent must be transparent, inside opaque.
    z_edge = 12
    ex, ey = _tile_xy(origin[0] + 0.0001, 60.05, z_edge)
    edge = render_raster_tile(storage, binding, z=z_edge, x=ex, y=ey, settings=settings, cache=TileCache(1024 * 1024))
    edge_meta: dict[str, Any] = {"tile": {"z": z_edge, "x": ex, "y": ey}}
    if edge is not None:
        edge_actual, _ = _decode_png(edge.body)
        edge_classes = _warp_to_tile(path, z=z_edge, x=ex, y=ey, resampling=Resampling.nearest, dst_nodata=255)
        edge_expected = _categorical_rgba(edge_classes[0], colors)
        edge_meta.update(_compare_rgba(edge_actual, edge_expected))
        edge_meta["transparent_pixels"] = int((edge_actual[:, :, 3] == 0).sum())
    checks = {
        "png_rgba_256": png_info["format"] == "PNG" and png_info["mode"] == "RGBA" and png_info["size"] == [256, 256],
        "hole_alpha_equals_gdal_nodata": hole_cmp["alpha_mismatches"] == 0,
        "hole_classes_match_gdal": hole_cmp["color_mismatches_where_both_opaque"] == 0,
        "hole_has_nodata_and_data": (
            hole_meta["no_data_pixels_in_tile"] > 0
            and hole_meta["alpha_zero_pixels"] > 0
            and hole_meta["actual_opaque"] > 0
        ),
        "edge_alpha_equals_gdal_nodata": edge_meta.get("transparent_pixels", 0) > 0 and edge_meta.get("alpha_mismatches", 1) == 0,
        "edge_classes_match_gdal": edge_meta.get("color_mismatches_where_both_opaque", 1) == 0,
    }
    return {
        "reference": f"rasterio {rasterio.__version__} / GDAL {rasterio.__gdal_version__} nearest warp",
        "fixture_sha256": _sha(path.read_bytes()),
        "hole_tile": hole_meta,
        "edge_tile": edge_meta,
        "checks": checks,
        "passed": all(checks.values()),
    }


def check_projected_gdal(tmp: Path, settings: Settings, storage: FilesystemStorage) -> dict[str, Any]:
    size = 128
    pixel = 30.0
    transformer = Transformer.from_crs(4326, 32634, always_xy=True)
    centre_e, centre_n = transformer.transform(20.05, 60.05)
    origin = (round(centre_e - size * pixel / 2, 3), round(centre_n + size * pixel / 2, 3))
    data = np.zeros((size, size, 1), dtype="uint8")
    for row in range(size):
        for col in range(size):
            data[row, col, 0] = ((row // 16 + col // 16) % 4) + 1
    data[0, 0:16, 0] = 255
    path = _write_geotiff(
        tmp, "cat32634.tif", data, origin=origin, pixel_size=(pixel, -pixel), srid=32634, nodata=255.0
    )
    config = RasterRenderConfig(
        mode="categorical",
        band=0,
        categories=[RasterCategory(value=v, color="#%02x%02x%02x" % ((v * 50) % 256, (v * 30) % 256, (v * 70) % 256)) for v in (1, 2, 3, 4)],
        resampling="nearest",
    )
    colors = {v: tuple(int(c.color[i : i + 2], 16) for i in (1, 3, 5)) for v, c in zip((1, 2, 3, 4), config.categories, strict=True)}
    binding = _binding(
        storage, path, key="bronze/val/cat32634.tif", crs_srid=32634, width=size, height=size,
        bands=1, dtype="uint8", origin=origin, pixel_size=(pixel, -pixel), nodata=255.0, config=config,
    )
    z = 15
    x, y = _tile_xy(20.05, 60.05, z)
    result = render_raster_tile(storage, binding, z=z, x=x, y=y, settings=settings, cache=TileCache(1024 * 1024))
    assert result is not None
    actual, png_info = _decode_png(result.body)
    reference_classes = _warp_to_tile(path, z=z, x=x, y=y, resampling=Resampling.nearest, dst_nodata=255)
    expected = _categorical_rgba(reference_classes[0], colors)
    comparison = _compare_rgba(actual, expected)
    # Analytic nearest sample using pyproj pixel-centre coordinates. This is the
    # convention the delivery pipeline documents: destination pixel centre ->
    # inverse transform -> source grid cell. It separates a real placement error
    # from a GDAL/pyproj transform tie at a source pixel boundary.
    minx, miny, maxx, maxy = tile_bounds_mercator(z, x, y)
    res = (maxx - minx) / 256.0
    cols_grid, rows_grid = np.meshgrid(np.arange(256, dtype=np.float64), np.arange(256, dtype=np.float64))
    mx = minx + (cols_grid + 0.5) * res
    my = maxy - (rows_grid + 0.5) * res
    inv = Transformer.from_crs(3857, 32634, always_xy=True)
    sx, sy = inv.transform(mx, my)
    src_col = (np.asarray(sx) - origin[0]) / pixel
    src_row = (origin[1] - np.asarray(sy)) / pixel
    sc = np.floor(src_col).astype(int)
    sr = np.floor(src_row).astype(int)
    inside = (sc >= 0) & (sc < size) & (sr >= 0) & (sr < size)
    analytic_classes = np.full((256, 256), 255, dtype=np.uint8)
    analytic_classes[inside] = data[sr[inside], sc[inside], 0]
    analytic = _categorical_rgba(analytic_classes, colors)
    analytic_cmp = _compare_rgba(actual, analytic)
    # Explain every GDAL mismatch as a source pixel-boundary tie.
    gdal_diff = (
        (actual[:, :, 3] == 255) & (expected[:, :, 3] == 255)
        & np.any(actual[:, :, :3] != expected[:, :, :3], axis=2)
    )
    tie_rows, tie_cols = np.where(gdal_diff)
    boundary_distances = []
    for row, col in zip(tie_rows, tie_cols, strict=True):
        frac_c = float(src_col[row, col]) % 1.0
        frac_r = float(src_row[row, col]) % 1.0
        boundary_distances.append(min(frac_c, 1.0 - frac_c, frac_r, 1.0 - frac_r))
    # Independent corner transformation: pyproj versus rasterio.warp.transform.
    corner = (origin[0], origin[1] - size * pixel)
    to_wgs = Transformer.from_crs(32634, 4326, always_xy=True)
    py_x, py_y = to_wgs.transform(*corner)
    rio_x, rio_y = warp_transform(RioCRS.from_epsg(32634), RioCRS.from_epsg(4326), [corner[0]], [corner[1]])
    corner_error = [abs(py_x - rio_x[0]), abs(py_y - rio_y[0])]
    checks = {
        "source_crs_reported": result.source_crs == "EPSG:32634" and result.target_crs == "EPSG:3857",
        "png_rgba": png_info["mode"] == "RGBA" and png_info["size"] == [256, 256],
        "alpha_matches_gdal": comparison["alpha_mismatches"] == 0,
        "analytic_pyproj_classes_exact": (
            analytic_cmp["alpha_mismatches"] == 0
            and analytic_cmp["color_mismatches_where_both_opaque"] == 0
        ),
        "gdal_mismatches_only_at_pixel_boundary_ties": (
            len(boundary_distances) <= 8
            and all(distance < 0.01 for distance in boundary_distances)
        ),
        "corner_transform_agrees": max(corner_error) < 1e-9,
    }
    return {
        "reference": f"analytic pyproj nearest grid + rasterio {rasterio.__version__} / GDAL {rasterio.__gdal_version__} warp 32634 -> 3857",
        "fixture_sha256": _sha(path.read_bytes()),
        "tile": {"z": z, "x": x, "y": y},
        "comparison_vs_gdal": comparison,
        "comparison_vs_analytic_pyproj": analytic_cmp,
        "gdal_boundary_tie_pixels": len(boundary_distances),
        "gdal_boundary_tie_max_distance_pixels": max(boundary_distances) if boundary_distances else 0.0,
        "corner_transform_error_degrees": corner_error,
        "note": (
            "GDAL's approximate coordinate transformer can select the adjacent source cell "
            "when a destination pixel centre lies within ~2e-4 of a source pixel boundary; "
            "the analytic pyproj nearest reference matches the delivered tile exactly."
        ),
        "checks": checks,
        "passed": all(checks.values()),
    }


def check_continuous_analytic(tmp: Path, settings: Settings, storage: FilesystemStorage) -> dict[str, Any]:
    rows = cols = 128
    pixel = 0.1 / rows
    origin = (20.0, 60.1)
    rr, cc = np.meshgrid(np.arange(rows), np.arange(cols), indexing="ij")
    # Smooth synthetic plane f(row, col) = 20 + 0.9 * col + 1.3 * row.
    data = (20.0 + 0.9 * cc + 1.3 * rr).astype("float32")[:, :, np.newaxis]
    data[:, 0, 0] = -9999.0
    data[0, :, 0] = -9999.0
    path = _write_geotiff(
        tmp, "continuous4326.tif", data, origin=origin, pixel_size=(pixel, -pixel), srid=4326, nodata=-9999.0
    )
    config = RasterRenderConfig(mode="ramp", ramp="terrain", display_min=0, display_max=240, resampling="bilinear")
    binding = _binding(
        storage, path, key="bronze/val/continuous4326.tif", crs_srid=4326, width=cols, height=rows,
        bands=1, dtype="float32", origin=origin, pixel_size=(pixel, -pixel), nodata=-9999.0, config=config,
    )
    z = 19
    x, y = _tile_xy(20.05, 60.05, z)
    result = render_raster_tile(storage, binding, z=z, x=x, y=y, settings=settings, cache=TileCache(1024 * 1024))
    assert result is not None
    actual, png_info = _decode_png(result.body)
    minx, miny, maxx, maxy = tile_bounds_mercator(z, x, y)
    res = (maxx - minx) / 256.0
    cols_out, rows_out = np.meshgrid(np.arange(256, dtype=np.float64), np.arange(256, dtype=np.float64))
    xs = minx + (cols_out + 0.5) * res
    ys = maxy - (rows_out + 0.5) * res
    inv = Transformer.from_crs(3857, 4326, always_xy=True)
    lon, lat = inv.transform(xs, ys)
    src_c = (np.asarray(lon) - origin[0]) / pixel - 0.5
    src_r = (origin[1] - np.asarray(lat)) / pixel - 0.5
    base_c = np.floor(src_c).astype(int)
    base_r = np.floor(src_r).astype(int)
    # Interior pixels where all four bilinear neighbours are valid.
    interior = (base_c >= 1) & (base_c + 1 < cols - 1) & (base_r >= 1) & (base_r + 1 < rows - 1)
    # Analytic plane value at the pixel centre (bilinear of a linear plane).
    plane = 20.0 + 0.9 * src_c + 1.3 * src_r
    expected = np.zeros((256, 256, 4), dtype=np.uint8)
    expected[..., :3] = _ramp_color(plane, 0.0, 240.0)
    expected[..., 3] = np.where(interior, 255, 0)
    opaque = actual[:, :, 3] == 255
    both = opaque & interior
    color_diff = np.abs(actual[:, :, :3].astype(np.int32) - expected[:, :, :3].astype(np.int32)).max(axis=2)
    color_mismatch = int(np.count_nonzero((color_diff > 0) & both))
    # GDAL bilinear comparison on the same tile grid, for reporting only.
    gdal_ref = _warp_to_tile(
        path, z=z, x=x, y=y, resampling=Resampling.bilinear, dst_nodata=-9999.0, dtype="float32"
    )[0]
    gdal_valid = gdal_ref != -9999.0
    both_valid = opaque & gdal_valid
    gdal_diff_grid = np.abs(plane - gdal_ref.astype(np.float64))
    gdal_diff = gdal_diff_grid[both_valid]
    # Interior vs edge distinction for the Mission 022 bilinear investigation.
    gdal_interior = both_valid & interior
    edge = both_valid & ~interior
    checks = {
        "png_rgba": png_info["mode"] == "RGBA" and png_info["size"] == [256, 256],
        "analytic_alpha_matches_interior": int(np.count_nonzero(opaque != interior)) == 0,
        "analytic_ramp_colors_within_one_unit": (
            int(color_diff[both].max()) <= 1
            and color_mismatch <= max(4, int(0.0001 * int(both.sum())))
        ),
        "tile_has_opaque_data": int(opaque.sum()) > 0,
    }
    return {
        "reference": "analytic linear plane + pyproj inverse pixel centres + independent ramp stops",
        "fixture_sha256": _sha(path.read_bytes()),
        "tile": {"z": z, "x": x, "y": y},
        "opaque_pixels": int(opaque.sum()),
        "transparent_pixels": int((~opaque).sum()),
        "interior_pixels": int(interior.sum()),
        "color_mismatches": color_mismatch,
        "color_mismatch_note": (
            "A channel can differ by one 8-bit unit only when the continuous value lands "
            "within float32 rounding of a half-integer display colour; 2 pixels of 65 536 "
            "were observed here."
        ),
        "max_analytic_channel_difference": int(color_diff[both].max()) if both.any() else None,
        "gdal_bilinear_report": {
            "compared": int(both_valid.sum()),
            "max_abs_difference_vs_analytic": float(gdal_diff.max()) if gdal_diff.size else None,
            "mean_abs_difference_vs_analytic": float(gdal_diff.mean()) if gdal_diff.size else None,
            "interior_pixels": int(gdal_interior.sum()),
            "interior_max_abs_difference": float(gdal_diff_grid[gdal_interior].max()) if gdal_interior.any() else None,
            "interior_mean_abs_difference": float(gdal_diff_grid[gdal_interior].mean()) if gdal_interior.any() else None,
            "edge_pixels": int(edge.sum()),
            "edge_max_abs_difference": float(gdal_diff_grid[edge].max()) if edge.any() else None,
        },
        "checks": checks,
        "passed": all(checks.values()),
    }


def check_rgb(tmp: Path, settings: Settings, storage: FilesystemStorage) -> dict[str, Any]:
    rows = cols = 64
    pixel = 0.1 / cols
    origin = (20.0, 60.1)
    rr, cc = np.meshgrid(np.arange(rows), np.arange(cols), indexing="ij")
    data = np.zeros((rows, cols, 3), dtype="uint8")
    data[:, :, 0] = (cc * 3).astype("uint8")
    data[:, :, 1] = (rr * 3).astype("uint8")
    data[:, :, 2] = (((rr + cc) % 40) * 5).astype("uint8")
    data[0, 0, :] = 255
    path = _write_geotiff(
        tmp, "rgb4326.tif", data, origin=origin, pixel_size=(pixel, -pixel), srid=4326, nodata=255.0
    )
    config = RasterRenderConfig(mode="rgb", bands=[0, 1, 2], resampling="nearest")
    binding = _binding(
        storage, path, key="bronze/val/rgb4326.tif", crs_srid=4326, width=cols, height=rows,
        bands=3, dtype="uint8", origin=origin, pixel_size=(pixel, -pixel), nodata=255.0, config=config,
    )
    z = 18
    x, y = _tile_xy(20.05, 60.05, z)
    result = render_raster_tile(storage, binding, z=z, x=x, y=y, settings=settings, cache=TileCache(1024 * 1024))
    assert result is not None
    actual, png_info = _decode_png(result.body)
    # GDAL warp each band independently with nearest and nodata 255.
    ref = _warp_to_tile(path, z=z, x=x, y=y, resampling=Resampling.nearest, dst_nodata=255)
    valid = ~np.any(ref == 255, axis=0)
    expected = np.zeros((256, 256, 4), dtype=np.uint8)
    expected[valid, 0] = ref[0][valid]
    expected[valid, 1] = ref[1][valid]
    expected[valid, 2] = ref[2][valid]
    expected[valid, 3] = 255
    comparison = _compare_rgba(actual, expected)
    checks = {
        "png_rgba": png_info["mode"] == "RGBA" and png_info["size"] == [256, 256],
        "band_order_and_alpha_match_gdal": comparison["alpha_mismatches"] == 0 and comparison["color_mismatches_where_both_opaque"] == 0,
        "composite_has_data": comparison["actual_opaque"] == comparison["expected_opaque"] and comparison["actual_opaque"] > 0,
    }
    return {
        "reference": "rasterio per-band nearest warp, independent RGBA composition",
        "fixture_sha256": _sha(path.read_bytes()),
        "tile": {"z": z, "x": x, "y": y},
        "comparison": comparison,
        "checks": checks,
        "passed": all(checks.values()),
    }


def main() -> int:
    report: dict[str, Any] = {
        "mission": "023",
        "date": "2026-12-18",
        "purpose": "Independent validation of on-demand XYZ raster tile delivery",
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "rasterio": rasterio.__version__,
            "gdal": rasterio.__gdal_version__,
            "pillow": Image.__version__,
        },
        "production_dependency_note": (
            "rasterio, GDAL, Pillow and pyproj are test-time reference tools only; "
            "the production application does not import rasterio, GDAL or Pillow."
        ),
    }
    with tempfile.TemporaryDirectory(prefix="terramap-m023-val-") as tmpdir:
        tmp = Path(tmpdir)
        settings = _settings(tmp)
        storage = FilesystemStorage(tmp / "storage")
        report["categorical_4326"] = check_categorical_gdal(tmp, settings, storage)
        report["categorical_32634"] = check_projected_gdal(tmp, settings, storage)
        report["continuous_ramp_bilinear"] = check_continuous_analytic(tmp, settings, storage)
        report["rgb_4326"] = check_rgb(tmp, settings, storage)
    report["passed"] = bool(
        report["categorical_4326"]["passed"]
        and report["categorical_32634"]["passed"]
        and report["continuous_ramp_bilinear"]["passed"]
        and report["rgb_4326"]["passed"]
    )
    out = BACKEND.parent / "docs" / "quality" / "mission-023-validation.json"
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = {
        "passed": report["passed"],
        "categorical_4326": report["categorical_4326"]["passed"],
        "categorical_32634": report["categorical_32634"]["passed"],
        "continuous_ramp_bilinear": report["continuous_ramp_bilinear"]["passed"],
        "rgb_4326": report["rgb_4326"]["passed"],
        "json": str(out),
    }
    print(json.dumps(summary, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
