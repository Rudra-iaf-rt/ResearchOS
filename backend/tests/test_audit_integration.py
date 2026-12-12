"""Audit emission, immutability, and redaction integration tests."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.audit.events import canonical_json, record_system_change
from app.core.config import DEFAULT_DEV_USER_ID
from app.main import create_app
from app.models.audit import AuditEvent
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000d1")
DEV_USER_ID = DEFAULT_DEV_USER_ID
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
        yield test_client


@contextmanager
def _session(client: TestClient) -> Iterator[Any]:
    application = cast(Any, client.app)
    with application.state.session_factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace_id, false)"),
            {"workspace_id": str(WORKSPACE_ID)},
        )
        yield session


def _url(collection: str, record_id: object | None = None) -> str:
    base = f"/api/v1/workspaces/{WORKSPACE_ID}/{collection}"
    return base if record_id is None else f"{base}/{record_id}"


def _payload(title: str) -> dict[str, Any]:
    return {
        "title": title,
        "description": "audit",
        "objectives": ["objective"],
        "status": "active",
        "progress": 5,
        "tags": ["audit"],
        "startDate": "2026-01-01",
        "targetDate": "2026-12-31",
        "accent": "teal",
    }


def _events(client: TestClient, target_id: UUID) -> list[AuditEvent]:
    with _session(client) as session:
        return list(
            session.execute(
                select(AuditEvent)
                .where(AuditEvent.target_id == target_id)
                .order_by(AuditEvent.occurred_at, AuditEvent.id)
            ).scalars()
        )


def test_crud_lifecycle_emits_exactly_one_event_per_write(client: TestClient) -> None:
    created = client.post(_url("projects"), json=_payload(f"{MARK} audit"))
    assert created.status_code == 201, created.text
    record = created.json()
    record_id = UUID(record["id"])

    patched = client.patch(
        _url("projects", record_id),
        json={"title": f"{MARK} audit edited"},
        headers={"If-Match": created.headers["etag"]},
    )
    assert patched.status_code == 200, patched.text

    deleted = client.delete(
        _url("projects", record_id),
        headers={"If-Match": patched.headers["etag"]},
    )
    assert deleted.status_code == 200, deleted.text

    events = _events(client, record_id)
    assert [event.action for event in events] == [
        "project.create",
        "project.update",
        "project.delete",
    ]
    assert all(event.target_type == "project" for event in events)
    assert all(event.workspace_id == WORKSPACE_ID for event in events)
    assert all(event.actor_id == DEV_USER_ID for event in events)
    assert all(event.actor_role == "owner" for event in events)
    assert all(event.source == "api" for event in events)
    assert all(event.request_id.startswith("req_") for event in events)
    assert all((event.person_snapshot or {}).get("name") == "Development User" for event in events)
    assert all(
        event.metadata_json == {"version": event.metadata_json["version"]} for event in events
    )

    create_event, update_event, delete_event = events
    assert create_event.before_hash is None
    assert create_event.after_hash is not None
    assert update_event.before_hash == create_event.after_hash
    assert update_event.after_hash is not None
    assert update_event.after_hash != update_event.before_hash
    assert "title" in update_event.changed_fields
    assert "version" in update_event.changed_fields
    assert delete_event.before_hash == update_event.after_hash
    assert "deleted_at" in delete_event.changed_fields


def test_rejected_write_emits_no_audit_event(client: TestClient) -> None:
    with _session(client) as session:
        before = session.execute(select(AuditEvent.id)).scalars().all()

    payload = _payload(f"{MARK} rejected")
    payload["targetDate"] = "2025-01-01"
    response = client.post(_url("projects"), json=payload)
    assert response.status_code == 422

    with _session(client) as session:
        after = session.execute(select(AuditEvent.id)).scalars().all()
    assert after == before


def test_audit_events_are_immutable_at_the_database(client: TestClient) -> None:
    created = client.post(_url("projects"), json=_payload(f"{MARK} immutable"))
    assert created.status_code == 201, created.text
    record_id = UUID(created.json()["id"])
    event_id = _events(client, record_id)[0].id

    engine = cast(Any, client.app).state.engine
    with engine.connect() as connection:
        with pytest.raises(DBAPIError):
            connection.execute(
                text("UPDATE audit_events SET action = 'tampered' WHERE id = :id"),
                {"id": event_id},
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("DELETE FROM audit_events WHERE id = :id"), {"id": event_id})
        connection.rollback()

    events = _events(client, record_id)
    assert len(events) == 1
    assert events[0].action == "project.create"


def test_audit_metadata_redacts_secret_names(client: TestClient) -> None:
    target_id = uuid4()
    with _session(client) as session:
        event = record_system_change(
            session,
            workspace_id=WORKSPACE_ID,
            action="retention.purge",
            target_type="retention",
            target_id=target_id,
            metadata={
                "apiKey": "sk-live-super-secret",
                "nested": {"accessToken": "tok_123", "count": 1},
            },
        )
        session.commit()
        event_id = event.id

    with _session(client) as session:
        stored = session.get(AuditEvent, event_id)
        assert stored is not None
        assert stored.metadata_json["apiKey"] == "[REDACTED]"
        assert stored.metadata_json["nested"]["accessToken"] == "[REDACTED]"
        assert stored.metadata_json["nested"]["count"] == 1
        serialized = canonical_json(stored.metadata_json)
        assert "sk-live" not in serialized
        assert "tok_123" not in serialized


def test_audit_event_failure_rolls_back_the_write(client: TestClient) -> None:
    """A failing audit insert must abort the domain write in the same transaction."""
    title = f"{MARK} rollback"
    payload = _payload(title)

    with _session(client) as session:
        session.execute(
            text(
                "CREATE OR REPLACE FUNCTION audit_events_fail_insert() RETURNS trigger "
                "LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'audit unavailable'; END; $$"
            )
        )
        session.execute(
            text(
                "CREATE TRIGGER audit_events_fail_insert BEFORE INSERT ON audit_events "
                "FOR EACH ROW EXECUTE FUNCTION audit_events_fail_insert()"
            )
        )
        session.commit()

    try:
        # The unhandled audit error surfaces as a server error. TestClient can
        # re-raise it instead of returning 500, so accept either shape.
        try:
            response = client.post(_url("projects"), json=payload)
            assert response.status_code == 500, response.text
        except DBAPIError:
            pass

        with _session(client) as session:
            remaining = session.execute(
                text("SELECT count(*) FROM projects WHERE title = :title"),
                {"title": title},
            ).scalar_one()
            assert remaining == 0
    finally:
        with _session(client) as session:
            session.execute(text("DROP TRIGGER IF EXISTS audit_events_fail_insert ON audit_events"))
            session.execute(text("DROP FUNCTION IF EXISTS audit_events_fail_insert()"))
            session.commit()
