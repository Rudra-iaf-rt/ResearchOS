"""Liveness and readiness endpoint behaviour."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings


def test_health_is_liveness_only(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body == {
        "status": "ok",
        "service": "ResearchOS API",
        "version": "0.1.0",
        "environment": "test",
    }
    assert response.headers["X-Request-Id"].startswith("req_")


def test_readiness_reports_database_metadata(client: TestClient) -> None:
    response = client.get("/api/v1/readiness")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["status"] == "up"
    assert body["checks"]["database"]["latencyMs"] == 0.42


def test_readiness_returns_problem_when_database_is_down(
    app_factory: Callable[..., FastAPI],
) -> None:
    def failing_probe() -> float:
        raise RuntimeError("connection refused")

    application = app_factory(db_probe=failing_probe)
    with TestClient(application) as client:
        response = client.get("/api/v1/readiness")

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "UNAVAILABLE"
    assert body["status"] == 503
    assert body["requestId"].startswith("req_")
    assert "connection refused" not in body["detail"]


def test_health_respects_custom_api_prefix(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(api_v1_prefix="/api/v2"))
    with TestClient(application) as client:
        assert client.get("/api/v2/health").status_code == 200
        assert client.get("/api/v1/health").status_code == 404


def test_openapi_is_versioned(client: TestClient) -> None:
    response = client.get("/api/v1/openapi.json")

    assert response.status_code == 200
    document = response.json()
    assert document["info"]["title"] == "ResearchOS API"
    assert document["info"]["version"] == "0.1.0"
    assert "/api/v1/health" in document["paths"]
    assert "/api/v1/readiness" in document["paths"]


@pytest.mark.parametrize("path", ["/api/v1/health", "/api/v1/readiness"])
def test_operations_endpoints_are_get_only(client: TestClient, path: str) -> None:
    response = client.post(path)

    assert response.status_code == 405
    assert response.json()["code"] == "METHOD_NOT_ALLOWED"
