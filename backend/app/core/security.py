"""Security headers and request-timeout middleware (WP-6 / E-4, E-5).

Both middleware operate at the ASGI layer so they also cover responses produced
by the authentication, host-validation, and rate-limit middleware rather than
only router responses.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Sequence
from contextlib import suppress

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, problem_response

logger = logging.getLogger("researchos.security")
_BODY_VALIDATED = "request_body_validated"


def _docs_paths(settings: Settings) -> frozenset[str]:
    if not settings.docs_enabled:
        return frozenset()
    return frozenset({"/docs", "/redoc", "/docs/oauth2-redirect"})


class SecurityHeadersMiddleware:
    """Attach browser-hardening headers to every HTTP response.

    Existing values set by a route are preserved. The API document UI needs
    script/style sources from its CDN, so the strict API CSP is skipped for the
    documentation paths while the remaining headers still apply.
    """

    def __init__(self, app: ASGIApp, *, settings: Settings) -> None:
        self.app = app
        self._enabled = settings.security_headers_enabled
        self._hsts = (
            f"max-age={settings.security_headers_hsts_seconds}; includeSubDomains"
            if settings.security_headers_hsts_seconds > 0
            else None
        )
        self._csp = settings.security_headers_csp
        self._docs = _docs_paths(settings)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._enabled:
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", "")).rstrip("/") or "/"
        skip_csp = path in self._docs

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                values = {
                    "X-Content-Type-Options": "nosniff",
                    "X-Frame-Options": "DENY",
                    "Referrer-Policy": "no-referrer",
                    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
                    "Cross-Origin-Opener-Policy": "same-origin",
                }
                if self._hsts is not None:
                    values["Strict-Transport-Security"] = self._hsts
                if not skip_csp and self._csp:
                    values["Content-Security-Policy"] = self._csp
                for name, value in values.items():
                    if name not in headers:
                        headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)


class RequestSizeMiddleware:
    """Reject oversized bodies before FastAPI invokes a route.

    Standard JSON/form routes are buffered up to ``max_bytes`` before routing.
    Configured streaming upload routes pass chunks directly through a bounded
    byte-counter without buffering the entire payload in memory.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_bytes: int,
        streaming_paths: Sequence[re.Pattern[str]] = (),
        streaming_max_bytes: int | None = None,
    ) -> None:
        self.app = app
        self._max_bytes = max_bytes
        self._streaming_paths = tuple(streaming_paths)
        self._streaming_max_bytes = streaming_max_bytes or max_bytes

    def _is_streaming_upload(self, scope: Scope) -> bool:
        if str(scope.get("method", "")).upper() != "POST":
            return False
        path = str(scope.get("path", ""))
        return any(pattern.match(path) for pattern in self._streaming_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        if self._is_streaming_upload(scope):
            limit = self._streaming_max_bytes
            advertised = Headers(scope=scope).get("content-length")
            if advertised is not None and advertised.isascii() and advertised.isdecimal():
                digits = advertised.lstrip("0") or "0"
                if len(digits) > len(str(limit)) or int(digits) > limit:
                    await self._reject(scope, receive, send, limit)
                    return

            received_bytes = 0

            async def streaming_receive() -> Message:
                nonlocal received_bytes
                message = await receive()
                if message["type"] == "http.request":
                    chunk = message.get("body", b"")
                    received_bytes += len(chunk)
                    if received_bytes > limit:
                        raise AppError(
                            ErrorCode.PAYLOAD_TOO_LARGE,
                            f"The request body exceeds the {limit}-byte limit.",
                        )
                return message

            await self.app(scope, streaming_receive, send)
            return

        advertised = Headers(scope=scope).get("content-length")
        if advertised is not None and advertised.isascii() and advertised.isdecimal():
            digits = advertised.lstrip("0") or "0"
            if len(digits) > len(str(self._max_bytes)) or int(digits) > self._max_bytes:
                await self._reject(scope, receive, send, self._max_bytes)
                return

        chunks = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(chunks) + len(chunk) > self._max_bytes:
                await self._reject(scope, receive, send, self._max_bytes)
                return
            chunks.extend(chunk)
            if not message.get("more_body", False):
                break

        body: bytes | None = bytes(chunks)
        del chunks

        async def receive_validated() -> Message:
            nonlocal body
            if body is None:
                return await receive()
            message: Message = {"type": "http.request", "body": body, "more_body": False}
            body = None
            return message

        scope.setdefault("state", {})[_BODY_VALIDATED] = True
        await self.app(scope, receive_validated, send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send, limit: int) -> None:
        response = problem_response(
            status_code=413,
            code=ErrorCode.PAYLOAD_TOO_LARGE,
            detail=f"The request body exceeds the {limit}-byte limit.",
            instance=str(scope.get("path", "")),
        )
        await response(scope, receive, send)


class RequestTimeoutMiddleware:
    """Bound total handler time and return a 504 problem response.

    The client deadline does not terminate a running synchronous handler.
    Its transaction can still commit, and callers use the normal recovery
    contract. A response that has already started is logged and truncated.
    """

    def __init__(self, app: ASGIApp, *, timeout_seconds: float) -> None:
        self.app = app
        self._timeout = timeout_seconds

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False
        expired = False

        async def send_tracking(message: Message) -> None:
            nonlocal response_started
            if expired:
                return
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        task = asyncio.ensure_future(self.app(scope, receive, send_tracking))
        try:
            done, _ = await asyncio.wait({task}, timeout=self._timeout)
            if done:
                await task
                return

            expired = True
            logger.warning(
                "request_timeout",
                extra={
                    "http": {
                        "method": scope.get("method"),
                        "path": scope.get("path"),
                        "responseStarted": response_started,
                    },
                },
            )
            if not scope.get("state", {}).get(_BODY_VALIDATED):
                # The request is still in middleware or uploading its body.
                task.cancel()
            if not response_started:
                response = problem_response(
                    status_code=504,
                    code=ErrorCode.GATEWAY_TIMEOUT,
                    detail="The request exceeded the server time limit.",
                    instance=str(scope.get("path", "")),
                )
                await response(scope, receive, send)

            # Let an active handler finish before dependency cleanup closes
            # resources its synchronous worker thread may still be using.
            with suppress(asyncio.CancelledError):
                await asyncio.shield(task)
        finally:
            if not task.done() and not scope.get("state", {}).get(_BODY_VALIDATED):
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


__all__ = ["RequestSizeMiddleware", "RequestTimeoutMiddleware", "SecurityHeadersMiddleware"]
