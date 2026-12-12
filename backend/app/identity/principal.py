"""Server-resolved principal for one request."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from app.identity.roles import WorkspaceRole

AuthMode = Literal["dev"]


@dataclass(frozen=True, slots=True)
class Principal:
    """The authenticated user and active workspace.

    ``workspace_id`` is derived server-side from the principal's membership and
    the optional workspace selector. It is never read from a request body.
    """

    user_id: UUID
    workspace_id: UUID
    display_name: str
    role: WorkspaceRole
    auth_mode: AuthMode


__all__ = ["AuthMode", "Principal"]
