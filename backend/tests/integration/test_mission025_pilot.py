"""Mission 025 controlled pilot workflow against live PostgreSQL.

The fixture is synthetic and explicitly labelled as such. It uses a non-SYNTH
test licence to exercise the real-data admission path without claiming any
real-world approval or dataset.

Covered:
- structured licence evidence without automatic review;
- candidate technical qualification and failed checks;
- default-deny upload before approval;
- exact binding of checksum, size, target, licence, actions and bbox;
- curator approval, revocation, audit log and readiness stages;
- consent recheck when a licence permission is withdrawn;
- provenance on dataset_version, asset and audit row;
- duplicate/tampered ingestion rollback;
- validation, publication, layer creation, MapLibre MVT routes and feature
  inspection via staged PostGIS data;
- vector query after staging.
"""

from __future__ import annotations

import hashlib
import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app.api.v1.deps import CSRF_COOKIE, CSRF_HEADER, get_actor, get_optional_actor
from app.core.errors import ErrorCode
from app.db.session import get_session, get_session_factory
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.catalog.models import Asset, Dataset, DatasetVersion
from app.modules.iam.policy import Actor
from app.modules.mapping import service as mapping_service
from app.modules.reference.models import License, LicensePermission
from app.modules.temporal.models import PilotAdmission, PilotCandidate
from app.modules.vector import service as vector_service
from app.modules.vector.schemas import VectorQueryIn

pytestmark = pytest.mark.integration

PREFIX = "test-25-"
LICENCE = "TEST-25-PILOT"
CSRF = "mission-025-csrf"
CSRF_COOKIES = {CSRF_COOKIE: CSRF}
CSRF_HEADERS = {CSRF_HEADER: CSRF}
ALLOWED_ACTIONS = ["internal_view", "internal_analysis", "public_view"]
BBOX = [19.9, 59.9, 20.2, 60.2]
ARTIFACT_BBOX = [20.0, 60.0, 20.02, 60.02]


def _geojson() -> bytes:
    document = {
        "type": "FeatureCollection",
        "name": "SYNTHETIC Mission 025 admission fixture",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::4326"}},
        "features": [
            {
                "type": "Feature",
                "id": "water-1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [20.001, 60.001],
                            [20.004, 60.001],
                            [20.004, 60.003],
                            [20.001, 60.003],
                            [20.001, 60.001],
                        ]
                    ],
                },
                "properties": {
                    "feature_group": "water",
                    "name": "SYNTHETIC test water",
                    "synthetic": True,
                },
            },
            {
                "type": "Feature",
                "id": "park-1",
                "geometry": {
                    "type": "Polygon",
                    "coordinates": [
                        [
                            [20.010, 60.010],
                            [20.016, 60.010],
                            [20.016, 60.016],
                            [20.010, 60.016],
                            [20.010, 60.010],
                        ]
                    ],
                },
                "properties": {
                    "feature_group": "park",
                    "name": "SYNTHETIC test park",
                    "synthetic": True,
                },
            },
        ],
    }
    return json.dumps(document, separators=(",", ":")).encode("utf-8")


