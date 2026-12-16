"""Persist native PDF text separately from OCR output."""

from alembic import op
import sqlalchemy as sa

revision = "c91a8f24d730"
down_revision = "a9c4e7f2b815"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("document_pages", sa.Column("native_text", sa.Text(), nullable=True))
    op.add_column("document_pages", sa.Column("ocr_text", sa.Text(), nullable=True))
    op.execute(
        "CREATE INDEX ix_document_passages_fts ON document_passages "
        "USING gin (to_tsvector('simple'::regconfig, text)) "
        "WHERE deleted_at IS NULL"
    )


def downgrade() -> None:
    op.drop_index("ix_document_passages_fts", table_name="document_passages")
    op.drop_column("document_pages", "ocr_text")
    op.drop_column("document_pages", "native_text")
