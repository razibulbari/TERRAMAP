"""Acquisition manifests: validation, duplicate/update detection and estimates.

This module is deliberately offline and side-effect free. It describes what may
be acquired and verifies the description; it never downloads data and never
approves a licence. Real acquisition stays blocked until a human curator
approves the exact licence and the source record satisfies the gates here.

The manifest shape supports Bangladesh-wide expansion: one plan can name
multiple sources, subsets and administrative levels, and every source is bound
to a licence code, evidence URL, integrity fields, CRS, schema, geometry checks,
storage estimate and update strategy.
"""

from __future__ import annotations

import re
from typing import Any

SHA256 = re.compile(r"^[0-9a-f]{64}$")
CRS = re.compile(r"^EPSG:[0-9]{4,6}$")
REVIEW_STATUSES = ("unreviewed", "under_review", "approved", "rejected")
ACCESS_ROUTES = ("open", "registration", "request", "paid", "view_only")
UPDATE_STRATEGIES = ("sha256", "etag", "last_modified", "version", "content_length", "manual")
GEOMETRY_TYPES = ("Point", "LineString", "Polygon", "MultiPoint", "MultiLineString",
                  "MultiPolygon", "GeometryCollection")


def _valid_bbox(value: Any) -> bool:
    if not isinstance(value, list) or len(value) != 4:
        return False
    if not all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value):
        return False
    west, south, east, north = (float(item) for item in value)
    return (-180 <= west < east <= 180) and (-90 <= south < north <= 90)


def bbox_contains(outer: list[float], inner: list[float], tolerance: float = 1e-9) -> bool:
    """True when inner [w,s,e,n] lies inside outer with a small numeric tolerance."""
    return bool(
        _valid_bbox(outer)
        and _valid_bbox(inner)
        and inner[0] >= outer[0] - tolerance
        and inner[1] >= outer[1] - tolerance
        and inner[2] <= outer[2] + tolerance
        and inner[3] <= outer[3] + tolerance
    )


def estimate_storage(
    feature_count: int,
    average_vertices: int,
    *,
    bytes_per_vertex: float = 24.0,
    attribute_bytes: float = 512.0,
    index_factor: float = 1.35,
    reserve_factor: float = 1.5,
) -> dict[str, Any]:
    """Deterministic planning estimate, not a measured size.

    Assumes WKB-like 24 bytes per coordinate pair, a documented average
    attribute payload, a GiST/btree index factor and a safety reserve. A real
    file size and SHA-256 always replace this estimate once bytes are obtained.
    """
    if feature_count <= 0 or average_vertices <= 0:
        raise ValueError("feature_count and average_vertices must be positive")
    geometry_bytes = float(feature_count) * float(average_vertices) * float(bytes_per_vertex)
    attribute_total = float(feature_count) * float(attribute_bytes)
    raw = geometry_bytes + attribute_total
    indexed = raw * float(index_factor)
    reserve = indexed * float(reserve_factor)
    return {
        "estimated_features": int(feature_count),
        "average_vertices_per_feature": int(average_vertices),
        "geometry_bytes": int(round(geometry_bytes)),
        "attribute_bytes": int(round(attribute_total)),
        "raw_bytes": int(round(raw)),
        "with_index_bytes": int(round(indexed)),
        "recommended_reserve_bytes": int(round(reserve)),
        "assumptions": {
            "bytes_per_vertex": bytes_per_vertex,
            "attribute_bytes_per_feature": attribute_bytes,
            "index_factor": index_factor,
            "reserve_factor": reserve_factor,
        },
        "note": "Planning estimate only; replace with measured size and SHA-256 after acquisition.",
    }


