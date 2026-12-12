"""Shared ORM primitives.

Every workspace-owned table inherits :class:`TenantMixin`, which supplies the
identity, tenancy, audit, soft-delete, and optimistic-concurrency columns the
Phase 8 blueprint requires. Primary keys are UUIDv7 values issued by the
application, with a database fallback for raw inserts.
"""

from __future__ import annotations

import os
import time
import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def uuid7() -> uuid.UUID:
    """Return a time-ordered UUIDv7.

    Layout: 48-bit Unix milliseconds, 4-bit version, 12-bit random A,
    2-bit variant, 62-bit random B.
    """
    timestamp_ms = int(time.time() * 1000) & ((1 << 48) - 1)
    random_a = int.from_bytes(os.urandom(2), "big") & 0x0FFF
    random_b = int.from_bytes(os.urandom(8), "big") & ((1 << 62) - 1)
    most_significant = (timestamp_ms << 16) | (0x7 << 12) | random_a
    least_significant = (0b10 << 62) | random_b
    return uuid.UUID(int=(most_significant << 64) | least_significant)


class AuditMixin:
    """Identity, audit, soft-delete, and version columns."""

    id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        primary_key=True,
        default=uuid7,
        server_default=text("gen_random_uuid()"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
    )
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=text("now()"),
        onupdate=text("now()"),
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=1,
        server_default=text("1"),
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )


class TenantMixin(AuditMixin):
    """Adds the mandatory workspace boundary to a tenant-owned table."""

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


__all__ = ["AuditMixin", "Base", "TenantMixin", "uuid7"]
