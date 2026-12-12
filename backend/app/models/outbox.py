"""Transactional outbox for reliable side effects.

A producer inserts an ``OutboxMessage`` in the same transaction as the domain
change. A dispatcher claims pending rows, invokes a topic handler, and records
the result. The ``(workspace_id, dedupe_key)`` uniqueness constraint makes
enqueue idempotent; consumers must also dedupe by ``dedupe_key`` because
delivery is at-least-once if a worker dies after the handler commits.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin

OUTBOX_STATUSES = ("pending", "delivered", "dead")


class OutboxMessage(TenantMixin, Base):
    __tablename__ = "outbox_messages"
    __table_args__ = (
        UniqueConstraint("workspace_id", "dedupe_key", name="uq_outbox_messages_workspace_dedupe"),
        Index("ix_outbox_messages_pending", "status", "available_at"),
        Index("ix_outbox_messages_workspace_created", "workspace_id", "created_at"),
    )

    topic: Mapped[str] = mapped_column(String(80), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False)
    payload: Mapped[dict[str, object]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    aggregate_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    aggregate_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


__all__ = ["OUTBOX_STATUSES", "OutboxMessage"]
