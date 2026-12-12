"""Request id propagation and header safety."""

from __future__ import annotations

import re

from fastapi.testclient import TestClient

_GENERATED = re.compile(r"^req_[0-9a-f]{32}$")


def test_request_id_is_generated_when_absent(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    request_id = response.headers["X-Request-Id"]
    assert _GENERATED.fullmatch(request_id)


def test_request_ids_are_unique(client: TestClient) -> None:
    first = client.get("/api/v1/health").headers["X-Request-Id"]
    second = client.get("/api/v1/health").headers["X-Request-Id"]

    assert first != second


def test_valid_inbound_request_id_is_echoed(client: TestClient) -> None:
    supplied = "req_client-supplied-12345"

    response = client.get("/api/v1/health", headers={"X-Request-Id": supplied})

    assert response.headers["X-Request-Id"] == supplied


def test_invalid_inbound_request_id_is_replaced(client: TestClient) -> None:
    response = client.get(
        "/api/v1/health",
        headers={"X-Request-Id": "bad id with spaces"},
    )

    request_id = response.headers["X-Request-Id"]
    assert request_id != "bad id with spaces"
    assert _GENERATED.fullmatch(request_id)


def test_too_short_inbound_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-Id": "short"})

    assert response.headers["X-Request-Id"] != "short"


def test_request_id_is_present_on_error_responses(client: TestClient) -> None:
    response = client.get("/api/v1/unknown")

    assert response.status_code == 404
    assert response.headers["X-Request-Id"] == response.json()["requestId"]
