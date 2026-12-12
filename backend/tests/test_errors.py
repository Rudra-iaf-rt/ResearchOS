"""RFC 7807-style error responses and stable error codes."""

from __future__ import annotations

from collections.abc import Callable

from app.core.errors import AppError, ErrorCode
from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.testclient import TestClient


def _router() -> APIRouter:
    router = APIRouter()

    @router.get("/_test/validate")
    def validate(count: int) -> dict[str, int]:
        return {"count": count}

    @router.get("/_test/conflict")
    def conflict() -> None:
        raise AppError(
            ErrorCode.CONFLICT,
            "The record changed since you loaded it.",
            headers={"ETag": 'W/"3"'},
        )

    @router.get("/_test/boom")
    def boom() -> None:
        raise RuntimeError("super-secret-token=abc123")

    return router


def _app(app_factory: Callable[..., FastAPI]) -> FastAPI:
    application = app_factory(db_probe=lambda: 0.1)
    application.include_router(_router(), prefix="/api/v1")
    return application


def test_not_found_uses_problem_details(app_factory: Callable[..., FastAPI]) -> None:
    application = _app(app_factory)
    with TestClient(application) as client:
        response = client.get("/api/v1/missing")

    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "NOT_FOUND"
    assert body["status"] == 404
    assert body["title"] == "Not found"
    assert body["instance"] == "/api/v1/missing"
    assert body["type"] == "https://api.researchos.example/problems/not-found"
    assert body["requestId"] == response.headers["X-Request-Id"]


def test_validation_error_lists_fields(app_factory: Callable[..., FastAPI]) -> None:
    application = _app(app_factory)
    with TestClient(application) as client:
        response = client.get("/api/v1/_test/validate", params={"count": "abc"})

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "VALIDATION_ERROR"
    assert body["title"] == "Validation failed"
    assert body["errors"][0]["field"] == "count"
    assert body["errors"][0]["code"] == "INT_PARSING"


def test_app_error_preserves_code_status_and_headers(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = _app(app_factory)
    with TestClient(application) as client:
        response = client.get("/api/v1/_test/conflict")

    assert response.status_code == 409
    assert response.headers["ETag"] == 'W/"3"'
    body = response.json()
    assert body["code"] == "CONFLICT"
    assert body["detail"] == "The record changed since you loaded it."


def test_unexpected_error_hides_internals_and_keeps_request_id(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = _app(app_factory)
    supplied = "req_unexpected-error-01"
    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/_test/boom", headers={"X-Request-Id": supplied})

    assert response.status_code == 500
    body = response.json()
    assert body["code"] == "INTERNAL"
    assert body["detail"] == "An unexpected error occurred."
    assert body["requestId"] == supplied
    assert response.headers["X-Request-Id"] == supplied
    assert "super-secret-token" not in response.text


def test_method_not_allowed_is_mapped(client: TestClient) -> None:
    response = client.delete("/api/v1/health")

    assert response.status_code == 405
    assert response.json()["code"] == "METHOD_NOT_ALLOWED"


def test_http_500_detail_is_not_leaked(app_factory: Callable[..., FastAPI]) -> None:
    application = app_factory(db_probe=lambda: 0.1)

    @application.get("/api/v1/_test/http-500")
    def http_500() -> None:
        raise HTTPException(status_code=500, detail="internal secret detail")

    with TestClient(application, raise_server_exceptions=False) as client:
        response = client.get("/api/v1/_test/http-500")

    assert response.status_code == 500
    assert response.json()["detail"] == "Internal server error"
    assert "internal secret detail" not in response.text