def _purge(session, actor_ids: tuple[str, ...] = ()) -> None:
    session.rollback()
    session.execute(text("SET session_replication_role = replica"))
    try:
        # Audit rows are append-only in production. Test cleanup removes only
        # rows written by this synthetic fixture so shared-database audit
        # assertions in other modules stay isolated.
        for actor_id in actor_ids:
            session.execute(
                text("DELETE FROM audit_log WHERE actor_id = CAST(:actor_id AS uuid)"),
                {"actor_id": actor_id},
            )
        for pattern in ("%test-25-%", "%TEST-25-PILOT%", "%synthetic-m025%"):
            session.execute(
                text(
                    "DELETE FROM audit_log WHERE after::text LIKE :pattern"
                    " OR before::text LIKE :pattern"
                ),
                {"pattern": pattern},
            )
        session.execute(
            text(
                "DELETE FROM layer WHERE dataset_id IN "
                "(SELECT id FROM dataset WHERE slug LIKE :prefix)"
            ),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text(
                "DELETE FROM style WHERE name LIKE :prefix"
            ),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text(
                "DELETE FROM vector_source_feature WHERE source_id IN ("
                " SELECT vs.id FROM vector_source vs JOIN asset a ON a.id = vs.asset_id"
                " JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE :prefix)"
            ),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text(
                "DELETE FROM vector_source WHERE asset_id IN ("
                " SELECT a.id FROM asset a JOIN dataset_version dv ON dv.id = a.dataset_version_id"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE :prefix)"
            ),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text(
                "DELETE FROM validation_report WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE :prefix)"
            ),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text(
                "DELETE FROM version_permission WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE :prefix)"
            ),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text(
                "DELETE FROM asset WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv JOIN dataset d ON d.id = dv.dataset_id"
                " WHERE d.slug LIKE :prefix)"
            ),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN "
                "(SELECT id FROM dataset WHERE slug LIKE :prefix)"
            ),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text("DELETE FROM dataset WHERE slug LIKE :prefix"), {"prefix": f"{PREFIX}%"}
        )
        session.execute(
            text("DELETE FROM pilot_admission WHERE dataset_slug LIKE :prefix"),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text("DELETE FROM pilot_candidate WHERE dataset_slug LIKE :prefix"),
            {"prefix": f"{PREFIX}%"},
        )
        session.execute(
            text(
                "DELETE FROM licence_review_evidence WHERE license_id IN "
                "(SELECT id FROM license WHERE code = :code)"
            ),
            {"code": LICENCE},
        )
        session.execute(
            text(
                "DELETE FROM license_permission WHERE license_id IN "
                "(SELECT id FROM license WHERE code = :code)"
            ),
            {"code": LICENCE},
        )
        session.execute(text("DELETE FROM license WHERE code = :code"), {"code": LICENCE})
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


def _candidate_payload(slug: str, payload: bytes, *, version: str = "v1") -> dict:
    digest = hashlib.sha256(payload).hexdigest()
    return {
        "source_id": "synthetic-m025-fixture-source",
        "provider": "TERRAMAP Mission 025 synthetic test provider",
        "dataset_slug": slug,
        "version_label": version,
        "licence_code": LICENCE,
        "expected_sha256": digest,
        "file_size_bytes": len(payload),
        "source_url": "https://example.invalid/terramap/synthetic-m025-fixture",
        "observation_start": None,
        "observation_end": None,
        "observation_precision": "unknown",
        "bbox_west": BBOX[0],
        "bbox_south": BBOX[1],
        "bbox_east": BBOX[2],
        "bbox_north": BBOX[3],
        "allowed_actions": ALLOWED_ACTIONS,
        "qualification_evidence": "docs/quality/mission-025-synthetic-fixture.json",
        "evidence": {
            "artifact": {
                "sha256": digest,
                "size_bytes": len(payload),
                "feature_count": 2,
                "geometry_valid": True,
                "invalid_geometry_count": 0,
                "crs": "EPSG:4326",
                "bbox": ARTIFACT_BBOX,
                "attribution": "SYNTHETIC TEST FIXTURE - not real geography",
                "feature_ids": ["water-1", "park-1"],
            },
            "source": {
                "snapshot_sha256": "e" * 64,
                "source_url": "https://example.invalid/terramap/synthetic-m025-fixture",
                "acquisition_method": "unit test deterministic fixture",
                "acquisition_timestamp": "2026-12-20T00:00:00Z",
            },
        },
    }


def _count(session, statement, **params) -> int:
    return int(session.scalar(statement, params) or 0)


@pytest.fixture()
def env():
    session = get_session_factory()()
    _purge(session)
    licence = License(
        code=LICENCE,
        name="Mission 025 synthetic fixture licence (not a real licence)",
        attribution_required=True,
        share_alike=True,
        review_status="unreviewed",
    )
    session.add(licence)
    session.flush()
    for action in ("internal_view", "internal_analysis", "public_view", "public_download", "redistribution"):
        session.add(
            LicensePermission(
                license_id=licence.id,
                action=action,
                allowed=False,
                decision_state="unreviewed",
            )
        )
    session.commit()

    curator = Actor(
        id=str(uuid.uuid4()), email="m025-curator@terramap.local", roles=frozenset({"curator"})
    )
    viewer = Actor(
        id=str(uuid.uuid4()), email="m025-viewer@terramap.local", roles=frozenset({"viewer"})
    )
    holder = {"actor": curator}

    def override_session():
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise

    app = create_app()
    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_actor] = lambda: holder["actor"]
    app.dependency_overrides[get_optional_actor] = lambda: holder["actor"]
    try:
        with TestClient(app) as client:
            yield {"client": client, "session": session, "holder": holder, "curator": curator, "viewer": viewer}
    finally:
        app.dependency_overrides.clear()
        _purge(session, (curator.id, viewer.id))
        session.close()


