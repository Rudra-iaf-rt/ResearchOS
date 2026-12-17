"""Add assistant generation metadata, saved-answer topic linkage and archive flag."""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "f4a1c9e2b7d3"
down_revision = "e28f0b16d453"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("research_messages", sa.Column("response_mode", sa.String(20), nullable=True))
    op.add_column("research_messages", sa.Column("request_id", sa.Uuid(), nullable=True))
    op.add_column(
        "research_messages",
        sa.Column("details", JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.create_index("ix_research_messages_request_id", "research_messages", ["request_id"])
    op.add_column("saved_research_answers", sa.Column("project_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        "fk_saved_research_answers_project_id",
        "saved_research_answers",
        "projects",
        ["project_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_saved_research_answers_project_id", "saved_research_answers", ["project_id"]
    )
    op.add_column(
        "saved_research_answers",
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade():
    op.drop_column("saved_research_answers", "archived")
    op.drop_index("ix_saved_research_answers_project_id", table_name="saved_research_answers")
    op.drop_constraint(
        "fk_saved_research_answers_project_id", "saved_research_answers", type_="foreignkey"
    )
    op.drop_column("saved_research_answers", "project_id")
    op.drop_index("ix_research_messages_request_id", table_name="research_messages")
    op.drop_column("research_messages", "details")
    op.drop_column("research_messages", "request_id")
    op.drop_column("research_messages", "response_mode")
