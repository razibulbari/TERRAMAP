"""API integration tests against a live PostGIS database.

The seeded reference data is deny-all, so these tests build their own
fixtures: one dataset the public may see, one that nobody may see. That
proves default-deny survives the API layer.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.security import digest_token, hash_password, new_session_token
from app.db.session import get_session_factory
from app.main import create_app
from app.modules.catalog.models import Asset, Dataset, DatasetVersion, VersionPermission
from app.modules.iam.models import AuthSession, Role, User, UserRole
from app.modules.reference.models import License, LicensePermission

pytestmark = pytest.mark.integration

PUBLIC_SLUG = "test-public-dataset"
RESTRICTED_SLUG = "test-restricted-dataset"


@pytest.fixture(scope="module")
def session():
    factory = get_session_factory()
    db = factory()
    yield db
    db.rollback()
    db.close()


def _purge(session) -> None:
    """Remove fixture rows in foreign-key order.

    The bronze immutability trigger is disabled for this cleanup only. It is a
    test utility, and it touches rows whose slugs start with 'test-'.
    """
    session.execute(text("SET session_replication_role = replica"))
    try:
        session.execute(
            text(
                "DELETE FROM asset WHERE dataset_version_id IN ("
                " SELECT dv.id FROM dataset_version dv"
                " JOIN dataset d ON d.id = dv.dataset_id WHERE d.slug LIKE 'test-%')"
            )
        )
        session.execute(
            text(
                "DELETE FROM dataset_version WHERE dataset_id IN"
                " (SELECT id FROM dataset WHERE slug LIKE 'test-%')"
            )
        )
        session.execute(text("DELETE FROM dataset WHERE slug LIKE 'test-%'"))
        session.execute(text("DELETE FROM license WHERE code LIKE 'TEST-%'"))
        session.execute(text("DELETE FROM user_account WHERE email LIKE 'test-%'"))
    finally:
        session.execute(text("SET session_replication_role = origin"))
    session.commit()


@pytest.fixture(scope="module", autouse=True)
def fixtures(session):
    """Create two licences, two datasets and one viewer account."""
    _purge(session)

    public_license = License(code="TEST-PUBLIC", name="Test open", review_status="approved")
    denied_license = License(code="TEST-DENY", name="Test restricted", review_status="approved")
    session.add_all([public_license, denied_license])
    session.flush()

    for action, allowed in {
        "internal_view": True,
        "internal_analysis": True,
        "public_view": True,
        "public_download": True,
        "redistribution": False,
    }.items():
        session.add(
            LicensePermission(
                license_id=public_license.id, action=action, allowed=allowed,
                condition_text="test fixture",
            )
        )
        session.add(
            LicensePermission(
                license_id=denied_license.id, action=action, allowed=False,
                condition_text="test fixture deny",
            )
        )

    for slug, license_row, extra in (
        (PUBLIC_SLUG, public_license, {"public_view": True}),
        (RESTRICTED_SLUG, denied_license, {}),
    ):
        dataset = Dataset(
            slug=slug,
            title=f"Test dataset {slug}",
            domain="environmental",
            license_id=license_row.id,
            legacy_code="TST-01",
        )
        session.add(dataset)
        session.flush()
        version = DatasetVersion(
            dataset_id=dataset.id,
            version_label="v1",
            status="published",
            observation_start="2020-01-01",
            observation_precision="day",
            publication_date="2021-02-03",
            publication_precision="day",
            access_route="open",
            crs_srid=4326,
            vertical_datum="EGM96",
            resolution_text="10 m",
            native_resolution_m=10,
        )
        session.add(version)
        session.flush()
        # The fixture creates published versions before adding their assets.
        # The published-version guard blocks that for ordinary operations, so
        # this test-only setup disables triggers around the fixture insert.
        session.execute(text("SET session_replication_role = replica"))
        for action, allowed in extra.items():
            session.add(
                VersionPermission(
                    dataset_version_id=version.id, action=action, allowed=allowed,
                    reason="test fixture",
                )
            )
        session.add(
            Asset(
                dataset_version_id=version.id,
                role="derived",  # not bronze: the bronze guard blocks deletion in cleanup
                filename="fixture.tif",
                format="GeoTIFF",
                size_bytes=128,
                sha256=uuid.uuid4().hex * 2,
                storage_key=f"derived/{uuid.uuid4()}/fixture.tif",
            )
        )

    session.flush()
    session.execute(text("SET session_replication_role = origin"))
    boot_role = session.get(Role, "viewer")
    if boot_role is None:
        session.add(Role(name="viewer", description="viewer"))
        session.flush()
    user = User(email="test-viewer@terramap.local", password_hash=hash_password("test password 123"))
    session.add(user)
    session.flush()
    session.add(UserRole(user_id=user.id, role_name="viewer"))
    session.commit()
    yield
    _purge(session)


@pytest.fixture()
def client():
    with TestClient(create_app()) as test_client:
        yield test_client


@pytest.fixture()
def viewer_cookie(session):
    token, digest = new_session_token()
    user = session.execute(
        text("SELECT id FROM user_account WHERE email = 'test-viewer@terramap.local'")
    ).scalar_one()
    session.add(
        AuthSession(
            user_id=user,
            token_digest=digest,
            expires_at=datetime(2099, 1, 1, tzinfo=UTC),
        )
    )
    session.commit()
    return {"terramap_session": token}


# --- regions ---------------------------------------------------------------


def test_region_list_is_ordered_and_paginated(client):
    response = client.get("/api/v1/regions", params={"limit": 5})
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 5
    assert body["next_cursor"]
    assert body["total_estimate"] >= 17
    names = [item["name"] for item in body["items"]]
    assert names == sorted(names)

    second = client.get("/api/v1/regions", params={"limit": 5, "cursor": body["next_cursor"]})
    assert second.status_code == 200
    assert {item["id"] for item in second.json()["items"]}.isdisjoint(
        {item["id"] for item in body["items"]}
    )


def test_region_filter_by_level(client):
    response = client.get("/api/v1/regions", params={"level": "upazila", "limit": 200})
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 9
    assert {item["level"] for item in items} == {"upazila"}
    assert all(item["boundary_status"] == "none" for item in items)
    assert all(item["analysis_srid"] == 32645 for item in items)


def test_region_detail_and_hierarchy(client):
    district = client.get("/api/v1/regions", params={"level": "district", "q": "Khulna"}).json()
    district_id = district["items"][0]["id"]

    hierarchy = client.get(f"/api/v1/regions/{district_id}/hierarchy").json()
    assert hierarchy["region"]["name"] == "Khulna District"
    assert [item["level"] for item in hierarchy["ancestors"]] == ["country", "division"]
    assert len(hierarchy["children"]) == 14

    children = client.get(f"/api/v1/regions/{district_id}/children").json()
    assert len(children["items"]) == 14


def test_region_missing_returns_problem_json(client):
    response = client.get(f"/api/v1/regions/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "NOT_FOUND"
    assert "detail" in body and "instance" in body


def test_region_invalid_level_is_a_validation_error(client):
    response = client.get("/api/v1/regions", params={"level": "planet"})
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"


def test_region_bad_cursor_is_rejected(client):
    response = client.get("/api/v1/regions", params={"cursor": "not-a-cursor"})
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_FAILED"


def test_region_limit_is_bounded(client):
    assert client.get("/api/v1/regions", params={"limit": 0}).status_code == 422
    assert client.get("/api/v1/regions", params={"limit": 500}).status_code == 422


# --- dataset visibility ----------------------------------------------------


def test_anonymous_sees_only_public_dataset(client):
    response = client.get("/api/v1/datasets", params={"q": "test dataset"})
    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["slug"] for item in items] == [PUBLIC_SLUG]
    assert items[0]["license"]["code"] == "TEST-PUBLIC"


def test_deny_all_licence_dataset_is_invisible_to_anonymous(client):
    response = client.get(f"/api/v1/datasets/{RESTRICTED_SLUG}")
    assert response.status_code == 404
    assert response.json()["code"] == "NOT_FOUND"
    assert response.json()["detail"] == "dataset not found"


def test_deny_all_licence_dataset_is_invisible_to_viewer(client, viewer_cookie):
    response = client.get(f"/api/v1/datasets/{RESTRICTED_SLUG}", cookies=viewer_cookie)
    assert response.status_code == 404


def test_seeded_datasets_stay_hidden_because_licences_are_unreviewed(client):
    response = client.get("/api/v1/datasets", params={"legacy_code": "ADM-01"})
    assert response.status_code == 200
    assert response.json()["items"] == []


def test_public_dataset_detail_carries_crs_and_both_dates(client):
    response = client.get(f"/api/v1/datasets/{PUBLIC_SLUG}")
    assert response.status_code == 200
    body = response.json()
    version = body["versions"][0]
    assert version["crs"] == "EPSG:4326"
    assert version["observation_start"] == "2020-01-01"
    assert version["publication_date"] == "2021-02-03"
    assert version["vertical_datum"] == "EGM96"
    assert version["delta_terrain_caution"] is False
    assert body["access_route"] == "open"


def test_version_and_asset_endpoints(client):
    versions = client.get(f"/api/v1/datasets/{PUBLIC_SLUG}/versions").json()
    assert [item["label"] for item in versions["items"]] == ["v1"]

    version = client.get(f"/api/v1/datasets/{PUBLIC_SLUG}/versions/v1").json()
    assert version["resolution_text"] == "10 m"

    assets = client.get(f"/api/v1/datasets/{PUBLIC_SLUG}/versions/v1/assets").json()
    assert assets[0]["format"] == "GeoTIFF"
    assert "storage_key" not in assets[0]

    missing = client.get(f"/api/v1/datasets/{PUBLIC_SLUG}/versions/v9")
    assert missing.status_code == 404


def test_dataset_filters_are_validated(client):
    assert client.get("/api/v1/datasets", params={"domain": "geology"}).status_code == 422
    assert client.get("/api/v1/datasets", params={"status": "archived"}).status_code == 422
    assert client.get("/api/v1/datasets", params={"access_route": "telepathy"}).status_code == 422


def test_dataset_filter_by_region_and_format(client):
    district = client.get("/api/v1/regions", params={"level": "district"}).json()["items"][0]
    response = client.get("/api/v1/datasets", params={"region_id": district["id"]})
    assert response.status_code == 200
    assert response.json()["items"] == []  # no coverage rows seeded

    by_format = client.get("/api/v1/datasets", params={"format": "geotiff", "q": "test dataset"})
    assert [item["slug"] for item in by_format.json()["items"]] == [PUBLIC_SLUG]


# --- permissions and leakage ----------------------------------------------


def test_permissions_require_authentication(client):
    response = client.get(f"/api/v1/datasets/{PUBLIC_SLUG}/versions/v1/permissions")
    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_permissions_return_five_actions_for_viewer(client, viewer_cookie):
    response = client.get(
        f"/api/v1/datasets/{PUBLIC_SLUG}/versions/v1/permissions", cookies=viewer_cookie
    )
    assert response.status_code == 200
    body = response.json()
    for action in (
        "internal_view",
        "internal_analysis",
        "public_view",
        "public_download",
        "redistribution",
    ):
        assert action in body
    assert body["public_view"]["allowed"] is True
    assert body["public_view"]["source"] == "version_override"
    assert body["redistribution"]["allowed"] is False


def test_permissions_refused_when_internal_view_is_denied(client, viewer_cookie):
    response = client.get(
        f"/api/v1/datasets/{RESTRICTED_SLUG}/versions/v1/permissions", cookies=viewer_cookie
    )
    assert response.status_code == 403
    assert response.json()["code"] == "DATA_ACCESS_DENIED"


def test_responses_do_not_leak_filesystem_paths(client):
    payloads = [
        client.get("/api/v1/regions").text,
        client.get("/api/v1/datasets", params={"q": "test dataset"}).text,
        client.get(f"/api/v1/datasets/{PUBLIC_SLUG}").text,
        client.get(f"/api/v1/datasets/{PUBLIC_SLUG}/versions/v1/assets").text,
        client.get("/api/v1/ready").text,
    ]
    for payload in payloads:
        lowered = payload.lower()
        assert "storage_key" not in lowered
        assert "bronze/" not in lowered
        assert "c:\\\\" not in lowered
        assert "appdata" not in lowered


def test_error_shape_is_consistent(client):
    for response in (
        client.get(f"/api/v1/regions/{uuid.uuid4()}"),
        client.get("/api/v1/datasets/does-not-exist"),
        client.get("/api/v1/regions", params={"cursor": "x"}),
    ):
        body = response.json()
        assert {"type", "title", "status", "detail", "code"} <= set(body)
        assert body["status"] == response.status_code
