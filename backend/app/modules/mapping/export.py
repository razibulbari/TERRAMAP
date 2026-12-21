"""Print-ready SVG map export with licence enforcement.

The export is generated on the server from stored, published vector layers.
Every requested layer must have the effective ``public_download`` permission;
a layer that is visible for viewing but not licensed for download is refused
with a clear message. No basemap provider is contacted and no layer is exported
without its attribution and licence information.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from typing import Any
from xml.sax.saxutils import escape

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError, ErrorCode, ValidationError
from app.modules.catalog.attribution import attribution_text, build_attribution
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
from app.modules.catalog.service import read_action
from app.modules.iam.policy import Actor, DataAction, effective_permissions
from app.modules.mapping import service as mapping
from app.modules.publication.models import Layer, Style
from app.modules.reference.models import LicensePermission
from app.modules.storage.factory import get_storage

MAP_WIDTH = 1200
MAP_HEIGHT = 900
MAP_LEFT = 30
MAP_TOP = 80
MAP_W = 880
MAP_H = 720
PALETTE = ("#2b8cbe", "#41ab5d", "#f16913", "#756bb1", "#e6550d", "#31a354", "#3182bd")


def _validate_bbox(raw: Any) -> tuple[float, float, float, float]:
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        raise ValidationError(
            "bbox must be [west, south, east, north]",
            [{"field": "bbox", "message": "four numbers required"}],
        )
    try:
        west, south, east, north = (float(value) for value in raw)
    except (TypeError, ValueError) as error:
        raise ValidationError(
            "bbox must be [west, south, east, north]",
            [{"field": "bbox", "message": "numeric values required"}],
        ) from error
    if not (-180 <= west < east <= 180 and -90 <= south < north <= 90):
        raise ValidationError(
            "bbox is outside valid longitude/latitude bounds or has west >= east / south >= north",
            [{"field": "bbox", "message": "invalid extent"}],
        )
    return west, south, east, north


def _permissions(session: Session, dataset: Dataset, version: DatasetVersion):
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


def _layer_color(session: Session, layer: Layer, index: int) -> str:
    if layer.default_style_id is not None:
        style = session.get(Style, layer.default_style_id)
        if style is not None:
            legend = style.legend if isinstance(style.legend, dict) else {}
            entries = legend.get("entries") if isinstance(legend.get("entries"), list) else []
            for entry in entries:
                if isinstance(entry, dict) and isinstance(entry.get("color"), str):
                    color = entry["color"]
                    if color.startswith("#") and len(color) in (4, 7):
                        return color
    return PALETTE[index % len(PALETTE)]


def _features(
    session: Session,
    layer: Layer,
    *,
    limit: int,
) -> list[dict[str, Any]]:
    source = mapping._staged_source(session, layer.asset_id)
    if source is not None:
        rows = session.execute(
            text(
                "SELECT feature_ref, properties, ST_AsGeoJSON(geom) "
                "FROM vector_source_feature WHERE source_id = :id ORDER BY id LIMIT :limit"
            ),
            {"id": str(source.id), "limit": limit + 1},
        ).all()
        return [
            {
                "id": row[0],
                "properties": row[1] or {},
                "geometry": json.loads(row[2]) if row[2] else None,
            }
            for row in rows[:limit]
            if row[2]
        ]
    features, _crs = mapping._artifact_document(session, layer)
    return features[:limit]


def _mercator(lon: float, lat: float) -> tuple[float, float]:
    clamped = max(-85.05112878, min(85.05112878, lat))
    rad = math.radians(clamped)
    x = math.radians(lon)
    y = math.log(math.tan(math.pi / 4 + rad / 2))
    return x, y


class _Viewport:
    def __init__(self, bbox: tuple[float, float, float, float]) -> None:
        west, south, east, north = bbox
        self.bbox = bbox
        x0, y0 = _mercator(west, south)
        x1, y1 = _mercator(east, north)
        self.x0, self.x1 = x0, x1
        self.y0, self.y1 = y0, y1
        span_x = max(x1 - x0, 1e-12)
        span_y = max(y1 - y0, 1e-12)
        scale = min(MAP_W / span_x, MAP_H / span_y)
        self.scale = scale
        self.offset_x = MAP_LEFT + (MAP_W - span_x * scale) / 2 - x0 * scale
        # SVG y grows downwards; mercator y grows northwards.
        self.offset_y = MAP_TOP + (MAP_H - span_y * scale) / 2 + y1 * scale

    def point(self, lon: float, lat: float) -> tuple[float, float]:
        x, y = _mercator(lon, lat)
        return x * self.scale + self.offset_x, self.offset_y - y * self.scale


def _ring_path(ring: list[Any], view: _Viewport) -> str:
    points: list[str] = []
    for item in ring:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            px, py = view.point(float(item[0]), float(item[1]))
            points.append(f"{px:.2f},{py:.2f}")
    if not points:
        return ""
    return "M" + " L".join(points) + " Z"


def _line_path(line: list[Any], view: _Viewport) -> str:
    points: list[str] = []
    for item in line:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            px, py = view.point(float(item[0]), float(item[1]))
            points.append(f"{px:.2f},{py:.2f}")
    if not points:
        return ""
    return "M" + " L".join(points)


def _geometry_svg(geometry: dict[str, Any] | None, view: _Viewport, color: str) -> str:
    if not isinstance(geometry, dict):
        return ""
    kind = geometry.get("type")
    coords = geometry.get("coordinates")
    if not coords:
        return ""
    fragments: list[str] = []
    if kind == "Point":
        px, py = view.point(float(coords[0]), float(coords[1]))
        fragments.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3" fill="{color}"/>')
    elif kind == "MultiPoint":
        for item in coords:
            px, py = view.point(float(item[0]), float(item[1]))
            fragments.append(f'<circle cx="{px:.2f}" cy="{py:.2f}" r="3" fill="{color}"/>')
    elif kind == "LineString":
        path = _line_path(coords, view)
        if path:
            fragments.append(
                f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2" '
                'stroke-linejoin="round" stroke-linecap="round"/>'
            )
    elif kind == "MultiLineString":
        for line in coords:
            path = _line_path(line, view)
            if path:
                fragments.append(
                    f'<path d="{path}" fill="none" stroke="{color}" stroke-width="2" '
                    'stroke-linejoin="round" stroke-linecap="round"/>'
                )
    elif kind == "Polygon":
        path = " ".join(_ring_path(ring, view) for ring in coords)
        if path:
            fragments.append(
                f'<path d="{path}" fill="{color}" fill-opacity="0.45" '
                f'stroke="{color}" stroke-width="1.2" fill-rule="evenodd"/>'
            )
    elif kind == "MultiPolygon":
        for polygon in coords:
            path = " ".join(_ring_path(ring, view) for ring in polygon)
            if path:
                fragments.append(
                    f'<path d="{path}" fill="{color}" fill-opacity="0.45" '
                    f'stroke="{color}" stroke-width="1.2" fill-rule="evenodd"/>'
                )
    elif kind == "GeometryCollection":
        for part in geometry.get("geometries") or []:
            fragments.append(_geometry_svg(part, view, color))
    return "".join(fragments)


def _scale_bar(bbox: tuple[float, float, float, float], view: _Viewport) -> str:
    west, south, east, north = bbox
    mid_lat = math.radians((south + north) / 2)
    width_m = abs(math.radians(east - west)) * 6371008.8 * math.cos(mid_lat)
    if width_m <= 0:
        return ""
    # Pixels between the projected west and east edges.
    left, _ = view.point(west, (south + north) / 2)
    right, _ = view.point(east, (south + north) / 2)
    span_px = max(abs(right - left), 1e-9)
    metres_per_px = width_m / span_px
    target = metres_per_px * 180
    nice = 10 ** math.floor(math.log10(target)) if target > 0 else 1
    for multiplier in (1, 2, 5, 10):
        if nice * multiplier >= target:
            nice = nice * multiplier
            break
    bar_px = nice / metres_per_px
    x = MAP_LEFT + 20
    y = MAP_TOP + MAP_H - 24
    label = f"{int(nice):,} m" if nice >= 1 else f"{nice:.2f} m"
    return (
        f'<g aria-label="Scale bar">'
        f'<rect x="{x}" y="{y}" width="{bar_px:.1f}" height="6" fill="#222"/>'
        f'<rect x="{x}" y="{y}" width="{bar_px / 2:.1f}" height="6" fill="#fff" stroke="#222"/>'
        f'<text x="{x + bar_px / 2:.1f}" y="{y - 6}" text-anchor="middle" '
        f'font-family="Arial, sans-serif" font-size="12" fill="#222">{label}</text>'
        f'</g>'
    )


def _north_arrow() -> str:
    x = MAP_LEFT + MAP_W - 30
    y = MAP_TOP + 34
    return (
        '<g aria-label="North indicator">'
        f'<path d="M{x},{y - 22} L{x - 9},{y + 8} L{x},{y + 2} L{x + 9},{y + 8} Z" fill="#222"/>'
        f'<text x="{x}" y="{y + 24}" text-anchor="middle" font-family="Arial, sans-serif" '
        'font-size="13" font-weight="bold" fill="#222">N</text>'
        '</g>'
    )


def export_map(
    session: Session,
    *,
    title: str,
    layer_slugs: list[str],
    bbox: list[float],
    available_actors: Actor | None = None,
) -> dict[str, Any]:
    """Generate an SVG map composition for the requested licensed layers."""
    settings = get_settings()
    extent = _validate_bbox(bbox)
    if not layer_slugs:
        raise ValidationError(
            "at least one visible layer is required for a map export",
            [{"field": "layers", "message": "one or more layer slugs required"}],
        )
    if len(layer_slugs) > 20:
        raise ValidationError(
            "too many layers requested for one map export",
            [{"field": "layers", "message": "maximum 20 layers"}],
        )
    clean_title = (title or "").strip()
    if not clean_title or len(clean_title) > 200:
        raise ValidationError(
            "map title is required and must be at most 200 characters",
            [{"field": "title", "message": "required, 1..200 characters"}],
        )

    resolved_layers: list[dict[str, Any]] = []
    denied: list[dict[str, str]] = []
    for index, slug in enumerate(dict.fromkeys(layer_slugs)):
        described = mapping._single_layer(session, slug, available_actors)
        row = mapping._layer_row(session, slug)
        dataset = session.get(Dataset, row.dataset_id)
        version = (
            mapping._layer_version(session, row, dataset, read_action(available_actors))
            if dataset is not None
            else None
        )
        if dataset is None or version is None:
            denied.append({"layer": slug, "reason": "layer is not available"})
            continue
        permissions = _permissions(session, dataset, version)
        decision = permissions[DataAction.PUBLIC_DOWNLOAD.value]
        if not decision.allowed:
            denied.append(
                {
                    "layer": slug,
                    "reason": decision.condition or decision.source,
                }
            )
            continue
        if described.kind != "vector" or described.version is None:
            denied.append({"layer": slug, "reason": "only published vector layers can be exported"})
            continue
        if version.crs_srid != 4326:
            denied.append({"layer": slug, "reason": "layer CRS is not EPSG:4326"})
            continue
        if not described.renderable:
            denied.append(
                {"layer": slug, "reason": described.unavailable_reason or "layer is not renderable"}
            )
            continue
        attribution = build_attribution(session, dataset, version)
        resolved_layers.append(
            {
                "slug": slug,
                "title": described.title,
                "color": _layer_color(session, row, index),
                "attribution": attribution,
                "licence": attribution.get("licence_code"),
                "legend": (described.legend or {}).get("entries")
                if isinstance(described.legend, dict)
                else None,
            }
        )

    if denied:
        raise AppError(
            code=ErrorCode.EXPORT_NOT_PERMITTED,
            message=(
                "map export refused because one or more visible layers are not "
                "licensed for download: "
                + "; ".join(f"{item['layer']}: {item['reason']}" for item in denied)
            ),
            status=403,
            errors=[{"field": item["layer"], "message": item["reason"]} for item in denied],
        )

    max_features = settings.map_export_max_features
    total_features = 0
    feature_sets: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for item in resolved_layers:
        remaining = max_features - total_features
        if remaining <= 0:
            raise AppError(
                code=ErrorCode.EXPORT_TOO_LARGE,
                message=(
                    f"map export exceeds the configured {max_features}-feature "
                    "synchronous limit; reduce the layers or extent"
                ),
                status=413,
            )
        features = _features(session, mapping._layer_row(session, item["slug"]), limit=remaining)
        total_features += len(features)
        feature_sets.append((item, features))
    if total_features > max_features:
        raise AppError(
            code=ErrorCode.EXPORT_TOO_LARGE,
            message=(
                f"map export exceeds the configured {max_features}-feature "
                "synchronous limit; reduce the layers or extent"
            ),
            status=413,
        )

    view = _Viewport(extent)
    exported_at = datetime.now(UTC).isoformat()
    attribution_lines: list[str] = []
    for item, _features_list in feature_sets:
        line = attribution_text(item["attribution"])
        if line and line not in attribution_lines:
            attribution_lines.append(line)

    parts: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{MAP_WIDTH}" height="{MAP_HEIGHT}" '
        f'viewBox="0 0 {MAP_WIDTH} {MAP_HEIGHT}" role="img" aria-label="{escape(clean_title)}">',
        '<defs><clipPath id="map-clip"><rect x="%d" y="%d" width="%d" height="%d"/></clipPath></defs>'
        % (MAP_LEFT, MAP_TOP, MAP_W, MAP_H),
        '<rect width="100%" height="100%" fill="#ffffff"/>',
        f'<text x="{MAP_LEFT}" y="38" font-family="Arial, sans-serif" font-size="24" '
        f'font-weight="bold" fill="#111">{escape(clean_title)}</text>',
        f'<text x="{MAP_LEFT}" y="62" font-family="Arial, sans-serif" font-size="12" fill="#444">'
        f'Extent (EPSG:4326): {extent[0]:.6f}, {extent[1]:.6f}, {extent[2]:.6f}, {extent[3]:.6f}'
        + '</text>',
        f'<rect x="{MAP_LEFT}" y="{MAP_TOP}" width="{MAP_W}" height="{MAP_H}" '
        'fill="#f7f7f5" stroke="#999" stroke-width="1"/>',
        '<g clip-path="url(#map-clip)">',
    ]
    for item, features in feature_sets:
        parts.append(f'<g data-layer="{escape(item["slug"])}">')
        for feature in features:
            parts.append(_geometry_svg(feature.get("geometry"), view, item["color"]))
        parts.append("</g>")
    parts.append("</g>")
    parts.append(_scale_bar(extent, view))
    parts.append(_north_arrow())

    side_x = MAP_LEFT + MAP_W + 20
    side_y = MAP_TOP
    parts.append(
        f'<text x="{side_x}" y="{side_y + 14}" font-family="Arial, sans-serif" '
        'font-size="15" font-weight="bold" fill="#111">Legend</text>'
    )
    side_y += 30
    for item, _features_list in feature_sets:
        parts.append(
            f'<rect x="{side_x}" y="{side_y - 10}" width="14" height="14" '
            f'fill="{item["color"]}" fill-opacity="0.55" stroke="{item["color"]}"/>'
        )
        title_text = escape(item["title"])[:42]
        parts.append(
            f'<text x="{side_x + 22}" y="{side_y + 2}" font-family="Arial, sans-serif" '
            f'font-size="12" fill="#111">{title_text}</text>'
        )
        side_y += 22
        entries = item.get("legend") if isinstance(item.get("legend"), list) else []
        for entry in entries[:6]:
            if not isinstance(entry, dict):
                continue
            label = escape(str(entry.get("label") or ""))[:30]
            color = entry.get("color") if isinstance(entry.get("color"), str) else item["color"]
            parts.append(
                f'<rect x="{side_x + 8}" y="{side_y - 9}" width="10" height="10" fill="{escape(color)}"/>'
            )
            parts.append(
                f'<text x="{side_x + 24}" y="{side_y + 1}" font-family="Arial, sans-serif" '
                f'font-size="11" fill="#333">{label}</text>'
            )
            side_y += 17
        side_y += 6

    side_y += 12
    parts.append(
        f'<text x="{side_x}" y="{side_y}" font-family="Arial, sans-serif" '
        'font-size="13" font-weight="bold" fill="#111">Attribution and licence</text>'
    )
    side_y += 18
    for line in attribution_lines:
        chunks = [line[i : i + 38] for i in range(0, len(line), 38)]
        for chunk in chunks[:8]:
            parts.append(
                f'<text x="{side_x}" y="{side_y}" font-family="Arial, sans-serif" '
                f'font-size="10" fill="#333">{escape(chunk)}</text>'
            )
            side_y += 14
        side_y += 4
    parts.append(
        f'<text x="{side_x}" y="{side_y + 6}" font-family="Arial, sans-serif" '
        f'font-size="10" fill="#555">Exported: {escape(exported_at)}</text>'
    )
    parts.append(
        f'<text x="{MAP_LEFT}" y="{MAP_HEIGHT - 14}" font-family="Arial, sans-serif" '
        f'font-size="10" fill="#555">Generated by TERRAMAP. No basemap provider contacted. '
        f'Layers: {escape(", ".join(item["slug"] for item, _ in feature_sets))}</text>'
    )
    parts.append("</svg>")
    svg = "\n".join(parts).encode("utf-8")
    digest = hashlib.sha256(svg).hexdigest()
    filename = "terramap-map-" + datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + ".svg"
    attribution_header = " | ".join(attribution_lines).encode("ascii", "replace").decode("ascii")
    return {
        "content": svg,
        "filename": filename,
        "media_type": "image/svg+xml; charset=utf-8",
        "sha256": digest,
        "size_bytes": len(svg),
        "feature_count": total_features,
        "layers": [item["slug"] for item, _ in feature_sets],
        "exported_at": exported_at,
        "attribution": attribution_lines,
        "headers": {
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Terramap-Export-Sha256": digest,
            "X-Terramap-Export-Bytes": str(len(svg)),
            "X-Terramap-Export-Timestamp": exported_at,
            "X-Terramap-Export-Layers": ",".join(item["slug"] for item, _ in feature_sets),
            "X-Terramap-Export-Features": str(total_features),
            "X-Terramap-Attribution": attribution_header,
            "X-Terramap-Licences": ",".join(
                sorted(
                    {
                        str(item["licence"])
                        for item, _ in feature_sets
                        if item.get("licence")
                    }
                )
            ),
        },
    }
