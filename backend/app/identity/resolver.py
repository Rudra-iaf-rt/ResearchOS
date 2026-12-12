"""Principal resolution.

WP-3 ships a development resolver only. A real identity provider replaces it in
Phase 9; the protocol keeps that swap local to this module.
"""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from starlette.datastructures import Headers
from starlette.types import Scope

from app.core.config import Settings
from app.core.errors import AppError, ErrorCode
from app.identity.errors import unauthenticated, workspace_not_found
from app.identity.principal import Principal


class PrincipalResolver(Protocol):
    """Resolve a principal from the ASGI request scope."""

    def resolve(self, scope: Scope) -> Principal: ...


class DevPrincipalResolver:
    """Development-only resolver controlled by ``dev_principal_enabled``.

    The flag is rejected in production. When enabled, the configured development
    user is authenticated and the optional workspace header selects among the
    configured workspace IDs.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def resolve(self, scope: Scope) -> Principal:
        if not self._settings.dev_principal_enabled:
            raise unauthenticated()

        workspace_id = self._select_workspace(scope)
        return Principal(
            user_id=self._settings.dev_user_id,
            workspace_id=workspace_id,
            display_name=self._settings.dev_user_name,
            role=self._settings.dev_user_role,
            auth_mode="dev",
        )

    def _select_workspace(self, scope: Scope) -> UUID:
        raw = Headers(scope=scope).get(self._settings.workspace_header)
        if raw is None or not raw.strip():
            return self._settings.dev_workspace_id

        try:
            workspace_id = UUID(raw.strip())
        except ValueError as exc:
            raise AppError(
                ErrorCode.BAD_REQUEST,
                f"{self._settings.workspace_header} must be a UUID.",
            ) from exc

        if workspace_id not in self._settings.allowed_workspace_ids:
            raise workspace_not_found()
        return workspace_id


__all__ = ["DevPrincipalResolver", "PrincipalResolver"]
