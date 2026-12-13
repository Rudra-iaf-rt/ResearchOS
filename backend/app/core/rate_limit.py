"""Application-level rate limiting (WP-6 / E-1).

The limiter is a fixed-window counter keyed by the client address. It runs
before authentication so unauthenticated floods are bounded too, and it skips
liveness, readiness, API-document, and CORS preflight requests.

The default store is process-local. That is the approved topology for the
single-process Phase 8 deployment; a horizontally scaled deployment must supply
a shared store (for example Redis) before it can rely on the same limits. The
store is a small protocol so that replacement does not touch middleware code.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Protocol

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import ErrorCode, problem_response

_MAX_TRACKED_CLIENTS = 4096
_DEFAULTS_EXEMPT_SUFFIXES = ("/health", "/readiness")


@dataclass(frozen=True, slots=True)
class RateLimitDecision:
    """Outcome of one rate-limit reservation."""

    allowed: bool
    limit: int
    remaining: int
    retry_after: int


class RateLimitStore(Protocol):
    """Counter store contract; replace for a shared deployment topology."""

    def hit(self, key: str, *, now: float) -> RateLimitDecision: ...


class InMemoryRateLimitStore:
    """Fixed-window counters held in process memory.

    A window is identified by ``int(now / window)``. Crossing the boundary
    resets the counter, which is the common fixed-window tradeoff: a burst may
    straddle two windows. That is acceptable here because the goal is bounding
    sustained abuse, not exact smoothing.
    """

    def __init__(self, *, limit: int, window_seconds: int) -> None:
        if limit < 1:
            raise ValueError("limit must be at least 1")
        if window_seconds < 1:
            raise ValueError("window_seconds must be at least 1")
        self.limit = limit
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._window: int | None = None
        self._counters: dict[str, int] = {}

    def hit(self, key: str, *, now: float) -> RateLimitDecision:
        window = int(now // self.window_seconds)
        with self._lock:
            if window != self._window:
                self._window = window
                self._counters.clear()
            if key in self._counters or len(self._counters) < _MAX_TRACKED_CLIENTS:
                count = min(self._counters.get(key, 0) + 1, self.limit + 1)
                self._counters[key] = count
            else:
                count = self.limit + 1

        retry_after = max(1, math.ceil((window + 1) * self.window_seconds - now))
        return RateLimitDecision(
            allowed=count <= self.limit,
            limit=self.limit,
            remaining=max(0, self.limit - count),
            retry_after=retry_after,
        )


def _exempt_paths(settings: Settings) -> frozenset[str]:
    prefix = settings.api_v1_prefix
    paths = {f"{prefix}{suffix}" for suffix in _DEFAULTS_EXEMPT_SUFFIXES}
    paths.add(settings.openapi_url)
    if settings.docs_enabled:
        paths.update({"/docs", "/redoc", "/docs/oauth2-redirect"})
    paths.update(settings.rate_limit_exempt_paths)
    return frozenset(path.rstrip("/") or "/" for path in paths)


def _client_key(scope: Scope) -> str:
    client = scope.get("client")
    if isinstance(client, (tuple, list)) and client:
        return str(client[0])
    return "unknown"


class RateLimitMiddleware:
    """Return a consistent 429 problem response once the window is exhausted."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        settings: Settings,
        store: RateLimitStore | None = None,
    ) -> None:
        self.app = app
        self._enabled = settings.rate_limit_enabled
        self._exempt = _exempt_paths(settings)
        self._store = store or InMemoryRateLimitStore(
            limit=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not self._enabled:
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", "")).rstrip("/") or "/"
        if scope.get("method") == "OPTIONS" or path in self._exempt:
            await self.app(scope, receive, send)
            return

        decision = self._store.hit(_client_key(scope), now=time.monotonic())
        if decision.allowed:
            await self.app(scope, receive, send)
            return

        headers = {
            "Retry-After": str(decision.retry_after),
            "X-RateLimit-Limit": str(decision.limit),
            "X-RateLimit-Remaining": "0",
        }
        response = problem_response(
            status_code=429,
            code=ErrorCode.RATE_LIMITED,
            detail=(f"Too many requests. Retry after {decision.retry_after} second(s)."),
            instance=path,
            headers=headers,
        )
        await response(scope, receive, send)


__all__ = [
    "InMemoryRateLimitStore",
    "RateLimitDecision",
    "RateLimitMiddleware",
    "RateLimitStore",
]
