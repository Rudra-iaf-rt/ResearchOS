"""Verify request-body limits before routing or parsing."""

import asyncio
from collections.abc import Callable

from app.core.security import RequestSizeMiddleware
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from tests.conftest import build_test_settings


def test_declared_content_length_and_exact_limit(app_factory: Callable[..., FastAPI]) -> None:
    origin = "https://research.example"
    app = app_factory(
        settings=build_test_settings(
            request_max_body_bytes=4,
            cors_allowed_origins=(origin,),
        )
    )

    @app.post("/api/v1/body")
    async def body(request: Request) -> dict[str, str]:
        return {"body": (await request.body()).decode()}

    with TestClient(app) as client:
        accepted = client.post("/api/v1/body", content=b"1234")
        assert accepted.json() == {"body": "1234"}
        rejected = client.post("/api/v1/body", content=b"12345", headers={"Origin": origin})

    assert rejected.status_code == 413
    assert rejected.json()["code"] == "PAYLOAD_TOO_LARGE"
    assert rejected.headers["X-Request-Id"] == rejected.json()["requestId"]
    assert rejected.headers["X-Content-Type-Options"] == "nosniff"
    assert rejected.headers["Access-Control-Allow-Origin"] == origin


def test_chunked_body_is_measured_before_the_route_runs() -> None:
    messages = iter(
        [
            {"type": "http.request", "body": b"123", "more_body": True},
            {"type": "http.request", "body": b"45", "more_body": True},
        ]
    )
    responses: list[Message] = []

    async def receive() -> Message:
        return next(messages)

    async def send(message: Message) -> None:
        responses.append(message)

    async def endpoint(scope: Scope, receive: Receive, send: Send) -> None:
        raise AssertionError("An oversized request reached the route")

    gate = RequestSizeMiddleware(endpoint, max_bytes=4)
    asyncio.run(gate({"type": "http", "path": "/body", "headers": []}, receive, send))
    assert responses[0]["status"] == 413
