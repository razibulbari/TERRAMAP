"""Mission 023 reproducible synthetic raster tile benchmark.

Measures on-demand XYZ PNG tile delivery over deterministic synthetic GeoTIFFs
in EPSG:4326 (near 20 E, 60 N, the synthetic Aster Vale area). No real dataset
is used and no result is a measurement of real geography.

Recorded:
- cold and warm single-tile latency, peak Python allocation, bytes read;
- bounded cache hits, misses and evictions;
- multi-tile concurrent cold and warm requests through the real tile renderer;
- overview selection and explicit failure under a low source memory budget;
- request limit errors (zoom, coordinates, outside extent);
- render + PNG encoding time for representative 256x256 tiles.

Run from the repository root:

    .venv/Scripts/python.exe backend/scripts/mission023_benchmark.py

Results: docs/quality/mission-023-bench.json
"""

from __future__ import annotations

import json
import math
import platform
import sys
import tempfile
import threading
import time
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.core.config import Settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.modules.processing.cog import CogSpec, write_cog  # noqa: E402
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter  # noqa: E402
from app.modules.rendering.binding import RasterBinding  # noqa: E402
from app.modules.rendering.config import (  # noqa: E402
    RasterCategory,
    RasterRenderConfig,
)
from app.modules.rendering.png import encode_rgba  # noqa: E402
from app.modules.rendering.render import render_rgba  # noqa: E402
from app.modules.rendering.tiles import (  # noqa: E402
    TileCache,
    render_raster_tile,
    reset_tile_cache,
    validate_coordinates,
)
from app.modules.storage.filesystem import FilesystemStorage  # noqa: E402

ORIGIN = (20.0, 60.6)
QUALITY = BACKEND.parent / "docs" / "quality"


def _settings(storage_root: Path, *, budget_mb: int = 64, cache_mb: int = 8) -> Settings:
    return Settings(
        _env_file=None,
        environment="ci",
        session_secret="benchmark-session-secret-0123456789abcdef",
        storage_root=storage_root,
        raster_tile_size=256,
        raster_tile_cache_mb=cache_mb,
        raster_tile_memory_budget_mb=budget_mb,
        raster_tile_max_zoom=22,
    )


