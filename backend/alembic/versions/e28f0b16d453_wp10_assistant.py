"""Add private workspace conversations, source references and saved answers."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY, UUID

revision = "e28f0b16d453"
down_revision = "d7b0a248fe13"
branch_labels = None
depends_on = None

TABLES = ("research_conversations", "research_messages", "research_citations", "saved_research_answers")


def tenant():
    return (
        sa.Column("id", UUID(), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("workspace_id", UUID(), sa.ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        *(sa.Column(name, UUID(), sa.ForeignKey("users.id", ondelete="SET NULL"))
          for name in ("created_by", "updated_by", "deleted_by")),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
    )


def scoped(column, parent):
    return sa.ForeignKeyConstraint(["workspace_id", column], [f"{parent}.workspace_id", f"{parent}.id"], ondelete="CASCADE")


def upgrade():
    op.create_table(
        TABLES[0], *tenant(),
        sa.Column("owner_id", UUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False), sa.Column("scope", sa.String(20), nullable=False),
        sa.Column("documents", ARRAY(UUID()), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.UniqueConstraint("workspace_id", "id"),
    )
    op.create_table(
        TABLES[1], *tenant(),
        sa.Column("conversation_id", UUID(), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("provider", sa.String(80)),
        sa.UniqueConstraint("workspace_id", "id"), scoped("conversation_id", TABLES[0]),
    )
    op.create_index("ix_research_messages_conversation", TABLES[1], ["conversation_id", "created_at", "id"])
    op.create_table(
        TABLES[2], *tenant(),
        sa.Column("answer_id", UUID(), nullable=False),
        sa.Column("passage_id", UUID(), sa.ForeignKey("document_passages.id", ondelete="CASCADE"), nullable=False),
        sa.Column("quotation", sa.Text(), nullable=False),
        sa.UniqueConstraint("answer_id", "passage_id"), scoped("answer_id", TABLES[1]),
    )
    op.create_table(
        TABLES[3], *tenant(),
        sa.Column("answer_id", UUID(), nullable=False),
        sa.Column("owner_id", UUID(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("notes", sa.Text(), nullable=False),
        sa.Column("tags", ARRAY(sa.String(80)), nullable=False),
        sa.UniqueConstraint("owner_id", "answer_id"), scoped("answer_id", TABLES[1]),
    )
    for table in TABLES:
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY tenant_isolation ON {table} "
            "USING (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid) "
            "WITH CHECK (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)"
        )


def downgrade():
    for table in reversed(TABLES):
        op.drop_table(table)
