"""backfill owner shares for existing artifacts

Revision ID: 9b1e4c7d2a63
Revises: 7f3a1c9e2b60
Create Date: 2026-12-09

WP-7 materializes the artifact owner's owner share on creation. Existing
projects, notebooks, experiments, and decisions need one derived row so the
read-only share list shows the real owner and the owner keeps effective access.

The backfill only inserts when the artifact has an owner and no share row for
that person already exists. It never overwrites an explicit grant.

Downgrade is intentionally a no-op: deleting owner grants could remove rows a
user explicitly created, and the local application is unaffected either way.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "9b1e4c7d2a63"
down_revision: str | None = "7f3a1c9e2b60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNS = """
    workspace_id, artifact_type, artifact_id, person_id, person, email, role,
    invited_by, id, created_at, created_by, updated_at, updated_by, version
"""

_PERSON = """
    jsonb_build_object(
        'id', {owner}::text,
        'name', COALESCE(wm.name, u.name),
        'initials', COALESCE(wm.initials, u.initials),
        'role', COALESCE(wm.role, u.role),
        'color', COALESCE(wm.avatar_color, u.avatar_color)
    )
"""


def _backfill(table: str, artifact_type: str, owner_column: str) -> None:
    owner = f"a.{owner_column}"
    op.execute(
        f"""
        INSERT INTO shares ({_COLUMNS})
        SELECT
            a.workspace_id,
            '{artifact_type}',
            a.id,
            {owner},
            {_PERSON.format(owner=owner)},
            COALESCE(wm.email, u.email),
            'owner',
            {owner},
            gen_random_uuid(),
            now(),
            {owner},
            now(),
            {owner},
            1
        FROM {table} a
        JOIN users u ON u.id = {owner}
        LEFT JOIN workspace_members wm
            ON wm.workspace_id = a.workspace_id
           AND wm.user_id = {owner}
           AND wm.deleted_at IS NULL
        WHERE {owner} IS NOT NULL
          AND a.deleted_at IS NULL
          AND NOT EXISTS (
              SELECT 1 FROM shares s
              WHERE s.artifact_type = '{artifact_type}'
                AND s.artifact_id = a.id
                AND s.person_id = {owner}
          )
        """
    )


def upgrade() -> None:
    _backfill("projects", "project", "owner_id")
    _backfill("notebooks", "notebook", "author_id")
    _backfill("experiments", "experiment", "owner_id")
    _backfill("decisions", "decision", "owner_id")


def downgrade() -> None:
    # Derived data only. Leave explicit owner grants untouched.
    pass
