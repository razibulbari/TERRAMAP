"""Mission 015 vector benchmark: staging, validation, queries, joins, jobs.

Synthetic features only, in EPSG:4326 near 20 E 60 N. The script measures
1 000, 10 000 and 100 000 features, records query plans and index use, and
writes a machine-readable report. It never touches real data or a real licence.

Run (local environment, live PostgreSQL + PostGIS):
    TERRAMAP_ENVIRONMENT=local python -m scripts.mission015_bench
"""

from __future__ import annotations

import json
import platform
import sys
import tempfile
import time
import tracemalloc
import uuid
from pathlib import Path
from typing import Any, Callable

from sqlalchemy import select, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import get_settings  # noqa: E402
from app.core.errors import AppError  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.modules.catalog.models import Asset, Dataset, DatasetVersion  # noqa: E402
from app.modules.iam.models import Role, User, UserRole  # noqa: E402
from app.modules.iam.policy import Actor  # noqa: E402
from app.modules.ingestion.registration import ensure_crs_row  # noqa: E402
from app.modules.processing import worker  # noqa: E402
from app.modules.processing.models import DerivedProduct, Job  # noqa: E402
from app.modules.reference.models import License, LicensePermission  # noqa: E402
from app.modules.storage.factory import get_storage  # noqa: E402
from app.modules.vector import service  # noqa: E402
from app.modules.vector.models import VectorSource  # noqa: E402
from app.modules.vector.schemas import (  # noqa: E402
    VectorJobCreateIn,
    VectorJoinIn,
    VectorQueryIn,
    VectorStageIn,
    VectorValidateIn,
)

SLUG = "bench-15-vector"
LICENCE = "BENCH-15-VECTOR"
EMAIL = "bench-15@terramap.local"
PASSWORD = "bench vector 1515"
SIZES = (1_000, 10_000, 100_000)
REPORT = Path(__file__).resolve().parents[2] / "docs" / "quality" / "mission-015-bench.json"


def _collection(features: list[dict[str, Any]]) -> bytes:
    return json.dumps(
        {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
            "features": features,
        },
        separators=(",", ":"),
    ).encode("utf-8")


def points(count: int) -> bytes:
    features = []
    for index in range(count):
        row, column = divmod(index, 1000)
        features.append(
            {
                "type": "Feature",
                "id": f"p{index:06d}",
                "geometry": {
                    "type": "Point",
                    "coordinates": [
                        round(20.0 + column * 0.0004, 6),
                        round(60.0 + row * 0.0004, 6),
                    ],
                },
                "properties": {
                    "index": index,
                    "class": "even" if index % 2 == 0 else "odd",
                    "value": (index % 100) / 10.0,
                },
            }
        )
    return _collection(features)


def parcels(count: int) -> bytes:
    features = []
    for index in range(count):
        row, column = divmod(index, 40)
        minx = 20.0 + column * 0.001
        miny = 60.0 + (index // 40) * 0.001
        features.append(
            {
                "type": "Feature",
                "id": f"b{index:06d}",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [round(minx, 6), round(miny, 6)],
                            [round(minx + 0.0008, 6), round(miny, 6)],
                            [round(minx + 0.0008, 6), round(miny + 0.0008, 6)],
                            [round(minx, 6), round(miny + 0.0008, 6)],
                            [round(minx, 6), round(miny, 6)],
                        ]
                    ],
                },
                "properties": {"parcel": index, "use": ("farm", "wood", "urban")[index % 3]},
            }
        )
    return _collection(features)


def zones() -> bytes:
    features = []
    for index in range(16):
        row, column = divmod(index, 4)
        minx = 20.0 + column * 0.03
        miny = 60.0 + row * 0.03
        features.append(
            {
                "type": "Feature",
                "id": f"z{index}",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [minx, miny],
                            [minx + 0.03, miny],
                            [minx + 0.03, miny + 0.03],
                            [minx, miny + 0.03],
                            [minx, miny],
                        ]
                    ],
                },
                "properties": {"zone": f"Z{index:02d}"},
            }
        )
    return _collection(features)


def _time(fn: Callable[[], Any]) -> tuple[Any, float]:
    started = time.perf_counter()
    value = fn()
    return value, round((time.perf_counter() - started) * 1000.0, 2)


