"""Workspace role vocabulary shared by identity and configuration."""

from __future__ import annotations

from typing import Literal

WorkspaceRole = Literal["owner", "admin", "editor", "commenter", "viewer"]

WORKSPACE_ROLES: frozenset[str] = frozenset({"owner", "admin", "editor", "commenter", "viewer"})

__all__ = ["WORKSPACE_ROLES", "WorkspaceRole"]
