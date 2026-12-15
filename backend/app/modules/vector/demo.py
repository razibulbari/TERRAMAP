"""The synthetic Aster Vale demonstration, built through the real vector engine.

Nothing here writes geometry straight into a layer. The sequence is:

1. write deterministic synthetic GeoJSON to the fixture folder;
2. register each file as an immutable raw asset (bronze object + checksum);
3. stage it into PostGIS through `vector.sources.stage_source`;
4. validate the staged source through `vector.validation.validate_source`;
5. run spatial operations as `vector_process` jobs through the worker;
6. adopt each derived product into one draft dataset version;
7. validate the version with the Mission 014 rules and publish it;
8. create map layers that point at the raw or derived asset.

The demonstration exists only in `TERRAMAP_ENVIRONMENT=local`, because a map
layer may serve a synthetic product only there. It is labelled synthetic in the
licence code, the dataset title and every layer title.

Run it with `python -m scripts.mission015_demo`.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import sys
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError, ConfigurationError
from app.core.security import hash_password
from app.db.session import get_session_factory
from app.modules.catalog import curation
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
from app.modules.catalog.versions import adopt_product
from app.modules.iam.models import Role, User, UserRole
from app.modules.iam.policy import Actor
from app.modules.ingestion.registration import ensure_crs_row
from app.modules.processing import worker
from app.modules.processing.models import DerivedProduct, Job
from app.modules.publication.models import Layer, Style
from app.modules.reference.models import License, LicensePermission, Publisher
from app.modules.storage.base import StorageBackend
from app.modules.storage.factory import get_storage
from app.modules.vector import service
from app.modules.vector.models import VectorSource
from app.modules.vector.schemas import VectorJobCreateIn, VectorStageIn, VectorValidateIn

DEMO_SLUG = "syn-03-aster-vale"
DEMO_LICENCE = "SYNTH-ASTER-VALE-1.0"
DEMO_LICENCE_NAME = "TERRAMAP synthetic demonstration licence (not a real licence)"
DEMO_PUBLISHER = "TERRAMAP synthetic demonstration"
DEMO_VERSION = "demo-0001"
DEMO_PASSWORD_ENV = "TERRAMAP_DEMO_PASSWORD"
DEMO_MIN_PASSWORD_LENGTH = 12
CURATOR_EMAIL = "demo.curator@terramap.local"
ANALYST_EMAIL = "demo.analyst@terramap.local"
LAYER_PREFIX = "syn-aster-"

TITLE = "TERRAMAP — Synthetic GIS Demonstration"
WARNING = (
    "All displayed geographic features are synthetic test data. They do not "
    "represent real-world locations, boundaries, infrastructure, or observations."
)
SCENARIO = (
    "Aster Vale is a fictional 4 km × 4 km study area at 20° E, 60° N. It is not "
    "Khulna, not Bangladesh and not a real place. Four fictional zones contain "
    "parcels, waterways and observation sites. Every layer below comes from these "
    "files, staged in PostGIS and processed by a real vector job."
)

BACKEND = Path(__file__).resolve().parents[3]
FIXTURE_DIR = BACKEND / "tests" / "fixtures" / "synthetic" / "aster-vale"


# --------------------------------------------------------------------------
# deterministic fixtures
# --------------------------------------------------------------------------

# 0.01 degrees of longitude at 60 N is about 556 m; the whole area is about
# 2.2 km wide and 4.4 km tall at the latitude of the synthetic centre.
ZONES = (
    ("AV-A", "Northwest", "meadow", 1420, None),
    ("AV-B", "Northeast", "woodland", 980, "2026-03-14"),
    ("AV-C", "Southwest", "wetland", 610, None),
    ("AV-D", "Southeast", "meadow", 1750, "2026-05-02"),
)


def _polygon(minx: float, miny: float, maxx: float, maxy: float) -> dict[str, Any]:
    return {
        "type": "Polygon",
        "coordinates": [
            [
                [minx, miny],
                [maxx, miny],
                [maxx, maxy],
                [minx, maxy],
                [minx, miny],
            ]
        ],
    }


def _collection(features: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "FeatureCollection",
        "name": "SYNTHETIC Aster Vale demonstration",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
        "features": features,
    }


def _feature(fid: str, geometry: dict[str, Any] | None, properties: dict[str, Any]) -> dict[str, Any]:
    return {"type": "Feature", "id": fid, "geometry": geometry, "properties": properties}


def zones() -> dict[str, Any]:
    features = []
    for index, (code, name, habitat, population, designated) in enumerate(ZONES):
        row, column = divmod(index, 2)
        minx = 20.0 + column * 0.02
        miny = 60.0 + (1 - row) * 0.02
        features.append(
            _feature(
                code.lower(),
                _polygon(minx, miny, minx + 0.02, miny + 0.02),
                {
                    "zone": name,
                    "code": code,
                    "habitat": habitat,
                    "population": population,
                    "designated": designated,
                    "synthetic": True,
                },
            )
        )
    return _collection(features)


def waterways() -> dict[str, Any]:
    return _collection(
        [
            _feature(
                "creek-01",
                {
                    "type": "LineString",
                    "coordinates": [[20.001, 60.010], [20.012, 60.014], [20.024, 60.012], [20.039, 60.018]],
                },
                {"name": "Aster Creek", "class": "minor", "flow": "perennial", "synthetic": True},
            ),
            _feature(
                "brook-02",
                {
                    "type": "MultiLineString",
                    "coordinates": [
                        [[20.004, 60.031], [20.015, 60.028], [20.021, 60.030]],
                        [[20.021, 60.030], [20.031, 60.026]],
                    ],
                },
                {"name": "Vale Brook", "class": "minor", "flow": "seasonal", "synthetic": True},
            ),
        ]
    )


def sites() -> dict[str, Any]:
    features = []
    positions = [
        (20.004, 60.005), (20.008, 60.015), (20.014, 60.003), (20.018, 60.012),
        (20.023, 60.006), (20.028, 60.016), (20.034, 60.004), (20.037, 60.013),
        (20.006, 60.024), (20.016, 60.034), (20.046, 60.046), (20.050, 60.005),
    ]
    for index, (x, y) in enumerate(positions, start=1):
        kind = ("spring", "well", "gauge")[index % 3]
        features.append(
            _feature(
                f"site-{index:02d}",
                {"type": "Point", "coordinates": [x, y]},
                {
                    "site_id": f"S{index:02d}",
                    "kind": kind,
                    "reading": None if index % 5 == 0 else round(3.5 + index * 0.7, 2),
                    "observed": "2026-12-01",
                    "synthetic": True,
                },
            )
        )
    features.append(
        _feature(
            "site-multi-13",
            {"type": "MultiPoint", "coordinates": [[20.011, 60.021], [20.012, 60.022]]},
            {
                "site_id": "S13",
                "kind": "well",
                "reading": 4.4,
                "observed": "2026-12-01",
                "synthetic": True,
            },
        )
    )
    return _collection(features)


def parcels() -> dict[str, Any]:
    features = []
    index = 0
    for row in range(5):
        for column in range(6):
            index += 1
            minx = 20.001 + column * 0.0063
            miny = 60.001 + row * 0.0075
            use = ("farm", "wood", "urban", "wetland")[index % 4]
            features.append(
                _feature(
                    f"parcel-{index:03d}",
                    _polygon(minx, miny, minx + 0.0058, miny + 0.0068),
                    {
                        "parcel_id": f"P{index:03d}",
                        "use": use,
                        "area_ha": round(0.9 + (index % 7) * 0.35, 2),
                        "owner": None if index % 5 == 0 else f"synthetic holder {index:02d}",
                        "rating": index % 4,
                        "synthetic": True,
                    },
                )
            )
    return _collection(features)


def invalid_geometry() -> dict[str, Any]:
    return _collection(
        [
            _feature(
                "bowtie-01",
                {
                    "type": "Polygon",
                    "coordinates": [
                        [[20.001, 60.001], [20.011, 60.011], [20.011, 60.001], [20.001, 60.011], [20.001, 60.001]]
                    ],
                },
                {"name": "self-intersecting fixture", "synthetic": True},
            ),
            _feature(
                "overlap-02",
                _polygon(20.003, 60.002, 20.013, 60.012),
                {"name": "overlapping ring fixture", "synthetic": True},
            ),
        ]
    )


def density() -> dict[str, Any]:
    """20 000 synthetic sample points, dense enough to need vector tiles."""
    features = []
    for index in range(20_000):
        row, column = divmod(index, 200)
        features.append(
            _feature(
                f"sample-{index:05d}",
                {
                    "type": "Point",
                    "coordinates": [
                        round(20.001 + column * 0.00024, 6),
                        round(60.001 + row * 0.00019, 6),
                    ],
                },
                {
                    "sample_id": f"X{index:05d}",
                    "value": round((index % 97) * 0.13, 2),
                    "stratum": ("a", "b", "c")[index % 3],
                    "synthetic": True,
                },
            )
        )
    return _collection(features)


def contours() -> dict[str, Any]:
    """120 complex polygons with 64 vertices each."""
    features = []
    for index in range(120):
        row, column = divmod(index, 12)
        cx = 20.004 + column * 0.0038
        cy = 60.004 + row * 0.0035
        ring: list[list[float]] = []
        for step in range(64):
            angle = 2.0 * math.pi * step / 64.0
            radius = 0.0011 * (1.0 + 0.25 * math.sin(3.0 * angle + index))
            ring.append(
                [round(cx + radius * math.cos(angle), 7), round(cy + radius * math.sin(angle), 7)]
            )
        ring.append(ring[0])
        features.append(
            _feature(
                f"contour-{index:03d}",
                {"type": "Polygon", "coordinates": [ring]},
                {
                    "band": index % 7,
                    "elevation_m": round(20.0 + index * 1.5, 1),
                    "synthetic": True,
                },
            )
        )
    return _collection(features)


def reaches() -> dict[str, Any]:
    """40 long, meandering lines with 160 vertices each."""
    features = []
    for index in range(40):
        start_y = 60.001 + (index % 20) * 0.0019
        start_x = 20.001 + (index // 20) * 0.024
        coordinates = [
            [
                round(start_x + step * 0.00027, 6),
                round(start_y + 0.0004 * math.sin(step / 9.0 + index), 6),
            ]
            for step in range(160)
        ]
        features.append(
            _feature(
                f"reach-{index:02d}",
                {"type": "LineString", "coordinates": coordinates},
                {
                    "reach_id": f"R{index:02d}",
                    "order": 1 + index % 4,
                    "synthetic": True,
                },
            )
        )
    return _collection(features)


FIXTURES = {
    "zones": zones,
    "waterways": waterways,
    "sites": sites,
    "parcels": parcels,
    "invalid": invalid_geometry,
    # Mission 016: datasets large enough that the map must use vector tiles.
    "density": density,
    "contours": contours,
    "reaches": reaches,
}

TILED_FIXTURES = ("density", "contours", "reaches")


def write_fixtures(directory: Path = FIXTURE_DIR) -> dict[str, Any]:
    """Write every fixture and return a manifest with checksums and counts."""
    directory.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {
        "dataset": DEMO_SLUG,
        "title": TITLE,
        "warning": WARNING,
        "scenario": SCENARIO,
        "crs": "EPSG:4326",
        "note": (
            "SYNTHETIC fixtures. Coordinates are near 20 E 60 N, about 4 000 km "
            "west of Khulna. They are generated by the same function on every run."
        ),
        "files": {},
    }
    for name, builder in FIXTURES.items():
        document = builder()
        payload = json.dumps(document, indent=1, sort_keys=True).encode("utf-8") + b"\n"
        path = directory / f"{name}.geojson"
        path.write_bytes(payload)
        try:
            recorded_path = str(path.resolve().relative_to(BACKEND.resolve())).replace(os.sep, "/")
        except ValueError:
            # A caller-supplied directory outside backend/ (for example a test
            # temp folder) keeps just the file name rather than leaking a host path.
            recorded_path = path.name
        manifest["files"][name] = {
            "path": recorded_path,
            "sha256": hashlib.sha256(payload).hexdigest(),
            "size_bytes": len(payload),
            "features": len(document["features"]),
            "geometry_types": sorted(
                {
                    str(feature["geometry"]["type"]).upper()
                    for feature in document["features"]
                    if feature.get("geometry")
                }
            ),
        }
    return manifest


def fixture_bytes(name: str) -> tuple[bytes, dict[str, Any]]:
    document = FIXTURES[name]()
    payload = json.dumps(document, indent=1, sort_keys=True).encode("utf-8") + b"\n"
    return payload, document


# --------------------------------------------------------------------------
# seeding through the real services
# --------------------------------------------------------------------------

LAYER_SPECS = (
    # (key, title, family, display_order, legend, operation, derived)
    ("zones", "Zones (staged source)", "Polygon", 10, [("meadow", "#7fbf9b"), ("woodland", "#3f7f5f"), ("wetland", "#4f8fb3")], None, False),
    ("waterways", "Waterways (staged source)", "MultiLineString", 20, [("minor watercourse", "#3b6ea5")], None, False),
    ("parcels", "Land parcels (staged source)", "Polygon", 30, [("farm", "#c9a24a"), ("wood", "#4f7f4a"), ("urban", "#8d7f98"), ("wetland", "#5b9fb5")], None, False),
    ("sites", "Observation sites (staged source)", "MultiPoint", 40, [("spring", "#2f6fb0"), ("well", "#1f9e89"), ("gauge", "#a35c9e")], None, False),
    ("union", "Derived: dissolved zones", "MultiPolygon", 50, [("dissolved zone", "#8a6fbf")], "union", True),
    ("intersection", "Derived: parcels clipped to zone B", "MultiPolygon", 60, [("intersection", "#d08a3a")], "intersection", True),
    ("difference", "Derived: parcels outside zone A", "MultiPolygon", 70, [("difference", "#b25b6b")], "difference", True),
    ("buffer", "Derived: 300 m observation buffers", "MultiPolygon", 80, [("300 m geodesic buffer", "#2f9e6f")], "buffer_geodesic", True),
    ("repair", "Derived: repaired geometry (audit)", "MultiPolygon", 90, [("repaired with ST_MakeValid", "#9e5bb0")], "repair_geometry", True),
    # Mission 016 tiled layers. These are staged sources served as PostGIS vector
    # tiles, so the browser never downloads the whole dataset.
    ("density", "Survey samples — 20 000 points (vector tiles)", "Point", 5, [("synthetic sample", "#e08a3c")], None, False),
    ("contours", "Terrain bands — complex polygons (vector tiles)", "Polygon", 7, [("synthetic band", "#9a7fbf")], None, False),
    ("reaches", "River reaches — long lines (vector tiles)", "LineString", 8, [("synthetic reach", "#3b6ea5")], None, False),
)

OPERATIONS = (
    # key, source, operation, parameters
    ("buffer", "sites", "buffer_geodesic", {"distance": 300, "segments": 16}),
    # Mission 018: the overlays must not partition the parcel extent, or the
    # intersection and difference results are mathematically identical. The
    # intersection takes an east-north band; the difference removes a west strip.
    ("intersection", "parcels", "intersection", {"overlay": _polygon(20.028, 60.012, 20.040, 60.030)}),
    ("difference", "parcels", "difference", {"overlay": _polygon(20.001, 60.001, 20.016, 60.039)}),
    ("repair", "invalid", "repair_geometry", {}),
    ("union", "zones", "union", {}),
)


def _ensure_roles(session: Session) -> None:
    for name in ("viewer", "analyst", "curator", "admin"):
        if session.get(Role, name) is None:
            session.add(Role(name=name, description=name))
    session.flush()


def _demo_password(existing: list[User | None]) -> str:
    """Return the password for the demonstration accounts.

    There is no built-in default. A committed default would be a credential in
    the repository, even when the accounts hold synthetic data only. The
    password comes from the environment, or it is generated once and printed.
    """
    given = os.environ.get(DEMO_PASSWORD_ENV)
    if given:
        if len(given) < DEMO_MIN_PASSWORD_LENGTH:
            raise AppError(
                code="VECTOR_DEMO_PASSWORD_WEAK",
                message=(
                    f"{DEMO_PASSWORD_ENV} must be at least "
                    f"{DEMO_MIN_PASSWORD_LENGTH} characters"
                ),
                status=422,
            )
        return given
    if any(user is not None for user in existing):
        raise AppError(
            code="VECTOR_DEMO_PASSWORD_REQUIRED",
            message=(
                "the demonstration accounts already exist; set "
                f"{DEMO_PASSWORD_ENV} to recreate the demonstration, or drop the "
                "demonstration database and build it again"
            ),
            status=409,
        )
    generated = secrets.token_urlsafe(18)
    print(
        "\n" + "=" * 72 + "\n"
        f"{DEMO_PASSWORD_ENV} is not set. A one-time password was generated for\n"
        f"{CURATOR_EMAIL} and {ANALYST_EMAIL}:\n\n    {generated}\n\n"
        "It is not stored or logged anywhere. Copy it now, or set\n"
        f"{DEMO_PASSWORD_ENV} yourself and rebuild the demonstration.\n" + "=" * 72,
        file=sys.stderr,
    )
    return generated


def _ensure_users(session: Session) -> tuple[Actor, Actor]:
    accounts = ((CURATOR_EMAIL, "curator"), (ANALYST_EMAIL, "analyst"))
    existing = [
        session.scalars(select(User).where(User.email == email)).first()
        for email, _role in accounts
    ]
    password = _demo_password(existing)
    actors: list[Actor] = []
    for (email, role), user in zip(accounts, existing, strict=True):
        if user is None:
            user = User(email=email, password_hash=hash_password(password))
            session.add(user)
            session.flush()
            session.add(UserRole(user_id=user.id, role_name=role))
        actors.append(
            Actor(id=str(user.id), email=email, roles=frozenset({role}))
        )
    return actors[0], actors[1]


def _ensure_licence(session: Session) -> License:
    licence = session.scalars(select(License).where(License.code == DEMO_LICENCE)).first()
    if licence is None:
        licence = License(
            code=DEMO_LICENCE,
            name=DEMO_LICENCE_NAME,
            url=None,
            attribution_required=False,
            review_status="approved",
            notes=(
                "SYNTHETIC demonstration licence written by TERRAMAP. It grants "
                "internal view and internal analysis only; public view, download "
                "and redistribution stay denied. It is not a real third-party "
                "licence and covers no real dataset."
            ),
        )
        session.add(licence)
        session.flush()
    else:
        licence.review_status = "approved"
    for action, allowed in (
        ("internal_view", True),
        ("internal_analysis", True),
        ("public_view", False),
        ("public_download", False),
        ("redistribution", False),
    ):
        row = session.scalars(
            select(LicensePermission).where(
                LicensePermission.license_id == licence.id,
                LicensePermission.action == action,
            )
        ).first()
        if row is None:
            session.add(
                LicensePermission(
                    license_id=licence.id,
                    action=action,
                    allowed=allowed,
                    condition_text="synthetic demonstration; not a real licence",
                )
            )
        else:
            row.allowed = allowed
    session.flush()
    return licence


def _purge(session: Session) -> list[str]:
    """Remove only the demonstration rows. Other data is never touched."""
    keys: list[str] = []
    dataset_ids = list(
        session.scalars(select(Dataset.id).where(Dataset.slug == DEMO_SLUG)).all()
    )
    if dataset_ids:
        keys = list(
            session.scalars(
                text(
                    "SELECT a.storage_key FROM asset a JOIN dataset_version dv"
                    " ON dv.id = a.dataset_version_id JOIN dataset d ON d.id = dv.dataset_id"
                    " WHERE d.slug = :slug"
                ),
                {"slug": DEMO_SLUG},
            ).all()
        )
        keys += list(
            session.scalars(
                text(
                    "SELECT dp.storage_key FROM derived_product dp"
                    " JOIN asset a ON a.id = dp.source_asset_id"
                    " JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                    " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug"
                ),
                {"slug": DEMO_SLUG},
            ).all()
        )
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
        if dataset_ids:
            session.execute(
                text(
                    "DELETE FROM lineage WHERE child_type = 'derived_product'"
                    " AND child_id IN (SELECT dp.id FROM derived_product dp"
                    " WHERE dp.source_asset_id IN " + assets + ")"
                ),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM derived_adoption WHERE destination_version_id IN " + versions),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM derived_product WHERE source_asset_id IN " + assets),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text(
                    "DELETE FROM job_run WHERE job_id IN (SELECT j.id FROM job j"
                    " WHERE j.input_asset_id IN " + assets + ")"
                ),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM job WHERE input_asset_id IN " + assets),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM validation_report WHERE dataset_version_id IN " + versions),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM version_permission WHERE dataset_version_id IN " + versions),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text(
                    "DELETE FROM vector_source_feature WHERE source_id IN"
                    " (SELECT vs.id FROM vector_source vs JOIN asset a ON a.id = vs.asset_id"
                    " JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                    " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug = :slug)"
                ),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM vector_profile WHERE asset_id IN " + assets),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM vector_source WHERE asset_id IN " + assets),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM asset WHERE dataset_version_id IN " + versions),
                {"slug": DEMO_SLUG},
            )
            session.execute(
                text("DELETE FROM layer WHERE slug LIKE :prefix"),
                {"prefix": f"{LAYER_PREFIX}%"},
            )
            session.execute(
                text("DELETE FROM style WHERE name LIKE 'SYNTHETIC Aster Vale%'")
            )
            session.execute(
                text(
                    "DELETE FROM dataset_version WHERE dataset_id IN"
                    " (SELECT id FROM dataset WHERE slug = :slug)"
                ),
                {"slug": DEMO_SLUG},
            )
            session.execute(text("DELETE FROM dataset WHERE slug = :slug"), {"slug": DEMO_SLUG})
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()
    return keys


def _publisher(session: Session) -> Publisher:
    publisher = session.scalars(
        select(Publisher).where(Publisher.name == DEMO_PUBLISHER)
    ).first()
    if publisher is None:
        publisher = Publisher(name=DEMO_PUBLISHER, acronym="SYNTH", url=None)
        session.add(publisher)
        session.flush()
    return publisher


def _raw_asset(session, storage: StorageBackend, version, name: str, payload: bytes) -> Asset:
    key = f"bronze/{uuid.uuid4()}/{name}.geojson"
    import tempfile

    handle = tempfile.NamedTemporaryFile(prefix="terramap-demo-", suffix=".geojson", delete=False)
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
        filename=f"{name}.geojson",
        format="GEOJSON",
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


def _run_job(
    session: Session, settings: Settings, storage: StorageBackend, job_id: uuid.UUID
) -> Job:
    factory = get_session_factory()
    session.commit()
    with factory() as own:
        status = worker.process_one(
            own, settings=settings, storage=storage, worker="mission015-demo"
        )
    session.expire_all()
    job = session.get(Job, job_id)
    if job is None:
        raise AppError(
            code="DEMO_JOB_MISSING", message=f"no job ran (worker said {status})", status=500
        )
    if job.status != "succeeded":
        raise AppError(
            code="DEMO_JOB_FAILED",
            message=f"{job.operation}: {job.error_code} {job.error_detail}",
            status=500,
        )
    return job


def seed_demo(
    session: Session,
    *,
    storage: StorageBackend | None = None,
    settings: Settings | None = None,
) -> dict[str, Any]:
    """Reset and rebuild the demonstration. Returns a machine-readable summary."""
    settings = settings or get_settings()
    if settings.environment != "local":
        raise ConfigurationError(
            "the synthetic demonstration is restricted to TERRAMAP_ENVIRONMENT=local"
        )
    storage = storage or get_storage()
    manifest = write_fixtures()

    removed = _purge(session)
    for key in removed:
        try:
            if storage.head(key) is not None:
                storage.delete(key)
        except Exception:  # noqa: BLE001 - cleanup never blocks the rebuild
            pass

    _ensure_roles(session)
    curator, analyst = _ensure_users(session)
    publisher = _publisher(session)
    licence = _ensure_licence(session)
    ensure_crs_row(session, 4326)
    session.commit()

    dataset = Dataset(
        slug=DEMO_SLUG,
        title=f"{TITLE} — Aster Vale (all features synthetic)",
        domain="physical",
        publisher_id=publisher.id,
        license_id=licence.id,
        legacy_code="SYN-03",
        description=f"{WARNING} {SCENARIO}",
        status="active",
    )
    session.add(dataset)
    session.flush()
    version = DatasetVersion(
        dataset_id=dataset.id,
        version_label=DEMO_VERSION,
        status="draft",
        observation_start=None,
        observation_precision="unknown",
        publication_date=None,
        publication_precision="unknown",
        access_route="view_only",
        crs_srid=4326,
        vertical_datum="UNKNOWN",
        resolution_text="Synthetic vector features; no survey resolution",
        is_derived=False,
    )
    session.add(version)
    session.flush()

    assets: dict[str, Asset] = {}
    payloads: dict[str, bytes] = {}
    for name in FIXTURES:
        payloads[name], _document = fixture_bytes(name)
        assets[name] = _raw_asset(session, storage, version, name, payloads[name])
    session.commit()

    sources: dict[str, VectorSource] = {}
    validations: dict[str, Any] = {}
    for name in FIXTURES:
        service.stage(
            session, payload=VectorStageIn(asset_id=assets[name].id), actor=curator
        )
        session.commit()
        source = session.scalars(
            select(VectorSource).where(VectorSource.asset_id == assets[name].id)
        ).one()
        sources[name] = source
        validations[name] = service.validate(
            session, payload=VectorValidateIn(source_id=source.id), actor=analyst
        )
        session.commit()

    jobs: dict[str, Job] = {}
    products: dict[str, DerivedProduct] = {}
    for key, source_name, operation, parameters in OPERATIONS:
        source = sources[source_name]
        job = service.create_job(
            session,
            actor=curator,
            payload=VectorJobCreateIn(
                source_id=source.id,
                operation=operation,
                parameters=parameters,
                overlay_crs="EPSG:4326" if "overlay" in parameters else None,
                idempotency_key=f"mission015-demo-{key}",
            ),
        )
        session.commit()
        job = _run_job(session, settings, storage, job.id)
        jobs[key] = job
        product = session.scalars(
            select(DerivedProduct).where(DerivedProduct.job_id == job.id)
        ).first()
        if product is None:
            raise AppError(
                code="DEMO_PRODUCT_MISSING",
                message=f"{operation} did not register a product",
                status=500,
            )
        products[key] = product

    for key, product in products.items():
        adopt_product(
            session,
            version_id=version.id,
            product_id=product.id,
            actor=curator,
            note=f"Synthetic Aster Vale demonstration: {product.operation}",
            storage=storage,
        )
        session.commit()

    validation = curation.validate_version(
        session, slug=DEMO_SLUG, label=DEMO_VERSION, actor=curator
    )
    if not validation.passed:
        codes = [item.rule_code for item in validation.findings if not item.passed]
        raise AppError(
            code="DEMO_VALIDATION_BLOCKED",
            message=f"the demonstration version did not validate: {', '.join(codes)}",
            status=500,
        )
    publication = curation.publish_version(
        session, slug=DEMO_SLUG, label=DEMO_VERSION, actor=curator
    )

    layer_assets = {
        name: assets[name]
        for name in ("zones", "waterways", "parcels", "sites", *TILED_FIXTURES)
    }
    # Map each derived product to the asset the adoption created.
    adopted: dict[str, Asset] = {}
    for adoption_row in session.execute(
        text(
            "SELECT dp.operation, da.asset_id FROM derived_adoption da"
            " JOIN derived_product dp ON dp.id = da.product_id"
            " WHERE da.destination_version_id = :version"
        ),
        {"version": version.id},
    ).all():
        adopted[str(adoption_row[0])] = session.get(Asset, adoption_row[1])

    layers: list[dict[str, Any]] = []
    for key, title, family, order, legend, operation, derived in LAYER_SPECS:
        if derived:
            asset = adopted.get(operation or "")
        else:
            asset = layer_assets.get(key)
        if asset is None:
            continue
        style = Style(
            name=f"SYNTHETIC Aster Vale {key}",
            maplibre_style={"version": 8, "sources": {}, "layers": []},
            legend={
                "kind": "categories",
                "entries": [{"label": label, "color": color} for label, color in legend],
            },
        )
        session.add(style)
        session.flush()
        layer = Layer(
            slug=f"{LAYER_PREFIX}{key}",
            title=f"{title} — SYNTHETIC",
            dataset_id=dataset.id,
            asset_id=asset.id,
            kind="vector",
            geometry_type=family,
            default_style_id=style.id,
            tile_mode="on_demand" if key in TILED_FIXTURES else "dynamic",
            tile_format="mvt",
            cache_policy="private_no_store",
            min_zoom=0,
            max_zoom=20,
            is_public=False,
            display_order=order,
            status="published",
        )
        session.add(layer)
        session.flush()
        layers.append(
            {
                "slug": layer.slug,
                "title": layer.title,
                "asset_id": str(asset.id),
                "role": asset.role,
                "operation": operation,
                "display_order": order,
            }
        )
    session.commit()

    return {
        "dataset": DEMO_SLUG,
        "title": TITLE,
        "warning": WARNING,
        "scenario": SCENARIO,
        "version": {
            "label": version.version_label,
            "status": session.get(DatasetVersion, version.id).status,
            "crs": "EPSG:4326",
            "validation_verdict": validation.passed,
            "publication": publication.status,
        },
        "accounts": {"curator": CURATOR_EMAIL, "analyst": ANALYST_EMAIL},
        "sources": {
            name: {
                "id": str(source.id),
                "asset_id": str(source.asset_id),
                "features": source.feature_count,
                "sha256": source.source_sha256,
                "verdict": validations[name]["verdict"],
            }
            for name, source in sources.items()
        },
        "jobs": {
            key: {
                "id": str(job.id),
                "operation": job.operation,
                "status": job.status,
                "progress": job.progress,
            }
            for key, job in jobs.items()
        },
        "products": {
            key: {
                "id": str(product.id),
                "operation": product.operation,
                "backend": product.backend,
                "feature_count": product.feature_count,
                "sha256": product.sha256,
                "validation_passed": bool((product.validation or {}).get("passed")),
            }
            for key, product in products.items()
        },
        "layers": layers,
        "fixtures": manifest["files"],
        "removed_objects": len(removed),
    }


__all__ = [
    "DEMO_LICENCE",
    "DEMO_PASSWORD_ENV",
    "DEMO_SLUG",
    "DEMO_VERSION",
    "FIXTURE_DIR",
    "SCENARIO",
    "TITLE",
    "WARNING",
    "seed_demo",
    "write_fixtures",
]
