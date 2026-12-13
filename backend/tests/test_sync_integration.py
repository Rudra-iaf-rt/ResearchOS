"""Cursor-based sync contract integration tests (Phase 8.1 WP-5).

Skipped unless ``RESEARCHOS_TEST_DATABASE_URL`` points at a PostgreSQL instance
with the Phase 8 schema. Each module run uses fresh workspace ids so the
append-only audit ledger from earlier runs never affects a cursor assertion.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.api.sync import SYNC_PATHS, SYNC_SPECS, decode_cursor, encode_cursor
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_A = uuid4()
WORKSPACE_B = uuid4()
MARK = uuid4().hex[:8]


def _app(database_url: str, workspace_id: UUID) -> TestClient:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=3,
        dev_workspace_id=workspace_id,
        dev_workspace_ids=(WORKSPACE_A, WORKSPACE_B),
        dev_identity_autoprovision=True,
    )
    return TestClient(create_app(settings, db_probe=lambda: 0.1))


@pytest.fixture(scope="module")
def client(database_url: str) -> Iterator[TestClient]:
    with _app(database_url, WORKSPACE_A) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def other_client(database_url: str) -> Iterator[TestClient]:
    with _app(database_url, WORKSPACE_B) as test_client:
        yield test_client


def _project_payload(title: str) -> dict[str, Any]:
    return {
        "title": title,
        "description": "sync contract",
        "objectives": ["checkpoint"],
        "status": "active",
        "progress": 5,
        "tags": ["sync"],
        "startDate": "2026-01-01",
        "targetDate": "2026-12-31",
        "accent": "teal",
    }


def _url(collection: str, workspace: UUID = WORKSPACE_A) -> str:
    return f"/api/v1/workspaces/{workspace}/{collection}"


def _create_project(
    client: TestClient,
    title: str,
    workspace: UUID = WORKSPACE_A,
) -> dict[str, Any]:
    response = client.post(_url("projects", workspace), json=_project_payload(title))
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _changes(
    client: TestClient,
    *,
    cursor: str | None = None,
    workspace: UUID = WORKSPACE_A,
) -> dict[str, Any]:
    params = {"cursor": cursor} if cursor else {}
    response = client.get(f"{_url('sync', workspace)}", params=params)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def _snapshot(client: TestClient, workspace: UUID = WORKSPACE_A) -> dict[str, Any]:
    response = client.get(f"{_url('sync', workspace)}/snapshot")
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def test_change_feed_cursor_checkpoint_update_and_delete(client: TestClient) -> None:
    project = _create_project(client, f"{MARK} cursor")
    project_id = project["id"]

    first = _changes(client)
    assert first["hasMore"] is False
    created = [
        change
        for change in first["changes"]
        if change["collection"] == "projects" and change["id"] == project_id
    ]
    assert len(created) == 1
    assert created[0]["operation"] == "upsert"
    assert created[0]["version"] == 1
    assert created[0]["record"]["title"] == f"{MARK} cursor"
    cursor = first["cursor"]
    position = decode_cursor(cursor, WORKSPACE_A)
    assert encode_cursor(WORKSPACE_A, *position) == cursor

    # A checkpoint at the current position replays nothing.
    quiet = _changes(client, cursor=cursor)
    assert quiet["changes"] == []
    assert quiet["cursor"] == cursor
    assert quiet["hasMore"] is False

    patched = client.patch(
        f"{_url('projects')}/{project_id}",
        json={"title": f"{MARK} cursor edited"},
        headers={"If-Match": '"1"'},
    )
    assert patched.status_code == 200, patched.text

    delta = _changes(client, cursor=cursor)
    updated = [
        change
        for change in delta["changes"]
        if change["collection"] == "projects" and change["id"] == project_id
    ]
    assert len(updated) == 1
    assert updated[0]["operation"] == "upsert"
    assert updated[0]["version"] == 2
    assert updated[0]["record"]["title"] == f"{MARK} cursor edited"
    cursor = delta["cursor"]

    deleted = client.delete(
        f"{_url('projects')}/{project_id}",
        headers={"If-Match": '"2"'},
    )
    assert deleted.status_code == 200, deleted.text

    tombstones = _changes(client, cursor=cursor)
    removed = [
        change
        for change in tombstones["changes"]
        if change["collection"] == "projects" and change["id"] == project_id
    ]
    assert len(removed) == 1
    assert removed[0]["operation"] == "delete"
    assert removed[0]["record"] is None

    # Applying the delete and saving the new checkpoint is idempotent.
    replay = _changes(client, cursor=tombstones["cursor"])
    assert replay["changes"] == []
    assert replay["cursor"] == tombstones["cursor"]


def test_snapshot_resync_returns_live_rows_and_a_continuation_cursor(
    client: TestClient,
) -> None:
    project = _create_project(client, f"{MARK} snapshot")
    project_id = project["id"]

    snapshot = _snapshot(client)
    rows = snapshot["collections"]["projects"]
    assert any(row["id"] == project_id for row in rows)
    assert set(snapshot["collections"]) == SYNC_PATHS
    cursor = snapshot["cursor"]

    # A change committed after the snapshot is replayed by the normal feed,
    # which is why the snapshot cursor must be captured before the row read.
    patched = client.patch(
        f"{_url('projects')}/{project_id}",
        json={"title": f"{MARK} snapshot edited"},
        headers={"If-Match": '"1"'},
    )
    assert patched.status_code == 200, patched.text

    delta = _changes(client, cursor=cursor)
    changed = [
        change
        for change in delta["changes"]
        if change["collection"] == "projects" and change["id"] == project_id
    ]
    assert len(changed) == 1
    assert changed[0]["record"]["title"] == f"{MARK} snapshot edited"


def test_invalid_cursor_requires_a_snapshot_resync(client: TestClient) -> None:
    response = client.get(_url("sync"), params={"cursor": "not-a-cursor"})
    assert response.status_code == 400
    problem = response.json()
    assert problem["code"] == "BAD_REQUEST"
    assert problem["errors"][0]["code"] == "INVALID_CURSOR"


def test_sync_is_workspace_scoped(
    client: TestClient,
    other_client: TestClient,
) -> None:
    project = _create_project(client, f"{MARK} scoped")
    other = _create_project(other_client, f"{MARK} other", WORKSPACE_B)

    mine = _changes(client)
    ids = {change["id"] for change in mine["changes"]}
    assert project["id"] in ids
    assert other["id"] not in ids

    theirs = _changes(other_client, workspace=WORKSPACE_B)
    other_ids = {change["id"] for change in theirs["changes"]}
    assert other["id"] in other_ids
    assert project["id"] not in other_ids

    foreign_snapshot = other_client.get(_url("sync", WORKSPACE_A))
    assert foreign_snapshot.status_code == 404


def test_cursor_survives_out_of_order_commits(client: TestClient, database_url: str) -> None:
    early = _create_project(client, f"{MARK} early")
    late = _create_project(client, f"{MARK} late")
    baseline = _snapshot(client)["cursor"]
    engine = create_engine(database_url)

    def stage_change(connection: Any, project_id: str, title: str, date: str) -> None:
        connection.execute(
            text("UPDATE projects SET title = :title, version = version + 1 WHERE id = :id"),
            {"title": title, "id": project_id},
        )
        connection.execute(
            text("""
                INSERT INTO audit_events
                    (id, workspace_id, actor_id, actor_role, action, target_type,
                     target_id, occurred_at)
                VALUES (:id, :workspace, :actor, 'owner', 'project.update', 'project',
                        :project, CAST(:occurred AS timestamptz))
            """),
            {
                "id": uuid4(),
                "workspace": WORKSPACE_A,
                "actor": uuid4(),
                "project": project_id,
                "occurred": date,
            },
        )

    try:
        with engine.begin() as first:
            stage_change(first, early["id"], "Early transaction", "2026-12-13T10:01:00Z")
            with engine.begin() as second:
                stage_change(second, late["id"], "Late transaction", "2026-12-13T10:02:00Z")
            # The later transaction has committed while the earlier one is still open.
            pending = _changes(client, cursor=baseline)
            assert pending["changes"] == []
            assert pending["cursor"] == baseline
            snapshot = _snapshot(client)
            titles = {row["id"]: row["title"] for row in snapshot["collections"]["projects"]}
            assert titles[late["id"]] == "Late transaction"
            assert titles[early["id"]] == early["title"]

        for cursor in (pending["cursor"], snapshot["cursor"]):
            response = client.get(_url("sync"), params={"cursor": cursor, "limit": 1})
            assert response.status_code == 200, response.text
            page = response.json()
            assert page["hasMore"] is True
            assert [change["id"] for change in page["changes"]] == [early["id"]]
            final = _changes(client, cursor=page["cursor"])
            assert [change["id"] for change in final["changes"]] == [late["id"]]
            assert final["hasMore"] is False
    finally:
        engine.dispose()


def test_checkpoint_cannot_be_used_in_a_different_workspace(
    client: TestClient, other_client: TestClient
) -> None:
    cursor = _snapshot(client)["cursor"]
    response = other_client.get(_url("sync", WORKSPACE_B), params={"cursor": cursor})
    assert response.status_code == 400
    assert response.json()["errors"][0]["code"] == "INVALID_CURSOR"


def test_sync_scope_is_exactly_the_writable_collection_matrix() -> None:
    assert len(SYNC_SPECS) == 20
    assert {spec.path for spec in SYNC_SPECS} == set(SYNC_PATHS)
    assert "trash" not in SYNC_PATHS
    assert len({spec.audit_type for spec in SYNC_SPECS}) == len(SYNC_SPECS)
