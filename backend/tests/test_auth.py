"""Default-deny authentication and workspace selection."""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

import pytest
from app.core.config import DEFAULT_DEV_USER_ID, DEFAULT_DEV_WORKSPACE_ID
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings

OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-000000000003")
FOREIGN_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-000000000004")


def test_me_returns_the_dev_principal(client: TestClient) -> None:
    response = client.get("/api/v1/me")

    assert response.status_code == 200
    assert response.json() == {
        "userId": str(DEFAULT_DEV_USER_ID),
        "workspaceId": str(DEFAULT_DEV_WORKSPACE_ID),
        "displayName": "Development User",
        "role": "owner",
        "authMode": "dev",
    }
    assert response.headers["X-Request-Id"].startswith("req_")


def test_me_requires_authentication(app_factory: Callable[..., FastAPI]) -> None:
    application = app_factory(settings=build_test_settings(dev_principal_enabled=False))
    with TestClient(application) as client:
        response = client.get("/api/v1/me")

    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["WWW-Authenticate"] == "Bearer"
    body = response.json()
    assert body["code"] == "UNAUTHENTICATED"
    assert body["status"] == 401
    assert body["requestId"] == response.headers["X-Request-Id"]


def test_auth_failure_echoes_a_valid_request_id(
    app_factory: Callable[..., FastAPI],
) -> None:
    supplied = "req_auth-failure-01"
    application = app_factory(settings=build_test_settings(dev_principal_enabled=False))
    with TestClient(application) as client:
        response = client.get("/api/v1/me", headers={"X-Request-Id": supplied})

    assert response.status_code == 401
    assert response.headers["X-Request-Id"] == supplied
    assert response.json()["requestId"] == supplied


def test_workspace_header_selects_an_allowed_workspace(
    app_factory: Callable[..., FastAPI],
) -> None:
    settings = build_test_settings(
        dev_workspace_ids=(DEFAULT_DEV_WORKSPACE_ID, OTHER_WORKSPACE_ID),
    )
    application = app_factory(settings=settings)
    with TestClient(application) as client:
        response = client.get(
            "/api/v1/me",
            headers={"X-Workspace-Id": str(OTHER_WORKSPACE_ID)},
        )

    assert response.status_code == 200
    assert response.json()["workspaceId"] == str(OTHER_WORKSPACE_ID)


def test_foreign_workspace_header_returns_404(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory()
    with TestClient(application) as client:
        response = client.get(
            "/api/v1/me",
            headers={"X-Workspace-Id": str(FOREIGN_WORKSPACE_ID)},
        )

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "NOT_FOUND"
    assert response.json()["detail"] == "Workspace not found."


def test_malformed_workspace_header_returns_400(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory()
    with TestClient(application) as client:
        response = client.get("/api/v1/me", headers={"X-Workspace-Id": "not-a-uuid"})

    assert response.status_code == 400
    assert response.json()["code"] == "BAD_REQUEST"


def test_blank_workspace_header_uses_the_default(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory()
    with TestClient(application) as client:
        response = client.get("/api/v1/me", headers={"X-Workspace-Id": "   "})

    assert response.status_code == 200
    assert response.json()["workspaceId"] == str(DEFAULT_DEV_WORKSPACE_ID)


@pytest.mark.parametrize(
    "path",
    ["/api/v1/health", "/api/v1/readiness", "/api/v1/openapi.json"],
)
def test_public_endpoints_do_not_require_authentication(
    app_factory: Callable[..., FastAPI],
    path: str,
) -> None:
    application = app_factory(
        settings=build_test_settings(dev_principal_enabled=False),
        db_probe=lambda: 0.42,
    )
    with TestClient(application) as client:
        response = client.get(path)

    assert response.status_code == 200


def test_unknown_api_path_is_rejected_when_unauthenticated(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(dev_principal_enabled=False))
    with TestClient(application) as client:
        response = client.get("/api/v1/unknown")

    assert response.status_code == 401
    assert response.json()["code"] == "UNAUTHENTICATED"


def test_non_api_path_is_not_authentication_protected(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(dev_principal_enabled=False))
    with TestClient(application) as client:
        response = client.get("/")

    assert response.status_code == 404


def test_authentication_follows_a_custom_api_prefix(
    app_factory: Callable[..., FastAPI],
) -> None:
    settings = build_test_settings(api_v1_prefix="/api/v2", dev_principal_enabled=False)
    application = app_factory(settings=settings)
    with TestClient(application) as client:
        assert client.get("/api/v2/me").status_code == 401
        assert client.get("/api/v1/me").status_code == 404


def test_production_refuses_to_start_without_identity_provider(
    app_factory: Callable[..., FastAPI],
) -> None:
    settings = build_test_settings(
        environment="production",
        dev_principal_enabled=False,
        backup_signing_key="test-production-signing-key",
    )
    application = app_factory(settings=settings)
    with (
        pytest.raises(RuntimeError, match="requires an identity provider"),
        TestClient(application),
    ):
        pass


@pytest.mark.parametrize(
    ("peer", "host", "origin", "status"),
    [
        ("127.0.0.1", "localhost:8000", "http://127.0.0.1:5173", 200),
        ("::1", "[::1]:8000", None, 200),
        ("192.0.2.1", "localhost:8000", None, 401),
        ("127.0.0.1", "public.example", None, 401),
        ("127.0.0.1", "localhost:8000", "https://public.example", 401),
        ("127.0.0.1", "localhost:8000", "null", 401),
    ],
)
def test_development_identity_is_loopback_only(
    app_factory: Callable[..., FastAPI],
    peer: str,
    host: str,
    origin: str | None,
    status: int,
) -> None:
    settings = build_test_settings(environment="development", trusted_hosts=())
    app = app_factory(settings=settings)
    headers = {"Host": host, "X-Forwarded-For": "127.0.0.1", "X-Role": "viewer"}
    if origin is not None:
        headers["Origin"] = origin
    with TestClient(app, client=(peer, 50000)) as client:
        response = client.get("/api/v1/me", headers=headers)
    assert response.status_code == status
    if status == 200:
        assert response.json()["role"] == settings.dev_user_role


def test_test_environment_does_not_expose_development_identity_on_the_network(
    app_factory: Callable[..., FastAPI],
) -> None:
    app = app_factory(settings=build_test_settings(trusted_hosts=()))
    with TestClient(app, client=("127.0.0.1", 50000), base_url="http://localhost") as client:
        assert client.get("/api/v1/me").status_code == 401


def test_production_startup_rejects_default_backup_signing_key(
    app_factory: Callable[..., FastAPI],
) -> None:
    settings = build_test_settings(environment="production", dev_principal_enabled=False)
    application = app_factory(settings=settings)
    with pytest.raises(RuntimeError, match="BACKUP_SIGNING_KEY"), TestClient(application):
        pass


def test_openapi_includes_the_identity_endpoint(client: TestClient) -> None:
    document = client.get("/api/v1/openapi.json").json()

    assert "/api/v1/me" in document["paths"]
