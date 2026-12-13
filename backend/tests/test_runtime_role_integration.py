"""Exercise real API and raw SQL connections authenticated as the runtime role."""

import os
from uuid import uuid4

import pytest
from app.db.bootstrap import ensure_dev_identity
from app.db.roles import verify_runtime_role
from app.db.session import build_engine
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration


def test_runtime_login_enforces_rls_and_cannot_modify_schema(database_url: str) -> None:
    runtime_url = os.environ.get("RESEARCHOS_RUNTIME_TEST_DATABASE_URL")
    if not runtime_url:
        pytest.skip("RESEARCHOS_RUNTIME_TEST_DATABASE_URL is not set")

    a, b = uuid4(), uuid4()
    settings = build_test_settings(
        database_url=runtime_url,
        database_pool_size=1,
        database_pool_overflow=0,
        database_require_runtime_role=True,
        dev_workspace_id=a,
        dev_workspace_ids=(a, b),
    )
    seed_settings = build_test_settings(
        database_url=database_url,
        dev_workspace_id=a,
        dev_workspace_ids=(a, b),
        dev_identity_autoprovision=True,
    )
    migrator = build_engine(seed_settings)
    try:
        assert ensure_dev_identity(migrator, seed_settings)
        with migrator.connect() as connection:
            owner = connection.scalar(text("SELECT session_user"))
            with pytest.raises(RuntimeError, match="non-owner runtime role"):
                verify_runtime_role(connection)
    finally:
        migrator.dispose()

    app = create_app(settings)
    with TestClient(app) as client:
        ids = []
        for workspace in (a, b):
            response = client.post(
                f"/api/v1/workspaces/{workspace}/projects",
                headers={"X-Workspace-Id": str(workspace)},
                json={
                    "title": f"RLS project {workspace}",
                    "startDate": "2026-01-01",
                    "targetDate": "2026-12-31",
                },
            )
            assert response.status_code == 201, response.text
            ids.append(response.json()["id"])

        foreign = client.get(
            f"/api/v1/workspaces/{a}/projects/{ids[1]}",
            headers={"X-Workspace-Id": str(a)},
        )
        assert foreign.status_code == 404

        with app.state.engine.begin() as connection:
            assert connection.scalar(text("SELECT session_user")) != owner
            assert connection.scalar(text("SELECT current_user = session_user")) is True
            assert connection.scalar(text("SELECT count(*) FROM projects")) == 0
            connection.execute(
                text("SELECT set_config('app.workspace_id', :workspace, true)"),
                {"workspace": str(a)},
            )
            visible_ids = connection.scalars(text("SELECT id FROM projects"))
            assert [str(value) for value in visible_ids] == [ids[0]]
            assert (
                connection.execute(
                    text("UPDATE projects SET title = title WHERE id = :id RETURNING id"),
                    {"id": ids[1]},
                ).first()
                is None
            )
            assert (
                connection.execute(
                    text("DELETE FROM projects WHERE id = :id RETURNING id"),
                    {"id": ids[1]},
                ).first()
                is None
            )
            with pytest.raises(DBAPIError) as rejected, connection.begin_nested():
                connection.execute(
                    text("UPDATE projects SET workspace_id = :target WHERE id = :id"),
                    {"target": str(b), "id": ids[0]},
                )
            assert getattr(rejected.value.orig, "sqlstate", None) == "42501"

            for statement in (
                "ALTER TABLE projects DISABLE ROW LEVEL SECURITY",
                "DELETE FROM audit_events",
                "SELECT * FROM alembic_version",
                "SELECT * FROM users",
            ):
                with pytest.raises(DBAPIError) as denied, connection.begin_nested():
                    connection.execute(text(statement))
                assert getattr(denied.value.orig, "sqlstate", None) == "42501"

        with app.state.engine.connect() as connection:
            assert connection.scalar(text("SELECT count(*) FROM projects")) == 0
