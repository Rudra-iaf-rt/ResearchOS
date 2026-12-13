"""Transactional outbox enqueue and dispatch.

Producers call :func:`enqueue` in the same transaction as their domain write.
The dispatcher claims pending rows with ``FOR UPDATE SKIP LOCKED``, runs one
handler per row, and commits each result. Delivery is at-least-once: a worker
that dies after the handler commits can replay the message, so handlers must
dedupe by ``dedupe_key``.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.audit.events import redact_mapping
from app.core.metrics import increment
from app.db.session import WORKSPACE_SETTING
from app.models.common import uuid7
from app.models.outbox import OutboxMessage

Handler = Callable[[Session, OutboxMessage], None]

MAX_ATTEMPTS = 5
MAX_BACKOFF_SECONDS = 3600


@dataclass(frozen=True, slots=True)
class DispatchResult:
    delivered: int = 0
    retried: int = 0
    dead: int = 0


def enqueue(
    session: Session,
    *,
    workspace_id: UUID,
    actor_id: UUID | None,
    topic: str,
    dedupe_key: str,
    payload: Mapping[str, Any],
    aggregate_type: str | None = None,
    aggregate_id: UUID | None = None,
    available_at: datetime | None = None,
) -> OutboxMessage:
    """Insert a message once per ``(workspace_id, dedupe_key)``.

    Re-enqueuing the same key returns the existing row without changing its
    state, so a retried producer transaction is safe.
    """
    if not topic.strip():
        raise ValueError("topic must not be blank")
    if not dedupe_key.strip():
        raise ValueError("dedupe_key must not be blank")

    values = {
        "id": uuid7(),
        "workspace_id": workspace_id,
        "topic": topic[:80],
        "dedupe_key": dedupe_key[:200],
        "payload": redact_mapping(dict(payload)),
        "aggregate_type": aggregate_type[:80] if aggregate_type else None,
        "aggregate_id": aggregate_id,
        "status": "pending",
        "attempts": 0,
        "available_at": available_at or datetime.now(UTC),
        "created_by": actor_id,
        "updated_by": actor_id,
    }
    statement = (
        pg_insert(OutboxMessage)
        .values(**values)
        .on_conflict_do_nothing(index_elements=["workspace_id", "dedupe_key"])
        .returning(OutboxMessage.id)
    )
    inserted_id = session.execute(statement).scalar_one_or_none()
    if inserted_id is None:
        row: OutboxMessage = session.execute(
            select(OutboxMessage).where(
                OutboxMessage.workspace_id == workspace_id,
                OutboxMessage.dedupe_key == values["dedupe_key"],
            )
        ).scalar_one()
        return row
    created: OutboxMessage = session.execute(
        select(OutboxMessage).where(OutboxMessage.id == inserted_id)
    ).scalar_one()
    return created


def enqueue_notification(
    session: Session,
    *,
    workspace_id: UUID,
    actor_id: UUID | None,
    dedupe_key: str,
    payload: Mapping[str, Any],
) -> OutboxMessage:
    """Enqueue an in-app notification projection."""
    return enqueue(
        session,
        workspace_id=workspace_id,
        actor_id=actor_id,
        topic="notification.create",
        dedupe_key=dedupe_key,
        payload=payload,
        aggregate_type="notification",
    )


def enqueue_webhook_delivery(
    session: Session,
    *,
    workspace_id: UUID,
    actor_id: UUID | None,
    dedupe_key: str,
    payload: Mapping[str, Any],
    webhook_id: UUID | None = None,
) -> OutboxMessage:
    """Enqueue a webhook delivery attempt."""
    return enqueue(
        session,
        workspace_id=workspace_id,
        actor_id=actor_id,
        topic="webhook.deliver",
        dedupe_key=dedupe_key,
        payload=payload,
        aggregate_type="webhook",
        aggregate_id=webhook_id,
    )


def _backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(2**attempts, MAX_BACKOFF_SECONDS))


def dispatch_pending(
    session: Session,
    handlers: Mapping[str, Handler],
    *,
    workspace_id: UUID | None = None,
    limit: int = 100,
    now: datetime | None = None,
    max_attempts: int = MAX_ATTEMPTS,
) -> DispatchResult:
    """Claim and process up to ``limit`` due messages.

    Each message is committed independently. A handler failure rolls back that
    message's effects, records the error, and schedules an exponential retry.
    Passing ``workspace_id`` scopes the claim explicitly in addition to RLS.
    """
    moment = now or datetime.now(UTC)
    conditions = [
        OutboxMessage.status == "pending",
        OutboxMessage.available_at <= moment,
    ]
    if workspace_id is not None:
        conditions.append(OutboxMessage.workspace_id == workspace_id)
    statement = (
        select(OutboxMessage)
        .where(*conditions)
        .order_by(OutboxMessage.available_at, OutboxMessage.created_at, OutboxMessage.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    delivered = 0
    retried = 0
    dead = 0
    for _ in range(limit):
        if workspace_id is not None:
            session.execute(
                text("SELECT set_config(:setting, :workspace_id, true)"),
                {"setting": WORKSPACE_SETTING, "workspace_id": str(workspace_id)},
            )
        # Claim only the row this transaction will process and commit. A commit
        # releases every row lock held by the transaction.
        message = session.execute(statement).scalar_one_or_none()
        if message is None:
            break
        message_id = message.id
        handler = handlers.get(message.topic)
        try:
            if handler is None:
                raise LookupError(f"No handler registered for topic '{message.topic}'")
            with session.begin_nested():
                handler(session, message)
        except Exception as exc:  # noqa: BLE001 - recorded and retried, not hidden
            increment("outbox_delivery_failures")
            increment("failed_job_attempts")
            # The savepoint rolled back the handler's effects. Keep the
            # transaction-local tenant scope and row lock for the retry update.
            row = session.get(OutboxMessage, message_id)
            if row is None:
                continue
            attempts = int(row.attempts) + 1
            row.attempts = attempts
            row.last_error = f"{type(exc).__name__}: {exc}"[:1000]
            if attempts >= max_attempts:
                row.status = "dead"
                dead += 1
            else:
                row.status = "pending"
                row.available_at = moment + _backoff(attempts)
                retried += 1
            session.commit()
            continue

        message.status = "delivered"
        message.attempts = int(message.attempts) + 1
        message.delivered_at = moment
        message.last_error = None
        session.commit()
        delivered += 1

    return DispatchResult(delivered=delivered, retried=retried, dead=dead)


__all__ = [
    "DispatchResult",
    "Handler",
    "MAX_ATTEMPTS",
    "dispatch_pending",
    "enqueue",
    "enqueue_notification",
    "enqueue_webhook_delivery",
]
