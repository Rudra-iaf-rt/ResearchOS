"""Duplicate-safe outbox consumers (WP-6 / E-7, E-8).

Delivery is at-least-once, so every consumer must make its side effect
idempotent. Use :func:`process_once` (or :func:`idempotent_handler`) rather
than raw handler functions: the receipt insert and the handler run inside one
savepoint, so either both the side effect and the receipt commit or neither
does. A replay therefore skips work that already committed.
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.jobs.outbox import Handler
from app.models.jobs import ConsumerReceipt
from app.models.outbox import OutboxMessage

ConsumerHandler = Callable[[Session], None]


def process_once(
    session: Session,
    *,
    workspace_id: UUID,
    consumer: str,
    dedupe_key: str,
    handler: ConsumerHandler,
    source_message_id: UUID | None = None,
) -> bool:
    """Run ``handler`` at most once per ``(workspace, consumer, dedupe_key)``.

    Returns ``True`` when the handler ran and ``False`` when a receipt already
    exists. Raises whatever the handler raises; the savepoint rolls back both
    the partial side effect and the receipt so the dispatcher's retry can run
    the handler again cleanly.
    """
    if not consumer.strip():
        raise ValueError("consumer must not be blank")
    if not dedupe_key.strip():
        raise ValueError("dedupe_key must not be blank")

    with session.begin_nested():
        statement = (
            pg_insert(ConsumerReceipt)
            .values(
                workspace_id=workspace_id,
                consumer=consumer[:80],
                dedupe_key=dedupe_key[:200],
                source_message_id=source_message_id,
            )
            .on_conflict_do_nothing(index_elements=["workspace_id", "consumer", "dedupe_key"])
            .returning(ConsumerReceipt.id)
        )
        inserted = session.execute(statement).scalar_one_or_none()
        if inserted is None:
            return False
        handler(session)
    return True


def idempotent_handler(consumer: str, handler: Handler) -> Handler:
    """Wrap an outbox handler with the receipt contract."""

    def wrapped(session: Session, message: OutboxMessage) -> None:
        process_once(
            session,
            workspace_id=message.workspace_id,
            consumer=consumer,
            dedupe_key=message.dedupe_key,
            handler=lambda active: handler(active, message),
            source_message_id=message.id,
        )

    wrapped.__name__ = getattr(handler, "__name__", "idempotent_handler")
    return wrapped


__all__ = ["ConsumerHandler", "idempotent_handler", "process_once"]
