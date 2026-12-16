"""Schema, foreign-key, and row-level-security integration tests.

These tests require a migrated PostgreSQL database and opt in through
``RESEARCHOS_TEST_DATABASE_URL``. The RLS test creates a non-superuser role so
PostgreSQL actually enforces the policies; the compose ``researchos`` user is a
superuser and would bypass RLS.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator

import pytest
from app import models  # noqa: F401  (registers all tables)
from app.db.base import Base
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError, IntegrityError

pytestmark = pytest.mark.integration

RLS_ROLE = "researchos_rls_test"
REQUIRED_TENANT_COLUMNS = {
    "id",
    "workspace_id",
    "created_at",
    "created_by",
    "updated_at",
    "updated_by",
    "version",
    "deleted_at",
    "deleted_by",
}
TENANT_TABLES = tuple(
    sorted(
        name
        for name, table in Base.metadata.tables.items()
        if "workspace_id" in table.c and name != "templates"
    )
)
RLS_TABLES = (*TENANT_TABLES, "templates")


@pytest.fixture(scope="module")
def engine(database_url: str) -> Iterator[Engine]:
    engine = create_engine(database_url)
    yield engine
    engine.dispose()


def _insert_user(conn, user_id: uuid.UUID) -> None:
    conn.execute(
        text("INSERT INTO users (id, name, email, initials) VALUES (:id, :name, :email, 'T')"),
        {"id": user_id, "name": "Test User", "email": f"{user_id}@example.test"},
    )


def _insert_workspace(conn, workspace_id: uuid.UUID, label: str) -> None:
    conn.execute(
        text(
            "INSERT INTO workspaces (id, name, slug, plan) VALUES (:id, :name, :slug, 'Academic')"
        ),
        {"id": workspace_id, "name": label, "slug": f"ws-{workspace_id}"},
    )


def _insert_project(conn, project_id: uuid.UUID, workspace_id: uuid.UUID, title: str) -> None:
    conn.execute(
        text(
            "INSERT INTO projects (id, workspace_id, title, start_date, target_date) "
            "VALUES (:id, :workspace_id, :title, CURRENT_DATE, CURRENT_DATE)"
        ),
        {"id": project_id, "workspace_id": workspace_id, "title": title},
    )


def _ensure_role(conn) -> None:
    conn.execute(
        text(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{RLS_ROLE}') THEN
                    CREATE ROLE {RLS_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS;
                END IF;
            END
            $$;
            """
        )
    )
    conn.execute(text(f"ALTER ROLE {RLS_ROLE} NOLOGIN NOSUPERUSER NOBYPASSRLS"))
    conn.execute(text(f"GRANT USAGE ON SCHEMA public TO {RLS_ROLE}"))
    conn.execute(
        text(f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {RLS_ROLE}")
    )


def _drop_role(conn) -> None:
    conn.execute(text(f"DROP OWNED BY {RLS_ROLE}"))
    conn.execute(text(f"DROP ROLE IF EXISTS {RLS_ROLE}"))


def test_tenant_table_count_is_complete() -> None:
    assert len(TENANT_TABLES) == 59
    assert {
        "datasets",
        "dataset_versions",
        "document_analyses",
        "document_analysis_fields",
        "document_embeddings",
        "document_metadata",
        "document_pages",
        "document_passages",
        "document_processing_runs",
        "document_references",
        "processing_jobs",
    }.issubset(TENANT_TABLES)
    assert "templates" in Base.metadata.tables


@pytest.mark.parametrize("table", TENANT_TABLES)
def test_tenant_tables_have_required_columns(engine: Engine, table: str) -> None:
    columns = {column["name"] for column in inspect(engine).get_columns(table)}

    assert columns >= REQUIRED_TENANT_COLUMNS


def test_templates_have_system_exception_columns(engine: Engine) -> None:
    columns = {column["name"] for column in inspect(engine).get_columns("templates")}

    assert {"id", "workspace_id", "is_system", "created_at", "version"} <= columns


def test_id_map_legacy_id_is_unique_per_workspace(engine: Engine) -> None:
    workspace_one, workspace_two = uuid.uuid4(), uuid.uuid4()
    try:
        with engine.begin() as conn:
            _insert_workspace(conn, workspace_one, "Map One")
            _insert_workspace(conn, workspace_two, "Map Two")
            for workspace in (workspace_one, workspace_two):
                conn.execute(
                    text(
                        "INSERT INTO id_map (workspace_id, collection, legacy_id, new_id) "
                        "VALUES (:workspace_id, 'projects', 'same-legacy', :new_id)"
                    ),
                    {"workspace_id": workspace, "new_id": uuid.uuid4()},
                )

        with engine.begin() as conn, pytest.raises(IntegrityError):
            conn.execute(
                text(
                    "INSERT INTO id_map (workspace_id, collection, legacy_id, new_id) "
                    "VALUES (:workspace_id, 'projects', 'same-legacy', :new_id)"
                ),
                {"workspace_id": workspace_one, "new_id": uuid.uuid4()},
            )
    finally:
        with engine.begin() as conn:
            conn.execute(
                text("DELETE FROM workspaces WHERE id IN (:a, :b)"),
                {"a": workspace_one, "b": workspace_two},
            )


def test_idempotency_key_scope_is_unique(engine: Engine) -> None:
    workspace, actor_one, actor_two = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    try:
        with engine.begin() as conn:
            _insert_user(conn, actor_one)
            _insert_user(conn, actor_two)
            _insert_workspace(conn, workspace, "Key Scope")
            for actor, path in ((actor_one, "/a"), (actor_two, "/a"), (actor_one, "/b")):
                conn.execute(
                    text(
                        "INSERT INTO idempotency_keys "
                        "(workspace_id, key, actor_id, method, path, request_hash, expires_at) "
                        "VALUES (:workspace_id, 'shared-key', :actor_id, 'POST', :path, "
                        ":request_hash, now() + interval '1 hour')"
                    ),
                    {
                        "workspace_id": workspace,
                        "actor_id": actor,
                        "path": path,
                        "request_hash": "a" * 64,
                    },
                )

        with engine.begin() as conn, pytest.raises(IntegrityError):
            conn.execute(
                text(
                    "INSERT INTO idempotency_keys "
                    "(workspace_id, key, actor_id, method, path, request_hash, expires_at) "
                    "VALUES (:workspace_id, 'shared-key', :actor_id, 'POST', '/a', "
                    ":request_hash, now() + interval '1 hour')"
                ),
                {
                    "workspace_id": workspace,
                    "actor_id": actor_one,
                    "request_hash": "b" * 64,
                },
            )
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM workspaces WHERE id = :id"), {"id": workspace})
            conn.execute(
                text("DELETE FROM users WHERE id IN (:a, :b)"),
                {"a": actor_one, "b": actor_two},
            )


def test_rls_is_enabled_and_forced_on_every_tenant_table(engine: Engine) -> None:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity "
                "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relname = ANY(:tables)"
            ),
            {"tables": list(RLS_TABLES)},
        ).all()
        policies = conn.execute(
            text(
                "SELECT tablename, count(*) FROM pg_policies "
                "WHERE schemaname = 'public' AND policyname = 'tenant_isolation' "
                "GROUP BY tablename"
            )
        ).all()

    state = {name: (enabled, forced) for name, enabled, forced in rows}
    assert len(state) == len(RLS_TABLES)
    assert all(state[name] == (True, True) for name in RLS_TABLES)
    policy_counts: dict[str, int] = {}
    for row in policies:
        policy_counts[str(row[0])] = int(row[1])
    assert policy_counts == dict.fromkeys(RLS_TABLES, 1)


