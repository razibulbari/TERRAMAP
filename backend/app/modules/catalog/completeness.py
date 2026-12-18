"""Expected asset manifests and dataset-version completeness.

A dataset version is one logical release; its physical files are assets. The
manifest declares the expected inventory. The evaluator never invents missing
tiles, and keeps technical qualification separate from licence permission.
"""

from __future__ import annotations

import re
import uuid
from datetime import date
from pathlib import Path
from typing import Any, Mapping

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.errors import ValidationError
from app.modules.catalog.models import Asset, DatasetVersion, RasterProfile

SCHEMA_VERSION = 1
RASTER_DTYPES = (
    "uint8",
    "uint16",
    "uint32",
    "int8",
    "int16",
    "int32",
    "float32",
    "float64",
)
MANIFEST_ROLES = (
    "raw",
    "primary",
    "tile",
    "metadata",
    "auxiliary",
    "georeferencing",
    "documentation",
    "preview",
)
SOURCE_ASSET_ROLES = MANIFEST_ROLES
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,79}$")
_FILENAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,299}$")
_TOP_KEYS = {"schema_version", "expected_assets", "coverage_bbox_4326", "notes"}
_ENTRY_KEYS = {
    "asset_key", "role", "required", "tile_id", "expected_filename",
    "expected_sha256", "expected_size_bytes", "crs_srid", "bbox_4326",
    "resolution_m", "product_version", "acquisition_date",
    # Raster-specific metadata (Mission 022). Optional so existing manifests and
    # non-raster assets keep working unchanged.
    "width", "height", "bands", "dtype", "nodata", "pixel_size", "origin",
    "pixel_interpretation",
}


def _valid_bbox(value: Any) -> bool:
    if not isinstance(value, (list, tuple)) or len(value) != 4:
        return False
    try:
        west, south, east, north = (float(item) for item in value)
    except (TypeError, ValueError):
        return False
    return -180.0 <= west < east <= 180.0 and -90.0 <= south < north <= 90.0


