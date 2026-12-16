"""Notebooks, papers, files, folders, and citation edges."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin


class Notebook(TenantMixin, Base):
    __tablename__ = "notebooks"

    title: Mapped[str] = mapped_column(String(300), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    author_person: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)


class NotebookEntry(TenantMixin, Base):
    __tablename__ = "notebook_entries"

    notebook_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("notebooks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content_html: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    position: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    author_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    author_person: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    entry_created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    entry_updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=text("now()"),
    )


class Paper(TenantMixin, Base):
    __tablename__ = "papers"

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    authors: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    journal: Mapped[str] = mapped_column(String(300), nullable=False, server_default="")
    doi: Mapped[str] = mapped_column(String(300), nullable=False, server_default="")
    abstract: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    tags: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    read_status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="unread")
    favorite: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    citations: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    added_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    url: Mapped[str | None] = mapped_column(Text, nullable=True)
    citation: Mapped[str | None] = mapped_column(Text, nullable=True)
    external_id: Mapped[str | None] = mapped_column(String(300), nullable=True)
    provenance: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)


class Folder(TenantMixin, Base):
    __tablename__ = "folders"

    name: Mapped[str] = mapped_column(String(300), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
    )


class ResearchFile(TenantMixin, Base):
    __tablename__ = "files"
    __table_args__ = (
        UniqueConstraint("storage_id", name="uq_files_storage_id"),
        Index("ix_files_workspace_checksum", "workspace_id", "checksum_sha256"),
        CheckConstraint(
            "upload_status IN ('completed', 'metadata_only')",
            name="upload_status",
        ),
    )

    name: Mapped[str] = mapped_column(String(500), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    folder_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("folders.id", ondelete="SET NULL"),
        nullable=True,
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="SET NULL"),
        nullable=True,
    )
    uploaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    uploaded_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    uploaded_by_person: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    starred: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    provenance: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)

    # WP-9.1 document binary metadata. The storage key is internal and is never
    # returned by an API response. Legacy metadata-only rows keep NULLs and are
    # explicitly marked so a client can never mistake them for stored binaries.
    storage_id: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True
    )
    storage_key: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    storage_provider: Mapped[str | None] = mapped_column(String(30), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    upload_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="metadata_only"
    )

    @property
    def has_content(self) -> bool:
        """Whether durable binary content exists for this record."""
        return self.upload_status == "completed" and bool(self.storage_key)


class Citation(TenantMixin, Base):
    __tablename__ = "citations"
    __table_args__ = (UniqueConstraint("from_paper_id", "to_paper_id", name="uq_citations_edge"),)

    from_paper_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("papers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    to_paper_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("papers.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
