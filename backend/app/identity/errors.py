"""Identity error helpers with stable problem responses."""

from __future__ import annotations

from app.core.errors import AppError, ErrorCode


def unauthenticated(detail: str = "Authentication is required.") -> AppError:
    """Build the standard 401 problem with a bearer challenge."""
    return AppError(
        ErrorCode.UNAUTHENTICATED,
        detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def workspace_not_found() -> AppError:
    """Return 404 for a workspace outside the principal's membership."""
    return AppError(ErrorCode.NOT_FOUND, "Workspace not found.")


__all__ = ["unauthenticated", "workspace_not_found"]
