"""TrustedHost policy: configured hosts pass, unknown hosts are rejected."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings


def test_configured_host_is_accepted(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(trusted_hosts=("api.example.test",)))
    with TestClient(application) as client:
        response = client.get(
            "/api/v1/health",
            headers={"Host": "api.example.test"},
        )

    assert response.status_code == 200


def test_unknown_host_is_rejected(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(trusted_hosts=("api.example.test",)))
    with TestClient(application) as client:
        response = client.get(
            "/api/v1/health",
            headers={"Host": "attacker.example.test"},
        )

    assert response.status_code == 400
    assert "Invalid host header" in response.text


def test_rejected_host_still_receives_security_headers(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(trusted_hosts=("api.example.test",)))
    with TestClient(application) as client:
        response = client.get(
            "/api/v1/health",
            headers={"Host": "attacker.example.test"},
        )

    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_wildcard_host_pattern_is_supported(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(trusted_hosts=("*.example.test",)))
    with TestClient(application) as client:
        accepted = client.get(
            "/api/v1/health",
            headers={"Host": "api.example.test"},
        )
        rejected = client.get(
            "/api/v1/health",
            headers={"Host": "api.other.test"},
        )

    assert accepted.status_code == 200
    assert rejected.status_code == 400


def test_empty_trusted_hosts_disables_the_check(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(trusted_hosts=()))
    with TestClient(application) as client:
        response = client.get(
            "/api/v1/health",
            headers={"Host": "anything.example.test"},
        )

    assert response.status_code == 200
