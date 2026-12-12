from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import create_app


def test_health_is_public():
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_version_reports_api_prefix():
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/version")
    body = response.json()
    assert response.status_code == 200
    assert body["api"] == "/api/v1"
    assert body["environment"] == "ci"


def test_readiness_reports_each_dependency():
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/ready")
    body = response.json()
    assert set(body) >= {"db", "storage", "cache", "storage_range_test"}
    assert body["storage_range_test"] is True


def test_unknown_route_returns_404_not_a_traceback():
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/does-not-exist")
    assert response.status_code == 404


def test_request_id_is_echoed():
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/health", headers={"X-Request-Id": "abc123"})
    assert response.headers["X-Request-Id"] == "abc123"
