"""Application-level request timeout bounds a slow handler."""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from app.core.security import RequestSizeMiddleware, RequestTimeoutMiddleware
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from tests.conftest import build_test_settings


def test_slow_handler_returns_a_problem_504(
    app_factory: Callable[..., FastAPI],
) -> None:
    origin = "https://research.example"
    application = app_factory(
        settings=build_test_settings(
            request_timeout_seconds=0.1,
            cors_allowed_origins=(origin,),
        )
    )

    @application.get("/api/v1/slow")
    async def slow() -> dict[str, bool]:
        await asyncio.sleep(0.3)
        return {"ok": True}

    with TestClient(application) as client:
        response = client.get("/api/v1/slow", headers={"Origin": origin})

    assert response.headers["Access-Control-Allow-Origin"] == origin
    assert response.status_code == 504
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["code"] == "GATEWAY_TIMEOUT"
    assert body["status"] == 504
    assert body["requestId"].startswith("req_")
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_fast_handler_is_not_affected(
    app_factory: Callable[..., FastAPI],
) -> None:
    application = app_factory(settings=build_test_settings(request_timeout_seconds=2.0))

    @application.get("/api/v1/fast")
    async def fast() -> dict[str, bool]:
        return {"ok": True}

    with TestClient(application) as client:
        response = client.get("/api/v1/fast")

    assert response.status_code == 200
    assert response.json() == {"ok": True}


def test_default_timeout_allows_normal_requests(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200


def test_deadline_sends_504_before_active_handler_cleanup() -> None:
    async def exercise() -> None:
        release = asyncio.Event()
        completed = False
        status_codes: list[int] = []

        async def handler(scope: Scope, receive: Receive, send: Send) -> None:
            nonlocal completed
            await release.wait()
            completed = True
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"late"})

        async def receive() -> Message:
            return {"type": "http.request", "body": b""}

        async def send(message: Message) -> None:
            if message["type"] == "http.response.start":
                assert not completed
                status_codes.append(message["status"])
            elif message["type"] == "http.response.body":
                release.set()

        app = RequestTimeoutMiddleware(
            RequestSizeMiddleware(handler, max_bytes=10), timeout_seconds=0.05
        )
        await asyncio.wait_for(
            app({"type": "http", "path": "/body", "headers": []}, receive, send),
            timeout=2,
        )
        assert status_codes == [504]
        assert completed

    asyncio.run(exercise())
