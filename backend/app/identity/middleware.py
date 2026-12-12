"""Default-deny authentication and workspace selection middleware."""

from __future__ import annotations

import logging

from starlette.types import ASGIApp, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode, problem_response
from app.identity.resolver import PrincipalResolver

logger = logging.getLogger("researchos.auth")


class AuthMiddleware:
    """Require a resolved principal for every protected API request.

    Health, readiness, and the OpenAPI document are public. Every other path
    beneath the configured API prefix is authenticated before routing, so an
    unknown protected path returns 401 rather than leaking whether it exists.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        settings: Settings,
        resolver: PrincipalResolver,
    ) -> None:
        self.app = app
        self.settings = settings
        self.resolver = resolver
        self._prefix = settings.api_v1_prefix
        self._public_paths = frozenset(
            {
                f"{self._prefix}/health",
                f"{self._prefix}/readiness",
                settings.openapi_url,
            }
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = str(scope.get("path", ""))
        if not self._is_protected(path):
            await self.app(scope, receive, send)
            return

        try:
            principal = self.resolver.resolve(scope)
        except AppError as exc:
            await self._send_problem(scope, receive, send, exc)
            return
        except Exception:
            logger.exception(
                "principal_resolution_failed",
                extra={"http": {"method": scope.get("method"), "path": path}},
            )
            await self._send_problem(
                scope,
                receive,
                send,
                AppError(ErrorCode.INTERNAL, "An unexpected error occurred."),
            )
            return

        state = scope.get("state")
        if state is None:
            state = {}
            scope["state"] = state
        state["principal"] = principal
        state["workspace_id"] = principal.workspace_id

        await self.app(scope, receive, send)

    def _is_protected(self, path: str) -> bool:
        normalized = path.rstrip("/") or "/"
        if normalized in self._public_paths:
            return False
        return path == self._prefix or path.startswith(f"{self._prefix}/")

    async def _send_problem(
        self,
        scope: Scope,
        receive: Receive,
        send: Send,
        error: AppError,
    ) -> None:
        response = problem_response(
            status_code=error.status_code,
            code=error.code,
            detail=error.detail,
            title=error.title,
            instance=str(scope.get("path", "")),
            headers=error.headers,
        )
        await response(scope, receive, send)


__all__ = ["AuthMiddleware"]
