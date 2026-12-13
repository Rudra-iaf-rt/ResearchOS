"""Transactional outbox tests: dedupe, delivery, retry, dead-letter, isolation."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.core.config import DEFAULT_DEV_USER_ID
from app.jobs.outbox import dispatch_pending, enqueue
from app.main import create_app
from app.models.identity import Workspace
from app.models.outbox import OutboxMessage
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000e1")
OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000e2")
ACTOR_ID = DEFAULT_DEV_USER_ID
MARK = uuid4().hex[:8]


@pytest.fixture(scope="module")
def client(database_url: str) -> Iterator[TestClient]:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=3,
        dev_workspace_id=WORKSPACE_ID,
        dev_workspace_ids=(WORKSPACE_ID,),
        dev_identity_autoprovision=True,
    )
    application = create_app(settings, db_probe=lambda: 0.1)
    with TestClient(application) as test_client:
        cast(Any, test_client.app)  # keep the app alive for the module
        _ensure_workspace(test_client, OTHER_WORKSPACE_ID, f"outbox-other-{MARK}")
        with _session(test_client) as session:
            session.execute(
                delete(OutboxMessage).where(
                    OutboxMessage.workspace_id.in_((WORKSPACE_ID, OTHER_WORKSPACE_ID))
                )
            )
            session.commit()
        yield test_client


def _ensure_workspace(client: TestClient, workspace_id: UUID, slug: str) -> None:
    application = cast(Any, client.app)
    session_factory = application.state.session_factory
    with session_factory() as session:
        session.execute(
            pg_insert(Workspace)
            .values(id=workspace_id, name="Outbox Other", slug=slug, plan="team")
            .on_conflict_do_nothing(index_elements=["id"])
        )
        session.commit()


@contextmanager
def _session(client: TestClient, workspace_id: UUID = WORKSPACE_ID) -> Iterator[Any]:
    application = cast(Any, client.app)
    with application.state.session_factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace_id, false)"),
            {"workspace_id": str(workspace_id)},
        )
        yield session


def _key(label: str) -> str:
    return f"{MARK}:{label}:{uuid4().hex}"


def test_enqueue_is_idempotent_per_dedupe_key(client: TestClient) -> None:
    dedupe_key = f"{MARK}:dedupe"
    with _session(client) as session:
        first = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="notification.create",
            dedupe_key=dedupe_key,
            payload={"title": "first"},
        )
        second = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="notification.create",
            dedupe_key=dedupe_key,
            payload={"title": "second"},
        )
        session.commit()
        assert first.id == second.id
        assert first.payload["title"] == "first"

        stored = (
            session.execute(select(OutboxMessage).where(OutboxMessage.dedupe_key == dedupe_key))
            .scalars()
            .all()
        )
        assert len(stored) == 1
        assert stored[0].status == "pending"
        assert stored[0].attempts == 0


def test_enqueue_is_independent_across_workspaces(client: TestClient) -> None:
    dedupe_key = f"{MARK}:shared"
    with _session(client) as session:
        first = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="webhook.deliver",
            dedupe_key=dedupe_key,
            payload={"n": 1},
        )
        session.commit()
        first_id = first.id

    with _session(client, OTHER_WORKSPACE_ID) as session:
        second = enqueue(
            session,
            workspace_id=OTHER_WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="webhook.deliver",
            dedupe_key=dedupe_key,
            payload={"n": 2},
        )
        session.commit()
        assert second.id != first_id

        count = session.execute(
            select(func.count())
            .select_from(OutboxMessage)
            .where(
                OutboxMessage.dedupe_key == dedupe_key,
                OutboxMessage.workspace_id == OTHER_WORKSPACE_ID,
            )
        ).scalar_one()
        assert count == 1


def test_enqueue_redacts_secret_payload_values(client: TestClient) -> None:
    dedupe_key = _key("redact")
    with _session(client) as session:
        message = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="webhook.deliver",
            dedupe_key=dedupe_key,
            payload={"apiKey": "sk-live-abc", "nested": {"token": "tok-1", "ok": True}},
        )
        session.commit()
        message_id = message.id

    with _session(client) as session:
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.payload["apiKey"] == "[REDACTED]"
        assert stored.payload["nested"]["token"] == "[REDACTED]"
        assert stored.payload["nested"]["ok"] is True


def test_dispatch_delivers_once_and_marks_delivered(client: TestClient) -> None:
    dedupe_key = _key("deliver")
    seen: list[str] = []

    def handler(session: Any, message: OutboxMessage) -> None:
        seen.append(message.dedupe_key)

    with _session(client) as session:
        message = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="test.deliver",
            dedupe_key=dedupe_key,
            payload={},
        )
        session.commit()
        message_id = message.id

    with _session(client) as session:
        result = dispatch_pending(session, {"test.deliver": handler}, workspace_id=WORKSPACE_ID)
        session.commit()
        assert result.delivered >= 1
        assert seen.count(dedupe_key) == 1

    with _session(client) as session:
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.status == "delivered"
        assert stored.attempts == 1
        assert stored.delivered_at is not None
        assert stored.last_error is None

    with _session(client) as session:
        replay = dispatch_pending(session, {"test.deliver": handler}, workspace_id=WORKSPACE_ID)
        session.commit()
    assert replay.delivered == 0
    assert seen.count(dedupe_key) == 1


def test_dispatch_retries_failed_handler_after_backoff(client: TestClient) -> None:
    dedupe_key = _key("retry")
    attempts: list[int] = []

    def failing(session: Any, message: OutboxMessage) -> None:
        attempts.append(1)
        raise RuntimeError("provider down")

    start = datetime.now(UTC)
    with _session(client) as session:
        message = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="test.retry",
            dedupe_key=dedupe_key,
            payload={},
            available_at=start,
        )
        session.commit()
        message_id = message.id

    with _session(client) as session:
        result = dispatch_pending(
            session,
            {"test.retry": failing},
            workspace_id=WORKSPACE_ID,
            now=start,
        )
        session.commit()
        assert result.retried >= 1

    with _session(client) as session:
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.status == "pending"
        assert stored.attempts == 1
        assert stored.last_error is not None
        assert "provider down" in stored.last_error
        assert stored.available_at > start

        # Not due yet: dispatching before the backoff elapses skips the row.
        early = dispatch_pending(
            session,
            {"test.retry": failing},
            workspace_id=WORKSPACE_ID,
            now=start + timedelta(seconds=1),
        )
        session.commit()
        assert early.retried == 0
        assert len(attempts) == 1

    with _session(client) as session:
        later = dispatch_pending(
            session,
            {"test.retry": failing},
            workspace_id=WORKSPACE_ID,
            now=start + timedelta(hours=1),
        )
        session.commit()
        assert later.retried >= 1
        assert len(attempts) == 2


def test_dispatch_dead_letters_after_max_attempts(client: TestClient) -> None:
    dedupe_key = _key("dead")

    def failing(session: Any, message: OutboxMessage) -> None:
        raise RuntimeError("always fails")

    now = datetime.now(UTC)
    with _session(client) as session:
        message = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="test.dead",
            dedupe_key=dedupe_key,
            payload={},
            available_at=now,
        )
        session.commit()
        message_id = message.id

    with _session(client) as session:
        dispatch_pending(
            session,
            {"test.dead": failing},
            workspace_id=WORKSPACE_ID,
            now=now,
            max_attempts=2,
        )
        session.commit()

    with _session(client) as session:
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.status == "pending"
        assert stored.attempts == 1

    with _session(client) as session:
        dispatch_pending(
            session,
            {"test.dead": failing},
            workspace_id=WORKSPACE_ID,
            now=now + timedelta(hours=2),
            max_attempts=2,
        )
        session.commit()

    with _session(client) as session:
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.status == "dead"
        assert stored.attempts == 2
        assert stored.last_error is not None


def test_missing_handler_retries_then_dead_letters(client: TestClient) -> None:
    dedupe_key = _key("missing-handler")
    now = datetime.now(UTC)
    with _session(client) as session:
        message = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="test.unregistered",
            dedupe_key=dedupe_key,
            payload={},
            available_at=now,
        )
        session.commit()
        message_id = message.id

    with _session(client) as session:
        result = dispatch_pending(session, {}, workspace_id=WORKSPACE_ID, now=now, max_attempts=1)
        session.commit()
        assert result.dead >= 1

    with _session(client) as session:
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.status == "dead"
        assert "No handler registered" in (stored.last_error or "")


def test_dispatch_recovers_from_handler_database_error(client: TestClient) -> None:
    dedupe_key = _key("db-error")
    now = datetime.now(UTC)

    def db_failure(session: Any, message: OutboxMessage) -> None:
        session.execute(text("SELECT 1 / 0"))

    with _session(client) as session:
        message = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="test.db-error",
            dedupe_key=dedupe_key,
            payload={},
            available_at=now,
        )
        session.commit()
        message_id = message.id

    with _session(client) as session:
        result = dispatch_pending(
            session,
            {"test.db-error": db_failure},
            workspace_id=WORKSPACE_ID,
            now=now,
            max_attempts=2,
        )
        session.commit()
        assert result.retried >= 1

    with _session(client) as session:
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.status == "pending"
        assert stored.attempts == 1
        assert stored.last_error is not None


def test_dispatch_scopes_to_one_workspace(client: TestClient) -> None:
    key_a = _key("iso-a")
    key_b = _key("iso-b")
    seen: list[str] = []

    def handler(session: Any, message: OutboxMessage) -> None:
        seen.append(message.dedupe_key)

    for workspace_id, dedupe_key in (
        (WORKSPACE_ID, key_a),
        (OTHER_WORKSPACE_ID, key_b),
    ):
        with _session(client, workspace_id) as session:
            message = enqueue(
                session,
                workspace_id=workspace_id,
                actor_id=ACTOR_ID,
                topic="test.iso",
                dedupe_key=dedupe_key,
                payload={},
            )
            session.commit()
            assert message.status == "pending"

    with _session(client, WORKSPACE_ID) as session:
        result = dispatch_pending(session, {"test.iso": handler}, workspace_id=WORKSPACE_ID)
        session.commit()
        assert result.delivered >= 1

    assert key_a in seen
    assert key_b not in seen

    with _session(client, OTHER_WORKSPACE_ID) as session:
        other = session.execute(
            select(OutboxMessage.status).where(OutboxMessage.dedupe_key == key_b)
        ).scalar_one()
        assert other == "pending"

    with _session(client, OTHER_WORKSPACE_ID) as session:
        dispatch_pending(session, {"test.iso": handler}, workspace_id=OTHER_WORKSPACE_ID)
        session.commit()
    assert key_b in seen


def test_dispatch_does_not_process_a_row_claimed_after_its_first_commit(client: TestClient) -> None:
    deliveries: list[UUID] = []

    def handler(session: Any, message: OutboxMessage) -> None:
        deliveries.append(message.id)

    with _session(client) as first:
        ids = {
            enqueue(
                first,
                workspace_id=WORKSPACE_ID,
                actor_id=ACTOR_ID,
                topic="test.overlap",
                dedupe_key=_key("overlap"),
                payload={},
            ).id
            for _ in range(2)
        }
        first.commit()

        def run_second_worker(session: Any) -> None:
            with _session(client) as second:
                result = dispatch_pending(second, handlers, workspace_id=WORKSPACE_ID)
                assert result.delivered == 1

        handlers = {"test.overlap": handler}
        event.listen(first, "after_commit", run_second_worker, once=True)
        result = dispatch_pending(first, handlers, workspace_id=WORKSPACE_ID)

    assert result.delivered == 1
    assert set(deliveries) == ids
    assert len(deliveries) == 2


def test_worker_interruption_releases_uncommitted_outbox_claim(client: TestClient) -> None:
    class WorkerInterrupted(BaseException):
        pass

    with _session(client) as origin:
        message_id = enqueue(
            origin,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="test.interruption",
            dedupe_key=_key("interruption"),
            payload={},
        ).id
        origin.commit()

    def interrupt(session: Any, message: OutboxMessage) -> None:
        message.last_error = "uncommitted state"
        session.flush()
        raise WorkerInterrupted

    with pytest.raises(WorkerInterrupted), _session(client) as worker:
        dispatch_pending(worker, {"test.interruption": interrupt}, workspace_id=WORKSPACE_ID)

    def recovered(session: Any, message: OutboxMessage) -> None:
        assert message.id == message_id
        assert message.last_error is None
        assert message.attempts == 0

    with _session(client) as replacement:
        result = dispatch_pending(
            replacement, {"test.interruption": recovered}, workspace_id=WORKSPACE_ID
        )
        assert result.delivered == 1
