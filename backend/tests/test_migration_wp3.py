"""WP-3 migration/backfill tests against a disposable PostgreSQL database.

These tests are skipped unless ``RESEARCHOS_MIGRATION_TEST_DATABASE_URL`` points
at a database that may be destroyed. They never target the shared test or live
database. The guard below refuses a URL whose database name does not clearly
identify it as disposable.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

pytestmark = pytest.mark.integration

BACKEND = Path(__file__).resolve().parents[1]
PRE_WP3 = "e9b2d7c4a110"


def _migration_url() -> str:
    url = os.environ.get("RESEARCHOS_MIGRATION_TEST_DATABASE_URL")
    if not url:
        pytest.skip("RESEARCHOS_MIGRATION_TEST_DATABASE_URL is not set")
    shared = os.environ.get("RESEARCHOS_TEST_DATABASE_URL")
    if shared and url == shared:
        pytest.skip("migration test URL must not be the shared test database")
    database = make_url(url).database or ""
    if "migration" not in database and "wp3" not in database:
        pytest.skip("migration test database name must contain 'migration' or 'wp3'")
    return url


def _alembic(url: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["RESEARCHOS_DATABASE_URL"] = url
    environment["RESEARCHOS_ENVIRONMENT"] = "test"
    environment["RESEARCHOS_LOG_LEVEL"] = "CRITICAL"
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env=environment,
        capture_output=True,
        text=True,
        check=check,
    )


def _reset_schema(url: str) -> None:
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            connection.execute(text("DROP SCHEMA public CASCADE"))
            connection.execute(text("CREATE SCHEMA public"))
    finally:
        engine.dispose()


@pytest.fixture
def migration_url() -> Iterator[str]:
    url = _migration_url()
    _reset_schema(url)
    try:
        yield url
    finally:
        _reset_schema(url)


def _seed_pre_wp3(url: str) -> dict[str, object]:
    ids: dict[str, object] = {
        "workspace_a": uuid4(),
        "workspace_b": uuid4(),
        "user": uuid4(),
        "project_a": uuid4(),
        "project_b": uuid4(),
        "document": uuid4(),
        "artifact_version": uuid4(),
        "template": uuid4(),
        "member": uuid4(),
    }
    engine = create_engine(url)
    try:
        with engine.begin() as connection:
            for key, label in (("workspace_a", "A"), ("workspace_b", "B")):
                connection.execute(
                    text(
                        "INSERT INTO workspaces (id, name, slug, plan) "
                        "VALUES (:id, :name, :slug, 'team')"
                    ),
                    {
                        "id": ids[key],
                        "name": f"Migration {label}",
                        "slug": f"migration-{ids[key]}",
                    },
                )
            connection.execute(
                text(
                    "INSERT INTO users (id, name, email, initials) "
                    "VALUES (:id, 'Migration User', :email, 'MU')"
                ),
                {"id": ids["user"], "email": f"{ids['user']}@example.test"},
            )
            for key, workspace_key in (
                ("project_a", "workspace_a"),
                ("project_b", "workspace_b"),
            ):
                connection.execute(
                    text(
                        "INSERT INTO projects "
                        "(id, workspace_id, title, start_date, target_date) "
                        "VALUES (:id, :workspace_id, 'Migration Project', "
                        "CURRENT_DATE, CURRENT_DATE)"
                    ),
                    {"id": ids[key], "workspace_id": ids[workspace_key]},
                )
            connection.execute(
                text(
                    "INSERT INTO artifact_versions "
                    "(id, workspace_id, artifact_type, artifact_id, version_number) "
                    "VALUES (:id, :workspace_id, 'document', :artifact_id, 1)"
                ),
                {
                    "id": ids["artifact_version"],
                    "workspace_id": ids["workspace_a"],
                    "artifact_id": ids["document"],
                },
            )
            connection.execute(
                text(
                    "INSERT INTO templates (id, workspace_id, kind, name, is_system) "
                    "VALUES (:id, :workspace_id, 'project', 'Owned Template', false)"
                ),
                {"id": ids["template"], "workspace_id": ids["workspace_a"]},
            )
            connection.execute(
                text(
                    "INSERT INTO workspace_members "
                    "(id, workspace_id, user_id, name, email, initials, role) "
                    "VALUES (:id, :workspace_id, :user_id, 'Migration User', "
                    "'migration@example.test', 'MU', 'owner')"
                ),
                {
                    "id": ids["member"],
                    "workspace_id": ids["workspace_a"],
                    "user_id": ids["user"],
                },
            )

            mappings = (
                ("projects", "legacy-project-a", ids["project_a"]),
                ("projects", "legacy-project-b", ids["project_b"]),
                ("documents", "legacy-document-a", ids["document"]),
                ("users", "legacy-user-a", ids["user"]),
                ("templates", "legacy-template-a", ids["template"]),
            )
            for collection, legacy_id, new_id in mappings:
                connection.execute(
                    text(
                        "INSERT INTO id_map (collection, legacy_id, new_id) "
                        "VALUES (:collection, :legacy_id, :new_id)"
                    ),
                    {
                        "collection": collection,
                        "legacy_id": legacy_id,
                        "new_id": new_id,
                    },
                )
    finally:
        engine.dispose()
    return ids


def test_backfill_preserves_rows_and_assigns_one_workspace(migration_url: str) -> None:
    _alembic(migration_url, "upgrade", PRE_WP3)
    ids = _seed_pre_wp3(migration_url)

    _alembic(migration_url, "upgrade", "head")

    engine = create_engine(migration_url)
    try:
        with engine.connect() as connection:
            rows = connection.execute(
                text(
                    "SELECT collection, legacy_id, workspace_id FROM id_map "
                    "ORDER BY collection, legacy_id"
                )
            ).all()
            assigned = {(collection, legacy): workspace for collection, legacy, workspace in rows}
            assert assigned == {
                ("documents", "legacy-document-a"): ids["workspace_a"],
                ("projects", "legacy-project-a"): ids["workspace_a"],
                ("projects", "legacy-project-b"): ids["workspace_b"],
                ("templates", "legacy-template-a"): ids["workspace_a"],
                ("users", "legacy-user-a"): ids["workspace_a"],
            }
            assert len(rows) == 5

            constraints = set(
                connection.execute(
                    text(
                        "SELECT conname FROM pg_constraint "
                        "WHERE conrelid = 'id_map'::regclass"
                    )
                ).scalars()
            )
            assert "uq_id_map_workspace_collection_legacy" in constraints
            assert "uq_id_map_legacy" not in constraints
            assert connection.execute(
                text(
                    "SELECT relrowsecurity, relforcerowsecurity "
                    "FROM pg_class WHERE relname = 'id_map'"
                )
            ).one() == (True, True)
    finally:
        engine.dispose()

    _alembic(migration_url, "downgrade", PRE_WP3)

    engine = create_engine(migration_url)
    try:
        with engine.connect() as connection:
            columns = set(
                connection.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'id_map'"
                    )
                ).scalars()
            )
            assert "workspace_id" not in columns
            assert connection.execute(text("SELECT count(*) FROM id_map")).scalar_one() == 5
    finally:
        engine.dispose()


def test_unassignable_mapping_aborts_before_ddl(migration_url: str) -> None:
    _alembic(migration_url, "upgrade", PRE_WP3)
    system_template = uuid4()
    engine = create_engine(migration_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO templates (id, kind, name, is_system) "
                    "VALUES (:id, 'project', 'System Template', true)"
                ),
                {"id": system_template},
            )
            connection.execute(
                text(
                    "INSERT INTO id_map (collection, legacy_id, new_id) "
                    "VALUES ('templates', 'legacy-system-template', :id)"
                ),
                {"id": system_template},
            )
    finally:
        engine.dispose()

    failed = _alembic(migration_url, "upgrade", "head", check=False)
    assert failed.returncode != 0
    output = f"{failed.stdout}\n{failed.stderr}"
    assert "cannot assign exactly one workspace" in output

    engine = create_engine(migration_url)
    try:
        with engine.connect() as connection:
            columns = set(
                connection.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'id_map'"
                    )
                ).scalars()
            )
            assert "workspace_id" not in columns
            assert connection.execute(text("SELECT count(*) FROM id_map")).scalar_one() == 1
    finally:
        engine.dispose()
