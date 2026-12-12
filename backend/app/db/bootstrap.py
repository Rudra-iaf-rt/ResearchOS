"""Development-only identity bootstrap.

The Phase 8 schema has no seeded rows. A development or test process that
authenticates with the configured development principal would otherwise fail
foreign keys (``created_by``/``owner_id`` -> ``users``, ``workspace_id`` ->
``workspaces``) on its first write.

:func:`ensure_dev_identity` is idempotent and never mutates existing rows. It is
called during application startup only when ``dev_principal_enabled`` is set and
only as a best-effort operation: an unreachable database must not stop the
process from starting, because readiness already reports database health.
"""

from __future__ import annotations

import logging
from uuid import UUID

from sqlalchemy import Engine, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.db.session import WORKSPACE_SETTING
from app.models.identity import User, Workspace, WorkspaceMember

logger = logging.getLogger("researchos.db")

__all__ = ["ensure_dev_identity"]


def _initials(name: str) -> str:
    words = [word for word in name.split() if word]
    return "".join(word[0].upper() for word in words[:2]) or "DU"


def _ensure_user(connection: object, settings: Settings) -> None:
    statement = (
        insert(User)
        .values(
            id=settings.dev_user_id,
            name=settings.dev_user_name,
            email=f"{settings.dev_user_id}@dev.researchos.local",
            initials=_initials(settings.dev_user_name),
            role=settings.dev_user_role,
            institution="ResearchOS Development",
            field="",
            bio="",
            timezone="UTC",
            avatar_color="teal",
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    connection.execute(statement)  # type: ignore[attr-defined]


def _ensure_workspace(connection: object, workspace_id: UUID) -> None:
    statement = (
        insert(Workspace)
        .values(
            id=workspace_id,
            name="Development Workspace",
            slug=f"dev-{workspace_id}",
            plan="internal",
            description="Automatically provisioned development workspace.",
        )
        .on_conflict_do_nothing(index_elements=["id"])
    )
    connection.execute(statement)  # type: ignore[attr-defined]


def _ensure_membership(connection: object, settings: Settings, workspace_id: UUID) -> None:
    statement = (
        insert(WorkspaceMember)
        .values(
            workspace_id=workspace_id,
            user_id=settings.dev_user_id,
            name=settings.dev_user_name,
            email=f"{settings.dev_user_id}@dev.researchos.local",
            initials=_initials(settings.dev_user_name),
            role=settings.dev_user_role,
            status="active",
            avatar_color="teal",
            created_by=settings.dev_user_id,
            updated_by=settings.dev_user_id,
        )
        .on_conflict_do_nothing(constraint="uq_workspace_members_user")
    )
    connection.execute(statement)  # type: ignore[attr-defined]


def ensure_dev_identity(engine: Engine, settings: Settings) -> bool:
    """Create the development user, workspace, and membership if missing.

    Returns ``True`` when the database was reachable and the rows now exist.
    Any connection or permission error is logged and reported as ``False`` so
    startup continues and readiness surfaces the real problem.
    """
    if not settings.dev_principal_enabled:
        return False
    if not settings.dev_identity_autoprovision:
        return False

    workspace_ids = settings.allowed_workspace_ids
    try:
        with engine.begin() as connection:
            # Workspace-owned rows are protected by RLS. Setting the tenant on
            # the transaction keeps the bootstrap working for non-superuser
            # development roles as well as the Compose superuser.
            connection.execute(
                text("SELECT set_config(:setting, :workspace_id, true)"),
                {"setting": WORKSPACE_SETTING, "workspace_id": str(workspace_ids[0])},
            )
            _ensure_user(connection, settings)
            for workspace_id in workspace_ids:
                _ensure_workspace(connection, workspace_id)
            for workspace_id in workspace_ids:
                # Each membership row must be written under its own tenant.
                connection.execute(
                    text("SELECT set_config(:setting, :workspace_id, true)"),
                    {"setting": WORKSPACE_SETTING, "workspace_id": str(workspace_id)},
                )
                _ensure_membership(connection, settings, workspace_id)
    except SQLAlchemyError:
        logger.warning("dev_identity_bootstrap_failed", exc_info=True)
        return False
    return True
