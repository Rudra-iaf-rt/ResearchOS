"""Security headers cover success, error, and documentation responses."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient
from httpx2 import Response

from tests.conftest import build_test_settings

EXPECTED = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
}


def _assert_hardening_headers(response: Response) -> None:
    for name, value in EXPECTED.items():
        assert response.headers[name] == value
    assert "camera=()" in response.headers["Permissions-Policy"]
    assert "default-src 'none'" in response.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert response.headers["Strict-Transport-Security"] == ("max-age=31536000; includeSubDomains")


def test_successful_response_carries_security_headers(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    _assert_hardening_headers(response)


def test_unauthenticated_response_carries_security_headers(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(
        settings=build_test_settings(dev_principal_enabled=False),
    )
    with TestClient(application) as client:
        response = client.get("/api/v1/me")

    assert response.status_code == 401
    _assert_hardening_headers(response)


def test_not_found_response_carries_security_headers(client: TestClient) -> None:
    response = client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    _assert_hardening_headers(response)


def test_headers_can_be_disabled(app_factory: Callable[..., FastAPI]) -> None:
    application = app_factory(
        settings=build_test_settings(security_headers_enabled=False),
    )
    with TestClient(application) as client:
        response = client.get("/api/v1/health")

    assert "X-Content-Type-Options" not in response.headers
    assert "Content-Security-Policy" not in response.headers


def test_hsts_can_be_disabled(app_factory: Callable[..., FastAPI]) -> None:
    application = app_factory(
        settings=build_test_settings(security_headers_hsts_seconds=0),
    )
    with TestClient(application) as client:
        response = client.get("/api/v1/health")

    assert "Strict-Transport-Security" not in response.headers
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_api_documentation_keeps_headers_but_skips_the_strict_csp(
    client: TestClient,
) -> None:
    response = client.get("/docs")

    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["X-Frame-Options"] == "DENY"
    assert "Content-Security-Policy" not in response.headers
