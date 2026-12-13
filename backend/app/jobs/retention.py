"""Durable, workspace-scoped retention and purge jobs.

The periods match ``AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md``: trash 30 days,
notifications 90 days, exports/backups 90 days, and webhook deliveries 30 days.
Expired idempotency keys (24 hours) and delivered/dead outbox rows are also
purged. Every destructive purge writes a ``retention.purge`` audit event in the
same transaction as the delete.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.audit.events import record_system_change
from app.models.activity import Notification
from app.models.data_jobs import BackupManifest, ExportJob
from app.models.idempotency import IdempotencyKey
from app.models.identity import Workspace
from app.models.integrations import WebhookDelivery
from app.models.jobs import ConsumerReceipt
from app.models.outbox import OutboxMessage
from app.models.trash import TrashItem

TRASH_RETENTION = timedelta(days=30)
NOTIFICATION_RETENTION = timedelta(days=90)
EXPORT_RETENTION = timedelta(days=90)
WEBHOOK_DELIVERY_RETENTION = timedelta(days=30)
IDEMPOTENCY_RETENTION = timedelta(hours=24)
OUTBOX_RETENTION = timedelta(days=30)
# Receipts only need to outlive the outbox replay window; matching the outbox
# period keeps a replayed message that survives the retention run safe.
CONSUMER_RECEIPT_RETENTION = OUTBOX_RETENTION

WORKSPACE_SETTING = "app.workspace_id"


@dataclass(frozen=True, slots=True)
class PurgePolicy:
    """One table's eligibility rule and retention period."""

    name: str
    model: Any
    timestamp: Any
    retention: timedelta
    predicate: Callable[[], Any] | None = None


POLICIES: tuple[PurgePolicy, ...] = (
    # Backups reference exports, so remove expired backups first.
    PurgePolicy("backup_manifests", BackupManifest, BackupManifest.created_at, EXPORT_RETENTION),
    PurgePolicy("export_jobs", ExportJob, ExportJob.created_at, EXPORT_RETENTION),
    PurgePolicy(
        "webhook_deliveries",
        WebhookDelivery,
        WebhookDelivery.requested_at,
        WEBHOOK_DELIVERY_RETENTION,
    ),
    PurgePolicy("notifications", Notification, Notification.created_at, NOTIFICATION_RETENTION),
    PurgePolicy("trash_items", TrashItem, TrashItem.expires_at, timedelta(0)),
    PurgePolicy("idempotency_keys", IdempotencyKey, IdempotencyKey.expires_at, timedelta(0)),
    PurgePolicy(
        "outbox_messages",
        OutboxMessage,
        OutboxMessage.updated_at,
        OUTBOX_RETENTION,
        lambda: OutboxMessage.status.in_(("delivered", "dead")),
    ),
    PurgePolicy(
        "consumer_receipts",
        ConsumerReceipt,
        ConsumerReceipt.processed_at,
        CONSUMER_RECEIPT_RETENTION,
    ),
)

RETENTION_PERIODS: dict[str, timedelta] = {
    "trash_items": TRASH_RETENTION,
    "notifications": NOTIFICATION_RETENTION,
    "export_jobs": EXPORT_RETENTION,
    "backup_manifests": EXPORT_RETENTION,
    "webhook_deliveries": WEBHOOK_DELIVERY_RETENTION,
    "idempotency_keys": IDEMPOTENCY_RETENTION,
    "outbox_messages": OUTBOX_RETENTION,
    "consumer_receipts": CONSUMER_RECEIPT_RETENTION,
}


@dataclass(frozen=True, slots=True)
class PurgeResult:
    category: str
    deleted: int
    audit_event_id: uuid.UUID | None = None
    error: str | None = None


def _delete_policy(
    session: Session, policy: PurgePolicy, workspace_id: uuid.UUID, cutoff: datetime
) -> int:
    statement = delete(policy.model).where(
        policy.timestamp <= cutoff,
        policy.model.workspace_id == workspace_id,
    )
    if policy.predicate is not None:
        statement = statement.where(policy.predicate())
    # Keep the eligibility check and count in the same database statement.
    # A competing worker can only audit rows it actually deleted.
    purged = statement.returning(policy.model.id).cte("purged")
    return int(session.execute(select(func.count()).select_from(purged)).scalar_one())


def purge_workspace(
    session: Session,
    workspace_id: uuid.UUID,
    *,
    now: datetime | None = None,
    policies: Iterable[PurgePolicy] = POLICIES,
) -> list[PurgeResult]:
    """Purge eligible rows for one workspace in the current transaction.

    Each category runs in its own savepoint: one failing table does not roll
    back the others. The caller commits; a failed run is retried on the next
    schedule because eligibility is derived from durable timestamps.
    """
    moment = now or datetime.now(UTC)
    results: list[PurgeResult] = []

    for policy in policies:
        cutoff = moment - policy.retention
        try:
            with session.begin_nested():
                deleted = _delete_policy(session, policy, workspace_id, cutoff)
                event_id = None
                if deleted:
                    event = record_system_change(
                        session,
                        workspace_id=workspace_id,
                        action="retention.purge",
                        target_type="retention",
                        target_id=workspace_id,
                        changed_fields=[],
                        metadata={
                            "category": policy.name,
                            "deleted": deleted,
                            "cutoff": cutoff.isoformat(),
                        },
                    )
                    event_id = event.id
            results.append(
                PurgeResult(category=policy.name, deleted=deleted, audit_event_id=event_id)
            )
        except SQLAlchemyError as exc:
            results.append(
                PurgeResult(
                    category=policy.name,
                    deleted=0,
                    error=f"{type(exc).__name__}: {exc}"[:1000],
                )
            )

    return results


def run_retention_for_all_workspaces(
    session: Session, *, now: datetime | None = None
) -> dict[uuid.UUID, list[PurgeResult]]:
    """Run retention for every registered workspace.

    Each workspace gets its own ``app.workspace_id`` setting and commit so a
    failure in one tenant cannot leak into another.
    """
    moment = now or datetime.now(UTC)
    workspace_ids = list(session.execute(select(Workspace.id)).scalars())
    results: dict[uuid.UUID, list[PurgeResult]] = {}

    for workspace_id in workspace_ids:
        try:
            session.execute(
                text("SELECT set_config(:setting, :workspace_id, true)"),
                {"setting": WORKSPACE_SETTING, "workspace_id": str(workspace_id)},
            )
            results[workspace_id] = purge_workspace(session, workspace_id, now=moment)
            session.commit()
        except SQLAlchemyError:
            session.rollback()
            results[workspace_id] = [
                PurgeResult(category="workspace", deleted=0, error="retention run failed")
            ]

    return results


__all__ = [
    "CONSUMER_RECEIPT_RETENTION",
    "EXPORT_RETENTION",
    "IDEMPOTENCY_RETENTION",
    "NOTIFICATION_RETENTION",
    "OUTBOX_RETENTION",
    "POLICIES",
    "PurgePolicy",
    "PurgeResult",
    "RETENTION_PERIODS",
    "TRASH_RETENTION",
    "WEBHOOK_DELIVERY_RETENTION",
    "purge_workspace",
    "run_retention_for_all_workspaces",
]
