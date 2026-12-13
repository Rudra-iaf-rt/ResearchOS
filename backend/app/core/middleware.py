"""Request correlation middleware."""

from __future__ import annotations

import logging
import re
import time
from uuid import uuid4

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import REQUEST_ID_CONTEXT
from app.core.metrics import ACTIVE_METRICS, OperationsMetrics
from app.core.tracing import TRACE_CONTEXT, new_trace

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

    def __init__(
        self,
        app: ASGIApp,
        *,
        header_name: str = "X-Request-Id",
        metrics: OperationsMetrics | None = None,
        operations_prefix: str = "",
    ) -> None:
        self.app = app
        self.header_name = header_name
        self.metrics = metrics
        self.operations_prefix = operations_prefix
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

        parents = Headers(scope=scope).getlist("traceparent")
        trace = new_trace(parents[0] if len(parents) == 1 else None)
        state["traceparent"] = trace.header
        trace_token = TRACE_CONTEXT.set(trace)
        metrics_token = ACTIVE_METRICS.set(self.metrics)
        token = REQUEST_ID_CONTEXT.set(request_id)
        replay = False
        status_code = 500
        response_elapsed: float | None = None
        started = time.perf_counter()

        async def send_with_request_id(message: Message) -> None:
            nonlocal status_code, replay, response_elapsed
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                mutable = MutableHeaders(scope=message)
                mutable[self.header_name] = request_id
                mutable["traceparent"] = trace.header
                replay = mutable.get("idempotency-replayed") == "true"
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body", False):
                response_elapsed = time.perf_counter() - started

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            elapsed = response_elapsed
            if elapsed is None:
                elapsed = time.perf_counter() - started
            route_template = getattr(scope.get("route"), "path", None)
            path = str(scope.get("path", ""))
            if self.metrics is not None and not (
                self.operations_prefix
                and (
                    path == self.operations_prefix or path.startswith(self.operations_prefix + "/")
                )
            ):
                self.metrics.request(status_code, elapsed, replay=replay)
            logger.info(
                "request_completed",
                extra={
                    "http": {
                        "method": scope.get("method"),
                        "route": route_template or "unmatched",
                        "status": status_code,
                        "durationMs": round(elapsed * 1000, 3),
                    }
                },
            )
            REQUEST_ID_CONTEXT.reset(token)
            ACTIVE_METRICS.reset(metrics_token)
            TRACE_CONTEXT.reset(trace_token)
