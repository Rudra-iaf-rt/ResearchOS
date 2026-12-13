"""Consumer receipts for duplicate-safe outbox handlers (WP-6 / E-7, E-8).

Outbox delivery is at-least-once. A worker can die after a handler's side
effect commits but before the message row is marked delivered, which replays
the message. :func:`app.jobs.consumers.process_once` writes a receipt in the
same transaction as the side effect, keyed by ``(workspace, consumer,
dedupe_key)``, so a replay is a no-op.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin


class ConsumerReceipt(TenantMixin, Base):
    """One processed event per consumer and dedupe key."""

    __tablename__ = "consumer_receipts"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "consumer",
            "dedupe_key",
            name="uq_consumer_receipts_scope",
        ),
        Index(
            "ix_consumer_receipts_workspace_consumer",
            "workspace_id",
            "consumer",
        ),
    )

    consumer: Mapped[str] = mapped_column(String(80), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=False)
    # The outbox row that first produced this receipt, for diagnosis only. No
    # foreign key: the outbox row is purged after its retention period while
    # the receipt keeps guarding the dedupe window.
    source_message_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )


__all__ = ["ConsumerReceipt"]
