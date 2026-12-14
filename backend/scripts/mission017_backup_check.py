"""Mission 017 backup and restore verification.

Reads the database and the storage root through the application's own service
layer, and writes a fingerprint: table row counts, published layer metadata,
derived-product and adoption counts, the SHA-256 of every rendered tile and
layer-data body, and a manifest of every stored object.

Run it twice, against the source environment and against the restored one, and
compare the two files:

    TERRAMAP_DATABASE_URL=... TERRAMAP_STORAGE_ROOT=... \
        python -m scripts.mission017_backup_check --out /tmp/fp-source.json

The comparison is done by `scripts/mission017_backup_compare.py`.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import json
import math
import sys
from pathlib import Path
from typing import Any

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.mapping import service  # noqa: E402

TABLES = (
    "dataset",
    "dataset_version",
    "asset",
    "layer",
    "job",
    "job_run",
    "derived_product",
    "derived_adoption",
    "vector_source",
    "vector_source_feature",
    "validation_report",
    "version_permission",
    "audit_log",
    "user_account",
)

TILE_ZOOM = 12


def _tile_xy(lon: float, lat: float, zoom: int) -> tuple[int, int]:
    n = 2**zoom
    x = int((lon + 180.0) / 360.0 * n)
    lat_rad = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def _digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _actor(session):
    from app.modules.iam.models import User, UserRole
    from app.modules.iam.policy import Actor

    email = os.environ.get("TERRAMAP_ACTOR_EMAIL") or "demo.curator@terramap.local"
    user = session.execute(text("SELECT id FROM user_account WHERE email = :email"), {"email": email}).first()
    if user is None:
        return None
    roles = [row[0] for row in session.execute(
        text("SELECT role_name FROM user_role WHERE user_id = :id"), {"id": user[0]}
    ).all()]
    return Actor(id=str(user[0]), email=email, roles=frozenset(roles or {"curator"}))


def _storage_manifest(root: str) -> dict[str, Any]:
    paths: list[dict[str, Any]] = []
    base = Path(root)
    if not base.exists():
        return {"root": root, "objects": [], "total_bytes": 0, "manifest_sha256": None}
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(base).as_posix()
        if any(part in {"_selftest", "cache"} for part in relative.split("/")):
            continue
        data = path.read_bytes()
        paths.append({"key": relative, "size": len(data), "sha256": _digest(data)})
    joined = "\n".join(f"{item['key']}:{item['sha256']}" for item in paths)
    return {
        "root": str(root),
        "objects": paths,
        "object_count": len(paths),
        "total_bytes": sum(item["size"] for item in paths),
        "manifest_sha256": _digest(joined.encode("utf-8")),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fingerprint TERRAMAP data for a restore check")
    parser.add_argument("--out", required=True)
    parser.add_argument("--tiles", type=int, default=4, help="tiles to render per layer")
    args = parser.parse_args(argv)

    settings = get_settings()
    session = get_session_factory()()
    fingerprint: dict[str, Any] = {
        "database_url": settings.database_url.split("@")[-1],
        "storage_root": str(settings.storage_root),
        "counts": {},
    }
    try:
        for table in TABLES:
            fingerprint["counts"][table] = int(
                session.execute(text(f"SELECT count(*) FROM {table}")).scalar_one()  # noqa: S608
            )

        actor = _actor(session)
        layers = service.list_layers(session, actor)
        entries: list[dict[str, Any]] = []
        for layer in layers:
            record: dict[str, Any] = layer.model_dump(mode="json")
            slug = record["slug"]
            data_digest = None
            try:
                data = service.get_layer_data(session, slug, actor)
                data_digest = _digest(json.dumps(data.model_dump(mode="json"), sort_keys=True).encode("utf-8"))
            except Exception as error:  # noqa: BLE001 - absence is part of the fingerprint
                data_digest = f"error: {type(error).__name__}"
            tiles: list[dict[str, Any]] = []
            tile_info = record.get("tile") or {}
            min_zoom = int(tile_info.get("min_zoom") or 0)
            max_zoom = int(tile_info.get("max_zoom") or 0)
            zoom = min(max(TILE_ZOOM, min_zoom), max_zoom) if max_zoom >= min_zoom else min_zoom
            if zoom < min_zoom:
                zoom = min_zoom
            extent = record.get("extent")
            if isinstance(extent, list) and len(extent) >= 4:
                centre_lon = (float(extent[0]) + float(extent[2])) / 2.0
                centre_lat = (float(extent[1]) + float(extent[3])) / 2.0
            else:
                centre_lon, centre_lat = 20.0, 60.0
            tiled = bool(tile_info.get("format"))  # on_demand, dynamic, pmtiles or static
            # extent is not always published; fall back to the Aster Vale centre
            if not (isinstance(extent, list) and len(extent) >= 4):
                centre_lon, centre_lat = 20.0, 60.0
            for dx, dy in ((0, 0), (1, 0), (0, 1), (-1, -1))[: args.tiles]:
                x, y = _tile_xy(centre_lon, centre_lat, zoom)
                try:
                    tile = service.get_layer_tile(
                        session, slug, z=zoom, x=max(0, x + dx), y=max(0, y + dy), actor=actor
                    )
                    tiles.append(
                        {
                            "z": TILE_ZOOM,
                            "x": max(0, x + dx),
                            "y": max(0, y + dy),
                            "features": tile.feature_count,
                            "body_sha256": _digest(tile.body) if tile.body else None,
                            "etag": tile.etag,
                        }
                    )
                except Exception as error:  # noqa: BLE001
                    tiles.append({"z": zoom, "x": x + dx, "y": y + dy, "error": type(error).__name__})
            record["layer_data_sha256"] = data_digest
            record["tiles"] = tiles if tiled else []
            entries.append(record)

        fingerprint["layers"] = entries
        fingerprint["storage"] = _storage_manifest(settings.storage_root)
        lineage = session.execute(
            text("SELECT child_type, count(*) FROM lineage GROUP BY child_type ORDER BY child_type")
        ).all()
        fingerprint["lineage"] = {row[0]: int(row[1]) for row in lineage}
        products = session.execute(
            text("SELECT kind, operation, count(*) FROM derived_product GROUP BY kind, operation ORDER BY kind, operation")
        ).all()
        fingerprint["derived_products"] = [
            {"kind": row[0], "operation": row[1], "count": int(row[2])} for row in products
        ]
    finally:
        session.close()

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(fingerprint, indent=2), encoding="utf-8")
    print(f"fingerprint written to {args.out}")
    print(f"layers={len(fingerprint['layers'])} objects={fingerprint['storage'].get('object_count')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
