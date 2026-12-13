"""Environment-driven CORS policy and preflight behaviour."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings

ORIGIN = "http://127.0.0.1:5173"
OTHER_ORIGIN = "https://app.example.test"


def _client(
    app_factory: Callable[..., FastAPI],
    **overrides: object,
) -> TestClient:
    settings = build_test_settings(cors_allowed_origins=(ORIGIN,), **overrides)
    application = app_factory(settings=settings)
    return TestClient(application)


def test_preflight_is_answered_before_authentication(
    app_factory: Callable[..., FastAPI],
) -> None:
    # Authentication is disabled on purpose: a preflight carries no principal,
    # so a 200 here proves CORS runs outside the default-deny middleware.
    with _client(
        app_factory,
        dev_principal_enabled=False,
        cors_allowed_headers=("Content-Type", "X-Workspace-Id"),
    ) as client:
        response = client.options(
            "/api/v1/workspaces/0192f5c0-0000-7000-8000-000000000002/projects",
            headers={
                "Origin": ORIGIN,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type, x-workspace-id",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "POST" in response.headers["access-control-allow-methods"]
    allowed_headers = response.headers["access-control-allow-headers"].lower()
    assert "content-type" in allowed_headers
    assert "x-workspace-id" in allowed_headers
    assert response.headers["access-control-max-age"] == "600"
    assert "origin" in response.headers["vary"].lower()


def test_actual_request_gets_the_allow_listed_origin(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _client(app_factory) as client:
        response = client.get("/api/v1/me", headers={"Origin": ORIGIN})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == ORIGIN
    assert response.headers["access-control-allow-credentials"] == "true"
    assert "origin" in response.headers["vary"].lower()
    assert response.headers["access-control-expose-headers"]


def test_response_exposes_the_request_and_version_headers(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _client(app_factory) as client:
        response = client.get("/api/v1/me", headers={"Origin": ORIGIN})

    exposed = response.headers["access-control-expose-headers"].lower()
    assert "x-request-id" in exposed
    assert "etag" in exposed
    assert "retry-after" in exposed


def test_preflight_from_a_disallowed_origin_is_rejected(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _client(app_factory) as client:
        response = client.options(
            "/api/v1/me",
            headers={
                "Origin": OTHER_ORIGIN,
                "Access-Control-Request-Method": "GET",
            },
        )

    assert response.status_code == 400
    assert "access-control-allow-origin" not in response.headers


def test_plain_options_without_a_cors_preflight_is_still_protected(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _client(app_factory, dev_principal_enabled=False) as client:
        response = client.options("/api/v1/me")

    assert response.status_code == 401


def test_actual_request_from_a_disallowed_origin_gets_no_cors_headers(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _client(app_factory) as client:
        response = client.get("/api/v1/me", headers={"Origin": OTHER_ORIGIN})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers


def test_no_cors_headers_are_emitted_without_an_allow_list(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings())
    with TestClient(application) as client:
        response = client.get("/api/v1/me", headers={"Origin": ORIGIN})

    assert response.status_code == 200
    assert "access-control-allow-origin" not in response.headers
    assert "access-control-allow-credentials" not in response.headers


def test_wildcard_without_credentials_reflects_a_star(
    app_factory: Callable[..., FastAPI],
) -> None:
    settings = build_test_settings(
        cors_allowed_origins=("*",),
        cors_allow_credentials=False,
    )
    application = app_factory(settings=settings)
    with TestClient(application) as client:
        response = client.get("/api/v1/me", headers={"Origin": ORIGIN})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    assert "access-control-allow-credentials" not in response.headers


def test_configured_methods_are_advertised(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _client(
        app_factory,
        cors_allowed_methods=("GET", "POST"),
    ) as client:
        response = client.options(
            "/api/v1/me",
            headers={
                "Origin": ORIGIN,
                "Access-Control-Request-Method": "PATCH",
            },
        )

    assert response.status_code == 400
