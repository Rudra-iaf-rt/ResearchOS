"""Rate limiting: consistent 429, Retry-After, exemptions, store isolation."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from app.core.rate_limit import InMemoryRateLimitStore
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings


def _limited_client(
    app_factory: Callable[..., FastAPI],
    **overrides: object,
) -> TestClient:
    values: dict[str, object] = {
        "rate_limit_enabled": True,
        "rate_limit_requests": 2,
        "rate_limit_window_seconds": 60,
    }
    values.update(overrides)
    settings = build_test_settings(**values)
    return TestClient(app_factory(settings=settings, db_probe=lambda: 0.1))


def test_requests_over_the_limit_return_a_problem_429(
    app_factory: Callable[..., FastAPI],
) -> None:
    origin = "https://research.example"
    with _limited_client(app_factory, cors_allowed_origins=(origin,)) as client:
        assert client.get("/api/v1/me").status_code == 200
        assert client.get("/api/v1/me").status_code == 200
        response = client.get("/api/v1/me", headers={"Origin": origin})

    assert response.status_code == 429
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["Access-Control-Allow-Origin"] == origin
    retry_after = response.headers["Retry-After"]
    assert retry_after.isdigit()
    assert int(retry_after) >= 1
    assert response.headers["X-RateLimit-Limit"] == "2"
    assert response.headers["X-RateLimit-Remaining"] == "0"
    body = response.json()
    assert body["code"] == "RATE_LIMITED"
    assert body["status"] == 429
    assert body["requestId"].startswith("req_")
    # Security headers are outermost and still apply to the 429.
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_liveness_and_readiness_are_not_rate_limited(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _limited_client(app_factory, rate_limit_requests=1) as client:
        for _ in range(5):
            assert client.get("/api/v1/health").status_code == 200
            assert client.get("/api/v1/readiness").status_code == 200


def test_openapi_document_is_not_rate_limited(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _limited_client(app_factory, rate_limit_requests=1) as client:
        for _ in range(3):
            assert client.get("/api/v1/openapi.json").status_code == 200


def test_configured_exempt_path_is_not_rate_limited(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _limited_client(
        app_factory,
        rate_limit_requests=1,
        rate_limit_exempt_paths=("/api/v1/me",),
    ) as client:
        for _ in range(4):
            assert client.get("/api/v1/me").status_code == 200


def test_preflight_bypasses_the_limiter(app_factory: Callable[..., FastAPI]) -> None:
    with _limited_client(
        app_factory,
        rate_limit_requests=1,
        dev_principal_enabled=False,
    ) as client:
        assert client.get("/api/v1/me").status_code == 401
        # Exhausted, but OPTIONS must remain available so CORS can answer.
        response = client.options("/api/v1/me")

    assert response.status_code == 401


def test_limiter_can_be_disabled(app_factory: Callable[..., FastAPI]) -> None:
    with _limited_client(
        app_factory,
        rate_limit_enabled=False,
        rate_limit_requests=1,
    ) as client:
        for _ in range(5):
            assert client.get("/api/v1/me").status_code == 200


def test_rate_limit_applies_to_unauthenticated_requests(
    app_factory: Callable[..., FastAPI],
) -> None:
    with _limited_client(
        app_factory,
        dev_principal_enabled=False,
        rate_limit_requests=2,
    ) as client:
        assert client.get("/api/v1/me").status_code == 401
        assert client.get("/api/v1/me").status_code == 401
        response = client.get("/api/v1/me")

    assert response.status_code == 429


def test_store_counters_are_isolated_per_key() -> None:
    store = InMemoryRateLimitStore(limit=1, window_seconds=60)

    assert store.hit("client-a", now=0.0).allowed is True
    assert store.hit("client-a", now=1.0).allowed is False
    assert store.hit("client-b", now=1.0).allowed is True


def test_store_resets_after_the_window() -> None:
    store = InMemoryRateLimitStore(limit=1, window_seconds=10)

    assert store.hit("client", now=0.0).allowed is True
    denied = store.hit("client", now=1.0)
    assert denied.allowed is False
    assert denied.retry_after == 9

    assert store.hit("client", now=10.0).allowed is True


@pytest.mark.parametrize(
    ("limit", "window"),
    [(0, 60), (-1, 60), (10, 0), (10, -5)],
)
def test_store_rejects_invalid_configuration(limit: int, window: int) -> None:
    with pytest.raises(ValueError):
        InMemoryRateLimitStore(limit=limit, window_seconds=window)


def test_store_limits_client_cardinality_until_the_next_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("app.core.rate_limit._MAX_TRACKED_CLIENTS", 2)
    store = InMemoryRateLimitStore(limit=2, window_seconds=10)
    assert store.hit("first", now=0).allowed
    assert store.hit("second", now=0).allowed
    assert not store.hit("third", now=1).allowed
    assert store.hit("first", now=1).allowed
    assert store.hit("third", now=10).allowed
