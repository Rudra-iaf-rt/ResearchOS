"""Align document intelligence workspace indexes with model metadata."""
from alembic import op

revision = "d7b0a248fe13"
down_revision = "c91a8f24d730"
branch_labels = None
depends_on = None

TABLES = (
    "dataset_versions", "datasets", "document_analyses", "document_analysis_fields",
    "document_embeddings", "document_metadata", "document_pages", "document_passages",
    "document_processing_runs", "document_references", "processing_jobs",
)

def upgrade() -> None:
    for table in TABLES:
        op.create_index(f"ix_{table}_workspace_id", table, ["workspace_id"])

def downgrade() -> None:
    for table in reversed(TABLES):
        op.drop_index(f"ix_{table}_workspace_id", table_name=table)
