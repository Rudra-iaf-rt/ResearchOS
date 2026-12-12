"""Request correlation middleware."""

from __future__ import annotations

import logging
import re
import time
from uuid import uuid4

from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import REQUEST_ID_CONTEXT

logger = logging.getLogger("researchos.access")

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")


def _generate_request_id() -> str:
    return f"req_{uuid4().hex}"


class RequestContextMiddleware:
    """Bind a request id to every HTTP request and response.

    A caller-supplied id is honoured only when it matches a safe character
    set and length; anything else is replaced so headers cannot inject log
    content.
    """

    def __init__(self, app: ASGIApp, header_name: str = "X-Request-Id") -> None:
        self.app = app
        self.header_name = header_name
        self._header_key = header_name.lower().encode("latin-1")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming: str | None = None
        for raw_name, raw_value in scope.get("headers", []):
            if raw_name.lower() == self._header_key:
                incoming = raw_value.decode("latin-1")
                break

        request_id = (
            incoming
            if incoming and _REQUEST_ID_PATTERN.fullmatch(incoming)
            else _generate_request_id()
        )

        state = scope.get("state")
        if state is None:
            state = {}
            scope["state"] = state
        state["request_id"] = request_id

        token = REQUEST_ID_CONTEXT.set(request_id)
        status_code = 500
        started = time.perf_counter()

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                mutable = MutableHeaders(scope=message)
                mutable[self.header_name] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 3)
            logger.info(
                "request_completed",
                extra={
                    "http": {
                        "method": scope.get("method"),
                        "path": scope.get("path"),
                        "status": status_code,
                        "durationMs": duration_ms,
                    }
                },
            )
            REQUEST_ID_CONTEXT.reset(token)