def _tile_xy(lon: float, lat: float, z: int) -> tuple[int, int]:
    n = 1 << z
    x = int(math.floor((lon + 180.0) / 360.0 * n))
    y = int(
        math.floor(
            (1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n
        )
    )
    limit = 1 << z
    return max(0, min(limit - 1, x)), max(0, min(limit - 1, y))


def _write_strips(
    path: Path,
    data: np.ndarray,
    *,
    pixel: float,
    nodata: float | None,
    strip_rows: int = 128,
) -> None:
    rows, cols, bands = data.shape
    spec = GeoTiffSpec(
        width=cols,
        height=rows,
        bands=bands,
        dtype=str(data.dtype),
        srid=4326,
        origin=ORIGIN,
        pixel_size=(pixel, -pixel),
        nodata=nodata,
        strip_rows=min(strip_rows, rows),
    )
    with path.open("w+b") as handle:
        writer = StreamingGeoTiffWriter(handle, spec)
        for start in range(0, rows, spec.strip_rows):
            writer.write_rows(data[start : start + spec.strip_rows])
        writer.close()


def _binding(
    storage: FilesystemStorage,
    key: str,
    *,
    width: int,
    height: int,
    bands: int,
    dtype: str,
    pixel: float,
    nodata: float | None,
    config: RasterRenderConfig,
    asset_format: str = "GEOTIFF",
    layer_id: str = "bench-layer",
    asset_id: str = "bench-asset",
) -> RasterBinding:
    meta = storage.head(key)
    if meta is None:
        raise RuntimeError(f"fixture missing: {key}")
    return RasterBinding(
        layer_id=layer_id,
        layer_slug=layer_id,
        version_id="bench-version-1",
        version_label="bench-0001",
        asset_id=asset_id,
        asset_sha256=meta.sha256,
        asset_format=asset_format,
        storage_key=key,
        asset_role="raw",
        crs_srid=4326,
        width=width,
        height=height,
        bands=bands,
        dtype=dtype,
        nodata=nodata,
        origin=ORIGIN,
        pixel_size=(pixel, -pixel),
        style_id="bench-style-1",
        style_version=1,
        config=config,
    )


def _timed(fn):
    tracemalloc.start()
    started = time.perf_counter()
    try:
        result = fn()
    finally:
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    return result, elapsed_ms, peak / (1024 * 1024)


def _case_result(
    name: str,
    *,
    storage: FilesystemStorage,
    binding: RasterBinding,
    settings: Settings,
    z: int,
    x: int,
    y: int,
    source_shape: list[int],
    source_pixel_degree: float,
    mode: str,
    resampling: str,
    fixture_bytes: int,
) -> tuple[dict[str, Any], RasterBinding]:
    reset_tile_cache()
    cache = TileCache(int(settings.raster_tile_cache_mb) * 1024 * 1024)
    cold, cold_ms, cold_peak = _timed(
        lambda: render_raster_tile(storage, binding, z=z, x=x, y=y, settings=settings, cache=cache)
    )
    if cold is None:
        raise RuntimeError(f"case {name}: tile outside extent")
    warm, warm_ms, warm_peak = _timed(
        lambda: render_raster_tile(storage, binding, z=z, x=x, y=y, settings=settings, cache=cache)
    )
    assert warm is not None
    # Repeated warm requests measure the cache-serving path throughput.
    repeats = 400
    started = time.perf_counter()
    for _ in range(repeats):
        render_raster_tile(storage, binding, z=z, x=x, y=y, settings=settings, cache=cache)
    repeat_ms = (time.perf_counter() - started) * 1000.0
    report = {
        "case": name,
        "source_shape": source_shape,
        "source_pixel_degree": source_pixel_degree,
        "source_pixel_metres_approx_lat": round(source_pixel_degree * 111_320.0, 2),
        "fixture_bytes": fixture_bytes,
        "tile": {"z": z, "x": x, "y": y, "size": int(settings.raster_tile_size)},
        "mode": mode,
        "resampling": resampling,
        "cold": {
            "duration_ms": round(cold.duration_ms, 3),
            "wall_ms": round(cold_ms, 3),
            "peak_python_memory_mb": round(cold_peak, 3),
            "bytes_read": cold.bytes_read,
            "source_level": cold.source_level,
            "overview_count": cold.overview_count,
            "png_bytes": len(cold.body),
            "cache_hit": cold.cache_hit,
        },
        "warm": {
            "duration_ms": round(warm.duration_ms, 3),
            "wall_ms": round(warm_ms, 3),
            "peak_python_memory_mb": round(warm_peak, 3),
            "bytes_read": warm.bytes_read,
            "cache_hit": warm.cache_hit,
            "png_bytes": len(warm.body),
        },
        "warm_repeat_throughput": {
            "requests": repeats,
            "total_ms": round(repeat_ms, 3),
            "requests_per_second": round(repeats / (repeat_ms / 1000.0), 1),
        },
        "cache": cache.stats(),
    }
    return report, binding


def _render_microbenchmark() -> dict[str, Any]:
    rng = np.random.default_rng(230)
    size = 256
    categories = [RasterCategory(value=v, color="#4fb3a0") for v in (0, 1, 2, 3)]
    configs = {
        "grayscale": (
            rng.integers(0, 2000, size=(size, size, 1), dtype="uint16"),
            RasterRenderConfig(mode="grayscale", display_min=0, display_max=2000),
            "uint16",
        ),
        "ramp_bilinear": (
            rng.random((size, size, 1), dtype=np.float32) * 100.0,
            RasterRenderConfig(mode="ramp", ramp="terrain", display_min=0, display_max=100, resampling="bilinear"),
            "float32",
        ),
        "categorical": (
            rng.integers(0, 4, size=(size, size, 1), dtype="uint8"),
            RasterRenderConfig(mode="categorical", categories=categories),
            "uint8",
        ),
        "rgb": (
            rng.integers(0, 256, size=(size, size, 3), dtype="uint8"),
            RasterRenderConfig(mode="rgb", bands=[0, 1, 2]),
            "uint8",
        ),
    }
    results = {}
    for name, (values, config, dtype) in configs.items():
        valid = np.ones_like(values, dtype=bool)
        # Warm up imports and caches once, then time 120 renders + PNG encodes.
        outcome = render_rgba(values, valid, config, dtype=dtype)
        encode_rgba(outcome.rgba)
        samples = []
        for _ in range(120):
            started = time.perf_counter()
            outcome = render_rgba(values, valid, config, dtype=dtype)
            body = encode_rgba(outcome.rgba)
            samples.append((time.perf_counter() - started) * 1000.0)
            if not body.startswith(b"\x89PNG"):
                raise RuntimeError("PNG encoding failed")
        samples.sort()
        results[name] = {
            "iterations": len(samples),
            "mean_ms": round(float(np.mean(samples)), 3),
            "p95_ms": round(float(np.percentile(samples, 95)), 3),
            "max_ms": round(float(np.max(samples)), 3),
            "png_bytes": len(body),
            "valid_pixels": outcome.valid_pixels,
        }
    return {"tile_size": size, "cases": results}


def main() -> int:
    report: dict[str, Any] = {
        "mission": "023",
        "date": "2026-12-18",
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "platform": platform.platform(),
            "processor": platform.processor(),
        },
        "note": (
            "Synthetic deterministic rasters near 20 E, 60 N (not real geography). "
            "Peak memory is tracemalloc Python allocation peak, not process RSS. "
            "Times are single-host wall-clock measurements on this environment."
        ),
        "cases": [],
    }
    with tempfile.TemporaryDirectory(prefix="terramap-m023-bench-") as tmpdir:
        tmp = Path(tmpdir)
        storage = FilesystemStorage(tmp / "storage")
        settings = _settings(tmp / "storage", budget_mb=64, cache_mb=8)

        # --- fixtures ------------------------------------------------------
        u8_path = tmp / "u8_512.tif"
        rr, cc = np.meshgrid(np.arange(512), np.arange(512), indexing="ij")
        u8_data = (((rr * 3 + cc * 5) % 250) + 1).astype("uint8")[:, :, None]
        _write_strips(u8_path, u8_data, pixel=0.0004, nodata=255.0)
        storage.put("bronze/bench/u8_512.tif", u8_path.read_bytes())

        u16_path = tmp / "u16_2048.tif"
        rows = np.arange(2048, dtype=np.uint32)[:, None]
        cols = np.arange(2048, dtype=np.uint32)[None, :]
        u16_data = ((rows * 7 + cols * 11) % 60000 + 1).astype("uint16")[:, :, None]
        del rows, cols
        _write_strips(u16_path, u16_data, pixel=0.0004, nodata=65535.0)
        storage.put("bronze/bench/u16_2048.tif", u16_path.read_bytes())
        del u16_data

        f32_path = tmp / "f32_2048.tif"
        rows = np.arange(2048, dtype=np.float32)[:, None]
        cols = np.arange(2048, dtype=np.float32)[None, :]
        f32_data = (rows * 0.05 + cols * 25.0).astype("float32")[:, :, None]
        del rows, cols
        _write_strips(f32_path, f32_data, pixel=0.0004, nodata=-9999.0)
        storage.put("bronze/bench/f32_2048.tif", f32_path.read_bytes())
        del f32_data

        rgb_path = tmp / "rgb_4096.tif"
        rgb_data = np.empty((4096, 4096, 3), dtype="uint8")
        row_scale = (np.arange(4096, dtype=np.uint32) * 255 // 4095).astype("uint8")
        col_scale = (np.arange(4096, dtype=np.uint32) * 255 // 4095).astype("uint8")
        rgb_data[:, :, 0] = col_scale[None, :]
        rgb_data[:, :, 1] = row_scale[:, None]
        rgb_data[:, :, 2] = ((row_scale[:, None].astype(np.uint16) + col_scale[None, :]) % 256).astype("uint8")
        rgb_data[0, 0, :] = 255
        _write_strips(rgb_path, rgb_data, pixel=0.0001, nodata=255.0)
        storage.put("bronze/bench/rgb_4096.tif", rgb_path.read_bytes())
        del rgb_data, row_scale, col_scale

        cat_path = tmp / "cat_1024.tif"
        rr, cc = np.meshgrid(np.arange(1024), np.arange(1024), indexing="ij")
        cat_data = (((rr // 64 + cc // 64) % 4) + 1).astype("uint16")[:, :, None]
        cat_data[0, :, 0] = 0
        _write_strips(cat_path, cat_data, pixel=0.0004, nodata=0.0)
        storage.put("bronze/bench/cat_1024.tif", cat_path.read_bytes())
        del rr, cc, cat_data

        # COG with internal overviews for the overview/budget case.
        rows = np.arange(2048, dtype=np.float32)[:, None]
        cols = np.arange(2048, dtype=np.float32)[None, :]
        cog_data = (rows * 0.05 + cols * 25.0).astype("float32")[:, :, None]
        del rows, cols
        cog_bytes = write_cog(
            cog_data,
            CogSpec(
                width=2048,
                height=2048,
                bands=1,
                dtype="float32",
                srid=4326,
                origin=ORIGIN,
                pixel_size=(0.0004, -0.0004),
                nodata=-9999.0,
                tile_size=256,
                overview_method="average",
                continuous=True,
            ),
        )
        cog_path = tmp / "cog_2048.tif"
        cog_path.write_bytes(cog_bytes)
        storage.put("bronze/bench/cog_2048.tif", cog_bytes)
        del cog_data

        # --- single-tile cases --------------------------------------------
        definitions = [
            {
                "name": "u8_512_30m_ramp",
                "key": "bronze/bench/u8_512.tif",
                "width": 512, "height": 512, "bands": 1, "dtype": "uint8",
                "pixel": 0.0004, "nodata": 255.0,
                "config": RasterRenderConfig(mode="ramp", ramp="terrain", display_min=0, display_max=255, resampling="bilinear"),
                "z": 12, "mode": "ramp", "resampling": "bilinear",
            },
            {
                "name": "u16_2048_30m_grayscale",
                "key": "bronze/bench/u16_2048.tif",
                "width": 2048, "height": 2048, "bands": 1, "dtype": "uint16",
                "pixel": 0.0004, "nodata": 65535.0,
                "config": RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=60000, resampling="nearest"),
                "z": 10, "mode": "grayscale", "resampling": "nearest",
            },
            {
                "name": "f32_2048_30m_bilinear",
                "key": "bronze/bench/f32_2048.tif",
                "width": 2048, "height": 2048, "bands": 1, "dtype": "float32",
                "pixel": 0.0004, "nodata": -9999.0,
                "config": RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=60000, resampling="bilinear"),
                "z": 10, "mode": "grayscale", "resampling": "bilinear",
            },
            {
                "name": "rgb_4096_10m_composite",
                "key": "bronze/bench/rgb_4096.tif",
                "width": 4096, "height": 4096, "bands": 3, "dtype": "uint8",
                "pixel": 0.0001, "nodata": 255.0,
                "config": RasterRenderConfig(mode="rgb", bands=[0, 1, 2], resampling="nearest"),
                "z": 11, "mode": "rgb", "resampling": "nearest",
            },
            {
                "name": "cat_1024_30m_nearest",
                "key": "bronze/bench/cat_1024.tif",
                "width": 1024, "height": 1024, "bands": 1, "dtype": "uint16",
                "pixel": 0.0004, "nodata": 0.0,
                "config": RasterRenderConfig(
                    mode="categorical",
                    categories=[RasterCategory(value=v, color="#4fb3a0") for v in (1, 2, 3, 4)],
                    resampling="nearest",
                ),
                "z": 11, "mode": "categorical", "resampling": "nearest",
            },
        ]
        for index, definition in enumerate(definitions):
            key = definition["key"]
            binding = _binding(
                storage, key,
                width=definition["width"], height=definition["height"],
                bands=definition["bands"], dtype=definition["dtype"],
                pixel=definition["pixel"], nodata=definition["nodata"],
                config=definition["config"],
                layer_id=f"bench-layer-{index}", asset_id=f"bench-asset-{index}",
            )
            lon = ORIGIN[0] + definition["width"] * definition["pixel"] / 2.0
            lat = ORIGIN[1] - definition["height"] * definition["pixel"] / 2.0
            x, y = _tile_xy(lon, lat, definition["z"])
            result, _ = _case_result(
                definition["name"],
                storage=storage, binding=binding, settings=settings,
                z=definition["z"], x=x, y=y,
                source_shape=[definition["height"], definition["width"], definition["bands"]],
                source_pixel_degree=definition["pixel"],
                mode=definition["mode"], resampling=definition["resampling"],
                fixture_bytes=Path(key).name and (tmp / Path(key).name).stat().st_size,
            )
            report["cases"].append(result)

        # --- overview selection under a 4 MB source budget ---------------
        reset_tile_cache()
        budget_settings = _settings(tmp / "storage", budget_mb=4, cache_mb=8)
        cog_binding = _binding(
            storage, "bronze/bench/cog_2048.tif",
            width=2048, height=2048, bands=1, dtype="float32",
            pixel=0.0004, nodata=-9999.0,
            config=RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=60000, resampling="bilinear"),
            asset_format="COG", layer_id="bench-cog", asset_id="bench-cog",
        )
        lon = ORIGIN[0] + 2048 * 0.0004 / 2.0
        lat = ORIGIN[1] - 2048 * 0.0004 / 2.0
        z = 7
        x, y = _tile_xy(lon, lat, z)
        cog_cache = TileCache(8 * 1024 * 1024)
        cog_result, cog_ms, cog_peak = _timed(
            lambda: render_raster_tile(
                storage, cog_binding, z=z, x=x, y=y, settings=budget_settings, cache=cog_cache
            )
        )
        if cog_result is None:
            raise RuntimeError("COG overview case returned no tile")
        report["overview_with_low_budget"] = {
            "budget_mb": 4,
            "tile": {"z": z, "x": x, "y": y},
            "source_shape": [2048, 2048, 1],
            "dtype": "float32",
            "full_window_estimate_mb": round(2048 * 2048 * 4 / (1024 * 1024), 2),
            "succeeded": True,
            "source_level": cog_result.source_level,
            "overview_count": cog_result.overview_count,
            "duration_ms": round(cog_result.duration_ms, 3),
            "wall_ms": round(cog_ms, 3),
            "peak_python_memory_mb": round(cog_peak, 3),
            "bytes_read": cog_result.bytes_read,
            "png_bytes": len(cog_result.body),
        }

        # --- explicit failure when no overview and budget is too small ---
        plain_binding = _binding(
            storage, "bronze/bench/f32_2048.tif",
            width=2048, height=2048, bands=1, dtype="float32",
            pixel=0.0004, nodata=-9999.0,
            config=RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=60000, resampling="bilinear"),
            layer_id="bench-limit", asset_id="bench-limit",
        )
        limit_failure: dict[str, Any] = {"budget_mb": 4, "tile": {"z": z, "x": x, "y": y}}
        try:
            render_raster_tile(
                storage, plain_binding, z=z, x=x, y=y,
                settings=budget_settings, cache=TileCache(1024 * 1024),
            )
            limit_failure.update({"refused": False})
        except AppError as error:
            limit_failure.update({
                "refused": True,
                "code": error.code,
                "status": error.status,
                "message": error.message,
                "leaks_storage_key": "bronze/" in error.message or "f32_2048" in error.message,
            })
        report["source_memory_limit"] = limit_failure

        # --- request-limit errors -----------------------------------------
        limit_checks = []
        for label, args in (
            ("zoom_above_max", (23, 0, 0)),
            ("x_out_of_range", (2, 4, 0)),
            ("y_out_of_range", (2, 0, 4)),
            ("negative", (2, -1, 0)),
        ):
            entry: dict[str, Any] = {"case": label, "args": list(args)}
            try:
                validate_coordinates(*args)
                entry.update({"refused": False})
            except AppError as error:
                entry.update({
                    "refused": True,
                    "code": error.code,
                    "status": error.status,
                    "message": error.message,
                })
            limit_checks.append(entry)
        # Outside-extent tile through the real renderer: None => API 404.
        outside = render_raster_tile(
            storage, plain_binding, z=2, x=0, y=0,
            settings=settings, cache=TileCache(1024 * 1024),
        )
        report["request_limits"] = {
            "coordinate_checks": limit_checks,
            "outside_extent_returns_none": outside is None,
        }

        # --- concurrent tile requests -------------------------------------
        reset_tile_cache()
        conc_binding = _binding(
            storage, "bronze/bench/u16_2048.tif",
            width=2048, height=2048, bands=1, dtype="uint16",
            pixel=0.0004, nodata=65535.0,
            config=RasterRenderConfig(mode="grayscale", band=0, display_min=0, display_max=60000, resampling="nearest"),
            layer_id="bench-concurrent", asset_id="bench-concurrent",
        )
        z = 10
        cx, cy = _tile_xy(lon, lat, z)
        tiles = [(z, cx + dx, cy + dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1)]
        conc_cache = TileCache(8 * 1024 * 1024)
        results_lock = threading.Lock()
        outcomes: list[dict[str, Any]] = []

        def fetch(tile: tuple[int, int, int]) -> None:
            tz, tx, ty = tile
            started = time.perf_counter()
            try:
                result = render_raster_tile(
                    storage, conc_binding, z=tz, x=tx, y=ty,
                    settings=settings, cache=conc_cache,
                )
                local = {
                    "tile": list(tile),
                    "ok": result is not None,
                    "cache_hit": bool(result and result.cache_hit),
                    "duration_ms": round((time.perf_counter() - started) * 1000.0, 3),
                    "source_level": result.source_level if result else None,
                    "png_bytes": len(result.body) if result else 0,
                }
            except Exception as error:  # noqa: BLE001 - recorded for the report
                local = {"tile": list(tile), "ok": False, "error": f"{type(error).__name__}: {error}"}
            with results_lock:
                outcomes.append(local)

        workers = 4
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(fetch, tiles))
        cold_wall_ms = (time.perf_counter() - started) * 1000.0
        cold_outcomes = list(outcomes)
        outcomes.clear()
        started = time.perf_counter()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            list(pool.map(fetch, tiles))
        warm_wall_ms = (time.perf_counter() - started) * 1000.0
        warm_outcomes = list(outcomes)
        report["concurrency"] = {
            "workers": workers,
            "tiles_requested": len(tiles),
            "cold": {
                "wall_ms": round(cold_wall_ms, 3),
                "tiles_per_second": round(len(tiles) / (cold_wall_ms / 1000.0), 3),
                "successful": sum(1 for item in cold_outcomes if item.get("ok")),
                "cache_hits": sum(1 for item in cold_outcomes if item.get("cache_hit")),
                "outcomes": sorted(cold_outcomes, key=lambda item: item["tile"]),
            },
            "warm": {
                "wall_ms": round(warm_wall_ms, 3),
                "tiles_per_second": round(len(tiles) / (warm_wall_ms / 1000.0), 3),
                "successful": sum(1 for item in warm_outcomes if item.get("ok")),
                "cache_hits": sum(1 for item in warm_outcomes if item.get("cache_hit")),
                "outcomes": sorted(warm_outcomes, key=lambda item: item["tile"]),
            },
            "cache": conc_cache.stats(),
        }

        # --- render + PNG encoding microbenchmark -------------------------
        report["render_encode_microbench"] = _render_microbenchmark()

        # --- operational ceilings -----------------------------------------
        report["operational_notes"] = {
            "tile_size_pixels": 256,
            "cache_bounded_by": "TERRAMAP_RASTER_TILE_CACHE_MB (LRU, process-local)",
            "source_read_budget": "TERRAMAP_RASTER_TILE_MEMORY_BUDGET_MB (overview preferred; refusal otherwise)",
            "max_zoom": 22,
            "deferred": [
                "no distributed cache (Redis) introduced; single-process cache only",
                "no pre-generation or CDN; on-demand synchronous rendering",
                "large rasters without internal overviews above the source budget are refused",
            ],
        }

    out = QUALITY / "mission-023-bench.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = {
        "cases": [
            {
                "case": item["case"],
                "cold_ms": item["cold"]["duration_ms"],
                "warm_ms": item["warm"]["duration_ms"],
                "cold_peak_mb": item["cold"]["peak_python_memory_mb"],
                "cold_bytes_read": item["cold"]["bytes_read"],
                "warm_rps": item["warm_repeat_throughput"]["requests_per_second"],
            }
            for item in report["cases"]
        ],
        "overview": report["overview_with_low_budget"],
        "limit": report["source_memory_limit"],
        "concurrency_cold_success": report["concurrency"]["cold"]["successful"],
        "json": str(out),
    }
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
