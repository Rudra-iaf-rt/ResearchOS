"""Retention/purge job tests: eligibility, audits, isolation, recovery, scheduling."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.core.config import DEFAULT_DEV_USER_ID
from app.jobs import retention as retention_module
from app.jobs.outbox import enqueue
from app.jobs.retention import (
    POLICIES,
    purge_workspace,
    run_retention_for_all_workspaces,
)
from app.jobs.scheduler import run_jobs_once
from app.main import create_app
from app.models.activity import Notification
from app.models.audit import AuditEvent
from app.models.data_jobs import BackupManifest, ExportJob
from app.models.idempotency import IdempotencyKey
from app.models.identity import Workspace
from app.models.integrations import Webhook, WebhookDelivery
from app.models.jobs import ConsumerReceipt
from app.models.outbox import OutboxMessage
from app.models.trash import TrashItem
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import SQLAlchemyError

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000e3")
OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000e4")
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
        cast(Any, test_client.app)
        _ensure_workspace(test_client, OTHER_WORKSPACE_ID, f"retention-other-{MARK}")
        _clean_retention_tables(test_client)
        yield test_client


def _ensure_workspace(client: TestClient, workspace_id: UUID, slug: str) -> None:
    session_factory = cast(Any, client.app).state.session_factory
    with session_factory() as session:
        session.execute(
            pg_insert(Workspace)
            .values(id=workspace_id, name="Retention Other", slug=slug, plan="team")
            .on_conflict_do_nothing(index_elements=["id"])
        )
        session.commit()


def _clean_retention_tables(client: TestClient) -> None:
    """Remove leftover retention rows for the two test workspaces.

    Audit events are append-only and cannot be deleted; tests isolate their
    audit assertions by cutoff instead.
    """
    session_factory = cast(Any, client.app).state.session_factory
    workspace_ids = (WORKSPACE_ID, OTHER_WORKSPACE_ID)
    order = (
        BackupManifest,
        ExportJob,
        WebhookDelivery,
        Webhook,
        Notification,
        TrashItem,
        IdempotencyKey,
        ConsumerReceipt,
        OutboxMessage,
    )
    with session_factory() as session:
        for model in order:
            session.execute(delete(model).where(model.workspace_id.in_(workspace_ids)))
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


def _policy(name: str) -> Any:
    for policy in POLICIES:
        if policy.name == name:
            return policy
    raise LookupError(name)


def _results_by_name(results: list[Any]) -> dict[str, Any]:
    return {result.category: result for result in results}


def test_purge_removes_expired_trash_and_notifications(client: TestClient) -> None:
    now = datetime.now(UTC)
    with _session(client) as session:
        old_trash = TrashItem(
            workspace_id=WORKSPACE_ID,
            artifact_type="project",
            artifact_id=uuid4(),
            label=f"{MARK} old trash",
            expires_at=now - timedelta(days=40),
        )
        fresh_trash = TrashItem(
            workspace_id=WORKSPACE_ID,
            artifact_type="project",
            artifact_id=uuid4(),
            label=f"{MARK} fresh trash",
            expires_at=now + timedelta(days=1),
        )
        old_notification = Notification(
            workspace_id=WORKSPACE_ID,
            kind="system",
            title=f"{MARK} old notification",
            created_at=now - timedelta(days=120),
        )
        fresh_notification = Notification(
            workspace_id=WORKSPACE_ID,
            kind="system",
            title=f"{MARK} fresh notification",
            created_at=now - timedelta(days=1),
        )
        session.add_all([old_trash, fresh_trash, old_notification, fresh_notification])
        session.commit()
        old_trash_id = old_trash.id
        fresh_trash_id = fresh_trash.id
        old_notification_id = old_notification.id
        fresh_notification_id = fresh_notification.id

    with _session(client) as session:
        results = purge_workspace(
            session,
            WORKSPACE_ID,
            now=now,
            policies=(_policy("trash_items"), _policy("notifications")),
        )
        session.commit()

    by_name = _results_by_name(results)
    assert by_name["trash_items"].deleted == 1
    assert by_name["notifications"].deleted == 1
    assert by_name["trash_items"].error is None
    assert by_name["notifications"].error is None

    with _session(client) as session:
        assert session.get(TrashItem, old_trash_id) is None
        assert session.get(TrashItem, fresh_trash_id) is not None
        assert session.get(Notification, old_notification_id) is None
        assert session.get(Notification, fresh_notification_id) is not None


def test_purge_removes_expired_exports_and_backups(client: TestClient) -> None:
    now = datetime.now(UTC)
    old_export_id = uuid4()
    fresh_export_id = uuid4()
    with _session(client) as session:
        session.add_all(
            [
                ExportJob(
                    id=old_export_id,
                    workspace_id=WORKSPACE_ID,
                    scope="workspace",
                    format="json",
                    file_name=f"{MARK}-old-export.json",
                    created_at=now - timedelta(days=120),
                ),
                ExportJob(
                    id=fresh_export_id,
                    workspace_id=WORKSPACE_ID,
                    scope="workspace",
                    format="json",
                    file_name=f"{MARK}-fresh-export.json",
                    created_at=now - timedelta(days=1),
                ),
            ]
        )
        session.commit()
        old_backup = BackupManifest(
            workspace_id=WORKSPACE_ID,
            export_job_id=old_export_id,
            schema_version=8,
            app_version="test",
            checksum="a" * 64,
            file_name=f"{MARK}-old-backup.json",
            created_at=now - timedelta(days=120),
        )
        fresh_backup = BackupManifest(
            workspace_id=WORKSPACE_ID,
            export_job_id=fresh_export_id,
            schema_version=8,
            app_version="test",
            checksum="b" * 64,
            file_name=f"{MARK}-fresh-backup.json",
            created_at=now - timedelta(days=1),
        )
        session.add_all([old_backup, fresh_backup])
        session.commit()
        old_backup_id = old_backup.id
        fresh_backup_id = fresh_backup.id

    with _session(client) as session:
        results = purge_workspace(
            session,
            WORKSPACE_ID,
            now=now,
            policies=(_policy("backup_manifests"), _policy("export_jobs")),
        )
        session.commit()

    by_name = _results_by_name(results)
    assert by_name["backup_manifests"].deleted == 1
    assert by_name["export_jobs"].deleted == 1

    with _session(client) as session:
        assert session.get(BackupManifest, old_backup_id) is None
        assert session.get(ExportJob, old_export_id) is None
        assert session.get(BackupManifest, fresh_backup_id) is not None
        assert session.get(ExportJob, fresh_export_id) is not None


def test_purge_removes_expired_webhook_deliveries(client: TestClient) -> None:
    now = datetime.now(UTC)
    with _session(client) as session:
        webhook = Webhook(
            workspace_id=WORKSPACE_ID,
            name=f"{MARK} hook",
            url="https://example.test/hook",
        )
        session.add(webhook)
        session.commit()
        webhook_id = webhook.id
        old_delivery = WebhookDelivery(
            workspace_id=WORKSPACE_ID,
            webhook_id=webhook_id,
            event_type="project.updated",
            status="delivered",
            requested_at=now - timedelta(days=45),
        )
        fresh_delivery = WebhookDelivery(
            workspace_id=WORKSPACE_ID,
            webhook_id=webhook_id,
            event_type="project.updated",
            status="delivered",
            requested_at=now - timedelta(days=1),
        )
        session.add_all([old_delivery, fresh_delivery])
        session.commit()
        old_id = old_delivery.id
        fresh_id = fresh_delivery.id

    with _session(client) as session:
        results = purge_workspace(
            session,
            WORKSPACE_ID,
            now=now,
            policies=(_policy("webhook_deliveries"),),
        )
        session.commit()

    assert _results_by_name(results)["webhook_deliveries"].deleted == 1
    with _session(client) as session:
        assert session.get(WebhookDelivery, old_id) is None
        assert session.get(WebhookDelivery, fresh_id) is not None


def test_purge_removes_expired_idempotency_and_finished_outbox(
    client: TestClient,
) -> None:
    now = datetime.now(UTC)
    with _session(client) as session:
        old_key = IdempotencyKey(
            workspace_id=WORKSPACE_ID,
            key=f"{MARK}-old-key",
            actor_id=ACTOR_ID,
            method="POST",
            path="/api/v1/workspaces/x/projects",
            request_hash="a" * 64,
            expires_at=now - timedelta(days=2),
        )
        fresh_key = IdempotencyKey(
            workspace_id=WORKSPACE_ID,
            key=f"{MARK}-fresh-key",
            actor_id=ACTOR_ID,
            method="POST",
            path="/api/v1/workspaces/x/projects",
            request_hash="b" * 64,
            expires_at=now + timedelta(hours=12),
        )
        old_delivered = OutboxMessage(
            workspace_id=WORKSPACE_ID,
            topic="test.old",
            dedupe_key=f"{MARK}-old-delivered",
            status="delivered",
            updated_at=now - timedelta(days=40),
        )
        fresh_delivered = OutboxMessage(
            workspace_id=WORKSPACE_ID,
            topic="test.fresh",
            dedupe_key=f"{MARK}-fresh-delivered",
            status="delivered",
            updated_at=now - timedelta(days=1),
        )
        old_pending = OutboxMessage(
            workspace_id=WORKSPACE_ID,
            topic="test.pending",
            dedupe_key=f"{MARK}-old-pending",
            status="pending",
            updated_at=now - timedelta(days=40),
        )
        session.add_all([old_key, fresh_key, old_delivered, fresh_delivered, old_pending])
        session.commit()
        ids = {
            "old_key": old_key.id,
            "fresh_key": fresh_key.id,
            "old_delivered": old_delivered.id,
            "fresh_delivered": fresh_delivered.id,
            "old_pending": old_pending.id,
        }

    with _session(client) as session:
        results = purge_workspace(
            session,
            WORKSPACE_ID,
            now=now,
            policies=(_policy("idempotency_keys"), _policy("outbox_messages")),
        )
        session.commit()

    by_name = _results_by_name(results)
    assert by_name["idempotency_keys"].deleted == 1
    assert by_name["outbox_messages"].deleted == 1

    with _session(client) as session:
        assert session.get(IdempotencyKey, ids["old_key"]) is None
        assert session.get(IdempotencyKey, ids["fresh_key"]) is not None
        assert session.get(OutboxMessage, ids["old_delivered"]) is None
        assert session.get(OutboxMessage, ids["fresh_delivered"]) is not None
        # Pending messages are never purged by retention.
        assert session.get(OutboxMessage, ids["old_pending"]) is not None


def test_purge_removes_expired_consumer_receipts(client: TestClient) -> None:
    now = datetime.now(UTC)
    with _session(client) as session:
        old = ConsumerReceipt(
            workspace_id=WORKSPACE_ID,
            consumer="notification-projection",
            dedupe_key=f"{MARK}-old-receipt",
            processed_at=now - timedelta(days=40),
        )
        fresh = ConsumerReceipt(
            workspace_id=WORKSPACE_ID,
            consumer="notification-projection",
            dedupe_key=f"{MARK}-fresh-receipt",
            processed_at=now - timedelta(days=1),
        )
        session.add_all([old, fresh])
        session.commit()
        old_id, fresh_id = old.id, fresh.id

    with _session(client) as session:
        results = purge_workspace(
            session,
            WORKSPACE_ID,
            now=now,
            policies=(_policy("consumer_receipts"),),
        )
        session.commit()

    assert _results_by_name(results)["consumer_receipts"].deleted == 1
    with _session(client) as session:
        assert session.get(ConsumerReceipt, old_id) is None
        assert session.get(ConsumerReceipt, fresh_id) is not None


def test_idempotency_purge_is_workspace_scoped(client: TestClient) -> None:
    now = datetime.now(UTC)
    with _session(client) as session:
        session.add(
            IdempotencyKey(
                workspace_id=WORKSPACE_ID,
                key=f"{MARK}-scope-a",
                actor_id=ACTOR_ID,
                method="POST",
                path="/api/v1/workspaces/x/projects",
                request_hash="c" * 64,
                expires_at=now - timedelta(hours=1),
            )
        )
        session.commit()
    with _session(client, OTHER_WORKSPACE_ID) as session:
        session.add(
            IdempotencyKey(
                workspace_id=OTHER_WORKSPACE_ID,
                key=f"{MARK}-scope-b",
                actor_id=ACTOR_ID,
                method="POST",
                path="/api/v1/workspaces/x/projects",
                request_hash="d" * 64,
                expires_at=now - timedelta(hours=1),
            )
        )
        session.commit()

    with _session(client) as session:
        results = purge_workspace(
            session,
            WORKSPACE_ID,
            now=now,
            policies=(_policy("idempotency_keys"),),
        )
        session.commit()
    assert _results_by_name(results)["idempotency_keys"].deleted == 1

    with _session(client) as session:
        remaining = session.execute(select(IdempotencyKey.key)).scalars().all()
        assert f"{MARK}-scope-a" not in remaining
    with _session(client, OTHER_WORKSPACE_ID) as session:
        remaining = session.execute(select(IdempotencyKey.key)).scalars().all()
        assert f"{MARK}-scope-b" in remaining


def test_each_purge_is_audited_as_a_system_change(client: TestClient) -> None:
    now = datetime.now(UTC)
    cutoff = (now - _policy("trash_items").retention).isoformat()
    with _session(client) as session:
        session.add(
            TrashItem(
                workspace_id=WORKSPACE_ID,
                artifact_type="project",
                artifact_id=uuid4(),
                label=f"{MARK} audited trash",
                expires_at=now - timedelta(days=40),
            )
        )
        session.commit()

    with _session(client) as session:
        results = purge_workspace(
            session, WORKSPACE_ID, now=now, policies=(_policy("trash_items"),)
        )
        session.commit()
        assert results[0].deleted == 1
        assert results[0].audit_event_id is not None

    with _session(client) as session:
        events = list(
            session.execute(
                select(AuditEvent).where(
                    AuditEvent.workspace_id == WORKSPACE_ID,
                    AuditEvent.action == "retention.purge",
                )
            ).scalars()
        )
    matching = [
        event
        for event in events
        if event.metadata_json.get("category") == "trash_items"
        and event.metadata_json.get("cutoff") == cutoff
    ]
    assert len(matching) == 1
    event = matching[0]
    assert event.metadata_json["deleted"] == 1
    assert event.target_type == "retention"
    assert event.target_id == WORKSPACE_ID
    assert event.actor_role == "system"
    assert event.source == "system"
    assert event.created_by is None
    assert str(event.actor_id) == "00000000-0000-7000-8000-000000000000"
    assert event.before_hash is None
    assert event.after_hash is None


def test_purge_is_workspace_isolated(client: TestClient) -> None:
    now = datetime.now(UTC)
    ids: dict[str, UUID] = {}
    for workspace_id, label in (
        (WORKSPACE_ID, "isolated-mine"),
        (OTHER_WORKSPACE_ID, "isolated-other"),
    ):
        with _session(client, workspace_id) as session:
            item = TrashItem(
                workspace_id=workspace_id,
                artifact_type="project",
                artifact_id=uuid4(),
                label=f"{MARK} {label}",
                expires_at=now - timedelta(days=40),
            )
            session.add(item)
            session.commit()
            ids[label] = item.id

    with _session(client) as session:
        results = purge_workspace(
            session, WORKSPACE_ID, now=now, policies=(_policy("trash_items"),)
        )
        session.commit()
    assert _results_by_name(results)["trash_items"].deleted == 1

    with _session(client, WORKSPACE_ID) as session:
        assert session.get(TrashItem, ids["isolated-mine"]) is None
    with _session(client, OTHER_WORKSPACE_ID) as session:
        assert session.get(TrashItem, ids["isolated-other"]) is not None


def test_purge_is_idempotent_on_second_run(client: TestClient) -> None:
    now = datetime.now(UTC)
    with _session(client) as session:
        item = TrashItem(
            workspace_id=WORKSPACE_ID,
            artifact_type="project",
            artifact_id=uuid4(),
            label=f"{MARK} idempotent trash",
            expires_at=now - timedelta(days=40),
        )
        session.add(item)
        session.commit()
        item_id = item.id

    with _session(client) as session:
        first = purge_workspace(session, WORKSPACE_ID, now=now, policies=(_policy("trash_items"),))
        session.commit()
    assert _results_by_name(first)["trash_items"].deleted == 1

    second_now = now + timedelta(minutes=1)
    with _session(client) as session:
        second = purge_workspace(
            session,
            WORKSPACE_ID,
            now=second_now,
            policies=(_policy("trash_items"),),
        )
        session.commit()
    assert _results_by_name(second)["trash_items"].deleted == 0
    assert _results_by_name(second)["trash_items"].audit_event_id is None

    cutoff = (second_now - _policy("trash_items").retention).isoformat()
    with _session(client) as session:
        assert session.get(TrashItem, item_id) is None
        count = (
            session.execute(
                select(AuditEvent).where(
                    AuditEvent.action == "retention.purge",
                    AuditEvent.workspace_id == WORKSPACE_ID,
                )
            )
            .scalars()
            .all()
        )
    assert not any(
        event.metadata_json.get("category") == "trash_items"
        and event.metadata_json.get("cutoff") == cutoff
        for event in count
    )


def test_failed_category_does_not_abort_others_and_recovers(
    client: TestClient,
) -> None:
    now = datetime.now(UTC)
    state = {"fail": True}
    original = retention_module._delete_policy

    def flaky(session: Any, policy: Any, workspace_id: Any, cutoff: Any) -> int:
        if policy.name == "trash_items" and state["fail"]:
            raise SQLAlchemyError("simulated purge failure")
        return original(session, policy, workspace_id, cutoff)

    with _session(client) as session:
        trash = TrashItem(
            workspace_id=WORKSPACE_ID,
            artifact_type="project",
            artifact_id=uuid4(),
            label=f"{MARK} recovery trash",
            expires_at=now - timedelta(days=40),
        )
        notification = Notification(
            workspace_id=WORKSPACE_ID,
            kind="system",
            title=f"{MARK} recovery notification",
            created_at=now - timedelta(days=120),
        )
        session.add_all([trash, notification])
        session.commit()
        trash_id = trash.id
        notification_id = notification.id

    retention_module._delete_policy = flaky
    try:
        with _session(client) as session:
            first = purge_workspace(
                session,
                WORKSPACE_ID,
                now=now,
                policies=(_policy("trash_items"), _policy("notifications")),
            )
            session.commit()
        by_name = _results_by_name(first)
        assert by_name["trash_items"].deleted == 0
        assert by_name["trash_items"].error is not None
        assert "simulated purge failure" in by_name["trash_items"].error
        assert by_name["notifications"].deleted == 1

        with _session(client) as session:
            assert session.get(TrashItem, trash_id) is not None
            assert session.get(Notification, notification_id) is None

        state["fail"] = False
        with _session(client) as session:
            second = purge_workspace(
                session,
                WORKSPACE_ID,
                now=now + timedelta(minutes=1),
                policies=(_policy("trash_items"),),
            )
            session.commit()
        assert _results_by_name(second)["trash_items"].deleted == 1
        with _session(client) as session:
            assert session.get(TrashItem, trash_id) is None
    finally:
        retention_module._delete_policy = original


def test_run_retention_for_all_workspaces_purges_each_tenant(
    client: TestClient,
) -> None:
    now = datetime.now(UTC)
    ids: dict[UUID, UUID] = {}
    for workspace_id in (WORKSPACE_ID, OTHER_WORKSPACE_ID):
        with _session(client, workspace_id) as session:
            item = TrashItem(
                workspace_id=workspace_id,
                artifact_type="project",
                artifact_id=uuid4(),
                label=f"{MARK} all-workspaces",
                expires_at=now - timedelta(days=40),
            )
            session.add(item)
            session.commit()
            ids[workspace_id] = item.id

    session_factory = cast(Any, client.app).state.session_factory
    with session_factory() as session:
        results = run_retention_for_all_workspaces(session, now=now)

    assert WORKSPACE_ID in results
    assert OTHER_WORKSPACE_ID in results
    for workspace_id in (WORKSPACE_ID, OTHER_WORKSPACE_ID):
        by_name = _results_by_name(results[workspace_id])
        assert by_name["trash_items"].deleted >= 1

    with _session(client) as session:
        assert session.get(TrashItem, ids[WORKSPACE_ID]) is None
    with _session(client, OTHER_WORKSPACE_ID) as session:
        assert session.get(TrashItem, ids[OTHER_WORKSPACE_ID]) is None


def test_run_jobs_once_dispatches_outbox_and_runs_retention(
    client: TestClient,
) -> None:
    now = datetime.now(UTC)
    delivered: list[str] = []

    def handler(session: Any, message: OutboxMessage) -> None:
        delivered.append(message.dedupe_key)

    dedupe_key = f"{MARK}:scheduled"
    with _session(client) as session:
        message = enqueue(
            session,
            workspace_id=WORKSPACE_ID,
            actor_id=ACTOR_ID,
            topic="test.jobs",
            dedupe_key=dedupe_key,
            payload={},
            available_at=now,
        )
        trash = TrashItem(
            workspace_id=WORKSPACE_ID,
            artifact_type="project",
            artifact_id=uuid4(),
            label=f"{MARK} scheduled trash",
            expires_at=now - timedelta(days=40),
        )
        session.add(trash)
        session.commit()
        message_id = message.id
        trash_id = trash.id

    session_factory = cast(Any, client.app).state.session_factory
    result = run_jobs_once(session_factory, {"test.jobs": handler}, now=now)

    assert dedupe_key in delivered
    assert result.outbox.delivered >= 1

    with _session(client) as session:
        stored = session.get(OutboxMessage, message_id)
        assert stored is not None
        assert stored.status == "delivered"
        assert session.get(TrashItem, trash_id) is None