def _purge(session) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    versions = (
        "(SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
        " WHERE d.slug = :slug)"
    )
    assets = (
        "(SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
        " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)"
    )
    try:
        session.execute(
            text("DELETE FROM lineage WHERE child_type = 'derived_product'"
                 " AND child_id IN (SELECT dp.id FROM derived_product dp"
                 " WHERE dp.source_asset_id IN " + assets + ")"),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM derived_adoption WHERE destination_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM derived_product WHERE source_asset_id IN " + assets),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM job_run WHERE job_id IN (SELECT id FROM job"
                 " WHERE input_asset_id IN " + assets + ")"),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM job WHERE input_asset_id IN " + assets),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM vector_source_feature WHERE source_id IN"
                 " (SELECT vs.id FROM vector_source vs WHERE vs.asset_id IN "
                 + assets + ")"),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM vector_profile WHERE asset_id IN " + assets),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM vector_source WHERE asset_id IN " + assets),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM validation_report WHERE dataset_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM version_permission WHERE dataset_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM asset WHERE dataset_version_id IN " + versions),
            {"slug": SLUG},
        )
        session.execute(
            text("DELETE FROM dataset_version WHERE dataset_id IN"
                 " (SELECT id FROM dataset WHERE slug = :slug)"),
            {"slug": SLUG},
        )
        session.execute(text("DELETE FROM dataset WHERE slug = :slug"), {"slug": SLUG})
        session.execute(
            text("DELETE FROM license_permission WHERE license_id IN"
                 " (SELECT id FROM license WHERE code = :code)"),
            {"code": LICENCE},
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
        session.execute(
            text("DELETE FROM auth_session WHERE user_id IN"
                 " (SELECT id FROM user_account WHERE email = :email)"),
            {"email": EMAIL},
        )
        session.execute(
            text("DELETE FROM user_role WHERE user_id IN"
                 " (SELECT id FROM user_account WHERE email = :email)"),
            {"email": EMAIL},
        )
        session.execute(text("DELETE FROM user_account WHERE email = :email"), {"email": EMAIL})
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


def main() -> int:
    settings = get_settings()
    storage = get_storage()
    session = get_session_factory()()
    _purge(session)
    ensure_crs_row(session, 4326)

    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()
    user = User(email=EMAIL, password_hash=hash_password(PASSWORD))
    session.add(user)
    session.flush()
    session.add(UserRole(user_id=user.id, role_name="curator"))
    actor = Actor(id=str(user.id), email=EMAIL, roles=frozenset({"curator"}))

    licence = License(code=LICENCE, name="Synthetic benchmark licence", review_status="approved")
    session.add(licence)
    session.flush()
    for action in (
        "internal_view",
        "internal_analysis",
        "public_view",
        "public_download",
        "redistribution",
    ):
        session.add(LicensePermission(license_id=licence.id, action=action, allowed=True))

    dataset = Dataset(
        slug=SLUG,
        title="SYNTHETIC vector benchmark (no real data)",
        domain="physical",
        license_id=licence.id,
    )
    session.add(dataset)
    session.flush()
    version = DatasetVersion(
        dataset_id=dataset.id,
        version_label="bench-0001",
        status="draft",
        access_route="view_only",
        crs_srid=4326,
    )
    session.add(version)
    session.flush()
    session.commit()

    def add_asset(name: str, payload: bytes, fmt: str = "GEOJSON") -> Asset:
        key = f"bronze/{uuid.uuid4()}/{name}"
        handle = tempfile.NamedTemporaryFile(prefix="bench-15-", suffix=".geojson", delete=False)
        path = Path(handle.name)
        handle.write(payload)
        handle.close()
        try:
            with path.open("rb") as source:
                metadata = storage.put(key, source, content_type="application/geo+json")
        finally:
            path.unlink(missing_ok=True)
        asset = Asset(
            dataset_version_id=version.id,
            role="raw",
            filename=name,
            format=fmt,
            size_bytes=metadata.size,
            sha256=metadata.sha256,
            storage_key=key,
            crs_srid=4326,
            crs_source="header",
            is_immutable=True,
        )
        session.add(asset)
        session.flush()
        return asset

    report: dict[str, Any] = {
        "mission": "015",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "machine": {
            "platform": platform.platform(),
            "processor": platform.processor() or platform.machine(),
            "cpu_count": __import__("os").cpu_count(),
            "python": platform.python_version(),
        },
        "database": {},
        "config": {
            "vector_staging_batch_size": settings.vector_staging_batch_size,
            "vector_query_timeout_ms": settings.vector_query_timeout_ms,
            "vector_query_max_features": settings.vector_query_max_features,
            "vector_join_max_pairs": settings.vector_join_max_pairs,
        },
        "note": (
            "Synthetic features near 20 E 60 N. No real dataset, licence or "
            "measurement is involved. The 200 000 feature threshold (V-10) is not "
            "closed by this run."
        ),
        "sizes": {},
        "jobs": {},
    }
    versions = session.execute(
        text("SELECT version(), postgis_full_version()")
    ).one()
    settings_rows = dict(
        session.execute(
            text(
                "SELECT name, setting FROM pg_settings WHERE name IN"
                " ('work_mem','maintenance_work_mem','shared_buffers','max_parallel_workers_per_gather')"
            )
        ).all()
    )
    report["database"] = {
        "postgresql": versions[0],
        "postgis": versions[1],
        "settings": settings_rows,
    }

    zones_asset = add_asset("zones.geojson", zones())
    session.commit()
    service.stage(session, payload=VectorStageIn(asset_id=zones_asset.id), actor=actor)
    session.commit()
    zone_source = session.scalars(
        select(VectorSource).where(VectorSource.asset_id == zones_asset.id)
    ).one()

    sources: dict[int, VectorSource] = {}
    for size in SIZES:
        payload = points(size)
        asset = add_asset(f"points-{size}.geojson", payload)
        session.commit()
        report["sizes"][str(size)] = {"payload_bytes": len(payload)}
        tracemalloc.start()
        _result, stage_ms = _time(
            lambda: service.stage(
                session, payload=VectorStageIn(asset_id=asset.id), actor=actor
            )
        )
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        session.commit()
        source = session.scalars(
            select(VectorSource).where(VectorSource.asset_id == asset.id)
        ).one()
        sources[size] = source
        _report, validate_ms = _time(
            lambda: service.validate(
                session, payload=VectorValidateIn(source_id=source.id), actor=actor
            )
        )
        session.commit()

        _bbox, bbox_ms = _time(
            lambda: service.query(
                session,
                payload=VectorQueryIn(
                    source_id=source.id, bbox=[20.0, 60.0, 20.002, 60.002], limit=100
                ),
                actor=actor,
            )
        )
        _attribute, attribute_ms = _time(
            lambda: service.query(
                session,
                payload=VectorQueryIn(
                    source_id=source.id,
                    filters=[{"column": "index", "op": "gte", "value": size - 100}],
                    limit=100,
                ),
                actor=actor,
            )
        )
        try:
            _join, join_ms = _time(
                lambda: service.join(
                    session,
                    payload=VectorJoinIn(
                        source_id=source.id, target_id=zone_source.id, predicate="intersects"
                    ),
                    actor=actor,
                )
            )
            join_outcome = "completed"
            join_count = _join.get("count")
        except AppError as error:
            # A timeout is a result: the guard is part of the measured behaviour.
            if error.code != "VECTOR_QUERY_TIMEOUT":
                raise
            join_ms = None
            join_outcome = error.code
            join_count = None
            session.rollback()

        session.execute(text("SET LOCAL enable_seqscan = off"))
        plan = session.execute(
            text(
                "EXPLAIN (FORMAT JSON) SELECT id FROM vector_source_feature"
                " WHERE geom && ST_MakeEnvelope(:a,:b,:c,:d,4326)"
            ),
            {"a": 20.0, "b": 60.0, "c": 20.002, "d": 60.002},
        ).scalar_one()
        session.execute(text("SET LOCAL enable_seqscan = on"))
        plan_text = json.dumps(plan)
        plan_nodes: list[dict[str, Any]] = []

        def collect(node: Any) -> None:
            if isinstance(node, dict):
                if "Node Type" in node:
                    plan_nodes.append(
                        {
                            key: node[key]
                            for key in ("Node Type", "Index Name", "Relation Name")
                            if key in node
                        }
                    )
                for value in node.values():
                    collect(value)
            elif isinstance(node, list):
                for value in node:
                    collect(value)

        collect(plan)

        report["sizes"][str(size)].update(
            {
                "staging_ms": stage_ms,
                "staging_peak_python_bytes": peak,
                "validation_ms": validate_ms,
                "bbox_query_ms": bbox_ms,
                "attribute_query_ms": attribute_ms,
                "join_ms": join_ms,
                "join_outcome": join_outcome,
                "join_count": join_count,
                "bbox_plan_nodes": plan_nodes,
                "gist_index_in_plan": "ix_vector_source_feature_geom" in plan_text,
            }
        )

    # A 1 000-feature overlay, buffer, measurement and artifact run.
    payload = parcels(1_000)
    asset = add_asset("parcels-1000.geojson", payload)
    session.commit()
    _result, stage_ms = _time(
        lambda: service.stage(session, payload=VectorStageIn(asset_id=asset.id), actor=actor)
    )
    session.commit()
    parcel_source = session.scalars(
        select(VectorSource).where(VectorSource.asset_id == asset.id)
    ).one()
    report["jobs"]["parcel_count"] = 1_000
    footprint = session.execute(
        text(
            "SELECT pg_size_pretty(pg_relation_size('vector_source_feature')) AS table_size,"
            " pg_size_pretty(pg_indexes_size('vector_source_feature')) AS index_size,"
            " pg_size_pretty(pg_total_relation_size('vector_source_feature')) AS total_size"
        )
    ).one()
    report["database"]["vector_footprint_100k"] = {
        "table": footprint[0],
        "indexes": footprint[1],
        "total": footprint[2],
    }
    report["jobs"]["staging_ms"] = stage_ms

    def run_job(operation: str, parameters: dict[str, Any], source: VectorSource) -> tuple[dict, DerivedProduct | None]:
        job = service.create_job(
            session,
            actor=actor,
            payload=VectorJobCreateIn(
                source_id=source.id,
                operation=operation,
                parameters=parameters,
                overlay_crs="EPSG:4326" if "overlay" in parameters else None,
            ),
        )
        session.commit()
        started = time.perf_counter()
        factory = get_session_factory()
        with factory() as own:
            worker.process_one(own, settings=settings, storage=storage, worker="bench-15")
        elapsed = round((time.perf_counter() - started) * 1000.0, 2)
        session.expire_all()
        job = session.get(Job, job.id)
        if job.status != "succeeded":
            raise RuntimeError(f"{operation} failed: {job.error_code} {job.error_detail}")
        product = session.scalars(
            select(DerivedProduct).where(DerivedProduct.job_id == job.id)
        ).first()
        return {"status": job.status, "duration_ms": elapsed, "result": job.result}, product

    overlay = {
        "type": "Polygon",
        "coordinates": [
            [
                [20.0, 60.0],
                [20.01, 60.0],
                [20.01, 60.01],
                [20.0, 60.01],
                [20.0, 60.0],
            ]
        ],
    }
    intersection, product = run_job("intersection", {"overlay": overlay}, parcel_source)
    report["jobs"]["intersection"] = intersection
    if product is not None:
        report["jobs"]["intersection"]["output_bytes"] = product.size_bytes
        report["jobs"]["intersection"]["output_features"] = product.feature_count

    buffer, product = run_job(
        "buffer_geodesic", {"distance": 100, "segments": 8}, sources[1_000]
    )
    report["jobs"]["buffer_geodesic"] = buffer
    if product is not None:
        report["jobs"]["buffer_geodesic"]["output_bytes"] = product.size_bytes
        report["jobs"]["buffer_geodesic"]["output_features"] = product.feature_count

    area, _ = run_job("area", {}, parcel_source)
    report["jobs"]["area"] = {
        "duration_ms": area["duration_ms"],
        "feature_count": (area["result"] or {}).get("feature_count"),
        "total": (area["result"] or {}).get("total"),
        "measurement": (area["result"] or {}).get("measurement"),
    }
    length, _ = run_job("length", {}, zone_source)
    report["jobs"]["length"] = {
        "duration_ms": length["duration_ms"],
        "feature_count": (length["result"] or {}).get("feature_count"),
        "measurement": (length["result"] or {}).get("measurement"),
    }

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    print(f"report: {REPORT}")
    session.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
