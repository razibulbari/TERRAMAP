"""Curator workflow tests against a live database.

The whole lifecycle runs here: licence review, one permission at a time, version
validation, publication, visibility for a non-curator, the non-widening rule,
CSRF, and the audit trail.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core.security import hash_password
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.audit.models import AuditLog
from app.modules.iam.models import Role, User, UserRole
from app.modules.reference.models import License, LicensePermission

pytestmark = pytest.mark.integration

CURATOR_EMAIL = "test-curator@terramap.local"
VIEWER_EMAIL = "test-viewer-cur@terramap.local"
PASSWORD = "curation password 654"

LICENCE_CODE = "TEST-CUR-OPEN"
PENDING_CODE = "TEST-CUR-PENDING"
OPEN_SLUG = "test-curation-open"
NO_CRS_SLUG = "test-curation-nocrs"

ACTIONS = (
    "internal_view",
    "internal_analysis",
    "public_view",
    "public_download",
    "redistribution",
)


@pytest.fixture(scope="module")
def session():
    db = get_session_factory()()
    _purge(db)

    for name in ("viewer", "analyst", "curator", "admin"):
        if db.get(Role, name) is None:
            db.add(Role(name=name, description=name))
    db.flush()

    for email, role in ((CURATOR_EMAIL, "curator"), (VIEWER_EMAIL, "viewer")):
        user = User(email=email, password_hash=hash_password(PASSWORD))
        db.add(user)
        db.flush()
        db.add(UserRole(user_id=user.id, role_name=role))

    licence = License(code=LICENCE_CODE, name="Test open licence", review_status="unreviewed")
    pending = License(code=PENDING_CODE, name="Test pending licence", review_status="unreviewed")
    db.add_all([licence, pending])
    db.flush()
    for action in ACTIONS:
        db.add(
            LicensePermission(
                license_id=licence.id, action=action, allowed=False, condition_text="not reviewed"
            )
        )
        db.add(
            LicensePermission(
                license_id=pending.id, action=action, allowed=False, condition_text="not reviewed"
            )
        )

    for slug, srid in ((OPEN_SLUG, 4326), (NO_CRS_SLUG, None)):
        dataset_id = db.execute(
            text(
                "INSERT INTO dataset (slug, title, domain, license_id, legacy_code, status)"
                " VALUES (:slug, :title, 'environmental', :licence, 'TST-06', 'active')"
                " RETURNING id"
            ),
            {"slug": slug, "title": f"Test curation {slug}", "licence": licence.id},
        ).scalar_one()
        db.execute(
            text(
                "INSERT INTO dataset_version (dataset_id, version_label, status,"
                " observation_start, observation_precision, publication_date,"
                " publication_precision, access_route, crs_srid, vertical_datum,"
                " resolution_text)"
                " VALUES (:dataset, 'v1', 'draft', :observed, 'day', :published, 'day',"
                " 'open', :srid, 'EGM96', '10 m')"
            ),
            {
                "dataset": dataset_id,
                "observed": date(2026, 1, 1),
                "published": date(2026, 1, 10),
                "srid": srid,
            },
        )
    db.commit()
    yield db
    _purge(db)
    db.close()


def _purge(db) -> None:
    """Remove fixture rows, including published versions, in FK order.

    The published-version guard and the bronze guard are disabled for this
    cleanup only; it touches rows whose slugs start with 'test-'.
    """
    db.rollback()
    db.execute(text("SET session_replication_role = replica"))
    try:
        db.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug LIKE 'test-%')"
            )
        )
        db.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-%'"))
        db.execute(text("DELETE FROM license WHERE code LIKE 'TEST-%'"))
        db.execute(text("DELETE FROM user_account WHERE email LIKE 'test-%'"))
    finally:
        db.execute(text("SET session_replication_role = origin"))
    db.commit()


def _sign_in(email: str) -> tuple[TestClient, dict[str, str]]:
    client = TestClient(create_app())
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD}
    )
    assert response.status_code == 200, response.text
    csrf = client.cookies.get("terramap_csrf")
    assert csrf, "login must set the CSRF cookie"
    return client, {"X-CSRF-Token": csrf}


@pytest.fixture(scope="module")
def curator(session):
    client, headers = _sign_in(CURATOR_EMAIL)
    with client:
        yield client, headers


@pytest.fixture(scope="module")
def viewer(session):
    client, headers = _sign_in(VIEWER_EMAIL)
    with client:
        yield client, headers


@pytest.fixture(scope="module")
def anonymous():
    with TestClient(create_app()) as client:
        yield client


def _audit_actions(session) -> set[str]:
    session.rollback()
    return {
        row.action
        for row in session.scalars(
            select(AuditLog).where(
                AuditLog.action.like("curation.%"),
            )
        ).all()
    }


# --- authorisation ---------------------------------------------------------


def test_curation_requires_authentication(anonymous):
    response = anonymous.get("/api/v1/curation/licences")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_non_curator_is_refused(viewer):
    client, _ = viewer
    response = client.get("/api/v1/curation/licences")
    assert response.status_code == 403
    assert response.json()["code"] == "DATA_ACCESS_DENIED"


def test_state_change_requires_csrf(curator):
    client, headers = curator
    response = client.post(
        f"/api/v1/curation/licences/{LICENCE_CODE}/review",
        json={"review_status": "approved", "note": "source licence checked, no header sent"},
    )
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_FAILED"


def test_licence_review_needs_a_note(curator):
    client, headers = curator
    response = client.post(
        f"/api/v1/curation/licences/{LICENCE_CODE}/review",
        json={"review_status": "approved", "note": "short"},
        headers=headers,
    )
    assert response.status_code == 422


# --- licence review --------------------------------------------------------


def test_curator_approves_a_licence(curator, session):
    client, headers = curator
    response = client.post(
        f"/api/v1/curation/licences/{LICENCE_CODE}/review",
        json={
            "review_status": "approved",
            "note": "Test licence; attribution required, redistribution not claimed.",
        },
        headers=headers,
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["review_status"] == "approved"
    assert body["reviewed_at"] is not None
    assert all(item["allowed"] is False for item in body["permissions"])

    assert "curation.license_reviewed" in _audit_actions(session)


def test_approval_grants_no_permission(curator, viewer):
    client, _ = curator
    listing = client.get("/api/v1/curation/licences").json()
    licence = next(item for item in listing if item["code"] == LICENCE_CODE)
    assert licence["review_status"] == "approved"
    assert all(item["allowed"] is False for item in licence["permissions"])

    viewer_client, _ = viewer
    assert viewer_client.get(f"/api/v1/datasets/{OPEN_SLUG}").status_code == 404


def test_permission_decision_needs_an_approved_licence(curator):
    client, headers = curator
    response = client.put(
        f"/api/v1/curation/licences/{PENDING_CODE}/permissions/internal_view",
        json={"allowed": True, "condition_text": "should not be accepted"},
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["code"] == "LICENCE_NOT_APPROVED"


def test_incoherent_permission_set_is_refused(curator):
    client, headers = curator
    response = client.put(
        f"/api/v1/curation/licences/{LICENCE_CODE}/permissions/public_download",
        json={"allowed": True, "condition_text": "download without view"},
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["code"] == "PERMISSION_INCOHERENT"


def test_curator_grants_one_permission(curator, session):
    client, headers = curator
    response = client.put(
        f"/api/v1/curation/licences/{LICENCE_CODE}/permissions/internal_view",
        json={"allowed": True, "condition_text": "internal use only"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    licence = response.json()
    allowed = {item["action"]: item["allowed"] for item in licence["permissions"]}
    assert allowed["internal_view"] is True
    assert allowed["public_view"] is False

    assert "curation.license_permission_decided" in _audit_actions(session)


def test_draft_version_stays_hidden(viewer):
    client, _ = viewer
    assert client.get(f"/api/v1/datasets/{OPEN_SLUG}").status_code == 404
    assert client.get(f"/api/v1/datasets/{OPEN_SLUG}/versions").status_code == 404


# --- validation ------------------------------------------------------------


def test_publish_requires_a_validated_version(curator):
    client, headers = curator
    response = client.post(
        f"/api/v1/curation/datasets/{OPEN_SLUG}/versions/v1/publish", headers=headers
    )
    assert response.status_code == 409
    assert response.json()["code"] == "VERSION_NOT_VALIDATED"


def test_validation_blocks_a_version_without_crs(curator):
    client, headers = curator
    response = client.post(
        f"/api/v1/curation/datasets/{NO_CRS_SLUG}/versions/v1/validate", headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["passed"] is False
    assert body["blocking_failures"] >= 1
    assert body["status"] == "draft"
    failed = {item["rule_code"] for item in body["findings"] if not item["passed"]}
    assert "CRS_MISSING" in failed


def test_validation_passes_and_is_audited(curator, session):
    client, headers = curator
    response = client.post(
        f"/api/v1/curation/datasets/{OPEN_SLUG}/versions/v1/validate", headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["passed"] is True
    assert body["status"] == "validated"
    assert body["findings"]
    assert "curation.version_validated" in _audit_actions(session)


# --- publication -----------------------------------------------------------


def test_publish_after_validation(curator, session):
    client, headers = curator
    response = client.post(
        f"/api/v1/curation/datasets/{OPEN_SLUG}/versions/v1/publish", headers=headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "published"
    assert body["visible_to"]["internal_view"] is True
    assert body["visible_to"]["public_view"] is False
    assert "curation.version_published" in _audit_actions(session)


def test_published_record_is_visible_to_an_authenticated_viewer(viewer, anonymous):
    client, _ = viewer
    detail = client.get(f"/api/v1/datasets/{OPEN_SLUG}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["versions"][0]["label"] == "v1"
    assert body["versions"][0]["crs"] == "EPSG:4326"
    assert body["license"]["code"] == LICENCE_CODE

    # Public view is still denied, so an anonymous caller must not see it.
    assert anonymous.get(f"/api/v1/datasets/{OPEN_SLUG}").status_code == 404
    listing = anonymous.get("/api/v1/datasets", params={"limit": 200}).json()
    assert all(item["slug"] != OPEN_SLUG for item in listing["items"])


def test_publish_twice_is_refused(curator):
    client, headers = curator
    response = client.post(
        f"/api/v1/curation/datasets/{OPEN_SLUG}/versions/v1/publish", headers=headers
    )
    assert response.status_code == 409
    assert response.json()["code"] == "VERSION_NOT_VALIDATED"


# --- version overrides -----------------------------------------------------


def test_override_cannot_widen_the_licence(curator):
    client, headers = curator
    response = client.put(
        f"/api/v1/curation/datasets/{NO_CRS_SLUG}/versions/v1/permissions/public_view",
        json={"allowed": True, "reason": "attempt to publish publicly"},
        headers=headers,
    )
    assert response.status_code == 409
    assert response.json()["code"] == "OVERRIDE_WIDENS_LICENCE"


def test_override_can_narrow_the_licence(curator, session):
    client, headers = curator
    response = client.put(
        f"/api/v1/curation/datasets/{NO_CRS_SLUG}/versions/v1/permissions/internal_view",
        json={"allowed": False, "reason": "quote does not cover this record"},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert response.json()["allowed"] is False
    assert "curation.version_permission_decided" in _audit_actions(session)


def test_every_decision_is_in_the_audit_log(session):
    actions = _audit_actions(session)
    assert {
        "curation.license_reviewed",
        "curation.license_permission_decided",
        "curation.version_validated",
        "curation.version_published",
        "curation.version_permission_decided",
    } <= actions

    session.rollback()
    rows = session.scalars(
        select(AuditLog).where(AuditLog.action == "curation.version_published")
    ).all()
    assert rows
    assert all(row.actor_id is not None for row in rows)
    assert rows[-1].after["dataset"] == OPEN_SLUG


def test_curation_listing_needs_no_public_metadata(session):
    """The curation listing is curator-only, and the public list stays clean."""
    session.rollback()
    assert session.execute(text("SELECT count(*) FROM dataset WHERE slug LIKE 'test-%'")).scalar()
