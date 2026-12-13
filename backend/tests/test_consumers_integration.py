"""Duplicate-safe consumer receipts (E-7, E-8)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.core.config import DEFAULT_DEV_USER_ID
from app.jobs.consumers import idempotent_handler, process_once
from app.jobs.outbox import dispatch_pending, enqueue
from app.main import create_app
from app.models.identity import Workspace
from app.models.jobs import ConsumerReceipt
from app.models.outbox import OutboxMessage
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000f1")
OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000f2")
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
        background_jobs_external=True,
    )
    application = create_app(settings, db_probe=lambda: 0.1)
    with TestClient(application) as test_client:
        cast(Any, test_client.app)
        _ensure_workspace(test_client, OTHER_WORKSPACE_ID, f"consumers-other-{MARK}")
        _clean(test_client)
        yield test_client
        _clean(test_client)


def _ensure_workspace(client: TestClient, workspace_id: UUID, slug: str) -> None:
    session_factory = cast(Any, client.app).state.session_factory
    with session_factory() as session:
        session.execute(
            pg_insert(Workspace)
            .values(id=workspace_id, name="Consumers Other", slug=slug, plan="team")
            .on_conflict_do_nothing(index_elements=["id"])
        )
        session.commit()


def _clean(client: TestClient) -> None:
    session_factory = cast(Any, client.app).state.session_factory
    workspace_ids = (WORKSPACE_ID, OTHER_WORKSPACE_ID)
    with session_factory() as session:
        session.execute(
            delete(ConsumerReceipt).where(ConsumerReceipt.workspace_id.in_(workspace_ids))
        )
        session.execute(delete(OutboxMessage).where(OutboxMessage.workspace_id.in_(workspace_ids)))
        session.commit()


@contextmanager
def _session(client: TestClient, workspace_id: UUID = WORKSPACE_ID) -> Iterator[Any]:
    session_factory = cast(Any, client.app).state.session_factory
    with session_factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace_id, false)"),
            {"workspace_id": str(workspace_id)},
        )
        yield session


def _key(label: str) -> str:
    return f"{MARK}:{label}:{uuid4().hex}"


def test_process_once_skips_a_replayed_event(client: TestClient) -> None:
    dedupe_key = _key("replay")
    seen: list[str] = []

    def handler(session: Any) -> None:
        seen.append(dedupe_key)

    with _session(client) as session:
        assert (
            process_once(
                session,
                workspace_id=WORKSPACE_ID,
                consumer="notification-projection",
                dedupe_key=dedupe_key,
                handler=handler,
            )
            is True
        )
        assert (
            process_once(
                session,
                workspace_id=WORKSPACE_ID,
                consumer="notification-projection",
                dedupe_key=dedupe_key,
                handler=handler,
            )
            is False
        )
        session.commit()

    assert seen == [dedupe_key]
    with _session(client) as session:
        count = session.execute(
            select(func.count())
            .select_from(ConsumerReceipt)
            .where(ConsumerReceipt.dedupe_key == dedupe_key)
        ).scalar_one()
    assert count == 1


def test_consumers_have_independent_receipts(client: TestClient) -> None:
    dedupe_key = _key("consumers")
    seen: list[str] = []

    def handler(session: Any) -> None:
        seen.append("ran")

    with _session(client) as session:
        for consumer in ("notifications", "webhooks"):
            assert process_once(
                session,
                workspace_id=WORKSPACE_ID,
                consumer=consumer,
                dedupe_key=dedupe_key,
                handler=handler,
            )
        session.commit()

    assert seen == ["ran", "ran"]


def test_receipts_are_workspace_scoped(client: TestClient) -> None:
    dedupe_key = _key("scope")
    runs: list[UUID] = []

    def handler_for(workspace_id: UUID) -> Any:
        def handler(session: Any) -> None:
            runs.append(workspace_id)

        return handler

    with _session(client) as session:
        assert process_once(
            session,
            workspace_id=WORKSPACE_ID,
            consumer="projection",
            dedupe_key=dedupe_key,
            handler=handler_for(WORKSPACE_ID),
        )
        session.commit()
    with _session(client, OTHER_WORKSPACE_ID) as session:
        assert process_once(
            session,
            workspace_id=OTHER_WORKSPACE_ID,
            consumer="projection",
            dedupe_key=dedupe_key,
            handler=handler_for(OTHER_WORKSPACE_ID),
        )
        session.commit()

    assert runs == [WORKSPACE_ID, OTHER_WORKSPACE_ID]


def test_handler_failure_rolls_back_the_receipt(client: TestClient) -> None:
    dedupe_key = _key("rollback")
    state = {"fail": True}
    seen: list[str] = []

    def flaky(session: Any) -> None:
        if state["fail"]:
            raise RuntimeError("side effect failed")
        seen.append(dedupe_key)

    with _session(client) as session:
        with pytest.raises(RuntimeError, match="side effect failed"):
            process_once(
                session,
                workspace_id=WORKSPACE_ID,
                consumer="projection",
                dedupe_key=dedupe_key,
                handler=flaky,
            )
        session.commit()

    with _session(client) as session:
        assert (
            session.execute(
                select(func.count())
                .select_from(ConsumerReceipt)
                .where(ConsumerReceipt.dedupe_key == dedupe_key)
            ).scalar_one()
            == 0
        )

    state["fail"] = False
    with _session(client) as session:
        assert process_once(
            session,
            workspace_id=WORKSPACE_ID,
            consumer="projection",
            dedupe_key=dedupe_key,
            handler=flaky,
        )
        session.commit()
    assert seen == [dedupe_key]


def test_idempotent_handler_survives_an_outbox_replay(client: TestClient) -> None:
    dedupe_key = _key("outbox-replay")
    deliveries: list[str] = []

    def project(session: Any, message: OutboxMessage) -> None:
        deliveries.append(message.dedupe_key)

    wrapped = idempotent_handler("notification-projection", project)

    with _session(client) as session:
        message = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="test.receipt",
            dedupe_key=dedupe_key,
            payload={},
        )
        session.commit()
        message_id = message.id

    handlers = {"test.receipt": wrapped}
    with _session(client) as session:
        first = dispatch_pending(session, handlers, workspace_id=WORKSPACE_ID)
        session.commit()
        assert first.delivered == 1

    # Simulate a worker that applied the effect but died before the message
    # row was marked delivered: the row becomes eligible again.
    with _session(client) as session:
        session.execute(
            update(OutboxMessage)
            .where(OutboxMessage.id == message_id)
            .values(status="pending", delivered_at=None)
        )
        session.commit()

    with _session(client) as session:
        second = dispatch_pending(session, handlers, workspace_id=WORKSPACE_ID)
        session.commit()
        assert second.delivered == 1
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.status == "delivered"

    assert deliveries == [dedupe_key]
