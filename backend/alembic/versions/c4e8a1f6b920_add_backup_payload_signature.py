"""add backup payload and signature

Revision ID: c4e8a1f6b920
Revises: 9b1e4c7d2a63
Create Date: 2026-12-09

WP-8 makes a JSON backup self-contained: the validated payload is stored next
to its checksum and HMAC-SHA256 signature so restore-by-id can re-verify the
bytes before touching the workspace. Legacy manifests keep NULL values and are
rejected by restore with an explicit error instead of being trusted.

Both columns are nullable because non-JSON exports never produce a manifest and
older manifests predate the signature. No defaults are supplied: a manifest
without a signature is never treated as valid.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c4e8a1f6b920"
down_revision: str | None = "9b1e4c7d2a63"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "backup_manifests",
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )
    op.add_column(
        "backup_manifests",
        sa.Column("signature", sa.String(length=128), nullable=True),
    )
    op.add_column(
        "import_jobs",
        sa.Column("project_id", sa.UUID(), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_import_jobs_project_id_projects"),
        "import_jobs",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_import_jobs_project_id_projects"), "import_jobs", type_="foreignkey"
    )
    op.drop_column("import_jobs", "project_id")
    op.drop_column("backup_manifests", "signature")
    op.drop_column("backup_manifests", "payload")
