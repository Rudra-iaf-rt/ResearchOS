"""Idempotency-key ledger for retry-safe creates.

A POST that carries ``Idempotency-Key`` stores the keyed request hash and the
final response in the same transaction as the domain write. Replaying the same
key and body returns the stored response; reusing the key with a different body
is rejected. Rows expire after 24 hours; purge is a WP-6 retention job.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin


class IdempotencyKey(TenantMixin, Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id",
            "actor_id",
            "method",
            "path",
            "key",
            name="uq_idempotency_keys_scope",
        ),
    )

    key: Mapped[str] = mapped_column(String(200), nullable=False)
    actor_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    path: Mapped[str] = mapped_column(Text, nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    # 0 means the request is still in progress; a completed request stores its
    # final HTTP status here.
    status: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # A crashed or abandoned in-progress row can be reclaimed after this lease.
    in_progress_until: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    # The created record for a single-resource create, used to reject a replay
    # whose record has since been deleted. NULL for batches and legacy rows.
    result_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    response_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    response_body: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    response_headers: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, server_default=text("now()")
    )
