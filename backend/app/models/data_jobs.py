"""Import, export, and backup job metadata."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin


class ImportJob(TenantMixin, Base):
    __tablename__ = "import_jobs"

    source: Mapped[str] = mapped_column(String(40), nullable=False)
    file_name: Mapped[str] = mapped_column(String(500), nullable=False, server_default="")
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
    )
    status: Mapped[str] = mapped_column(String(30), nullable=False, server_default="ready")
    mapping: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    records: Mapped[list[dict[str, object]]] = mapped_column(
        JSONB, nullable=False, server_default=text("'[]'::jsonb")
    )
    summary: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    overwrite_duplicates: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default=text("false")
    )


class ExportJob(TenantMixin, Base):
    __tablename__ = "export_jobs"

    scope: Mapped[str] = mapped_column(String(40), nullable=False)
    format: Mapped[str] = mapped_column(String(20), nullable=False)
    file_name: Mapped[str] = mapped_column(String(500), nullable=False)
    included_collections: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    record_counts: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    checksum: Mapped[str] = mapped_column(String(128), nullable=False, server_default="")
    simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))


class BackupManifest(TenantMixin, Base):
    __tablename__ = "backup_manifests"

    export_job_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("export_jobs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    schema_version: Mapped[int] = mapped_column(Integer, nullable=False)
    app_version: Mapped[str] = mapped_column(String(40), nullable=False)
    checksum: Mapped[str] = mapped_column(String(128), nullable=False)
    checksum_algorithm: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="SHA-256"
    )
    file_name: Mapped[str] = mapped_column(String(500), nullable=False)
    included_collections: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    record_counts: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    scope: Mapped[str | None] = mapped_column(String(40), nullable=True)
    complete: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    format: Mapped[str | None] = mapped_column(String(20), nullable=True)
    workspace: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    excluded_collections: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    excluded_fields: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    collection_checksums: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    # WP-8 stores the exact payload that produced the checksum so a backup can
    # be validated and restored by id without an object store. Legacy rows and
    # non-JSON exports leave these null.
    payload: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    signature: Mapped[str | None] = mapped_column(String(128), nullable=True)
