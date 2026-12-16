"""Phase 9 WP-9.2 - WP-9.9 document intelligence persistence.

Every table inherits :class:`TenantMixin` so rows are workspace-scoped, carry
the standard audit/version/soft-delete columns, and receive forced row-level
security in the migration. Original document binaries stay in ``files`` and
object storage; these tables hold derived, versioned processing artefacts.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import (
    text as sql_text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin


class ProcessingJob(TenantMixin, Base):
    """Durable background job coordinating one processing attempt."""

    __tablename__ = "processing_jobs"
    __table_args__ = (
        Index("ix_processing_jobs_workspace_status", "workspace_id", "status", "available_at"),
        Index("ix_processing_jobs_workspace_document", "workspace_id", "document_id"),
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')",
            name="ck_processing_jobs_status",
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_type: Mapped[str] = mapped_column(String(30), nullable=False, server_default="full")
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="queued")
    stage: Mapped[str] = mapped_column(String(40), nullable=False, server_default="queued")
    progress: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="3")
    lease_owner: Mapped[str | None] = mapped_column(String(120), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_requested: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("false")
    )
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    result: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=sql_text("now()")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    requested_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class DocumentProcessingRun(TenantMixin, Base):
    """One repeatable processing version of a document."""

    __tablename__ = "document_processing_runs"
    __table_args__ = (
        UniqueConstraint(
            "document_id", "version_number", name="uq_document_processing_runs_version"
        ),
        Index(
            "ix_document_processing_runs_workspace_document",
            "workspace_id",
            "document_id",
            "is_current",
        ),
        CheckConstraint(
            "status IN ('uploaded', 'queued', 'extracting', 'metadata_extraction', "
            "'indexing', 'embedding', 'analysis', 'completed', "
            "'partially_completed', 'failed', 'cancelled')",
            name="ck_document_processing_runs_status",
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("processing_jobs.id", ondelete="SET NULL"),
        nullable=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    source_checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="queued")
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("false")
    )
    extraction_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="pending"
    )
    metadata_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="pending"
    )
    indexing_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="pending"
    )
    embedding_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="pending"
    )
    analysis_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="pending"
    )
    extraction_method: Mapped[str | None] = mapped_column(String(40), nullable=True)
    ocr_used: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("false")
    )
    ocr_provider: Mapped[str | None] = mapped_column(String(80), nullable=True)
    ocr_failures: Mapped[list[object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    page_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    stage_errors: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    timings: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentMetadata(TenantMixin, Base):
    """Resolved metadata plus layered extracted/enriched/manual provenance."""

    __tablename__ = "document_metadata"
    __table_args__ = (
        UniqueConstraint("workspace_id", "document_id", name="uq_document_metadata_document"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_processing_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    extracted_fields: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    enriched_fields: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    manual_fields: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    provenance: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    confidence: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    duplicate_candidates: Mapped[list[object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    title: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    authors: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=sql_text("'{}'::text[]")
    )
    abstract: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    venue: Mapped[str] = mapped_column(String(500), nullable=False, server_default="")
    publisher: Mapped[str] = mapped_column(String(500), nullable=False, server_default="")
    doi: Mapped[str | None] = mapped_column(String(300), nullable=True)
    isbn: Mapped[str | None] = mapped_column(String(40), nullable=True)
    keywords: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=sql_text("'{}'::text[]")
    )
    language: Mapped[str | None] = mapped_column(String(16), nullable=True)
    page_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    document_type: Mapped[str] = mapped_column(String(40), nullable=False, server_default="")
    references_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class DocumentReference(TenantMixin, Base):
    """One extracted reference/bibliographic entry."""

    __tablename__ = "document_references"
    __table_args__ = (
        Index("ix_document_references_workspace_document", "workspace_id", "document_id"),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_processing_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    raw_text: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    title: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    authors: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=sql_text("'{}'::text[]")
    )
    year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    venue: Mapped[str | None] = mapped_column(String(500), nullable=True)
    doi: Mapped[str | None] = mapped_column(String(300), nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    page_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provenance: Mapped[str] = mapped_column(String(40), nullable=False, server_default="")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)


class DocumentPage(TenantMixin, Base):
    """Extracted page text, geometry, layout blocks, and OCR outcome."""

    __tablename__ = "document_pages"
    __table_args__ = (
        UniqueConstraint("run_id", "page_number", name="uq_document_pages_run_page"),
        Index(
            "ix_document_pages_workspace_document",
            "workspace_id",
            "document_id",
            "page_number",
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    native_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    ocr_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    width: Mapped[float | None] = mapped_column(Float, nullable=True)
    height: Mapped[float | None] = mapped_column(Float, nullable=True)
    blocks: Mapped[list[object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    headings: Mapped[list[object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    paragraphs: Mapped[list[object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    reading_order: Mapped[list[object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    is_scanned: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("false")
    )
    ocr_used: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("false")
    )
    ocr_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    ocr_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    extraction_method: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default="text"
    )
    char_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class DocumentPassage(TenantMixin, Base):
    """Indexed passage/page unit used for full-text and semantic retrieval."""

    __tablename__ = "document_passages"
    __table_args__ = (
        Index(
            "ix_document_passages_fts",
            sql_text("to_tsvector('simple'::regconfig, text)"),
            postgresql_using="gin",
            postgresql_where=sql_text("deleted_at IS NULL"),
        ),
        UniqueConstraint(
            "run_id",
            "page_number",
            "order_index",
            name="uq_document_passages_run_page_order",
        ),
        Index(
            "ix_document_passages_workspace_document",
            "workspace_id",
            "document_id",
            "run_id",
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    page_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_pages.id", ondelete="CASCADE"),
        nullable=True,
    )
    page_number: Mapped[int] = mapped_column(Integer, nullable=False)
    section: Mapped[str] = mapped_column(String(500), nullable=False, server_default="")
    order_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    text: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    start_offset: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    end_offset: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    extraction_method: Mapped[str] = mapped_column(
        String(40), nullable=False, server_default="text"
    )
    provenance: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")


class DocumentEmbedding(TenantMixin, Base):
    """Persisted vector for one passage under a specific provider/model."""

    __tablename__ = "document_embeddings"
    __table_args__ = (
        UniqueConstraint(
            "passage_id",
            "provider",
            "model",
            name="uq_document_embeddings_passage_provider_model",
        ),
        Index(
            "ix_document_embeddings_workspace_document",
            "workspace_id",
            "document_id",
            "run_id",
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_processing_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    passage_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_passages.id", ondelete="CASCADE"),
        nullable=False,
    )
    provider: Mapped[str] = mapped_column(String(80), nullable=False)
    model: Mapped[str] = mapped_column(String(160), nullable=False)
    dimensions: Mapped[int] = mapped_column(Integer, nullable=False)
    vector: Mapped[list[object]] = mapped_column(JSONB, nullable=False)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")


class DocumentAnalysis(TenantMixin, Base):
    """Versioned structured analysis of a document."""

    __tablename__ = "document_analyses"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "document_id",
            "version_number",
            name="uq_document_analyses_document_version",
        ),
        Index(
            "ix_document_analyses_workspace_document",
            "workspace_id",
            "document_id",
            "is_current",
        ),
    )

    document_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="CASCADE"),
        nullable=False,
    )
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_processing_runs.id", ondelete="SET NULL"),
        nullable=True,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    provider: Mapped[str] = mapped_column(String(80), nullable=False, server_default="none")
    model: Mapped[str] = mapped_column(String(160), nullable=False, server_default="")
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="pending")
    is_current: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=sql_text("false")
    )
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DocumentAnalysisField(TenantMixin, Base):
    """One analysis field with source, method, confidence, and verification."""

    __tablename__ = "document_analysis_fields"
    __table_args__ = (
        UniqueConstraint("analysis_id", "field_name", name="uq_document_analysis_fields_field"),
        Index("ix_document_analysis_fields_analysis", "analysis_id"),
    )

    analysis_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_analyses.id", ondelete="CASCADE"),
        nullable=False,
    )
    field_name: Mapped[str] = mapped_column(String(60), nullable=False)
    machine_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    value: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_page: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source_passage_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("document_passages.id", ondelete="SET NULL"),
        nullable=True,
    )
    source_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    method: Mapped[str] = mapped_column(String(32), nullable=False, server_default="unavailable")
    confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="suggested")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)


class Dataset(TenantMixin, Base):
    """Researcher dataset metadata; binaries live in ``files``/object storage."""

    __tablename__ = "datasets"

    name: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    format: Mapped[str] = mapped_column(String(20), nullable=False, server_default="")
    source: Mapped[str] = mapped_column(String(200), nullable=False, server_default="")
    current_version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    experiment_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("experiments.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )


class DatasetVersion(TenantMixin, Base):
    """Immutable uploaded dataset version linked 1:1 to a stored file row."""

    __tablename__ = "dataset_versions"
    __table_args__ = (
        UniqueConstraint("dataset_id", "version_number", name="uq_dataset_versions_version"),
        UniqueConstraint("file_id", name="uq_dataset_versions_file_id"),
        Index("ix_dataset_versions_workspace_dataset", "workspace_id", "dataset_id"),
    )

    dataset_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("datasets.id", ondelete="CASCADE"),
        nullable=False,
    )
    version_number: Mapped[int] = mapped_column(Integer, nullable=False)
    file_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("files.id", ondelete="RESTRICT"),
        nullable=False,
    )
    format: Mapped[str] = mapped_column(String(20), nullable=False, server_default="")
    original_filename: Mapped[str] = mapped_column(String(500), nullable=False, server_default="")
    source: Mapped[str] = mapped_column(String(200), nullable=False, server_default="")
    size: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False, server_default="")
    schema_overview: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    stats: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    preview: Mapped[list[object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'[]'::jsonb")
    )
    validation: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=sql_text("'{}'::jsonb")
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False, server_default="")


__all__ = [
    "Dataset",
    "DatasetVersion",
    "DocumentAnalysis",
    "DocumentAnalysisField",
    "DocumentEmbedding",
    "DocumentMetadata",
    "DocumentPage",
    "DocumentPassage",
    "DocumentProcessingRun",
    "DocumentReference",
    "ProcessingJob",
]
