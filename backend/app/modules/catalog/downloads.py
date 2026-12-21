"""Licence-gated asset downloads and derived format exports.

A caller who may view or analyse a dataset does not automatically get download
rights. Every route here requires the effective ``public_download`` permission
for the asset's published dataset version. The licence stays a ceiling: a
version override can narrow it but never widen it.

Supported formats are explicit and bounded:

- ``original``: the immutable stored bytes, checksum verified;
- ``geojson``: only for stored GeoJSON vector assets;
- ``csv``: only for stored GeoJSON vector assets, properties plus geometry.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode, NotFoundError
from app.modules.catalog.attribution import attribution_text, build_attribution
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
from app.modules.iam.policy import Actor, DataAction, effective_permissions
from app.modules.reference.models import LicensePermission
from app.modules.storage.factory import get_storage

EXPORT_FORMATS = ("original", "geojson", "csv")
_FILENAME = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(slots=True)
class DownloadResult:
    content: bytes
    filename: str
    media_type: str
    sha256: str
    size_bytes: int
    headers: dict[str, str]


def _safe_name(filename: str) -> str:
    base = filename.replace("\\", "/").split("/")[-1]
    cleaned = _FILENAME.sub("-", base).strip(".-") or "asset"
    return cleaned[:120]


def _effective_permissions(session: Session, dataset: Dataset, version: DatasetVersion):
    overrides = {
        row.action: row.allowed
        for row in session.scalars(
            select(VersionPermission).where(
                VersionPermission.dataset_version_id == version.id
            )
        ).all()
    }
    defaults = (
        {
            row.action: row.allowed
            for row in session.scalars(
                select(LicensePermission).where(
                    LicensePermission.license_id == dataset.license_id
                )
            ).all()
        }
        if dataset.license_id
        else {}
    )
    return effective_permissions(version_overrides=overrides, licence_defaults=defaults)


def _load_asset(
    session: Session, asset_id: Any
) -> tuple[Asset, DatasetVersion, Dataset, dict[str, Any]]:
    asset = session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    version = session.get(DatasetVersion, asset.dataset_version_id)
    dataset = session.get(Dataset, version.dataset_id) if version else None
    if version is None or dataset is None or dataset.deleted_at is not None:
        raise NotFoundError("asset not found")
    if version.status != "published":
        raise NotFoundError("asset not found")
    return asset, version, dataset, _effective_permissions(session, dataset, version)


def _export_headers(
    *,
    asset: Asset,
    version: DatasetVersion,
    dataset: Dataset,
    session: Session,
    export_format: str,
    digest: str,
    size_bytes: int,
    filename: str,
) -> dict[str, str]:
    attribution = build_attribution(session, dataset, version)
    exported_at = datetime.now(UTC).isoformat()
    licence_code = attribution.get("licence_code") or "not-recorded"
    licence_url = attribution.get("licence_url") or ""
    attribution_value = attribution_text(attribution).replace("\r", " ").replace("\n", " ")
    # HTTP headers are latin-1. Replace non-ASCII characters in the attribution
    # header; the JSON response metadata keeps the exact Unicode text.
    safe_attribution = attribution_value.encode("ascii", "replace").decode("ascii")
    return {
        "Content-Disposition": f'attachment; filename="{filename}"',
        "Cache-Control": "private, no-store",
        "ETag": f'"{digest}"',
        "X-Terramap-Asset-Sha256": asset.sha256,
        "X-Terramap-Export-Sha256": digest,
        "X-Terramap-Export-Bytes": str(size_bytes),
        "X-Terramap-Export-Format": export_format,
        "X-Terramap-Export-Timestamp": exported_at,
        "X-Terramap-Dataset": dataset.slug,
        "X-Terramap-Version": version.version_label,
        "X-Terramap-Licence-Code": licence_code,
        "X-Terramap-Licence-Url": licence_url,
        "X-Terramap-Attribution": safe_attribution,
        "X-Terramap-Provenance": f"/api/v1/provenance/dataset/{dataset.id}",
    }


def _vector_document(payload: bytes) -> dict[str, Any]:
    try:
        document = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message=f"the stored asset is not valid UTF-8 GeoJSON: {type(error).__name__}",
            status=422,
        ) from error
    if not isinstance(document, dict) or document.get("type") not in (
        "FeatureCollection",
        "Feature",
    ):
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message="the stored asset is not a GeoJSON FeatureCollection or Feature",
            status=422,
        )
    return document


def _features(document: dict[str, Any]) -> list[dict[str, Any]]:
    if document.get("type") == "Feature":
        return [document]
    return [item for item in (document.get("features") or []) if isinstance(item, dict)]


def _csv_bytes(document: dict[str, Any], *, max_features: int) -> bytes:
    features = _features(document)
    if len(features) > max_features:
        raise AppError(
            code=ErrorCode.EXPORT_TOO_LARGE,
            message=(
                f"the export has {len(features)} features, above the configured "
                f"{max_features}-feature limit for synchronous CSV export"
            ),
            status=413,
        )
    keys: list[str] = []
    for feature in features:
        properties = feature.get("properties") or {}
        if isinstance(properties, dict):
            for key in properties:
                if key not in keys:
                    keys.append(str(key))
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["feature_id", *keys, "geometry_geojson"])
    for feature in features:
        properties = feature.get("properties") or {}
        row = [feature.get("id", "")]
        for key in keys:
            value = properties.get(key) if isinstance(properties, dict) else None
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            row.append("" if value is None else value)
        geometry = feature.get("geometry")
        row.append(
            json.dumps(geometry, ensure_ascii=False, separators=(",", ":"))
            if geometry is not None
            else ""
        )
        writer.writerow(row)
    return output.getvalue().encode("utf-8")


def download_asset(
    session: Session,
    asset_id: Any,
    *,
    export_format: str = "original",
    actor: Actor | None = None,
) -> DownloadResult:
    """Return export bytes after the download permission check.

    `actor` is kept in the signature for callers and future audit; the licence
    check is the same for anonymous and authenticated callers: the effective
    `public_download` permission must be true for the asset's version.
    """
    _ = actor
    settings = get_settings()
    if export_format not in EXPORT_FORMATS:
        raise AppError(
            code=ErrorCode.UNSUPPORTED_FORMAT,
            message=f"export format must be one of {', '.join(EXPORT_FORMATS)}",
            status=422,
        )
    asset, version, dataset, resolved = _load_asset(session, asset_id)
    decision = resolved[DataAction.PUBLIC_DOWNLOAD.value]
    if not decision.allowed:
        raise AppError(
            code=ErrorCode.EXPORT_NOT_PERMITTED,
            message=(
                "download is not permitted for this dataset version: "
                f"{decision.condition or decision.source}"
            ),
            status=403,
            errors=[
                {
                    "field": "public_download",
                    "message": decision.condition or decision.source,
                }
            ],
        )

    stored = get_storage().read(asset.storage_key)
    actual_sha = hashlib.sha256(stored).hexdigest()
    if actual_sha != asset.sha256:
        raise AppError(
            code=ErrorCode.INTEGRITY_MISMATCH,
            message="the stored asset does not match its recorded checksum",
            status=409,
        )
    suffix = asset.filename.rsplit(".", 1)[-1].lower() if "." in asset.filename else ""
    original_name = _safe_name(asset.filename)
    stem = original_name.rsplit(".", 1)[0] if "." in original_name else original_name

    if export_format == "original":
        if len(stored) > settings.export_max_bytes:
            raise AppError(
                code=ErrorCode.EXPORT_TOO_LARGE,
                message=(
                    f"the asset is {len(stored)} bytes, above the configured "
                    f"{settings.export_max_bytes}-byte synchronous download limit"
                ),
                status=413,
            )
        content = stored
        media_type = {
            "geojson": "application/geo+json",
            "json": "application/json",
            "csv": "text/csv; charset=utf-8",
            "tif": "image/tiff",
            "tiff": "image/tiff",
            "gpkg": "application/geopackage+sqlite3",
            "zip": "application/zip",
        }.get(suffix, "application/octet-stream")
        filename = original_name
    else:
        if asset.format != "GEOJSON":
            raise AppError(
                code=ErrorCode.UNSUPPORTED_FORMAT,
                message=(
                    f"format '{export_format}' is generated only for stored GeoJSON "
                    f"assets; this asset format is '{asset.format}'"
                ),
                status=422,
            )
        document = _vector_document(stored)
        if export_format == "geojson":
            features = _features(document)
            if len(features) > settings.export_max_features:
                raise AppError(
                    code=ErrorCode.EXPORT_TOO_LARGE,
                    message=(
                        f"the export has {len(features)} features, above the configured "
                        f"{settings.export_max_features}-feature limit"
                    ),
                    status=413,
                )
            content = json.dumps(
                document, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
            media_type = "application/geo+json"
            filename = f"{stem}.geojson"
        else:
            content = _csv_bytes(document, max_features=settings.export_max_features)
            media_type = "text/csv; charset=utf-8"
            filename = f"{stem}.csv"
        if len(content) > settings.export_max_bytes:
            raise AppError(
                code=ErrorCode.EXPORT_TOO_LARGE,
                message=(
                    f"the export is {len(content)} bytes, above the configured "
                    f"{settings.export_max_bytes}-byte synchronous download limit"
                ),
                status=413,
            )

    digest = hashlib.sha256(content).hexdigest()
    headers = _export_headers(
        asset=asset,
        version=version,
        dataset=dataset,
        session=session,
        export_format=export_format,
        digest=digest,
        size_bytes=len(content),
        filename=filename,
    )
    return DownloadResult(
        content=content,
        filename=filename,
        media_type=media_type,
        sha256=digest,
        size_bytes=len(content),
        headers=headers,
    )