def test_rls_blocks_cross_workspace_reads_and_writes(engine: Engine) -> None:
    user_one, workspace_one, project_one = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    user_two, workspace_two, project_two = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    system_template = uuid.uuid4()
    own_template = uuid.uuid4()
    own_project = uuid.uuid4()

    with engine.connect() as conn:
        try:
            _insert_user(conn, user_one)
            _insert_user(conn, user_two)
            _insert_workspace(conn, workspace_one, "Workspace One")
            _insert_workspace(conn, workspace_two, "Workspace Two")
            _insert_project(conn, project_one, workspace_one, "Project One")
            _insert_project(conn, project_two, workspace_two, "Project Two")
            conn.execute(
                text(
                    "INSERT INTO templates (id, kind, name, is_system) "
                    "VALUES (:id, 'project', 'System Template', true)"
                ),
                {"id": system_template},
            )
            conn.execute(
                text(
                    "INSERT INTO id_map (workspace_id, collection, legacy_id, new_id) "
                    "VALUES (:workspace_id, 'projects', 'legacy-one', :new_id)"
                ),
                {"workspace_id": workspace_one, "new_id": uuid.uuid4()},
            )
            conn.execute(
                text(
                    "INSERT INTO id_map (workspace_id, collection, legacy_id, new_id) "
                    "VALUES (:workspace_id, 'projects', 'legacy-one', :new_id)"
                ),
                {"workspace_id": workspace_two, "new_id": uuid.uuid4()},
            )
            conn.commit()

            _ensure_role(conn)
            conn.commit()

            conn.execute(text(f"SET ROLE {RLS_ROLE}"))
            conn.execute(
                text("SELECT set_config('app.workspace_id', :workspace, false)"),
                {"workspace": str(workspace_one)},
            )

            visible = set(conn.execute(text("SELECT id FROM projects")).scalars())
            assert visible == {project_one}
            assert set(conn.execute(text("SELECT workspace_id FROM id_map")).scalars()) == {
                workspace_one
            }
            assert (
                conn.execute(
                    text("SELECT count(*) FROM projects WHERE id = :id"), {"id": project_two}
                ).scalar_one()
                == 0
            )
            assert (
                conn.execute(
                    text("SELECT count(*) FROM templates WHERE id = :id"),
                    {"id": system_template},
                ).scalar_one()
                == 1
            )

            _insert_project(conn, own_project, workspace_one, "Own Project")
            conn.commit()

            with pytest.raises(DBAPIError):
                conn.execute(
                    text(
                        "INSERT INTO projects "
                        "(id, workspace_id, title, start_date, target_date) "
                        "VALUES (:id, :workspace_id, 'Foreign Project', CURRENT_DATE, CURRENT_DATE)"
                    ),
                    {"id": uuid.uuid4(), "workspace_id": workspace_two},
                )
            conn.rollback()

            with pytest.raises(DBAPIError):
                conn.execute(
                    text(
                        "INSERT INTO id_map (workspace_id, collection, legacy_id, new_id) "
                        "VALUES (:workspace_id, 'projects', 'foreign', :new_id)"
                    ),
                    {"workspace_id": workspace_two, "new_id": uuid.uuid4()},
                )
            conn.rollback()

            update_result = conn.execute(
                text("UPDATE projects SET title = 'Hijacked' WHERE id = :id"),
                {"id": project_two},
            )
            delete_result = conn.execute(
                text("DELETE FROM projects WHERE id = :id"), {"id": project_two}
            )
            assert update_result.rowcount == 0
            assert delete_result.rowcount == 0

            id_map_update = conn.execute(
                text("UPDATE id_map SET legacy_id = 'hijacked' WHERE workspace_id = :workspace_id"),
                {"workspace_id": workspace_two},
            )
            id_map_delete = conn.execute(
                text("DELETE FROM id_map WHERE workspace_id = :workspace_id"),
                {"workspace_id": workspace_two},
            )
            assert id_map_update.rowcount == 0
            assert id_map_delete.rowcount == 0

            with pytest.raises(DBAPIError):
                conn.execute(
                    text(
                        "INSERT INTO templates (id, kind, name, is_system) "
                        "VALUES (:id, 'project', 'Global Template', true)"
                    ),
                    {"id": uuid.uuid4()},
                )
            conn.rollback()

            conn.execute(
                text(
                    "INSERT INTO templates (id, workspace_id, kind, name, is_system) "
                    "VALUES (:id, :workspace_id, 'project', 'Own Template', false)"
                ),
                {"id": own_template, "workspace_id": workspace_one},
            )
            conn.commit()

            conn.execute(text("RESET ROLE"))
            conn.commit()
        finally:
            try:
                conn.rollback()
                conn.execute(text("RESET ROLE"))
                conn.commit()
            except DBAPIError:
                conn.rollback()

            for template_id in (system_template, own_template):
                conn.execute(text("DELETE FROM templates WHERE id = :id"), {"id": template_id})
            for project_id in (project_one, project_two, own_project):
                conn.execute(text("DELETE FROM projects WHERE id = :id"), {"id": project_id})
            for workspace_id in (workspace_one, workspace_two):
                conn.execute(text("DELETE FROM workspaces WHERE id = :id"), {"id": workspace_id})
            for user_id in (user_one, user_two):
                conn.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
            conn.commit()

            try:
                _drop_role(conn)
                conn.commit()
            except DBAPIError:
                conn.rollback()


