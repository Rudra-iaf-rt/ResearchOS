"""FastAPI dependencies for the resolved principal and workspace scope."""

from __future__ import annotations

from uuid import UUID

from fastapi import Depends, Request

from app.identity.errors import unauthenticated, workspace_not_found
from app.identity.principal import Principal


def get_principal(request: Request) -> Principal:
    """Return the principal attached by ``AuthMiddleware``."""
    principal = getattr(request.state, "principal", None)
    if not isinstance(principal, Principal):
        raise unauthenticated()
    return principal


def require_workspace(
    workspace_id: UUID,
    principal: Principal = Depends(get_principal),
) -> UUID:
    """Reject a path workspace that is not the principal's active workspace.

    WP-4 uses this on ``/workspaces/{workspaceId}/...`` routes so a foreign
    workspace returns 404 rather than confirming that it exists.
    """
    if workspace_id != principal.workspace_id:
        raise workspace_not_found()
    return workspace_id


__all__ = ["get_principal", "require_workspace"]