def validate_asset_manifest(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Validate and normalise a manifest. Raise ValidationError on any error."""
    errors: list[dict[str, str]] = []

    def error(field: str, message: str) -> None:
        errors.append({"field": field, "message": message})

    if not isinstance(manifest, Mapping):
        raise ValidationError("asset manifest must be an object")
    if sorted(set(manifest) - _TOP_KEYS):
        error("manifest", "unknown field(s): " + ", ".join(sorted(set(manifest) - _TOP_KEYS)))
    if manifest.get("schema_version") != SCHEMA_VERSION:
        error("schema_version", f"must be {SCHEMA_VERSION}")
    entries = manifest.get("expected_assets")
    if not isinstance(entries, list) or not entries:
        error("expected_assets", "must be a non-empty list")
        entries = []
    if len(entries) > 10_000:
        error("expected_assets", "at most 10000 entries are allowed")
    if manifest.get("coverage_bbox_4326") is not None and not _valid_bbox(
        manifest["coverage_bbox_4326"]
    ):
        error("coverage_bbox_4326", "must be [west, south, east, north] in EPSG:4326")
    if manifest.get("notes") is not None and (
        not isinstance(manifest["notes"], str) or len(manifest["notes"]) > 2000
    ):
        error("notes", "must be text of at most 2000 characters")

    normalised: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    seen_tiles: set[str] = set()
    seen_files: set[str] = set()
    seen_hashes: set[str] = set()
    required_count = 0
    for index, raw in enumerate(entries):
        prefix = f"expected_assets[{index}]"
        if not isinstance(raw, Mapping):
            error(prefix, "must be an object")
            continue
        if sorted(set(raw) - _ENTRY_KEYS):
            error(prefix, "unknown field(s): " + ", ".join(sorted(set(raw) - _ENTRY_KEYS)))
        key = raw.get("asset_key")
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            error(f"{prefix}.asset_key", "required: 1-80 letters, digits or . _ : -")
            continue
        if key.casefold() in seen_keys:
            error(f"{prefix}.asset_key", f"duplicate asset_key '{key}'")
        seen_keys.add(key.casefold())
        role = raw.get("role")
        if role not in MANIFEST_ROLES:
            error(f"{prefix}.role", "must be one of " + ", ".join(MANIFEST_ROLES))
        required = raw.get("required", True)
        if not isinstance(required, bool):
            error(f"{prefix}.required", "must be a boolean")
            required = True
        required_count += int(required)
        item: dict[str, Any] = {"asset_key": key, "role": role, "required": required}

        for field, pattern in (("tile_id", _KEY), ("expected_filename", _FILENAME)):
            value = raw.get(field)
            if value is None:
                continue
            if not isinstance(value, str) or not pattern.fullmatch(value):
                error(f"{prefix}.{field}", "invalid identifier or path supplied")
                continue
            seen = seen_tiles if field == "tile_id" else seen_files
            if value.casefold() in seen:
                error(f"{prefix}.{field}", f"duplicate {field} '{value}'")
            else:
                seen.add(value.casefold())
                item[field] = value

        checksum = raw.get("expected_sha256")
        if checksum is not None:
            if not isinstance(checksum, str) or not _SHA256.fullmatch(checksum):
                error(f"{prefix}.expected_sha256", "must be 64 lowercase hex characters")
            elif checksum in seen_hashes:
                error(f"{prefix}.expected_sha256", "duplicate checksum")
            else:
                seen_hashes.add(checksum)
                item["expected_sha256"] = checksum

        size = raw.get("expected_size_bytes")
        if size is not None:
            if not isinstance(size, int) or isinstance(size, bool) or size <= 0:
                error(f"{prefix}.expected_size_bytes", "must be a positive integer")
            else:
                item["expected_size_bytes"] = size
        srid = raw.get("crs_srid")
        if srid is not None:
            if not isinstance(srid, int) or isinstance(srid, bool) or srid <= 0:
                error(f"{prefix}.crs_srid", "must be a positive integer")
            else:
                item["crs_srid"] = srid
        bbox = raw.get("bbox_4326")
        if bbox is not None:
            if not _valid_bbox(bbox):
                error(f"{prefix}.bbox_4326", "must be [west, south, east, north] in EPSG:4326")
            else:
                item["bbox_4326"] = [float(value) for value in bbox]
        resolution = raw.get("resolution_m")
        if resolution is not None:
            if (
                not isinstance(resolution, (int, float))
                or isinstance(resolution, bool)
                or float(resolution) <= 0
            ):
                error(f"{prefix}.resolution_m", "must be a positive number")
            else:
                item["resolution_m"] = float(resolution)
        product_version = raw.get("product_version")
        if product_version is not None:
            if not isinstance(product_version, str) or not product_version.strip() or len(product_version) > 80:
                error(f"{prefix}.product_version", "must be 1-80 characters")
            else:
                item["product_version"] = product_version.strip()
        acquired = raw.get("acquisition_date")
        if acquired is not None:
            parsed = acquired.isoformat() if isinstance(acquired, date) else None
            if parsed is None and isinstance(acquired, str):
                try:
                    parsed = date.fromisoformat(acquired).isoformat()
                except ValueError:
                    pass
            if parsed is None:
                error(f"{prefix}.acquisition_date", "must be an ISO date (YYYY-MM-DD)")
            else:
                item["acquisition_date"] = parsed

        for field in ("width", "height", "bands"):
            value = raw.get(field)
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
                error(f"{prefix}.{field}", "must be a positive integer")
            else:
                item[field] = value
        dtype = raw.get("dtype")
        if dtype is not None:
            if dtype not in RASTER_DTYPES:
                error(f"{prefix}.dtype", "must be one of " + ", ".join(RASTER_DTYPES))
            else:
                item["dtype"] = dtype
        nodata = raw.get("nodata")
        if nodata is not None:
            if isinstance(nodata, bool) or not isinstance(nodata, (int, float)):
                error(f"{prefix}.nodata", "must be a number")
            else:
                item["nodata"] = float(nodata)
        pair_specs = (("pixel_size", True), ("origin", False))
        for field, nonzero in pair_specs:
            value = raw.get(field)
            if value is None:
                continue
            if not isinstance(value, (list, tuple)) or len(value) != 2:
                error(f"{prefix}.{field}", "must be two numbers")
                continue
            try:
                first, second = (float(part) for part in value)
            except (TypeError, ValueError):
                error(f"{prefix}.{field}", "must be two numbers")
                continue
            if nonzero and (first == 0 or second == 0):
                error(f"{prefix}.{field}", "pixel size parts must not be zero")
                continue
            item[field] = [first, second]
        interpretation = raw.get("pixel_interpretation")
        if interpretation is not None:
            if (
                not isinstance(interpretation, str)
                or not interpretation.strip()
                or len(interpretation) > 80
            ):
                error(f"{prefix}.pixel_interpretation", "must be 1-80 characters")
            else:
                item["pixel_interpretation"] = interpretation.strip()

        if role in ("tile", "primary", "raw") and not any(
            field in item for field in ("tile_id", "expected_filename", "expected_sha256")
        ):
            error(prefix, "a data asset needs tile_id, expected_filename or expected_sha256")
        normalised.append(item)

    if entries and required_count == 0:
        error("expected_assets", "at least one asset must be required")
    if errors:
        raise ValidationError("asset manifest is invalid", errors)
    result: dict[str, Any] = {"schema_version": SCHEMA_VERSION, "expected_assets": normalised}
    if manifest.get("coverage_bbox_4326") is not None:
        result["coverage_bbox_4326"] = [float(v) for v in manifest["coverage_bbox_4326"]]
    if manifest.get("notes") is not None:
        result["notes"] = manifest["notes"]
    return result


def _candidate_match(entry: Mapping[str, Any], assets: list[Asset]) -> list[Asset]:
    matches: list[Asset] = []
    if entry.get("tile_id"):
        matches = [asset for asset in assets if asset.tile_id == entry["tile_id"]]
    if not matches and entry.get("expected_filename"):
        matches = [asset for asset in assets if asset.filename == entry["expected_filename"]]
    if not matches:
        key = str(entry.get("asset_key", "")).casefold()
        matches = [asset for asset in assets if Path(asset.filename).stem.casefold() == key]
    if not matches and entry.get("expected_sha256"):
        matches = [asset for asset in assets if asset.sha256 == entry["expected_sha256"]]
    return list({asset.id: asset for asset in matches}.values())


def _asset_bboxes(session: Session, version_id: uuid.UUID) -> dict[uuid.UUID, list[float]]:
    rows = session.execute(
        text(
            "SELECT id, ST_XMin(ST_Envelope(spatial_extent)),"
            " ST_YMin(ST_Envelope(spatial_extent)),"
            " ST_XMax(ST_Envelope(spatial_extent)),"
            " ST_YMax(ST_Envelope(spatial_extent))"
            " FROM asset WHERE dataset_version_id = :version"
            " AND spatial_extent IS NOT NULL"
        ),
        {"version": version_id},
    ).all()
    return {row[0]: [float(row[1]), float(row[2]), float(row[3]), float(row[4])] for row in rows}


def _overlaps(a: list[float], b: list[float]) -> float:
    from shapely.geometry import box

    inter = box(*a).intersection(box(*b))
    return 0.0 if inter.is_empty else float(inter.area)


def _bbox_union_contains(bboxes: list[list[float]], target: list[float]) -> bool:
    from shapely.geometry import box
    from shapely.ops import unary_union

    if not bboxes:
        return False
    return unary_union([box(*item) for item in bboxes]).covers(box(*target))


def evaluate_completeness(session: Session, version: DatasetVersion) -> dict[str, Any]:
    """Compare declared expected assets with stored assets. Read-only."""
    manifest = version.asset_manifest
    base: dict[str, Any] = {
        "manifest_defined": manifest is not None,
        "manifest_valid": None,
        "state": "not_defined",
        "complete": None,
        "technically_qualified": None,
        "expected_count": 0,
        "required_count": 0,
        "present_required_count": 0,
        "asset_count": 0,
        "expected": [],
        "missing_required": [],
        "missing_optional": [],
        "unexpected_assets": [],
        "duplicate_matches": [],
        "checksum_mismatches": [],
        "size_mismatches": [],
        "extent_mismatches": [],
        "unqualified_required": [],
        "crs_conflicts": [],
        "resolution_conflicts": [],
        "product_conflicts": [],
        "date_conflicts": [],
        "overlapping_tiles": [],
        "coverage": None,
        "coverage_gaps": None,
        # Raster-specific consistency (Mission 022).
        "profile_mismatches": [],
        "bands_conflicts": [],
        "dtype_conflicts": [],
        "nodata_conflicts": [],
        "grid_misalignments": [],
        "pixel_interpretation_conflicts": [],
        "errors": [],
    }
    if manifest is None:
        return base

    assets = list(
        session.scalars(
            select(Asset).where(Asset.dataset_version_id == version.id).order_by(Asset.created_at)
        ).all()
    )
    source_assets = [asset for asset in assets if asset.role in SOURCE_ASSET_ROLES]
    base["asset_count"] = len(assets)
    bboxes = _asset_bboxes(session, version.id)
    profiles = {
        profile.asset_id: profile
        for profile in session.scalars(
            select(RasterProfile).where(
                RasterProfile.asset_id.in_([asset.id for asset in source_assets])
            )
        ).all()
    } if source_assets else {}
    try:
        normalised = validate_asset_manifest(manifest)
    except ValidationError as error:
        base.update(
            manifest_valid=False, state="conflict", complete=False,
            technically_qualified=False, errors=error.errors,
        )
        return base

    entries = normalised["expected_assets"]
    base["manifest_valid"] = True
    base["expected_count"] = len(entries)
    base["required_count"] = sum(1 for entry in entries if entry["required"])
    matched_ids: set[uuid.UUID] = set()
    used_ids: set[uuid.UUID] = set()
    present_bboxes: list[list[float]] = []
    matched: list[tuple[dict[str, Any], Asset]] = []
    raster_signatures: list[dict[str, Any]] = []

    for entry in entries:
        candidates = _candidate_match(entry, source_assets)
        detail = {
            "asset_key": entry["asset_key"], "role": entry["role"],
            "required": entry["required"], "tile_id": entry.get("tile_id"),
            "status": "missing", "asset_id": None, "filename": None,
            "sha256": None, "qualification_status": None,
        }
        if not candidates:
            bucket = "missing_required" if entry["required"] else "missing_optional"
            base[bucket].append(entry["asset_key"])
            base["expected"].append(detail)
            continue
        if len(candidates) > 1:
            base["duplicate_matches"].append(
                {"asset_key": entry["asset_key"], "asset_ids": [str(a.id) for a in candidates]}
            )
        asset = candidates[0]
        if asset.id in used_ids:
            base["duplicate_matches"].append(
                {"asset_key": entry["asset_key"], "asset_ids": [str(asset.id)],
                 "reason": "the same stored asset matches more than one expected entry"}
            )
        used_ids.add(asset.id)
        matched_ids.add(asset.id)
        matched.append((entry, asset))
        detail.update(
            status="present", asset_id=str(asset.id), filename=asset.filename,
            sha256=asset.sha256, qualification_status=asset.qualification_status,
        )
        base["expected"].append(detail)
        if entry["required"]:
            base["present_required_count"] += 1

        if entry.get("expected_sha256") and asset.sha256 != entry["expected_sha256"]:
            base["checksum_mismatches"].append(
                {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                 "expected": entry["expected_sha256"], "actual": asset.sha256}
            )
        if entry.get("expected_size_bytes") and asset.size_bytes != entry["expected_size_bytes"]:
            base["size_mismatches"].append(
                {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                 "expected": entry["expected_size_bytes"], "actual": asset.size_bytes}
            )
        if entry.get("crs_srid") and asset.crs_srid != entry["crs_srid"]:
            base["crs_conflicts"].append(
                {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                 "expected": entry["crs_srid"], "actual": asset.crs_srid}
            )
        if version.crs_srid and asset.crs_srid and asset.crs_srid != version.crs_srid:
            base["crs_conflicts"].append(
                {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                 "version_crs": version.crs_srid, "asset_crs": asset.crs_srid}
            )
        expected_bbox = entry.get("bbox_4326")
        actual_bbox = bboxes.get(asset.id)
        if expected_bbox is not None:
            if actual_bbox is None or max(
                abs(expected_bbox[i] - actual_bbox[i]) for i in range(4)
            ) > 1e-6:
                base["extent_mismatches"].append(
                    {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                     "expected": expected_bbox, "actual": actual_bbox}
                )
            effective = actual_bbox or expected_bbox
        else:
            effective = actual_bbox
        if effective is not None:
            present_bboxes.append(effective)
        if entry["required"] and asset.qualification_status != "technically_qualified":
            base["unqualified_required"].append(
                {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                 "qualification_status": asset.qualification_status}
            )
        profile = profiles.get(asset.id)
        transform = profile.transform if profile is not None and isinstance(profile.transform, dict) else {}
        actual = {
            "asset_key": entry["asset_key"],
            "asset_id": str(asset.id),
            "width": profile.width if profile is not None else None,
            "height": profile.height if profile is not None else None,
            "bands": asset.band_count,
            "dtype": profile.dtype if profile is not None else None,
            "nodata": profile.nodata if profile is not None else None,
            "pixel_size": transform.get("pixel_size"),
            "origin": transform.get("origin"),
            "pixel_interpretation": entry.get("pixel_interpretation"),
        }
        for field in ("width", "height", "bands", "dtype", "nodata"):
            expected = entry.get(field)
            if expected is None:
                continue
            observed = actual[field]
            if observed is None:
                base["profile_mismatches"].append(
                    {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                     "field": field, "expected": expected, "actual": None}
                )
                continue
            if field == "nodata":
                matches = observed is not None and float(observed) == float(expected)
            elif field in ("width", "height", "bands"):
                matches = int(observed) == int(expected)
            else:
                matches = str(observed) == str(expected)
            if not matches:
                base["profile_mismatches"].append(
                    {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                     "field": field, "expected": expected, "actual": observed}
                )
        for field in ("pixel_size", "origin"):
            expected = entry.get(field)
            if expected is None:
                continue
            observed = actual[field]
            if not isinstance(observed, (list, tuple)) or len(observed) != 2:
                base["profile_mismatches"].append(
                    {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                     "field": field, "expected": expected, "actual": observed}
                )
                continue
            tolerance = 1e-9 if field == "pixel_size" else 1e-6
            if max(abs(float(observed[i]) - float(expected[i])) for i in range(2)) > tolerance:
                base["profile_mismatches"].append(
                    {"asset_key": entry["asset_key"], "asset_id": str(asset.id),
                     "field": field, "expected": expected,
                     "actual": [float(observed[0]), float(observed[1])]}
                )
        if (
            any(actual[field] is not None for field in ("width", "height", "bands", "dtype", "nodata"))
            or actual["pixel_size"] or actual["origin"]
        ):
            raster_signatures.append(actual)

    for asset in source_assets:
        if asset.id not in matched_ids:
            base["unexpected_assets"].append(
                {"asset_id": str(asset.id), "filename": asset.filename, "role": asset.role}
            )

    crs_values = {a.crs_srid for _, a in matched if a.crs_srid}
    expected_crs = {e["crs_srid"] for e in entries if e.get("crs_srid")}
    all_crs = crs_values | expected_crs | ({version.crs_srid} if version.crs_srid else set())
    if len(all_crs) > 1:
        base["crs_conflicts"].append(
            {"values": sorted(int(v) for v in all_crs), "reason": "inconsistent CRS"}
        )
    resolutions = {
        round(float(e["resolution_m"]), 6) for e in entries if e.get("resolution_m") is not None
    }
    if version.native_resolution_m is not None and resolutions:
        resolutions.add(round(float(version.native_resolution_m), 4))
    if len(resolutions) > 1:
        base["resolution_conflicts"].append(
            {"values_m": sorted(resolutions), "reason": "inconsistent resolution"}
        )
    products = {e["product_version"] for e in entries if e.get("product_version")}
    if len(products) > 1:
        base["product_conflicts"].append(
            {"values": sorted(products), "reason": "inconsistent product version"}
        )
    dates = {e["acquisition_date"] for e in entries if e.get("acquisition_date")}
    if len(dates) > 1:
        base["date_conflicts"].append(
            {"values": sorted(dates), "reason": "inconsistent acquisition date"}
        )
    boxed = [(e["asset_key"], e["bbox_4326"]) for e in entries if e.get("bbox_4326")]
    for left in range(len(boxed)):
        for right in range(left + 1, len(boxed)):
            area = _overlaps(boxed[left][1], boxed[right][1])
            if area > 1e-12:
                base["overlapping_tiles"].append(
                    {"left": boxed[left][0], "right": boxed[right][0],
                     "overlap_square_degrees": area}
                )
    # Raster consistency across matched tiles and expected entries.
    def _distinct(field: str) -> list[Any]:
        values: list[Any] = []
        for signature in raster_signatures:
            value = signature.get(field)
            if value is None:
                continue
            key = float(value) if field == "nodata" else value
            if key not in values:
                values.append(key)
        for entry in entries:
            value = entry.get(field)
            if value is None:
                continue
            key = float(value) if field == "nodata" else value
            if key not in values:
                values.append(key)
        return values

    for field, bucket, label in (
        ("bands", "bands_conflicts", "inconsistent band count"),
        ("dtype", "dtype_conflicts", "inconsistent sample type"),
        ("nodata", "nodata_conflicts", "inconsistent NoData convention"),
        ("pixel_interpretation", "pixel_interpretation_conflicts", "inconsistent pixel interpretation"),
    ):
        values = _distinct(field)
        if len(values) > 1:
            base[bucket].append({"values": values, "reason": label})

    # Grid alignment: every tile origin must sit on the reference pixel grid.
    if len(raster_signatures) > 1:
        reference = raster_signatures[0]
        ref_px = reference.get("pixel_size")
        ref_origin = reference.get("origin")
        if ref_px and ref_origin:
            for tile in raster_signatures[1:]:
                px = tile.get("pixel_size")
                origin = tile.get("origin")
                if not px or not origin:
                    continue
                if any(
                    abs(float(px[i]) - float(ref_px[i]))
                    > 1e-9 * max(1.0, abs(float(ref_px[i])))
                    for i in range(2)
                ):
                    base["grid_misalignments"].append(
                        {"asset_key": tile["asset_key"], "reason": "pixel size differs",
                         "reference_pixel_size": ref_px, "pixel_size": px}
                    )
                    continue
                offsets = [
                    (float(origin[i]) - float(ref_origin[i])) / float(ref_px[i]) for i in range(2)
                ]
                residuals = [abs(value - round(value)) for value in offsets]
                if max(residuals) > 1e-6:
                    base["grid_misalignments"].append(
                        {"asset_key": tile["asset_key"],
                         "reason": "origin is not on the reference pixel grid",
                         "reference_origin": ref_origin, "origin": origin,
                         "offset_pixels": offsets, "residual_pixels": residuals}
                    )

    target = normalised.get("coverage_bbox_4326")
    if target is not None:
        base["coverage"] = {
            "required_bbox_4326": target,
            "complete": _bbox_union_contains(present_bboxes, target),
        }
        from shapely.geometry import box as _box
        from shapely.ops import unary_union as _unary_union

        union = _unary_union([_box(*item) for item in present_bboxes]) if present_bboxes else None
        gap = _box(*target).difference(union) if union is not None else _box(*target)
        base["coverage_gaps"] = {
            "area_square_degrees": 0.0 if gap.is_empty else float(gap.area),
            "part_count": 0 if gap.is_empty else int(len(gap.geoms) if hasattr(gap, "geoms") else 1),
        }

    conflicts = (
        base["crs_conflicts"] or base["resolution_conflicts"] or base["product_conflicts"]
        or base["date_conflicts"] or base["overlapping_tiles"] or base["duplicate_matches"]
        or base["profile_mismatches"] or base["bands_conflicts"] or base["dtype_conflicts"]
        or base["nodata_conflicts"] or base["grid_misalignments"]
        or base["pixel_interpretation_conflicts"]
    )
    incomplete = (
        base["missing_required"] or base["unexpected_assets"]
        or base["checksum_mismatches"] or base["size_mismatches"]
        or base["extent_mismatches"]
        or (base["coverage"] is not None and not base["coverage"]["complete"])
    )
    state = "conflict" if conflicts else ("incomplete" if incomplete else "complete")
    base.update(
        state=state,
        complete=state == "complete",
        technically_qualified=state == "complete" and not base["unqualified_required"],
    )
    return base


def version_lifecycle(
    *, completeness: Mapping[str, Any], version: DatasetVersion,
    permissions: Mapping[str, Any], asset_count: int,
) -> dict[str, Any]:
    """Separate completeness, qualification, permission, ingestion and publication."""
    if completeness.get("state") == "not_defined":
        technical = "not_defined"
    elif completeness.get("technically_qualified"):
        technical = "qualified"
    else:
        technical = "unqualified"
    internal = bool(
        permissions.get("internal_view", {}).allowed
        and permissions.get("internal_analysis", {}).allowed
    )
    public = bool(
        permissions.get("public_view", {}).allowed
        and permissions.get("public_download", {}).allowed
    )
    if not internal:
        approval = "not_approved"
    elif permissions.get("redistribution", {}).allowed and public:
        approval = "redistribution_approved"
    elif public:
        approval = "public_use_approved"
    else:
        approval = "internal_use_approved"
    return {
        "asset_completeness": completeness.get("state", "not_defined"),
        "technical_qualification": technical,
        "permission_approval": approval,
        "ingestion": "assets_present" if asset_count else "not_ingested",
        "publication": version.status,
    }


__all__ = [
    "MANIFEST_ROLES", "SCHEMA_VERSION", "SOURCE_ASSET_ROLES",
    "evaluate_completeness", "validate_asset_manifest", "version_lifecycle",
]