def _upload(client, payload: bytes, slug: str, **extra):
    params = {
        "filename": "synthetic-m025.geojson",
        "slug": slug,
        "title": "SYNTHETIC Mission 025 admission fixture — not Khulna geography",
        "domain": "environmental",
        "licence_code": LICENCE,
        "version_label": "v1",
        "declared_crs": "EPSG:4326",
        **extra,
    }
    return client.post(
        "/api/v1/curation/ingestions",
        params=params,
        content=payload,
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )


def test_candidate_approval_ingestion_publication_map_and_vector_path(env):
    client = env["client"]
    session = env["session"]
    holder = env["holder"]
    curator = env["curator"]
    slug = f"{PREFIX}{uuid.uuid4().hex[:8]}"
    payload = _geojson()
    candidate_payload = _candidate_payload(slug, payload)

    # A viewer cannot enter the curator workflow.
    holder["actor"] = env["viewer"]
    denied = client.post(
        "/api/v1/temporal/pilot-candidates",
        json=candidate_payload,
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert denied.status_code == 403
    assert client.get("/api/v1/temporal/pilot-candidates").status_code == 403
    holder["actor"] = curator

    # Evidence registration records citations but never approves the licence.
    evidence = client.post(
        f"/api/v1/curation/licences/{LICENCE}/evidence",
        json={
            "topic": "internal_use",
            "title": "Synthetic fixture evidence (test only)",
            "source_url": "https://example.invalid/licence-evidence",
            "accessed_on": "2026-12-20",
            "finding": "Synthetic test evidence recorded by a test curator; this does not approve any real licence.",
            "supports": ["internal_view", "internal_analysis"],
        },
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert evidence.status_code == 200, evidence.text
    assert evidence.json()["review_status"] == "unreviewed"
    assert len(evidence.json()["evidence"]) == 1

    # Register candidate: the checks are recomputed from submitted evidence.
    created = client.post(
        "/api/v1/temporal/pilot-candidates",
        json=candidate_payload,
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert created.status_code == 201, created.text
    candidate = created.json()
    assert candidate["technical_status"] == "qualified"
    assert len(candidate["evidence"]["technical_checks"]) == 9
    assert all(item["passed"] for item in candidate["evidence"]["technical_checks"])
    candidate_id = candidate["id"]

    duplicate_candidate = client.post(
        "/api/v1/temporal/pilot-candidates",
        json=candidate_payload,
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert duplicate_candidate.status_code == 409

    # A mismatched artifact checksum is rejected by the technical gate.
    bad_payload = json.loads(json.dumps(candidate_payload))
    bad_payload["dataset_slug"] = f"{slug}-bad"
    bad_payload["evidence"]["artifact"]["sha256"] = "0" * 64
    bad = client.post(
        "/api/v1/temporal/pilot-candidates",
        json=bad_payload,
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert bad.status_code == 201
    assert bad.json()["technical_status"] == "failed"
    bad_id = bad.json()["id"]
    refused = client.post(
        f"/api/v1/temporal/pilot-candidates/{bad_id}/request-admission",
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert refused.status_code == 409

    # Request admission: pending. Approval needs an approved licence.
    requested = client.post(
        f"/api/v1/temporal/pilot-candidates/{candidate_id}/request-admission",
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert requested.status_code == 201, requested.text
    admission = requested.json()
    assert admission["status"] == "pending"
    assert admission["candidate_id"] == candidate_id
    admission_id = admission["id"]

    approve_early = client.post(
        f"/api/v1/temporal/pilot-admissions/{admission_id}/decision",
        json={"decision": "approved", "note": "Synthetic test approval before licence review."},
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert approve_early.status_code == 409
    assert approve_early.json()["code"] == ErrorCode.LICENCE_NOT_APPROVED

    # Default-deny: pending admission cannot ingest, and leaves no draft rows.
    blocked = _upload(client, payload, slug, pilot_admission_id=admission_id)
    assert blocked.status_code == 409, blocked.text
    failure_codes = {item["rule_code"] for item in blocked.json().get("errors", [])}
    assert "PILOT_ADMISSION_APPROVED" in failure_codes
    assert _count(session, select(func.count()).select_from(Dataset).where(Dataset.slug == slug)) == 0
    assert _count(
        session,
        select(func.count()).select_from(DatasetVersion).join(Dataset).where(Dataset.slug == slug),
    ) == 0

    # Curator reviews the licence, then selects each permission explicitly.
    reviewed = client.post(
        f"/api/v1/curation/licences/{LICENCE}/review",
        json={
            "review_status": "approved",
            "note": "Synthetic fixture licence approved by the test curator for workflow validation only.",
            "evidence_reference": "https://example.invalid/licence-evidence",
        },
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert reviewed.status_code == 200, reviewed.text
    for action in ALLOWED_ACTIONS:
        decided = client.put(
            f"/api/v1/curation/licences/{LICENCE}/permissions/{action}",
            json={
                "allowed": True,
                "condition_text": "Synthetic fixture: internal workflow test only",
                "evidence_reference": "mission-025-integration-test",
            },
            cookies=CSRF_COOKIES,
            headers=CSRF_HEADERS,
        )
        assert decided.status_code == 200, decided.text

    readiness = client.get(
        f"/api/v1/temporal/pilot-candidates/{candidate_id}/readiness",
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert readiness.status_code == 200
    stages = {item["name"]: item for item in readiness.json()["stages"]}
    assert stages["technical_qualification"]["status"] == "complete"
    assert stages["licence_review"]["status"] == "complete"
    assert stages["permission_selection"]["status"] == "complete"
    assert stages["curator_approval"]["status"] == "pending"
    assert stages["ingestion_readiness"]["status"] == "blocked"
    assert readiness.json()["ready_for_approval"] is True
    assert readiness.json()["ready_for_ingestion"] is False

    approved = client.post(
        f"/api/v1/temporal/pilot-admissions/{admission_id}/decision",
        json={"decision": "approved", "note": "Synthetic test curator approval for fixture workflow."},
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["decided_by"] == curator.id

    ready = client.get(
        f"/api/v1/temporal/pilot-candidates/{candidate_id}/readiness",
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    ).json()
    assert ready["ready_for_ingestion"] is True
    assert {item["name"]: item["status"] for item in ready["stages"]}["ingestion_readiness"] == "complete"

    # Tampered package bytes are refused and write no catalogue rows.
    tampered = payload.replace(b"SYNTHETIC test water", b"SYNTHETIC test water ")
    tampered_response = _upload(client, tampered, slug, pilot_admission_id=admission_id)
    assert tampered_response.status_code == 409, tampered_response.text
    codes = {item["rule_code"] for item in tampered_response.json().get("errors", [])}
    assert "PILOT_ADMISSION_MATCH" in codes
    assert _count(session, select(func.count()).select_from(Dataset).where(Dataset.slug == slug)) == 0

    # Exact target: an approved admission cannot admit another slug or licence.
    wrong_target = _upload(client, payload, f"{slug}-other", pilot_admission_id=admission_id)
    assert wrong_target.status_code == 409
    codes = {item["rule_code"] for item in wrong_target.json().get("errors", [])}
    assert "PILOT_ADMISSION_MATCH" in codes

    # Ingestion rechecks the licence permission at the moment of registration.
    permission = session.scalars(
        select(LicensePermission)
        .join(License, License.id == LicensePermission.license_id)
        .where(License.code == LICENCE, LicensePermission.action == "internal_analysis")
    ).one()
    permission.allowed = False
    session.commit()
    withdrawn = _upload(client, payload, slug, pilot_admission_id=admission_id)
    assert withdrawn.status_code == 409, withdrawn.text
    codes = {item["rule_code"] for item in withdrawn.json().get("errors", [])}
    assert "PILOT_ADMISSION_APPROVED" in codes
    assert _count(session, select(func.count()).select_from(Dataset).where(Dataset.slug == slug)) == 0
    permission = session.scalars(
        select(LicensePermission)
        .join(License, License.id == LicensePermission.license_id)
        .where(License.code == LICENCE, LicensePermission.action == "internal_analysis")
    ).one()
    permission.allowed = True
    session.commit()

    # Successful controlled ingestion: draft, provenance and checksum preserved.
    ingested = _upload(client, payload, slug, pilot_admission_id=admission_id)
    assert ingested.status_code == 201, ingested.text
    body = ingested.json()
    assert body["synthetic"] is False
    assert body["pilot_admission_id"] == admission_id
    assert body["version_status"] == "draft"
    assert body["permissions_granted"] is False
    assert body["curator_decision"]["status"] == "approved"
    assert body["curator_decision"]["decided_by"] == curator.id
    assert body["asset"]["sha256"] == hashlib.sha256(payload).hexdigest()
    assert body["asset"]["source_reference"] == f"pilot-admission:{admission_id}:synthetic-m025.geojson"
    version_id = uuid.UUID(body["version_id"])
    session.expire_all()
    version = session.get(DatasetVersion, version_id)
    assert str(version.pilot_admission_id) == admission_id
    summary = version.quality_summary
    assert summary["pilot_admission"]["id"] == admission_id
    assert summary["pilot_admission"]["candidate_id"] == candidate_id
    assert summary["pilot_admission"]["decided_by"] == curator.id
    assert summary["licence_code"] == LICENCE
    assert summary["source_checksum_sha256"] == hashlib.sha256(payload).hexdigest()
    assert summary["source_lineage"]["snapshot_sha256"] == "e" * 64
    assert summary["attribution"] == "SYNTHETIC TEST FIXTURE - not real geography"
    assert summary["feature_ids"] == ["water-1", "park-1"]
    asset = session.get(Asset, uuid.UUID(body["asset"]["asset_id"]))
    assert asset.source_reference.startswith(f"pilot-admission:{admission_id}:")
    assert session.scalar(
        select(func.count())
        .select_from(AuditLog)
        .where(
            AuditLog.action == "ingestion.http_submitted",
            AuditLog.entity_id == str(version_id),
        )
    ) == 1

    # Repeated ingestion is refused and does not duplicate rows.
    duplicate = _upload(client, payload, slug, pilot_admission_id=admission_id)
    assert duplicate.status_code == 409, duplicate.text
    assert _count(
        session,
        select(func.count()).select_from(DatasetVersion).join(Dataset).where(Dataset.slug == slug),
    ) == 1

    # Validation, publication and the layer pathway.
    validation = client.post(
        f"/api/v1/curation/datasets/{slug}/versions/v1/validate",
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert validation.status_code == 200, validation.text
    assert validation.json()["passed"] is True, validation.json()
    published = client.post(
        f"/api/v1/curation/datasets/{slug}/versions/v1/publish",
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "published"
    assert published.json()["visible_to"]["internal_view"] is True
    assert published.json()["visible_to"]["public_view"] is True

    layer_response = client.post(
        f"/api/v1/curation/datasets/{slug}/versions/v1/layers",
        json={
            "title": "SYNTHETIC Mission 025 water and park fixture",
            "display_order": 0,
            "legend": [
                {"label": "Water", "color": "#2563eb"},
                {"label": "Park", "color": "#16a34a"},
            ],
        },
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert layer_response.status_code == 201, layer_response.text
    layer = layer_response.json()
    assert layer["staged"] is True
    assert layer["tile_mode"] == "on_demand"
    assert layer["tile_format"] == "mvt"
    assert layer["asset_sha256"] == hashlib.sha256(payload).hexdigest()
    layer_slug = layer["slug"]

    # MapLibre layer registry and feature-inspection routes.
    layers = client.get("/api/v1/layers", cookies=CSRF_COOKIES)
    assert layers.status_code == 200
    found = next(item for item in layers.json() if item["slug"] == layer_slug)
    assert found["renderable"] is True
    assert found["synthetic"] is False
    assert found["source"]["type"] == "mvt"
    assert found["source"]["layer"] == layer["source_layer"]
    assert found["version"]["label"] == "v1"
    assert found["version"]["status"] == "published"
    assert found["attribution"]
    assert found["extent"] is not None
    assert found["asset_sha256"] == hashlib.sha256(payload).hexdigest()

    features = client.get(
        f"/api/v1/layers/{layer_slug}/features", params={"limit": 10}, cookies=CSRF_COOKIES
    )
    assert features.status_code == 200, features.text
    items = features.json()["items"]
    assert features.json()["count"] == 2
    assert {item["feature_ref"] for item in items} == {"water-1", "park-1"}
    assert {item["properties"]["feature_group"] for item in items} == {"water", "park"}

    detail = client.get(
        f"/api/v1/layers/{layer_slug}/features/water-1", cookies=CSRF_COOKIES
    )
    assert detail.status_code == 200, detail.text
    assert detail.json()["authoritative"] is True
    assert detail.json()["origin"] == "staged"
    assert detail.json()["crs"] == "EPSG:4326"
    assert detail.json()["geometry"]["coordinates"][0][0] == pytest.approx([20.001, 60.001])

    tile = client.get(
        f"/api/v1/layers/{layer_slug}/tiles/12/2275/1189.mvt", cookies=CSRF_COOKIES
    )
    assert tile.status_code == 200, tile.text
    assert tile.headers["content-type"].startswith("application/vnd.mapbox-vector-tile")
    assert int(tile.headers["x-tile-features"]) >= 1
    assert len(tile.content) > 0

    # Readiness after ingestion + publication and layer creation.
    after = client.get(
        f"/api/v1/temporal/pilot-candidates/{candidate_id}/readiness",
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    ).json()
    after_stages = {item["name"]: item["status"] for item in after["stages"]}
    assert after_stages["ingestion_readiness"] == "complete"
    assert after_stages["publication_readiness"] == "complete"
    assert after["ready_for_publication"] is True

    # Vector analysis pathway: the staged source is queryable with its attributes.
    sources = vector_service.list_sources(session, actor=curator, limit=200)
    staged = next(item for item in sources if item.get("asset_id") == layer["asset_id"])
    assert staged["feature_count"] == 2
    query = vector_service.query(
        session,
        payload=VectorQueryIn(source_id=uuid.UUID(staged["id"]), limit=10),
        actor=curator,
    )
    assert query["count"] == 2
    assert {item["properties"]["feature_group"] for item in query["items"]} == {"water", "park"}

    # Direct mapping service parity with HTTP.
    direct = mapping_service.get_layer(session, layer_slug, curator)
    assert direct.renderable is True
    assert direct.source.type == "mvt"


def test_revocation_and_candidate_binding_block_ingestion(env):
    client = env["client"]
    session = env["session"]
    payload = _geojson()
    slug = f"{PREFIX}revoke-{uuid.uuid4().hex[:8]}"

    # Approval requires the licence to be reviewed and permissions allowed.
    reviewed = client.post(
        f"/api/v1/curation/licences/{LICENCE}/review",
        json={
            "review_status": "approved",
            "note": "Synthetic fixture licence approved for revocation workflow test only.",
            "evidence_reference": "mission-025-integration-test",
        },
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert reviewed.status_code == 200
    for action in ALLOWED_ACTIONS:
        response = client.put(
            f"/api/v1/curation/licences/{LICENCE}/permissions/{action}",
            json={"allowed": True, "condition_text": "test fixture", "evidence_reference": "test"},
            cookies=CSRF_COOKIES,
            headers=CSRF_HEADERS,
        )
        assert response.status_code == 200

    created = client.post(
        "/api/v1/temporal/pilot-candidates",
        json=_candidate_payload(slug, payload),
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert created.status_code == 201
    candidate_id = created.json()["id"]
    admission = client.post(
        f"/api/v1/temporal/pilot-candidates/{candidate_id}/request-admission",
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert admission.status_code == 201
    admission_id = admission.json()["id"]
    approved = client.post(
        f"/api/v1/temporal/pilot-admissions/{admission_id}/decision",
        json={"decision": "approved", "note": "Synthetic approval before revocation test."},
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert approved.status_code == 200
    revoked = client.post(
        f"/api/v1/temporal/pilot-admissions/{admission_id}/decision",
        json={"decision": "revoked", "note": "Synthetic revocation before any ingestion."},
        cookies=CSRF_COOKIES,
        headers=CSRF_HEADERS,
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"

    blocked = _upload(client, payload, slug, pilot_admission_id=admission_id)
    assert blocked.status_code == 409, blocked.text
    codes = {item["rule_code"] for item in blocked.json().get("errors", [])}
    assert "PILOT_ADMISSION_APPROVED" in codes
    assert _count(session, select(func.count()).select_from(Dataset).where(Dataset.slug == slug)) == 0
    assert _count(
        session,
        select(func.count()).select_from(DatasetVersion).join(Dataset).where(Dataset.slug == slug),
    ) == 0
    assert _count(
        session,
        select(func.count()).select_from(PilotAdmission).where(PilotAdmission.dataset_slug == slug),
    ) == 1
    assert _count(
        session,
        select(func.count()).select_from(PilotCandidate).where(PilotCandidate.id == uuid.UUID(candidate_id)),
    ) == 1
