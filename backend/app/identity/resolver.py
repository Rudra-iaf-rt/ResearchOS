"""Principal resolution.

WP-3 ships a development resolver only. A real identity provider replaces it in
Phase 9; the protocol keeps that swap local to this module.
"""

from __future__ import annotations

from ipaddress import ip_address
from typing import Protocol
from urllib.parse import urlsplit
from uuid import UUID

from starlette.datastructures import Headers
from starlette.types import Scope

from app.core.config import AppEnvironment, Settings
from app.core.errors import AppError, ErrorCode
from app.identity.errors import unauthenticated, workspace_not_found
from app.identity.principal import Principal


class PrincipalResolver(Protocol):
    """Resolve a principal from the ASGI request scope."""

    def resolve(self, scope: Scope) -> Principal: ...


def _is_loopback(host: str | None) -> bool:
    if host is None:
        return False
    if host.lower() == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


def _is_local_request(scope: Scope) -> bool:
    peer = scope.get("client")
    if not peer or not _is_loopback(peer[0]):
        return False

    headers = Headers(scope=scope)
    try:
        authority = urlsplit("//" + headers.get("host", ""))
        origin = headers.get("origin")
        if not _is_loopback(authority.hostname):
            return False
        if origin is not None:
            parsed = urlsplit(origin)
            return parsed.scheme in {"http", "https"} and _is_loopback(parsed.hostname)
    except ValueError:
        return False
    return True


class DevPrincipalResolver:
    """Development-only resolver controlled by ``dev_principal_enabled``.

    The flag is rejected in production. When enabled, the configured development
    user is authenticated and the optional workspace header selects among the
    configured workspace IDs.
    """

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def resolve(self, scope: Scope) -> Principal:
        environment = self._settings.environment
        if not self._settings.dev_principal_enabled:
            raise unauthenticated()
        peer = scope.get("client")
        # Starlette's in-process TestClient uses these synthetic addresses.
        # Network requests in test deployments do not get a principal.
        test_client = (
            environment is AppEnvironment.TEST
            and peer is not None
            and peer[0] == "testclient"
            and Headers(scope=scope).get("host") == "testserver"
        )
        if not test_client and (
            environment is not AppEnvironment.DEVELOPMENT or not _is_local_request(scope)
        ):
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
