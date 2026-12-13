"""Add a transaction ID for incremental sync without modifying audit history."""

import sqlalchemy as sa
from alembic import op

revision = "e6f2c8a4d901"
down_revision = "d4e6a9c1f205"
branch_labels = None
depends_on = None

TRANSACTION_ID = sa.text("((pg_current_xact_id()::text)::bigint)")


def upgrade() -> None:
    # Existing events remain intact and are represented by the initial snapshot.
    op.add_column("audit_events", sa.Column("sync_transaction_id", sa.BigInteger()))
    op.alter_column("audit_events", "sync_transaction_id", server_default=TRANSACTION_ID)
    op.create_index(
        "ix_audit_events_workspace_sync",
        "audit_events",
        ["workspace_id", "sync_transaction_id", "id"],
        postgresql_where=sa.text("sync_transaction_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_audit_events_workspace_sync", table_name="audit_events")
    op.drop_column("audit_events", "sync_transaction_id")
