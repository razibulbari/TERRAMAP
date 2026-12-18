"""Mission 022 independent validation of the NumPy raster pipeline.

This script uses GDAL through rasterio and rio-cogeo as independent reference
tools in a disposable development environment only. Neither library is imported
by the production application and neither is a production dependency.

It checks:

1. Synthetic tile read-back with rasterio versus TERRAMAP's stored arrays,
   geotransform, CRS and NoData.
2. Mosaic pixels and grid against a numpy reference built from rasterio reads.
3. Nearest and bilinear reprojection against ``rasterio.warp.reproject``.
4. COG structure with ``rio_cogeo.cog_validate`` and pixel round-trip.
5. Exact windowed statistics and categorical histograms against rasterio reads.
6. NoData and gap behaviour in mosaics and reprojection.

Run with an environment that has rasterio, rio-cogeo and tifffile installed:

    python backend/scripts/mission022_validation.py
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import platform
import sys
import tempfile
from pathlib import Path

import numpy as np

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.modules.ingestion.pixels import open_raster_bytes  # noqa: E402
from app.modules.ingestion.raster import inspect_geotiff  # noqa: E402
from app.modules.ingestion.raster_ops import (  # noqa: E402
    sampled_statistics,
    windowed_statistics,
)
from app.modules.processing.cog import CogSpec, write_cog  # noqa: E402
from app.modules.processing.mosaic import plan_mosaic, read_mosaic_window  # noqa: E402
from app.modules.processing.resample import (  # noqa: E402
    plan_reprojection,
    reproject_window,
)
from app.modules.processing.writer import GeoTiffSpec, StreamingGeoTiffWriter  # noqa: E402

import rasterio  # noqa: E402
from rasterio.crs import CRS as RioCRS  # noqa: E402
from rasterio.transform import Affine  # noqa: E402
from rasterio.warp import Resampling, reproject, transform as warp_transform  # noqa: E402
from rasterio.windows import from_bounds  # noqa: E402
from rio_cogeo.cogeo import cog_validate  # noqa: E402
import tifffile  # noqa: E402

ORIGIN_X = 500000.0
ORIGIN_Y = 2500000.0
PIXEL = 30.0
SRID = 32646
NODATA_U8 = 255.0
NODATA_F32 = -9999.0


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def write_tile(
    path: Path,
    data: np.ndarray,
    *,
    origin: tuple[float, float],
    pixel: float,
    srid: int,
    nodata: float | None,
    strip_rows: int | None = None,
) -> bytes:
    rows, cols, bands = data.shape
    spec = GeoTiffSpec(
        width=cols,
        height=rows,
        bands=bands,
        dtype=str(data.dtype),
        srid=srid,
        origin=origin,
        pixel_size=(pixel, -pixel),
        nodata=nodata,
        strip_rows=min(strip_rows or rows, rows),
    )
    buffer = io.BytesIO()
    writer = StreamingGeoTiffWriter(buffer, spec)
    for start in range(0, rows, spec.strip_rows):
        writer.write_rows(data[start:start + spec.strip_rows])
    writer.close()
    payload = buffer.getvalue()
    path.write_bytes(payload)
    return payload


class SourceInput:
    """Minimal raster input matching the processing module protocol."""

    def __init__(self, asset_id: str, payload: bytes, *, width: int, height: int, bands: int,
                 dtype: str, origin: tuple[float, float], pixel_size: tuple[float, float],
                 srid: int, nodata: float | None) -> None:
        self.asset_id = asset_id
        self.width = width
        self.height = height
        self.bands = bands
        self.dtype = dtype
        self.origin = origin
        self.pixel_size = pixel_size
        self.crs_srid = srid
        self.nodata = nodata
        self.bytes_read = 0
        self.reader = open_raster_bytes(payload)

    def read(self, column, row, width, height, *, level=0, bands=None):
        block = self.reader.read_window(column, row, width, height, level=level, bands=bands)
        self.bytes_read += block.bytes_read
        return block


def make_sources(tmp: Path, rng: np.random.Generator):
    # Categorical left and right tiles overlap by 12 columns (40 rows x 12).
    left_cat = rng.integers(1, 6, size=(40, 64, 1), dtype="uint8")
    right_cat = rng.integers(1, 6, size=(40, 40, 1), dtype="uint8")
    left_cat[0, 0, 0] = int(NODATA_U8)
    right_cat[7, 3, 0] = int(NODATA_U8)
    left_cat[20, 60, 0] = int(NODATA_U8)  # inside the overlap
    left_cat_payload = write_tile(
        tmp / "left_cat.tif", left_cat, origin=(ORIGIN_X, ORIGIN_Y), pixel=PIXEL,
        srid=SRID, nodata=NODATA_U8,
    )
    right_origin = (ORIGIN_X + 52 * PIXEL, ORIGIN_Y)  # right starts at column 52
    right_cat_payload = write_tile(
        tmp / "right_cat.tif", right_cat, origin=right_origin, pixel=PIXEL,
        srid=SRID, nodata=NODATA_U8,
    )
    left = SourceInput(
        "left", left_cat_payload, width=64, height=40, bands=1, dtype="uint8",
        origin=(ORIGIN_X, ORIGIN_Y), pixel_size=(PIXEL, -PIXEL), srid=SRID,
        nodata=NODATA_U8,
    )
    right = SourceInput(
        "right", right_cat_payload, width=40, height=40, bands=1, dtype="uint8",
        origin=right_origin, pixel_size=(PIXEL, -PIXEL), srid=SRID, nodata=NODATA_U8,
    )

    # Continuous float plane with NoData at the corners and one interior pixel.
    rows, cols = 48, 64
    rr, cc = np.meshgrid(np.arange(rows), np.arange(cols), indexing="ij")
    plane = (250.0 + 0.75 * cc + 1.5 * rr).astype("float32")[:, :, np.newaxis]
    plane[0, 0, 0] = NODATA_F32
    plane[-1, -1, 0] = NODATA_F32
    plane[24, 32, 0] = NODATA_F32
    plane_payload = write_tile(
        tmp / "plane.tif", plane, origin=(ORIGIN_X, ORIGIN_Y), pixel=PIXEL,
        srid=SRID, nodata=NODATA_F32, strip_rows=11,
    )
    continuous = SourceInput(
        "plane", plane_payload, width=cols, height=rows, bands=1, dtype="float32",
        origin=(ORIGIN_X, ORIGIN_Y), pixel_size=(PIXEL, -PIXEL), srid=SRID,
        nodata=NODATA_F32,
    )
    return left, right, continuous, {
        "left_cat_sha256": sha256(left_cat_payload),
        "right_cat_sha256": sha256(right_cat_payload),
        "plane_sha256": sha256(plane_payload),
    }


def check_tile_readback(tmp: Path) -> dict:
    left_path = tmp / "left_cat.tif"
    with rasterio.open(left_path) as ds:
        array = ds.read(1)
        meta = {
            "width": ds.width,
            "height": ds.height,
            "count": ds.count,
            "dtype": ds.dtypes[0],
            "crs": ds.crs.to_string(),
            "transform": [ds.transform.a, ds.transform.b, ds.transform.c,
                          ds.transform.d, ds.transform.e, ds.transform.f],
            "nodata": ds.nodata,
        }
    from app.modules.ingestion.pixels import open_raster_bytes

    reader = open_raster_bytes(left_path.read_bytes())
    block = reader.read_window(0, 0, reader.width, reader.height)
    app = block.data[:, :, 0]
    checks = {
        "shape": meta["width"] == 64 and meta["height"] == 40 and meta["count"] == 1,
        "dtype": meta["dtype"] == "uint8",
        "crs": meta["crs"] == "EPSG:32646",
        "transform": meta["transform"] == [PIXEL, 0.0, ORIGIN_X, 0.0, -PIXEL, ORIGIN_Y],
        "nodata": meta["nodata"] == NODATA_U8,
        "pixels_equal": bool(np.array_equal(array, app)),
    }
    return {"tool": f"rasterio {rasterio.__version__} / GDAL {rasterio.__gdal_version__}",
            "metadata": meta, "pixel_mismatches": int(np.count_nonzero(array != app)),
            "checks": checks, "passed": all(checks.values())}


def check_mosaic(tmp: Path, left: SourceInput, right: SourceInput, rng: np.random.Generator) -> dict:
    plan = plan_mosaic([left, right], policy="first", output_nodata=NODATA_U8)
    window = read_mosaic_window(
        plan, column=0, row=0, width=plan.width, height=plan.height
    )
    ours = window.data[:, :, 0]
    left_vals = left.reader.read_window(0, 0, left.width, left.height).data[:, :, 0]
    right_vals = right.reader.read_window(0, 0, right.width, right.height).data[:, :, 0]

    # Independent reference: use rasterio to read transforms and arrays, then
    # compose the same "first valid" policy from metadata.
    with rasterio.open(tmp / "left_cat.tif") as ds_left, rasterio.open(tmp / "right_cat.tif") as ds_right:
        left_r = ds_left.read(1)
        right_r = ds_right.read(1)
        left_transform = ds_left.transform
        right_transform = ds_right.transform
        nodata_left = ds_left.nodata
        nodata_right = ds_right.nodata
        assert ds_left.crs.to_epsg() == SRID and ds_right.crs.to_epsg() == SRID
        ref = np.full((plan.height, plan.width), nodata_left, dtype="uint8")
        filled = np.zeros((plan.height, plan.width), dtype=bool)
        for arr, transform, nodata in (
            (left_r, left_transform, nodata_left),
            (right_r, right_transform, nodata_right),
        ):
            col_off = int(round((transform.c - plan.origin[0]) / plan.pixel_size[0]))
            row_off = int(round((transform.f - plan.origin[1]) / plan.pixel_size[1]))
            valid = arr != nodata
            target = ref[row_off:row_off + arr.shape[0], col_off:col_off + arr.shape[1]]
            target_filled = filled[row_off:row_off + arr.shape[0], col_off:col_off + arr.shape[1]]
            take = valid & ~target_filled
            target[take] = arr[take]
            target_filled |= valid

    checks = {
        "dimensions": (plan.width, plan.height) == (92, 40),
        "pixels_equal_reference": bool(np.array_equal(ours, ref)),
        "overlap_pixels": window.overlap_pixels == 40 * 12 - 2,  # two NoData pixels inside overlap
        "coverage_complete": plan.coverage_complete is True,
        "nodata_preserved": int(ours[0, 0]) == 255,
    }
    return {
        "tool": "numpy reference built from rasterio reads",
        "plan": {"origin": list(plan.origin), "pixel_size": list(plan.pixel_size),
                 "width": plan.width, "height": plan.height,
                 "overlap_pixels": window.overlap_pixels,
                 "covered_pixels": window.covered_pixels,
                 "uncovered_pixels": window.uncovered_pixels},
        "pixel_mismatches": int(np.count_nonzero(ours != ref)),
        "checks": checks,
        "passed": all(checks.values()),
    }


def check_mosaic_gap(tmp: Path, left: SourceInput, rng: np.random.Generator) -> dict:
    # A tile separated by a gap of 4 columns from the left tile.
    gap_right = rng.integers(1, 6, size=(40, 20, 1), dtype="uint8")
    origin = (ORIGIN_X + 68 * PIXEL, ORIGIN_Y)
    payload = write_tile(
        tmp / "gap_right.tif", gap_right, origin=origin, pixel=PIXEL, srid=SRID,
        nodata=NODATA_U8,
    )
    gap = SourceInput(
        "gap", payload, width=20, height=40, bands=1, dtype="uint8",
        origin=origin, pixel_size=(PIXEL, -PIXEL), srid=SRID, nodata=NODATA_U8,
    )
    plan = plan_mosaic([left, gap], policy="first", output_nodata=NODATA_U8)
    window = read_mosaic_window(
        plan, column=0, row=0, width=plan.width, height=plan.height
    ).data[:, :, 0]
    full = read_mosaic_window(plan, column=0, row=0, width=plan.width, height=plan.height)
    gap_cols = window[:, 64:68]
    uncovered_expected = 40 * 4 + 2  # gap columns + two NoData pixels in the left tile
    checks = {
        "coverage_incomplete": plan.coverage_complete is False,
        "gap_pixels": full.uncovered_pixels == uncovered_expected,
        "gap_is_nodata": bool(np.all(gap_cols == 255)),
        "gap_not_zero": bool(np.all(gap_cols != 0)),
    }
    return {
        "plan": {"width": plan.width, "height": plan.height},
        "window": full.describe(),
        "expected_uncovered_pixels": uncovered_expected,
        "checks": checks, "passed": all(checks.values()),
    }


def check_reprojection(tmp: Path, continuous: SourceInput) -> dict:
    results = {}
    for method, categorical, resampling in (
        ("nearest", True, Resampling.nearest),
        ("bilinear", False, Resampling.bilinear),
    ):
        plan = plan_reprojection(
            continuous, target_srid=4326, resolution=(0.0004, 0.0004),
            method=method, categorical=categorical,
        )
        ours = reproject_window(
            plan, continuous, column=0, row=0, width=plan.width, height=plan.height
        )[:, :, 0]
        with rasterio.open(tmp / "plane.tif") as ds:
            reference = np.full((plan.height, plan.width), NODATA_F32, dtype="float32")
            reproject(
                source=rasterio.band(ds, 1), destination=reference,
                src_transform=ds.transform, src_crs=ds.crs,
                src_nodata=NODATA_F32,
                dst_transform=Affine(plan.pixel_size[0], 0, plan.origin[0],
                                     0, plan.pixel_size[1], plan.origin[1]),
                dst_crs=RioCRS.from_epsg(plan.target_srid),
                dst_nodata=NODATA_F32, resampling=resampling,
            )
        ours_nodata = ours == NODATA_F32
        ref_nodata = reference == NODATA_F32
        both_valid = (~ours_nodata) & (~ref_nodata)
        diff = np.abs(ours[both_valid].astype("float64") - reference[both_valid].astype("float64"))
        max_diff = float(diff.max()) if diff.size else None
        mean_diff = float(diff.mean()) if diff.size else None
        mismatch_pixels = int(np.count_nonzero(ours != reference))
        # Nearest must match exactly. Bilinear is also checked against the
        # analytic plane; GDAL's approximate warp transformer differs slightly
        # (recorded as an observed difference, not hidden).
        analytic_max = None
        if method == "bilinear":
            from pyproj import Transformer

            inv = Transformer.from_crs(4326, SRID, always_xy=True)
            out_cols, out_rows = np.meshgrid(
                np.arange(plan.width, dtype=np.float64),
                np.arange(plan.height, dtype=np.float64),
            )
            xs = plan.origin[0] + (out_cols + 0.5) * plan.pixel_size[0]
            ys = plan.origin[1] + (out_rows + 0.5) * plan.pixel_size[1]
            tx, ty = inv.transform(xs, ys)
            src_c = (np.asarray(tx) - ORIGIN_X) / PIXEL - 0.5
            src_r = (np.asarray(ty) - ORIGIN_Y) / (-PIXEL) - 0.5
            base_c = np.floor(src_c).astype(int)
            base_r = np.floor(src_r).astype(int)
            inside = (
                (base_c >= 0) & (base_c + 1 < 64)
                & (base_r >= 0) & (base_r + 1 < 48)
            )
            nodata_pixels = {(0, 0), (47, 63), (24, 32)}
            for dr in (0, 1):
                for dc in (0, 1):
                    inside &= np.vectorize(
                        lambda r, c: (int(r), int(c)) not in nodata_pixels
                    )(base_r + dr, base_c + dc)
            expected_plane = 250.0 + 0.75 * src_c + 1.5 * src_r
            diff_plane = np.abs(ours.astype(np.float64) - expected_plane)
            analytic_max = float(diff_plane[inside].max()) if inside.any() else None
        tolerance = 0.0 if method == "nearest" else 0.5
        passed = (
            bool(np.array_equal(ours_nodata, ref_nodata))
            and max_diff is not None
            and max_diff <= tolerance
            and (method != "bilinear" or (analytic_max is not None and analytic_max <= 1e-3))
        )
        # Independent centre check: pyproj and rasterio.warp.transform agree.
        centre_x = plan.origin[0] + (plan.width / 2) * plan.pixel_size[0]
        centre_y = plan.origin[1] + (plan.height / 2) * plan.pixel_size[1]
        from pyproj import Transformer

        py_x, py_y = Transformer.from_crs(SRID, 4326, always_xy=True).transform(centre_x, centre_y)
        rio_x, rio_y = warp_transform(RioCRS.from_epsg(SRID), RioCRS.from_epsg(4326), [centre_x], [centre_y])
        centre_error = [abs(py_x - rio_x[0]), abs(py_y - rio_y[0])]
        results[method] = {
            "reference": f"rasterio.warp.reproject ({resampling.name})",
            "width": plan.width, "height": plan.height,
            "origin": list(plan.origin), "pixel_size": list(plan.pixel_size),
            "ours_nodata_pixels": int(ours_nodata.sum()),
            "reference_nodata_pixels": int(ref_nodata.sum()),
            "mismatch_pixels": mismatch_pixels,
            "valid_compared": int(both_valid.sum()),
            "max_absolute_difference_vs_gdal": max_diff,
            "mean_absolute_difference_vs_gdal": mean_diff,
            "gdal_tolerance": tolerance,
            "analytic_plane_max_difference": analytic_max,
            "analytic_plane_valid_compared": int(inside.sum()) if method == "bilinear" else None,
            "centre_transform_error_degrees": centre_error,
            "checks": {
                "nodata_mask_equal": bool(np.array_equal(ours_nodata, ref_nodata)),
                "within_gdal_tolerance": bool(max_diff is not None and max_diff <= tolerance),
                "analytic_plane": bool(method != "bilinear" or (analytic_max is not None and analytic_max <= 1e-3)),
                "centre_transform": max(centre_error) < 1e-12,
            },
            "passed": bool(passed and max(centre_error) < 1e-12),
        }
    return results


def check_cog(tmp: Path, rng: np.random.Generator) -> dict:
    rows, cols = 64, 48
    cat = rng.integers(1, 6, size=(rows, cols, 1), dtype="uint8")
    cat[0, 0, 0] = int(NODATA_U8)
    cat[31, 20, 0] = int(NODATA_U8)
    float_data = (
        100.0 + np.arange(rows * cols, dtype="float32").reshape(rows, cols, 1) * 0.125
    )
    float_data[0, 0, 0] = NODATA_F32
    float_data[-1, -1, 0] = NODATA_F32
    results = {}
    for label, data, method, continuous, nodata in (
        ("categorical", cat, "nearest", False, NODATA_U8),
        ("continuous", float_data, "average", True, NODATA_F32),
    ):
        spec = CogSpec(
            width=cols, height=rows, bands=1, dtype=str(data.dtype), srid=SRID,
            origin=(ORIGIN_X, ORIGIN_Y), pixel_size=(PIXEL, -PIXEL), nodata=nodata,
            tile_size=16, overview_method=method, continuous=continuous,
        )
        payload = write_cog(data, spec)
        path = tmp / f"output_{label}.tif"
        path.write_bytes(payload)
        valid, errors, warnings = cog_validate(str(path), strict=True)
        with rasterio.open(path) as ds:
            main = ds.read(1)
            overviews = ds.overviews(1)
            factor_list = overviews
            overview_data = [ds.read(1, out_shape=(max(1, rows // f), max(1, cols // f)), resampling=Resampling.nearest) for f in overviews]
            meta = {
                "width": ds.width, "height": ds.height, "count": ds.count,
                "dtype": ds.dtypes[0], "crs": ds.crs.to_string(),
                "block_shapes": list(ds.block_shapes),
                "overviews": overviews,
                "nodata": ds.nodata,
                "transform": [ds.transform.a, ds.transform.b, ds.transform.c,
                              ds.transform.d, ds.transform.e, ds.transform.f],
            }
        inspection = inspect_geotiff(payload)
        checks = {
            "rio_cogeo_valid": bool(valid),
            "pixel_roundtrip": bool(np.array_equal(main, data[:, :, 0])),
            "crs": meta["crs"] == "EPSG:32646",
            "tiled": all(shape[0] == 16 and shape[1] == 16 for shape in meta["block_shapes"]),
            "has_overviews": len(meta["overviews"]) >= 1,
            "header_before_data": inspection.header_before_data is True,
            "nodata_tag": meta["nodata"] == nodata,
        }
        results[label] = {
            "reference": "rio-cogeo cog_validate(strict=True) + rasterio/GDAL read",
            "size_bytes": len(payload),
            "sha256": sha256(payload),
            "metadata": meta,
            "inspection": {
                "header_before_data": inspection.header_before_data,
                "tile_size": getattr(inspection, "tile_width", None),
                "overview_count": inspection.overview_count,
                "compression": inspection.compression,
            },
            "rio_cogeo_errors": errors,
            "rio_cogeo_warnings": warnings,
            "checks": checks,
            "passed": all(checks.values()),
        }
    return results


def check_statistics(tmp: Path, continuous: SourceInput) -> dict:
    exact = windowed_statistics(continuous.reader, window_size=17, histogram=True, backend="numpy")
    band = exact["bands"][0]
    with rasterio.open(tmp / "plane.tif") as ds:
        arr = ds.read(1)
        valid = arr[(arr != ds.nodata) & np.isfinite(arr)].astype("float64")
        values = arr[(arr != ds.nodata) & np.isfinite(arr)].astype("float64")
        unique, counts = np.unique(values, return_counts=True)
    hist = {float(item["value"]): int(item["count"]) for item in band["histogram"]["bins"]}
    ref_hist = {float(v): int(c) for v, c in zip(unique, counts)}
    sampled = sampled_statistics(continuous.reader, sample_step=5)
    checks = {
        "exact_flag": exact["exact"] is True,
        "valid_count": band["valid"] == int(valid.size),
        "nodata_count": band["nodata"] == 3,
        "min": math.isclose(band["minimum"], float(valid.min()), rel_tol=0, abs_tol=1e-9),
        "max": math.isclose(band["maximum"], float(valid.max()), rel_tol=0, abs_tol=1e-9),
        "mean": math.isclose(band["mean"], float(valid.mean()), rel_tol=0, abs_tol=1e-9),
        "stddev": math.isclose(band["stddev"], float(valid.std(ddof=0)), rel_tol=0, abs_tol=1e-9),
        "histogram": hist == ref_hist,
        "sampled_estimated": sampled.get("estimated") is True,
        "sampled_distinct": sampled.get("estimated") is True and exact.get("exact") is True,
    }
    return {
        "reference": "rasterio main-band read + numpy float64 statistics",
        "expected": {
            "valid": int(valid.size), "nodata": 3,
            "minimum": float(valid.min()), "maximum": float(valid.max()),
            "mean": float(valid.mean()), "stddev": float(valid.std(ddof=0)),
            "distinct_values": len(ref_hist),
        },
        "actual": {
            "valid": band["valid"], "nodata": band["nodata"],
            "minimum": band["minimum"], "maximum": band["maximum"],
            "mean": band["mean"], "stddev": band["stddev"],
            "method": exact.get("method"),
        },
        "checks": checks,
        "passed": all(checks.values()),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", default=str(BACKEND.parent / "docs" / "quality" / "mission-022-validation.json"))
    args = parser.parse_args()
    rng = np.random.default_rng(22022)
    report: dict = {
        "mission": "022",
        "date": "2026-12-17",
        "purpose": "Independent raster validation with GDAL/rasterio and rio-cogeo",
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "rasterio": rasterio.__version__,
            "gdal": rasterio.__gdal_version__,
            "tifffile": tifffile.__version__,
        },
        "production_dependency_note": "rasterio, GDAL and rio-cogeo are test-only reference tools; the application imports none of them.",
    }
    passed = True
    with tempfile.TemporaryDirectory(prefix="terramap-m022-val-") as tmpdir:
        tmp = Path(tmpdir)
        left, right, continuous, fixture_hashes = make_sources(tmp, rng)
        report["fixtures"] = fixture_hashes
        report["tile_readback"] = check_tile_readback(tmp)
        report["mosaic"] = check_mosaic(tmp, left, right, rng)
        report["mosaic_gap"] = check_mosaic_gap(tmp, left, rng)
        report["reprojection"] = check_reprojection(tmp, continuous)
        report["cog"] = check_cog(tmp, rng)
        report["statistics"] = check_statistics(tmp, continuous)
    report["passed"] = bool(
        report["tile_readback"]["passed"]
        and report["mosaic"]["passed"]
        and report["mosaic_gap"]["passed"]
        and all(item["passed"] for item in report["reprojection"].values())
        and all(item["passed"] for item in report["cog"].values())
        and report["statistics"]["passed"]
    )
    out = Path(args.json)
    out.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    summary = {
        "passed": report["passed"],
        "tile_readback": report["tile_readback"]["passed"],
        "mosaic": report["mosaic"]["passed"],
        "mosaic_gap": report["mosaic_gap"]["passed"],
        "reprojection": {k: v["passed"] for k, v in report["reprojection"].items()},
        "cog": {k: v["passed"] for k, v in report["cog"].items()},
        "statistics": report["statistics"]["passed"],
        "json": str(out),
    }
    print(json.dumps(summary, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
