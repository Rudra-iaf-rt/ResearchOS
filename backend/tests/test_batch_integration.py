"""Atomic multi-record batch mutation integration tests (WP-1).

Every test runs against PostgreSQL unless ``RESEARCHOS_TEST_DATABASE_URL`` is
unset. The batch endpoint is the only place the suite proves all-or-nothing
behaviour: independent HTTP calls are never treated as atomic.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.core.config import DEFAULT_DEV_USER_ID
from app.main import create_app
from app.models.audit import AuditEvent
from fastapi.testclient import TestClient
from psycopg.errors import DiskFull
from sqlalchemy import event, func, select, text

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000d2")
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


def _batch_url() -> str:
    return f"/api/v1/workspaces/{WORKSPACE_ID}/batch-mutations"


def _project_payload(title: str) -> dict[str, Any]:
    return {
        "title": title,
        "description": "batch",
        "objectives": ["objective"],
        "status": "active",
        "progress": 5,
        "tags": ["batch"],
        "startDate": "2026-01-01",
        "targetDate": "2026-12-31",
        "accent": "teal",
    }


def _task_payload(title: str, project_id: Any = None) -> dict[str, Any]:
    payload: dict[str, Any] = {"title": title, "status": "todo"}
    if project_id is not None:
        payload["projectId"] = project_id
    return payload


def _post_batch(
    client: TestClient,
    operations: list[dict[str, Any]],
    *,
    key: str | None = None,
) -> Any:
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.post(_batch_url(), json={"operations": operations}, headers=headers)


def _create(client: TestClient, collection: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = client.post(_url(collection), json=payload)
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _count(client: TestClient, collection: str, search: str) -> int:
    response = client.get(_url(collection), params={"search": search})
    assert response.status_code == 200, response.text
    return int(response.json()["totalItems"])


def _audit_count(client: TestClient) -> int:
    with _session(client) as session:
        return int(
            session.execute(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.workspace_id == WORKSPACE_ID)
            ).scalar_one()
        )


def test_batch_creates_parent_and_child_with_ref(client: TestClient) -> None:
    marker = f"{MARK} ref"
    response = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "projects",
                "clientRef": "p1",
                "data": _project_payload(f"{marker} project"),
            },
            {
                "op": "create",
                "collection": "tasks",
                "clientRef": "t1",
                "data": _task_payload(f"{marker} task", {"$ref": "p1"}),
            },
            {
                "op": "create",
                "collection": "milestones",
                "data": {
                    "projectId": {"$ref": "p1"},
                    "title": f"{marker} milestone",
                    "dueDate": "2026-06-01",
                },
            },
        ],
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [item["index"] for item in body["results"]] == [0, 1, 2]
    assert [item["collection"] for item in body["results"]] == [
        "projects",
        "tasks",
        "milestones",
    ]
    assert all(item["version"] == 1 for item in body["results"])

    project_id = body["results"][0]["id"]
    task_id = body["results"][1]["id"]
    assert body["results"][0]["clientRef"] == "p1"
    assert body["results"][1]["clientRef"] == "t1"

    task = client.get(_url("tasks", task_id))
    assert task.status_code == 200, task.text
    assert task.json()["projectId"] == project_id

    milestone = client.get(_url("milestones", body["results"][2]["id"]))
    assert milestone.status_code == 200, milestone.text
    assert milestone.json()["projectId"] == project_id

    # One audit event per committed operation, all in the batch transaction.
    assert _audit_count(client) >= 3


def test_batch_failure_on_first_operation_writes_nothing(client: TestClient) -> None:
    marker = f"{MARK} first"
    before = _audit_count(client)
    bad = _project_payload(f"{marker} bad")
    bad["targetDate"] = "2025-01-01"

    response = _post_batch(
        client,
        [
            {"op": "create", "collection": "projects", "data": bad},
            {
                "op": "create",
                "collection": "projects",
                "data": _project_payload(f"{marker} good"),
            },
        ],
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert _count(client, "projects", marker) == 0
    assert _audit_count(client) == before


def test_batch_failure_in_middle_rolls_back_earlier_create(client: TestClient) -> None:
    marker = f"{MARK} middle"
    before = _audit_count(client)
    response = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "projects",
                "data": _project_payload(f"{marker} project"),
            },
            {
                "op": "create",
                "collection": "tasks",
                "data": _task_payload(f"{marker} task", str(uuid4())),
            },
        ],
    )
    assert response.status_code == 422, response.text
    assert any(error["code"] == "INVALID_REFERENCE" for error in response.json()["errors"])
    assert _count(client, "projects", marker) == 0
    assert _count(client, "tasks", marker) == 0
    assert _audit_count(client) == before


def test_batch_failure_on_final_operation_rolls_back_updates(client: TestClient) -> None:
    created = _create(client, "projects", _project_payload(f"{MARK} final base"))
    project_id = created["id"]
    before_audit = _audit_count(client)

    response = _post_batch(
        client,
        [
            {
                "op": "update",
                "collection": "projects",
                "id": project_id,
                "ifMatch": '"1"',
                "data": {"title": f"{MARK} final edited"},
            },
            {
                "op": "delete",
                "collection": "projects",
                "id": str(uuid4()),
                "ifMatch": '"1"',
            },
        ],
    )
    assert response.status_code == 404, response.text

    fetched = client.get(_url("projects", project_id))
    assert fetched.status_code == 200
    assert fetched.json()["title"] == f"{MARK} final base"
    assert fetched.json()["version"] == 1
    assert _audit_count(client) == before_audit


def test_batch_version_conflict_rolls_back_earlier_create(client: TestClient) -> None:
    created = _create(client, "projects", _project_payload(f"{MARK} stale base"))
    project_id = created["id"]
    patch = client.patch(
        _url("projects", project_id),
        json={"progress": 40},
        headers={"If-Match": '"1"'},
    )
    assert patch.status_code == 200, patch.text

    marker = f"{MARK} sibling"
    before = _audit_count(client)
    response = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "projects",
                "data": _project_payload(f"{marker} sibling"),
            },
            {
                "op": "update",
                "collection": "projects",
                "id": project_id,
                "ifMatch": '"1"',
                "data": {"title": f"{marker} overwritten"},
            },
        ],
    )
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "VERSION_CONFLICT"
    assert _count(client, "projects", marker) == 0
    assert _audit_count(client) == before
    assert client.get(_url("projects", project_id)).json()["version"] == 2


def test_batch_update_and_delete_commit_together(client: TestClient) -> None:
    first = _create(client, "projects", _project_payload(f"{MARK} update me"))
    second = _create(client, "projects", _project_payload(f"{MARK} delete me"))

    response = _post_batch(
        client,
        [
            {
                "op": "update",
                "collection": "projects",
                "id": first["id"],
                "ifMatch": '"1"',
                "data": {"title": f"{MARK} updated"},
            },
            {
                "op": "delete",
                "collection": "projects",
                "id": second["id"],
                "ifMatch": '"1"',
            },
        ],
    )
    assert response.status_code == 200, response.text
    results = response.json()["results"]
    assert results[0]["version"] == 2
    assert results[1]["op"] == "delete"

    updated = client.get(_url("projects", first["id"]))
    assert updated.status_code == 200
    assert updated.json()["title"] == f"{MARK} updated"
    assert updated.json()["version"] == 2
    assert client.get(_url("projects", second["id"])).status_code == 404

    trash = client.get(_url("trash"), params={"search": f"{MARK} delete me"}).json()
    assert any(item["artifactId"] == second["id"] for item in trash["items"])


def test_batch_replay_returns_stored_response_without_duplicates(client: TestClient) -> None:
    marker = f"{MARK} replay"
    key = f"{MARK}-batch-replay"
    operations = [
        {
            "op": "create",
            "collection": "projects",
            "clientRef": "p1",
            "data": _project_payload(f"{marker} project"),
        },
        {
            "op": "create",
            "collection": "tasks",
            "data": _task_payload(f"{marker} task", {"$ref": "p1"}),
        },
    ]

    first = _post_batch(client, operations, key=key)
    assert first.status_code == 200, first.text

    replay = _post_batch(client, operations, key=key)
    assert replay.status_code == 200, replay.text
    assert replay.headers["idempotency-replayed"] == "true"
    assert replay.json() == first.json()

    assert _count(client, "projects", marker) == 1
    assert _count(client, "tasks", marker) == 1


def test_batch_replay_survives_application_restart(
    database_url: str,
    client: TestClient,
) -> None:
    """A committed batch response is durable, not held in process memory."""
    marker = f"{MARK} restart"
    key = f"{MARK}-batch-restart"
    operations = [
        {
            "op": "create",
            "collection": "projects",
            "clientRef": "p1",
            "data": _project_payload(f"{marker} project"),
        }
    ]
    first = _post_batch(client, operations, key=key)
    assert first.status_code == 200, first.text

    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=3,
        dev_workspace_id=WORKSPACE_ID,
        dev_workspace_ids=(WORKSPACE_ID,),
        dev_identity_autoprovision=True,
    )
    application = create_app(settings, db_probe=lambda: 0.1)
    with TestClient(application) as restarted:
        replay = restarted.post(
            _batch_url(),
            json={"operations": operations},
            headers={
                "Idempotency-Key": key,
            },
        )
        assert replay.status_code == 200, replay.text
        assert replay.headers["idempotency-replayed"] == "true"
        assert replay.json() == first.json()

    assert _count(client, "projects", marker) == 1


def test_batch_same_key_different_body_conflicts(client: TestClient) -> None:
    key = f"{MARK}-batch-reuse"
    first = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "projects",
                "data": _project_payload(f"{MARK} reuse one"),
            }
        ],
        key=key,
    )
    assert first.status_code == 200, first.text

    reused = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "projects",
                "data": _project_payload(f"{MARK} reuse two"),
            }
        ],
        key=key,
    )
    assert reused.status_code == 409, reused.text
    assert reused.json()["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert _count(client, "projects", f"{MARK} reuse") == 1


def test_failed_batch_does_not_poison_the_idempotency_key(client: TestClient) -> None:
    marker = f"{MARK} poison"
    key = f"{MARK}-batch-poison"
    bad = _project_payload(f"{marker} bad")
    bad["targetDate"] = "2025-01-01"

    failed = _post_batch(
        client,
        [{"op": "create", "collection": "projects", "data": bad}],
        key=key,
    )
    assert failed.status_code == 422, failed.text

    recovered = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "projects",
                "data": _project_payload(f"{marker} recovered"),
            }
        ],
        key=key,
    )
    assert recovered.status_code == 200, recovered.text
    assert recovered.headers.get("idempotency-replayed") is None
    assert _count(client, "projects", marker) == 1


def test_batch_rejects_read_only_collection(client: TestClient) -> None:
    response = _post_batch(
        client,
        [{"op": "create", "collection": "trash", "data": {"label": "nope"}}],
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "BAD_REQUEST"


def test_batch_rejects_duplicate_and_unknown_refs(client: TestClient) -> None:
    marker = f"{MARK} badref"
    duplicate = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "projects",
                "clientRef": "dup",
                "data": _project_payload(f"{marker} one"),
            },
            {
                "op": "create",
                "collection": "projects",
                "clientRef": "dup",
                "data": _project_payload(f"{marker} two"),
            },
        ],
    )
    assert duplicate.status_code == 422, duplicate.text
    assert any(error["code"] == "DUPLICATE_CLIENT_REF" for error in duplicate.json()["errors"])

    unknown = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "tasks",
                "data": _task_payload(f"{marker} task", {"$ref": "missing"}),
            }
        ],
    )
    assert unknown.status_code == 422, unknown.text
    assert any(error["code"] == "UNKNOWN_CLIENT_REF" for error in unknown.json()["errors"])
    assert _count(client, "projects", marker) == 0
    assert _count(client, "tasks", marker) == 0


def test_batch_requires_if_match_for_updates_and_deletes(client: TestClient) -> None:
    created = _create(client, "projects", _project_payload(f"{MARK} precondition"))
    response = _post_batch(
        client,
        [
            {
                "op": "update",
                "collection": "projects",
                "id": created["id"],
                "data": {"title": "x"},
            }
        ],
    )
    assert response.status_code == 428, response.text

    response = _post_batch(
        client,
        [{"op": "delete", "collection": "projects", "id": created["id"]}],
    )
    assert response.status_code == 428, response.text


def test_batch_size_limit_is_enforced(client: TestClient) -> None:
    operations = [
        {
            "op": "create",
            "collection": "projects",
            "data": _project_payload(f"{MARK} bulk {index}"),
        }
        for index in range(201)
    ]
    response = _post_batch(client, operations)
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"
    assert _count(client, "projects", f"{MARK} bulk") == 0


def test_batch_rejects_empty_operation_list(client: TestClient) -> None:
    response = client.post(_batch_url(), json={"operations": []})
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_batch_records_audit_actor_and_workspace(client: TestClient) -> None:
    marker = f"{MARK} audit actor"
    response = _post_batch(
        client,
        [
            {
                "op": "create",
                "collection": "projects",
                "data": _project_payload(marker),
            }
        ],
    )
    assert response.status_code == 200, response.text
    project_id = UUID(response.json()["results"][0]["id"])

    with _session(client) as session:
        rows = list(
            session.execute(
                select(AuditEvent).where(
                    AuditEvent.workspace_id == WORKSPACE_ID,
                    AuditEvent.target_id == project_id,
                )
            ).scalars()
        )
    assert len(rows) == 1
    assert rows[0].action == "project.create"
    assert rows[0].actor_id == DEV_USER_ID


def test_batch_recovers_after_simulated_disk_full(client: TestClient) -> None:
    marker = f"{MARK} simulated storage"
    fault_title = f"{marker} second"
    key = str(uuid4())
    operations = [
        {"op": "create", "collection": "projects", "data": _project_payload(title)}
        for title in (f"{marker} first", fault_title)
    ]
    engine = cast(Any, client.app).state.engine

    def fail_project_insert(_conn, cursor, statement, parameters, _context, _executemany):
        if statement.startswith("INSERT INTO projects") and parameters.get("title") == fault_title:
            cursor.execute("DO $$ BEGIN RAISE SQLSTATE '53100'; END $$")

    event.listen(engine, "before_cursor_execute", fail_project_insert)
    try:
        with pytest.raises(DiskFull):
            _post_batch(client, operations, key=key)
        assert _count(client, "projects", marker) == 0
    finally:
        event.remove(engine, "before_cursor_execute", fail_project_insert)

    response = _post_batch(client, operations, key=key)
    assert response.status_code == 200, response.text
    assert _count(client, "projects", marker) == 2
