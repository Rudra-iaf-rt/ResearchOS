"""WP-9.1 document storage metadata on files

Revision ID: f8a2d6c4b731
Revises: e6f2c8a4d901
Create Date: 2026-12-15

Adds object-storage identity, content type, SHA-256 checksum, and upload status
to ``files``. Existing rows are explicitly marked ``metadata_only`` because the
prototype never stored their binaries; new uploads are marked ``completed``
only after the object is written and its digest verified.

``storage_id`` is unique so an object key can never be shared by two records.
The workspace+checksum index supports duplicate detection without weakening
tenant isolation. All columns are nullable except ``upload_status`` so the
migration preserves every existing row without a rewrite.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "f8a2d6c4b731"
down_revision: str | None = "e6f2c8a4d901"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("files", sa.Column("storage_id", sa.UUID(), nullable=True))
    op.add_column("files", sa.Column("storage_key", sa.String(length=1024), nullable=True))
    op.add_column("files", sa.Column("storage_provider", sa.String(length=30), nullable=True))
    op.add_column("files", sa.Column("content_type", sa.String(length=255), nullable=True))
    op.add_column("files", sa.Column("checksum_sha256", sa.String(length=64), nullable=True))
    op.add_column(
        "files",
        sa.Column(
            "upload_status",
            sa.String(length=20),
            server_default="metadata_only",
            nullable=False,
        ),
    )
    op.create_unique_constraint("uq_files_storage_id", "files", ["storage_id"])
    op.create_index(
        "ix_files_workspace_checksum",
        "files",
        ["workspace_id", "checksum_sha256"],
    )
    op.create_check_constraint(
        "ck_files_upload_status",
        "files",
        "upload_status IN ('completed', 'metadata_only')",
    )


def downgrade() -> None:
    op.drop_constraint("ck_files_upload_status", "files", type_="check")
    op.drop_index("ix_files_workspace_checksum", table_name="files")
    op.drop_constraint("uq_files_storage_id", "files", type_="unique")
    op.drop_column("files", "upload_status")
    op.drop_column("files", "checksum_sha256")
    op.drop_column("files", "content_type")
    op.drop_column("files", "storage_provider")
    op.drop_column("files", "storage_key")
    op.drop_column("files", "storage_id")