def test_foreign_keys_reject_dangling_references(engine: Engine) -> None:
    workspace_id = uuid.uuid4()
    project_id = uuid.uuid4()
    task_id = uuid.uuid4()

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            with pytest.raises(IntegrityError), conn.begin_nested():
                _insert_project(conn, project_id, uuid.uuid4(), "Dangling")

            _insert_workspace(conn, workspace_id, "FK Workspace")
            _insert_project(conn, project_id, workspace_id, "Valid Project")

            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(
                    text(
                        "INSERT INTO tasks (id, workspace_id, title, project_id) "
                        "VALUES (:id, :workspace_id, 'Dangling Task', :project_id)"
                    ),
                    {
                        "id": task_id,
                        "workspace_id": workspace_id,
                        "project_id": uuid.uuid4(),
                    },
                )
        finally:
            transaction.rollback()


def test_audit_columns_and_version_have_database_defaults(engine: Engine) -> None:
    workspace_id = uuid.uuid4()
    project_id = uuid.uuid4()

    with engine.connect() as conn:
        transaction = conn.begin()
        try:
            _insert_workspace(conn, workspace_id, "Defaults Workspace")
            _insert_project(conn, project_id, workspace_id, "Defaults Project")
            row = conn.execute(
                text(
                    "SELECT version, created_at, updated_at, deleted_at "
                    "FROM projects WHERE id = :id"
                ),
                {"id": project_id},
            ).one()
        finally:
            transaction.rollback()

    assert row.version == 1
    assert row.created_at is not None
    assert row.updated_at is not None
    assert row.deleted_at is None
