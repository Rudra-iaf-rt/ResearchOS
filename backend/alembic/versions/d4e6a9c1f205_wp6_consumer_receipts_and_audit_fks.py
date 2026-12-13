"""WP-6 consumer receipts and append-only audit foreign keys

Revision ID: d4e6a9c1f205
Revises: b3f7c1d9e2a4
Create Date: 2026-12-13

E-7/E-8: record one receipt per ``(workspace, consumer, dedupe_key)`` so an
at-least-once outbox replay becomes a no-op.

E-10: the append-only trigger on ``audit_events`` rejects every UPDATE and
DELETE. Cascading deletes from ``workspaces`` and the ``SET NULL`` action from
deleting a ``users`` row both issued those mutations and failed. The ledger now
stores plain actor UUIDs (no user foreign keys) and restricts workspace
deletion, so routine purge work never has to disable the trigger.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "d4e6a9c1f205"
down_revision: str | None = "b3f7c1d9e2a4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_SETTING = "NULLIF(current_setting('app.workspace_id', true), '')::uuid"


def _enable_rls(table: str) -> None:
    op.execute(f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY')
    op.execute(
        f'CREATE POLICY tenant_isolation ON "{table}" '
        f"USING (workspace_id = {WORKSPACE_SETTING}) "
        f"WITH CHECK (workspace_id = {WORKSPACE_SETTING})"
    )


def _disable_rls(table: str) -> None:
    op.execute(f'DROP POLICY IF EXISTS tenant_isolation ON "{table}"')
    op.execute(f'ALTER TABLE "{table}" NO FORCE ROW LEVEL SECURITY')
    op.execute(f'ALTER TABLE "{table}" DISABLE ROW LEVEL SECURITY')


def upgrade() -> None:
    # E-10: the ledger must survive actor deletion without issuing an UPDATE.
    for column in ("created_by", "updated_by", "deleted_by"):
        op.drop_constraint(
            op.f(f"fk_audit_events_{column}_users"),
            "audit_events",
            type_="foreignkey",
        )

    op.drop_constraint(
        op.f("fk_audit_events_workspace_id_workspaces"),
        "audit_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_audit_events_workspace_id_workspaces"),
        "audit_events",
        "workspaces",
        ["workspace_id"],
        ["id"],
        ondelete="RESTRICT",
    )

    op.create_table(
        "consumer_receipts",
        sa.Column("consumer", sa.String(length=80), nullable=False),
        sa.Column("dedupe_key", sa.String(length=200), nullable=False),
        sa.Column("source_message_id", sa.UUID(), nullable=True),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("updated_by", sa.UUID(), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.UUID(), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_consumer_receipts_workspace_id_workspaces"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["created_by"],
            ["users.id"],
            name=op.f("fk_consumer_receipts_created_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"],
            ["users.id"],
            name=op.f("fk_consumer_receipts_updated_by_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by"],
            ["users.id"],
            name=op.f("fk_consumer_receipts_deleted_by_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_consumer_receipts")),
        sa.UniqueConstraint(
            "workspace_id",
            "consumer",
            "dedupe_key",
            name="uq_consumer_receipts_scope",
        ),
    )
    op.create_index(
        "ix_consumer_receipts_workspace_id",
        "consumer_receipts",
        ["workspace_id"],
        unique=False,
    )
    op.create_index(
        "ix_consumer_receipts_workspace_consumer",
        "consumer_receipts",
        ["workspace_id", "consumer"],
        unique=False,
    )

    _enable_rls("consumer_receipts")


def downgrade() -> None:
    _disable_rls("consumer_receipts")
    op.drop_index(
        "ix_consumer_receipts_workspace_consumer",
        table_name="consumer_receipts",
    )
    op.drop_index("ix_consumer_receipts_workspace_id", table_name="consumer_receipts")
    op.drop_table("consumer_receipts")

    op.drop_constraint(
        op.f("fk_audit_events_workspace_id_workspaces"),
        "audit_events",
        type_="foreignkey",
    )
    op.create_foreign_key(
        op.f("fk_audit_events_workspace_id_workspaces"),
        "audit_events",
        "workspaces",
        ["workspace_id"],
        ["id"],
        ondelete="CASCADE",
    )
    for column in ("created_by", "updated_by", "deleted_by"):
        op.create_foreign_key(
            op.f(f"fk_audit_events_{column}_users"),
            "audit_events",
            "users",
            [column],
            ["id"],
            ondelete="SET NULL",
        )
