"""Append-only audit event ledger.

Audit events are written in the same transaction as the domain change. They
store hashes of the before/after snapshots rather than full values, so no
secret or large content body is duplicated in the compliance trail. The
migration installs a trigger that rejects UPDATE and DELETE at the database
level.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.common import TenantMixin

SOURCE_VALUES = ("api", "import", "restore", "system")


class AuditEvent(TenantMixin, Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_workspace_occurred", "workspace_id", "occurred_at"),
        Index(
            "ix_audit_events_workspace_sync",
            "workspace_id",
            "sync_transaction_id",
            "id",
            postgresql_where=text("sync_transaction_id IS NOT NULL"),
        ),
        Index("ix_audit_events_target", "target_type", "target_id", "occurred_at"),
        Index("ix_audit_events_actor", "actor_id", "occurred_at"),
    )

    # System jobs use a reserved UUID for the actor. No foreign key is declared
    # because the audit trail must survive actor deletion.
    actor_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    actor_role: Mapped[str] = mapped_column(String(40), nullable=False)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[str] = mapped_column(String(80), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(PGUUID(as_uuid=True), nullable=False)
    project_id: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    sync_transaction_id: Mapped[int | None] = mapped_column(
        BigInteger, server_default=text("((pg_current_xact_id()::text)::bigint)")
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    request_id: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    source: Mapped[str] = mapped_column(String(20), nullable=False, server_default="api")
    before_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    after_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    changed_fields: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    metadata_json: Mapped[dict[str, object]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    person_snapshot: Mapped[dict[str, object] | None] = mapped_column(JSONB, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # E-10: the append-only trigger rejects every UPDATE, including the
    # ``SET NULL`` a cascading user delete would issue. The ledger therefore
    # keeps plain actor UUIDs (identity is preserved in ``person_snapshot``)
    # instead of foreign keys to ``users``.
    created_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    deleted_by: Mapped[uuid.UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)

    # A workspace cascade would also have to UPDATE/DELETE the ledger and hit
    # the same trigger. RESTRICT makes the conflict explicit: workspaces are
    # soft-deleted, and a hard purge is a privileged archival action rather
    # than an application delete that silently drops the compliance trail.
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )


__all__ = ["AuditEvent"]
