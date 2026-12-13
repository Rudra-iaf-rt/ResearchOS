"""Append-only audit ledger with no routine trigger disable (E-10)."""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engine(database_url: str) -> Iterator[Engine]:
    engine = create_engine(database_url)
    yield engine
    engine.dispose()


def _insert_user(conn, user_id: uuid.UUID) -> None:
    conn.execute(
        text("INSERT INTO users (id, name, email, initials) VALUES (:id, 'Ledger', :email, 'L')"),
        {"id": user_id, "email": f"{user_id}@example.test"},
    )


def _insert_workspace(conn, workspace_id: uuid.UUID) -> None:
    conn.execute(
        text(
            "INSERT INTO workspaces (id, name, slug, plan) "
            "VALUES (:id, 'Ledger Workspace', :slug, 'Academic')"
        ),
        {"id": workspace_id, "slug": f"ledger-{workspace_id}"},
    )


def _insert_audit_event(
    conn,
    *,
    workspace_id: uuid.UUID,
    actor_id: uuid.UUID,
    event_id: uuid.UUID,
) -> None:
    conn.execute(
        text(
            "INSERT INTO audit_events "
            "(id, workspace_id, actor_id, actor_role, action, target_type, target_id, "
            "created_by, updated_by) "
            "VALUES (:id, :workspace_id, :actor_id, 'owner', 'workspace.updated', "
            "'workspace', :workspace_id, :actor_id, :actor_id)"
        ),
        {
            "id": event_id,
            "workspace_id": workspace_id,
            "actor_id": actor_id,
        },
    )


def test_append_only_trigger_is_installed_and_enabled(engine: Engine) -> None:
    with engine.connect() as conn:
        trigger = conn.execute(
            text(
                "SELECT tgenabled FROM pg_trigger "
                "WHERE tgname = 'audit_events_append_only' "
                "AND tgrelid = 'audit_events'::regclass"
            )
        ).scalar_one_or_none()

    assert trigger == "O"


def test_ledger_rejects_update_and_delete(engine: Engine) -> None:
    workspace_id, actor_id, event_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            _insert_user(conn, actor_id)
            _insert_workspace(conn, workspace_id)
            _insert_audit_event(
                conn,
                workspace_id=workspace_id,
                actor_id=actor_id,
                event_id=event_id,
            )

            with pytest.raises(DBAPIError, match="append-only"), conn.begin_nested():
                conn.execute(
                    text("UPDATE audit_events SET action = 'tampered' WHERE id = :id"),
                    {"id": event_id},
                )
            with pytest.raises(DBAPIError, match="append-only"), conn.begin_nested():
                conn.execute(
                    text("DELETE FROM audit_events WHERE id = :id"),
                    {"id": event_id},
                )
        finally:
            transaction.rollback()


def test_actor_delete_succeeds_without_mutating_the_ledger(engine: Engine) -> None:
    workspace_id, actor_id, event_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            _insert_user(conn, actor_id)
            _insert_workspace(conn, workspace_id)
            _insert_audit_event(
                conn,
                workspace_id=workspace_id,
                actor_id=actor_id,
                event_id=event_id,
            )

            # Before WP-6 this cascaded into ``SET NULL`` updates on the ledger
            # and the append-only trigger aborted the user delete.
            conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": actor_id})

            row = conn.execute(
                text("SELECT actor_id, created_by FROM audit_events WHERE id = :id"),
                {"id": event_id},
            ).one()
            assert row.actor_id == actor_id
            assert row.created_by == actor_id
        finally:
            transaction.rollback()


def test_workspace_delete_is_restricted_not_cascaded(engine: Engine) -> None:
    workspace_id, actor_id, event_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            _insert_user(conn, actor_id)
            _insert_workspace(conn, workspace_id)
            _insert_audit_event(
                conn,
                workspace_id=workspace_id,
                actor_id=actor_id,
                event_id=event_id,
            )

            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text("DELETE FROM workspaces WHERE id = :id"),
                    {"id": workspace_id},
                )

            assert (
                conn.execute(
                    text("SELECT count(*) FROM audit_events WHERE id = :id"),
                    {"id": event_id},
                ).scalar_one()
                == 1
            )
        finally:
            transaction.rollback()


def test_ledger_foreign_keys_do_not_reference_users(engine: Engine) -> None:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.conname, c.confdeltype FROM pg_constraint c "
                "WHERE c.conrelid = 'audit_events'::regclass AND c.contype = 'f'"
            )
        )
        constraints: dict[str, str] = dict(rows.tuples().all())

    assert constraints["fk_audit_events_workspace_id_workspaces"] == "r"
    assert not any(name.endswith("_by_users") for name in constraints)