def detect_updates(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Compare two observations of the same source using stable observables."""
    fields = ("version", "publication_date", "url", "etag", "last_modified", "sha256", "size_bytes")
    changes: dict[str, dict[str, Any]] = {}
    for field in fields:
        before = previous.get(field)
        after = current.get(field)
        if before is not None or after is not None:
            if before != after:
                changes[field] = {"before": before, "after": after}
    observable = [field for field in fields if previous.get(field) is not None or current.get(field) is not None]
    if not observable:
        return {"changed": None, "changes": {}, "warning": "no_observable_fields_recorded"}
    return {"changed": bool(changes), "changes": changes, "warning": None}


def acquisition_allowed(source: dict[str, Any], licence_review: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return the acquisition gate result; default deny."""
    reasons: list[str] = []
    review = licence_review if licence_review is not None else {}
    status = review.get("review_status", source.get("licence_review_status", "unreviewed"))
    if status != "approved":
        reasons.append(f"licence {source.get('licence_code')} is {status}, not approved")
    route = source.get("access_route")
    if route not in ACCESS_ROUTES:
        reasons.append("access route is unknown")
    if route in ("request", "paid", "view_only"):
        reasons.append(f"access route {route} requires manual authorised access")
    download = source.get("download") or {}
    if download.get("automatic") is not True:
        reasons.append("no authorised automatic download is configured")
    integrity = source.get("integrity") or {}
    if not (isinstance(integrity.get("sha256"), str) and SHA256.fullmatch(integrity["sha256"])):
        reasons.append("expected SHA-256 is not recorded before acquisition")
    if not isinstance(integrity.get("size_bytes"), int) or integrity.get("size_bytes", 0) <= 0:
        reasons.append("expected byte size is not recorded before acquisition")
    return {"allowed": not reasons, "reasons": reasons}


def validate_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """Validate structure, integrity and default-deny rules of an acquisition plan."""
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []

    def err(path: str, message: str) -> None:
        errors.append({"path": path, "message": message})

    def warn(path: str, message: str) -> None:
        warnings.append({"path": path, "message": message})

    if not isinstance(manifest, dict):
        return {"valid": False, "errors": [{"path": "$", "message": "manifest must be an object"}],
                "warnings": [], "duplicates": [], "source_count": 0}
    for key in ("schema_version", "manifest_id", "created", "scope", "sources", "expansion"):
        if not manifest.get(key):
            err(key, "required field is missing")
    if manifest.get("schema_version") != "1.0":
        err("schema_version", "only schema_version 1.0 is supported")
    scope = manifest.get("scope") if isinstance(manifest.get("scope"), dict) else {}
    if not _valid_bbox(scope.get("planning_bbox")):
        err("scope.planning_bbox", "must be [west, south, east, north] with west<east and south<north")
    if scope.get("boundary_status") not in ("qualified", "blocked", "provisional"):
        err("scope.boundary_status", "must be qualified, blocked or provisional")
    if scope.get("boundary_status") != "blocked":
        warn("scope.boundary_status", "planning bbox is not an authoritative administrative boundary")

    sources = manifest.get("sources")
    if not isinstance(sources, list) or not sources:
        err("sources", "at least one source record is required")
        sources = []

    seen_ids: dict[str, int] = {}
    seen_versions: dict[tuple[Any, Any], int] = {}
    seen_hashes: dict[tuple[str, Any], int] = {}
    seen_urls: dict[tuple[Any, Any], int] = {}
    for index, source in enumerate(sources):
        prefix = f"sources[{index}]"
        if not isinstance(source, dict):
            err(prefix, "source must be an object")
            continue
        for field in ("source_id", "title", "publisher", "url", "dataset_slug", "version_label",
                      "licence_code", "licence_evidence_url", "format", "crs", "access_route",
                      "extraction", "subsets", "feature_schema", "geometry_quality",
                      "storage_estimate", "update_detection"):
            if not source.get(field):
                err(f"{prefix}.{field}", "required field is missing")
        source_id = source.get("source_id")
        if isinstance(source_id, str):
            if source_id in seen_ids:
                duplicates.append({"type": "source_id", "value": source_id,
                                   "first_index": seen_ids[source_id], "duplicate_index": index})
            else:
                seen_ids[source_id] = index
        dataset_key = (source.get("dataset_slug"), source.get("version_label"))
        if all(dataset_key):
            if dataset_key in seen_versions:
                duplicates.append({"type": "dataset_version", "value": list(dataset_key),
                                   "first_index": seen_versions[dataset_key], "duplicate_index": index})
            else:
                seen_versions[dataset_key] = index
        url = source.get("url")
        if isinstance(url, str) and not url.startswith("https://"):
            err(f"{prefix}.url", "source URL must use https://")
        version = source.get("version_label")
        if isinstance(url, str) and version:
            url_key = (url, version)
            if url_key in seen_urls:
                duplicates.append({"type": "url_version", "value": list(url_key),
                                   "first_index": seen_urls[url_key], "duplicate_index": index})
            else:
                seen_urls[url_key] = index

        status = source.get("licence_review_status")
        if status not in REVIEW_STATUSES:
            err(f"{prefix}.licence_review_status", f"must be one of {', '.join(REVIEW_STATUSES)}")
        if source.get("access_route") not in ACCESS_ROUTES:
            err(f"{prefix}.access_route", f"must be one of {', '.join(ACCESS_ROUTES)}")
        evidence_url = source.get("licence_evidence_url")
        if isinstance(evidence_url, str) and not evidence_url.startswith("https://"):
            err(f"{prefix}.licence_evidence_url", "must be an https:// evidence URL")
        if not isinstance(source.get("crs"), str) or not CRS.fullmatch(str(source.get("crs"))):
            err(f"{prefix}.crs", "must be an EPSG code such as EPSG:4326")
        if source.get("vertical_datum") and source.get("vertical_datum") != "UNKNOWN":
            warn(f"{prefix}.vertical_datum", "vertical/compound CRS support (V-02) is not available; do not claim it")

        extraction = source.get("extraction") if isinstance(source.get("extraction"), dict) else {}
        if extraction.get("deterministic") is not True:
            err(f"{prefix}.extraction.deterministic", "extraction specification must be deterministic")
        if not isinstance(extraction.get("selection"), str) or not extraction.get("selection", "").strip():
            err(f"{prefix}.extraction.selection", "selection rule is required")
        if extraction.get("network_required") is True and source.get("licence_review_status") != "approved":
            warn(f"{prefix}.extraction", "network acquisition requires curator licence approval first")

        subsets = source.get("subsets")
        if not isinstance(subsets, list) or not subsets:
            err(f"{prefix}.subsets", "at least one geographic subset is required")
            subsets = []
        for sub_index, subset in enumerate(subsets):
            sub_path = f"{prefix}.subsets[{sub_index}]"
            if not isinstance(subset, dict):
                err(sub_path, "subset must be an object")
                continue
            if not _valid_bbox(subset.get("bbox")):
                err(f"{sub_path}.bbox", "must be [west, south, east, north]")
            elif _valid_bbox(scope.get("planning_bbox")) and not bbox_contains(
                scope["planning_bbox"], subset["bbox"]
            ):
                err(f"{sub_path}.bbox", "subset lies outside scope.planning_bbox")
            if not isinstance(subset.get("name"), str) or not subset.get("name"):
                err(f"{sub_path}.name", "subset name is required")
            if subset.get("claimed_admin_boundary") is True and scope.get("boundary_status") != "qualified":
                err(f"{sub_path}.claimed_admin_boundary",
                    "cannot claim an administrative boundary while boundary_status is not qualified")

        integrity = source.get("integrity") if isinstance(source.get("integrity"), dict) else {}
        sha = integrity.get("sha256")
        size = integrity.get("size_bytes")
        if sha is not None and not (isinstance(sha, str) and SHA256.fullmatch(sha)):
            err(f"{prefix}.integrity.sha256", "must be 64 lowercase hex characters")
        if size is not None and not (isinstance(size, int) and not isinstance(size, bool) and size > 0):
            err(f"{prefix}.integrity.size_bytes", "must be a positive integer")
        if isinstance(sha, str) and SHA256.fullmatch(sha):
            hash_key = (sha, size)
            if hash_key in seen_hashes:
                duplicates.append({"type": "content_sha256", "value": sha,
                                   "first_index": seen_hashes[hash_key], "duplicate_index": index})
            else:
                seen_hashes[hash_key] = index
        download = source.get("download") if isinstance(source.get("download"), dict) else {}
        if download.get("automatic") is True:
            if status != "approved":
                err(f"{prefix}.download.automatic",
                    "automatic download is denied until the licence is approved")
            if not (isinstance(sha, str) and SHA256.fullmatch(sha)):
                err(f"{prefix}.integrity.sha256", "automatic download needs an expected SHA-256")
            if not (isinstance(size, int) and size > 0):
                err(f"{prefix}.integrity.size_bytes", "automatic download needs an expected byte size")
            download_url = download.get("url")
            if not (isinstance(download_url, str) and download_url.startswith("https://")):
                err(f"{prefix}.download.url", "automatic download needs an https:// URL")
        if download.get("fetched") not in (True, False):
            err(f"{prefix}.download.fetched", "must state whether bytes were fetched (true/false)")

        schema = source.get("feature_schema") if isinstance(source.get("feature_schema"), dict) else {}
        fields = schema.get("required_properties")
        if not isinstance(fields, list) or not fields or not all(isinstance(item, str) and item for item in fields):
            err(f"{prefix}.feature_schema.required_properties", "non-empty list of property names required")
        geometry_types = schema.get("geometry_types")
        if (not isinstance(geometry_types, list) or not geometry_types
                or any(item not in GEOMETRY_TYPES for item in geometry_types)):
            err(f"{prefix}.feature_schema.geometry_types", "must list supported geometry types")
        geometry_quality = source.get("geometry_quality") if isinstance(source.get("geometry_quality"), dict) else {}
        if geometry_quality.get("require_valid_geometry") is not True:
            err(f"{prefix}.geometry_quality.require_valid_geometry", "must be true")
        if geometry_quality.get("allow_empty") is not False:
            err(f"{prefix}.geometry_quality.allow_empty", "must be false")
        min_features = geometry_quality.get("min_features")
        if not isinstance(min_features, int) or isinstance(min_features, bool) or min_features <= 0:
            err(f"{prefix}.geometry_quality.min_features", "must be a positive integer")
        storage = source.get("storage_estimate") if isinstance(source.get("storage_estimate"), dict) else {}
        if not isinstance(storage.get("estimated_features"), int) or storage["estimated_features"] <= 0:
            err(f"{prefix}.storage_estimate.estimated_features", "must be a positive integer")
        if not isinstance(storage.get("estimated_bytes"), int) or storage["estimated_bytes"] <= 0:
            err(f"{prefix}.storage_estimate.estimated_bytes", "must be a positive integer")
        if not isinstance(storage.get("method"), str) or not storage.get("method"):
            err(f"{prefix}.storage_estimate.method", "estimate method is required")
        update = source.get("update_detection") if isinstance(source.get("update_detection"), dict) else {}
        strategies = update.get("strategies")
        if (not isinstance(strategies, list) or not strategies
                or any(item not in UPDATE_STRATEGIES for item in strategies)):
            err(f"{prefix}.update_detection.strategies", "list of known strategies is required")
        if not isinstance(update.get("owner"), str) or not update.get("owner"):
            err(f"{prefix}.update_detection.owner", "update owner is required")

    expansion = manifest.get("expansion") if isinstance(manifest.get("expansion"), dict) else {}
    if expansion and not isinstance(expansion.get("next_levels"), list):
        err("expansion.next_levels", "must be a list of administrative levels")

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "duplicates": duplicates,
        "source_count": len(sources),
        "note": "Static validation only. Valid does not mean approved; acquisition_allowed() stays default-deny.",
    }


__all__ = [
    "acquisition_allowed",
    "bbox_contains",
    "detect_updates",
    "estimate_storage",
    "validate_manifest",
]
