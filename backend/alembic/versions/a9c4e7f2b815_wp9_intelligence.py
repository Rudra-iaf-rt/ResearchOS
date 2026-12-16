"""Phase 9 WP-9.2 through WP-9.9 document intelligence tables.

Revision ID: a9c4e7f2b815
Revises: f8a2d6c4b731
Create Date: 2026-12-16

Adds durable processing jobs/runs, page/passage indexes, layered metadata,
references, embeddings, versioned analyses, and datasets. Every table inherits
workspace_id plus the standard audit/version/soft-delete columns and gets
enabled + forced row-level security using the same ``app.workspace_id`` setting
as the Phase 8 tenant tables. No existing row or binary is modified.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "a9c4e7f2b815"
down_revision: str | None = "f8a2d6c4b731"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

WORKSPACE_SETTING = "NULLIF(current_setting('app.workspace_id', true), '')::uuid"
NEW_TENANT_TABLES = (
    "processing_jobs",
    "document_processing_runs",
    "document_metadata",
    "document_references",
    "document_pages",
    "document_passages",
    "document_embeddings",
    "document_analyses",
    "document_analysis_fields",
    "datasets",
    "dataset_versions",
)

JSONB = postgresql.JSONB
UUID = postgresql.UUID


def _audit_columns() -> list[sa.Column[sa.types.TypeEngine[object]]]:
    return [
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column("workspace_id", sa.UUID(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_by", sa.UUID(), nullable=True),
        sa.Column("version", sa.Integer(), server_default=sa.text("1"), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_by", sa.UUID(), nullable=True),
    ]


def _audit_constraints(table: str) -> list[sa.Constraint]:
    return [
        sa.PrimaryKeyConstraint("id", name=f"pk_{table}"),
        sa.ForeignKeyConstraint(
            ["workspace_id"], ["workspaces.id"], name=f"fk_{table}_workspace_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=f"fk_{table}_created_by", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["updated_by"], ["users.id"], name=f"fk_{table}_updated_by", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["deleted_by"], ["users.id"], name=f"fk_{table}_deleted_by", ondelete="SET NULL"
        ),
    ]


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
    op.create_table(
        "processing_jobs",
        *_audit_columns(),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("job_type", sa.String(length=30), server_default="full", nullable=False),
        sa.Column("status", sa.String(length=20), server_default="queued", nullable=False),
        sa.Column("stage", sa.String(length=40), server_default="queued", nullable=False),
        sa.Column("progress", sa.Integer(), server_default="0", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="3", nullable=False),
        sa.Column("lease_owner", sa.String(length=120), nullable=True),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("heartbeat_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_requested", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("details", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("result", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
        sa.Column("requested_by", sa.UUID(), nullable=True),
        *_audit_constraints("processing_jobs"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["files.id"], name="fk_processing_jobs_document_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"], ["users.id"], name="fk_processing_jobs_requested_by", ondelete="SET NULL"
        ),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_processing_jobs_status",
        ),
    )
    op.create_index(
        "ix_processing_jobs_workspace_status",
        "processing_jobs",
        ["workspace_id", "status", "available_at"],
    )
    op.create_index(
        "ix_processing_jobs_workspace_document",
        "processing_jobs",
        ["workspace_id", "document_id"],
    )

    op.create_table(
        "document_processing_runs",
        *_audit_columns(),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("job_id", sa.UUID(), nullable=True),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("source_checksum", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), server_default="queued", nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("extraction_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("metadata_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("indexing_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("embedding_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("analysis_status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("extraction_method", sa.String(length=40), nullable=True),
        sa.Column("ocr_used", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("ocr_provider", sa.String(length=80), nullable=True),
        sa.Column("ocr_failures", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("page_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("stage_errors", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("timings", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        *_audit_constraints("document_processing_runs"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["files.id"], name="fk_document_processing_runs_document_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["job_id"], ["processing_jobs.id"], name="fk_document_processing_runs_job_id", ondelete="SET NULL"
        ),
        sa.UniqueConstraint(
            "document_id", "version_number", name="uq_document_processing_runs_version"
        ),
        sa.CheckConstraint(
            "status IN ('uploaded', 'queued', 'extracting', 'metadata_extraction', "
            "'indexing', 'embedding', 'analysis', 'completed', "
            "'partially_completed', 'failed', 'cancelled')",
            name="ck_document_processing_runs_status",
        ),
    )
    op.create_index(
        "ix_document_processing_runs_workspace_document",
        "document_processing_runs",
        ["workspace_id", "document_id", "is_current"],
    )

    op.create_table(
        "document_metadata",
        *_audit_columns(),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("extracted_fields", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("enriched_fields", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("manual_fields", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("provenance", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("confidence", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("duplicate_candidates", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("title", sa.String(length=1000), nullable=True),
        sa.Column("authors", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
        sa.Column("abstract", sa.Text(), server_default="", nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("venue", sa.String(length=500), server_default="", nullable=False),
        sa.Column("publisher", sa.String(length=500), server_default="", nullable=False),
        sa.Column("doi", sa.String(length=300), nullable=True),
        sa.Column("isbn", sa.String(length=40), nullable=True),
        sa.Column("keywords", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
        sa.Column("language", sa.String(length=16), nullable=True),
        sa.Column("page_count", sa.Integer(), nullable=True),
        sa.Column("document_type", sa.String(length=40), server_default="", nullable=False),
        sa.Column("references_count", sa.Integer(), server_default="0", nullable=False),
        *_audit_constraints("document_metadata"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["files.id"], name="fk_document_metadata_document_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["document_processing_runs.id"], name="fk_document_metadata_run_id", ondelete="SET NULL"
        ),
        sa.UniqueConstraint("workspace_id", "document_id", name="uq_document_metadata_document"),
    )

    op.create_table(
        "document_references",
        *_audit_columns(),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("raw_text", sa.Text(), server_default="", nullable=False),
        sa.Column("title", sa.String(length=1000), nullable=True),
        sa.Column("authors", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("venue", sa.String(length=500), nullable=True),
        sa.Column("doi", sa.String(length=300), nullable=True),
        sa.Column("url", sa.Text(), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=True),
        sa.Column("order_index", sa.Integer(), nullable=False),
        sa.Column("provenance", sa.String(length=40), server_default="", nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        *_audit_constraints("document_references"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["files.id"], name="fk_document_references_document_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["document_processing_runs.id"], name="fk_document_references_run_id", ondelete="SET NULL"
        ),
    )
    op.create_index(
        "ix_document_references_workspace_document",
        "document_references",
        ["workspace_id", "document_id"],
    )

    op.create_table(
        "document_pages",
        *_audit_columns(),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column("width", sa.Float(), nullable=True),
        sa.Column("height", sa.Float(), nullable=True),
        sa.Column("blocks", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("headings", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("paragraphs", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("reading_order", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("is_scanned", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("ocr_used", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("ocr_confidence", sa.Float(), nullable=True),
        sa.Column("ocr_error", sa.Text(), nullable=True),
        sa.Column("extraction_method", sa.String(length=40), server_default="text", nullable=False),
        sa.Column("char_count", sa.Integer(), server_default="0", nullable=False),
        *_audit_constraints("document_pages"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["files.id"], name="fk_document_pages_document_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["document_processing_runs.id"], name="fk_document_pages_run_id", ondelete="CASCADE"
        ),
        sa.UniqueConstraint("run_id", "page_number", name="uq_document_pages_run_page"),
    )
    op.create_index(
        "ix_document_pages_workspace_document",
        "document_pages",
        ["workspace_id", "document_id", "page_number"],
    )

    op.create_table(
        "document_passages",
        *_audit_columns(),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("page_id", sa.UUID(), nullable=True),
        sa.Column("page_number", sa.Integer(), nullable=False),
        sa.Column("section", sa.String(length=500), server_default="", nullable=False),
        sa.Column("order_index", sa.Integer(), nullable=False),
        sa.Column("text", sa.Text(), server_default="", nullable=False),
        sa.Column("start_offset", sa.Integer(), server_default="0", nullable=False),
        sa.Column("end_offset", sa.Integer(), server_default="0", nullable=False),
        sa.Column("extraction_method", sa.String(length=40), server_default="text", nullable=False),
        sa.Column("provenance", sa.String(length=120), server_default="", nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), server_default="", nullable=False),
        *_audit_constraints("document_passages"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["files.id"], name="fk_document_passages_document_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["document_processing_runs.id"], name="fk_document_passages_run_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["page_id"], ["document_pages.id"], name="fk_document_passages_page_id", ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "run_id", "page_number", "order_index", name="uq_document_passages_run_page_order"
        ),
    )
    op.create_index(
        "ix_document_passages_workspace_document",
        "document_passages",
        ["workspace_id", "document_id", "run_id"],
    )

    op.create_table(
        "document_embeddings",
        *_audit_columns(),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=False),
        sa.Column("passage_id", sa.UUID(), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=False),
        sa.Column("model", sa.String(length=160), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("vector", JSONB(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), server_default="", nullable=False),
        *_audit_constraints("document_embeddings"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["files.id"], name="fk_document_embeddings_document_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["document_processing_runs.id"], name="fk_document_embeddings_run_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["passage_id"], ["document_passages.id"], name="fk_document_embeddings_passage_id", ondelete="CASCADE"
        ),
        sa.UniqueConstraint(
            "passage_id",
            "provider",
            "model",
            name="uq_document_embeddings_passage_provider_model",
        ),
    )
    op.create_index(
        "ix_document_embeddings_workspace_document",
        "document_embeddings",
        ["workspace_id", "document_id", "run_id"],
    )

    op.create_table(
        "document_analyses",
        *_audit_columns(),
        sa.Column("document_id", sa.UUID(), nullable=False),
        sa.Column("run_id", sa.UUID(), nullable=True),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=80), server_default="none", nullable=False),
        sa.Column("model", sa.String(length=160), server_default="", nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("is_current", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("error_code", sa.String(length=80), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        *_audit_constraints("document_analyses"),
        sa.ForeignKeyConstraint(
            ["document_id"], ["files.id"], name="fk_document_analyses_document_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["run_id"], ["document_processing_runs.id"], name="fk_document_analyses_run_id", ondelete="SET NULL"
        ),
        sa.UniqueConstraint(
            "workspace_id", "document_id", "version_number", name="uq_document_analyses_document_version"
        ),
    )
    op.create_index(
        "ix_document_analyses_workspace_document",
        "document_analyses",
        ["workspace_id", "document_id", "is_current"],
    )

    op.create_table(
        "document_analysis_fields",
        *_audit_columns(),
        sa.Column("analysis_id", sa.UUID(), nullable=False),
        sa.Column("field_name", sa.String(length=60), nullable=False),
        sa.Column("machine_value", sa.Text(), nullable=True),
        sa.Column("value", sa.Text(), nullable=True),
        sa.Column("source_page", sa.Integer(), nullable=True),
        sa.Column("source_passage_id", sa.UUID(), nullable=True),
        sa.Column("source_text", sa.Text(), nullable=True),
        sa.Column("method", sa.String(length=32), server_default="unavailable", nullable=False),
        sa.Column("confidence", sa.Float(), nullable=True),
        sa.Column("status", sa.String(length=24), server_default="suggested", nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        *_audit_constraints("document_analysis_fields"),
        sa.ForeignKeyConstraint(
            ["analysis_id"], ["document_analyses.id"], name="fk_document_analysis_fields_analysis_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["source_passage_id"], ["document_passages.id"],
            name="fk_document_analysis_fields_source_passage_id", ondelete="SET NULL"
        ),
        sa.UniqueConstraint(
            "analysis_id", "field_name", name="uq_document_analysis_fields_field"
        ),
    )
    op.create_index(
        "ix_document_analysis_fields_analysis", "document_analysis_fields", ["analysis_id"]
    )

    op.create_table(
        "datasets",
        *_audit_columns(),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("description", sa.Text(), server_default="", nullable=False),
        sa.Column("format", sa.String(length=20), server_default="", nullable=False),
        sa.Column("source", sa.String(length=200), server_default="", nullable=False),
        sa.Column("current_version", sa.Integer(), server_default="0", nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column("experiment_id", sa.UUID(), nullable=True),
        *_audit_constraints("datasets"),
        sa.ForeignKeyConstraint(
            ["project_id"], ["projects.id"], name="fk_datasets_project_id", ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["experiment_id"], ["experiments.id"], name="fk_datasets_experiment_id", ondelete="SET NULL"
        ),
    )
    op.create_index("ix_datasets_project_id", "datasets", ["project_id"])
    op.create_index("ix_datasets_experiment_id", "datasets", ["experiment_id"])

    op.create_table(
        "dataset_versions",
        *_audit_columns(),
        sa.Column("dataset_id", sa.UUID(), nullable=False),
        sa.Column("version_number", sa.Integer(), nullable=False),
        sa.Column("file_id", sa.UUID(), nullable=False),
        sa.Column("format", sa.String(length=20), server_default="", nullable=False),
        sa.Column("original_filename", sa.String(length=500), server_default="", nullable=False),
        sa.Column("source", sa.String(length=200), server_default="", nullable=False),
        sa.Column("size", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("checksum_sha256", sa.String(length=64), server_default="", nullable=False),
        sa.Column("schema_overview", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("stats", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("preview", JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column("validation", JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False),
        sa.Column("notes", sa.Text(), server_default="", nullable=False),
        *_audit_constraints("dataset_versions"),
        sa.ForeignKeyConstraint(
            ["dataset_id"], ["datasets.id"], name="fk_dataset_versions_dataset_id", ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["file_id"], ["files.id"], name="fk_dataset_versions_file_id", ondelete="RESTRICT"
        ),
        sa.UniqueConstraint("dataset_id", "version_number", name="uq_dataset_versions_version"),
        sa.UniqueConstraint("file_id", name="uq_dataset_versions_file_id"),
    )
    op.create_index(
        "ix_dataset_versions_workspace_dataset",
        "dataset_versions",
        ["workspace_id", "dataset_id"],
    )

    for table in NEW_TENANT_TABLES:
        _enable_rls(table)


def downgrade() -> None:
    for table in reversed(NEW_TENANT_TABLES):
        _disable_rls(table)
    op.drop_table("dataset_versions")
    op.drop_table("datasets")
    op.drop_table("document_analysis_fields")
    op.drop_table("document_analyses")
    op.drop_table("document_embeddings")
    op.drop_table("document_passages")
    op.drop_table("document_pages")
    op.drop_table("document_references")
    op.drop_table("document_metadata")
    op.drop_table("document_processing_runs")
    op.drop_table("processing_jobs")
