"""Workspace-scoped CRUD and list-contract integration tests.

Skipped unless ``RESEARCHOS_TEST_DATABASE_URL`` points at a PostgreSQL instance
with the Phase 8 schema. The development identity is provisioned automatically
by the application lifespan, so every write below is a real database round trip.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.core.config import DEFAULT_DEV_USER_ID
from app.main import create_app
from app.models.projects import Project, ProjectMember
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000b1")
OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000b2")
DEV_USER_ID = DEFAULT_DEV_USER_ID
MARK = uuid4().hex[:8]


@pytest.fixture(scope="module")
def client(database_url: str) -> Iterator[TestClient]:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=3,
        dev_workspace_id=WORKSPACE_ID,
        dev_workspace_ids=(WORKSPACE_ID, OTHER_WORKSPACE_ID),
        dev_identity_autoprovision=True,
    )
    application = create_app(settings, db_probe=lambda: 0.1)
    with TestClient(application) as test_client:
        yield test_client


def _url(collection: str, record_id: object | None = None, workspace: UUID = WORKSPACE_ID) -> str:
    base = f"/api/v1/workspaces/{workspace}/{collection}"
    return base if record_id is None else f"{base}/{record_id}"


def _create(client: TestClient, collection: str, payload: dict[str, Any]) -> dict[str, Any]:
    response = client.post(_url(collection), json=payload)
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _project_payload(title: str, *, status: str = "active") -> dict[str, Any]:
    return {
        "title": title,
        "description": "integration",
        "objectives": ["objective"],
        "status": status,
        "progress": 5,
        "tags": ["integration"],
        "startDate": "2026-01-01",
        "targetDate": "2026-12-31",
        "accent": "teal",
    }


def test_project_crud_lifecycle_and_trash(client: TestClient) -> None:
    title = f"{MARK} lifecycle"
    created = _create(client, "projects", _project_payload(title))
    project_id = created["id"]

    assert created["workspaceId"] == str(WORKSPACE_ID)
    assert created["createdBy"] == str(DEV_USER_ID)
    assert created["updatedBy"] == str(DEV_USER_ID)
    assert created["version"] == 1

    fetched = client.get(_url("projects", project_id))
    assert fetched.status_code == 200
    assert fetched.headers["etag"] == '"1"'
    assert fetched.json()["title"] == title

    patched = client.patch(
        _url("projects", project_id),
        json={"title": f"{title} edited"},
        headers={"If-Match": fetched.headers["etag"]},
    )
    assert patched.status_code == 200
    assert patched.headers["etag"] == '"2"'
    assert patched.json()["title"] == f"{title} edited"
    assert patched.json()["version"] == 2
    assert patched.json()["updatedBy"] == str(DEV_USER_ID)

    listed = client.get(_url("projects"), params={"search": MARK})
    assert listed.status_code == 200
    body = listed.json()
    assert body["totalItems"] == 1
    assert body["items"][0]["id"] == project_id

    deleted = client.delete(
        _url("projects", project_id),
        headers={"If-Match": patched.headers["etag"]},
    )
    assert deleted.status_code == 200
    assert deleted.json() == {"id": project_id}

    assert client.get(_url("projects", project_id)).status_code == 404
    assert client.get(_url("projects"), params={"search": MARK}).json()["totalItems"] == 0

    trash = client.get(_url("trash"), params={"search": MARK})
    assert trash.status_code == 200
    items = trash.json()["items"]
    assert len(items) == 1
    assert items[0]["artifactId"] == project_id
    assert items[0]["artifactType"] == "project"
    assert items[0]["label"] == f"{title} edited"
    assert items[0]["deletedBy"]["id"] == str(DEV_USER_ID)
    assert items[0]["artifact"]["id"] == project_id


def test_create_rejects_server_owned_and_unknown_fields(client: TestClient) -> None:
    base = _project_payload(f"{MARK} strict")

    for field, value in (
        ("workspaceId", str(WORKSPACE_ID)),
        ("createdBy", str(DEV_USER_ID)),
        ("version", 9),
        ("deletedAt", "2026-01-01T00:00:00Z"),
        ("unexpected", True),
    ):
        payload = {**base, field: value}
        response = client.post(_url("projects"), json=payload)
        assert response.status_code == 422, response.text
        problem = response.json()
        assert problem["code"] == "VALIDATION_ERROR"
        assert any(field in f"{error['field']} {error['message']}" for error in problem["errors"])


def test_create_validates_payload(client: TestClient) -> None:
    payload = _project_payload(f"{MARK} bad dates")
    payload["targetDate"] = "2025-01-01"
    response = client.post(_url("projects"), json=payload)
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_list_pagination_sorting_filtering_and_errors(client: TestClient) -> None:
    for suffix in ("AAA", "BBB", "CCC"):
        _create(client, "projects", _project_payload(f"{MARK} {suffix}"))

    first = client.get(
        _url("projects"),
        params={
            "search": MARK,
            "pageSize": 2,
            "sortBy": "title",
            "sortOrder": "asc",
        },
    )
    assert first.status_code == 200
    body = first.json()
    assert body["totalItems"] == 3
    assert body["totalPages"] == 2
    assert body["hasNextPage"] is True
    assert body["hasPreviousPage"] is False
    assert [item["title"] for item in body["items"]] == [
        f"{MARK} AAA",
        f"{MARK} BBB",
    ]
    assert body["page"] == 1
    assert body["pageSize"] == 2

    second = client.get(
        _url("projects"),
        params={
            "search": MARK,
            "pageSize": 2,
            "page": 2,
            "sortBy": "title",
            "sortOrder": "asc",
        },
    ).json()
    assert second["hasNextPage"] is False
    assert second["hasPreviousPage"] is True
    assert [item["title"] for item in second["items"]] == [f"{MARK} CCC"]

    filtered = client.get(
        _url("projects"),
        params={"search": MARK, "filter[status]": "active"},
    ).json()
    assert filtered["totalItems"] == 3

    json_filtered = client.get(
        _url("projects"),
        params={"search": MARK, "filters": '{"status":{"in":["active","planning"]}}'},
    ).json()
    assert json_filtered["totalItems"] == 3

    for params, expected_field in (
        ({"sortBy": "password"}, "sortBy"),
        ({"pageSize": 201}, "pageSize"),
        ({"filter[password]": "x"}, "password"),
        ({"filters": "not-json"}, "filters"),
    ):
        response = client.get(_url("projects"), params=params)
        assert response.status_code == 422, (params, response.text)
        problem = response.json()
        assert problem["code"] == "VALIDATION_ERROR"
        assert problem["errors"][0]["field"] == expected_field


def test_foreign_workspace_and_missing_records_are_not_found(client: TestClient) -> None:
    assert client.get(_url("projects", workspace=OTHER_WORKSPACE_ID)).status_code == 404
    assert (
        client.post(
            _url("projects", workspace=OTHER_WORKSPACE_ID),
            json=_project_payload(f"{MARK} foreign"),
        ).status_code
        == 404
    )
    assert client.get(_url("projects", uuid4())).status_code == 404


def test_records_are_isolated_by_workspace(client: TestClient) -> None:
    application = cast(Any, client.app)
    factory = application.state.session_factory
    foreign_id = uuid4()
    with factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace_id, false)"),
            {"workspace_id": str(OTHER_WORKSPACE_ID)},
        )
        session.add(
            Project(
                id=foreign_id,
                workspace_id=OTHER_WORKSPACE_ID,
                title="Foreign project",
                description="",
                objectives=[],
                status="planning",
                progress=0,
                tags=[],
                start_date=date(2026, 1, 1),
                target_date=date(2026, 2, 1),
                accent="teal",
                created_by=DEV_USER_ID,
                updated_by=DEV_USER_ID,
            )
        )
        session.commit()

    response = client.get(_url("projects", foreign_id))
    assert response.status_code == 404
    assert (
        client.get(_url("projects"), params={"search": "Foreign project"}).json()["totalItems"] == 0
    )


def test_all_collections_accept_minimal_payloads(client: TestClient) -> None:
    project = _create(client, "projects", _project_payload(f"{MARK} all"))
    project_id = project["id"]

    milestone = _create(
        client,
        "milestones",
        {"projectId": project_id, "title": "M1", "dueDate": "2026-03-01"},
    )
    _create(client, "tasks", {"title": "T1", "projectId": project_id})
    notebook = _create(client, "notebooks", {"title": "N1", "projectId": project_id})
    _create(
        client,
        "notebook-entries",
        {"notebookId": notebook["id"], "title": "Entry", "content": "<p>x</p>", "order": 0},
    )
    _create(client, "papers", {"title": "P1", "projectId": project_id})
    folder = _create(client, "folders", {"name": "F1", "projectId": project_id})
    _create(
        client,
        "files",
        {"name": "dataset.csv", "kind": "dataset", "folderId": folder["id"]},
    )
    hypothesis = _create(
        client,
        "hypotheses",
        {"projectId": project_id, "statement": "H1", "researchQuestion": "R1"},
    )
    experiment = _create(
        client,
        "experiments",
        {"projectId": project_id, "title": "E1", "hypothesisId": hypothesis["id"]},
    )
    _create(
        client,
        "experiment-runs",
        {
            "experimentId": experiment["id"],
            "projectId": project_id,
            "runNumber": 1,
            "label": "run",
        },
    )
    _create(
        client,
        "evidence",
        {"hypothesisId": hypothesis["id"], "projectId": project_id, "description": "EVD"},
    )
    _create(client, "decisions", {"projectId": project_id, "title": "D1"})
    _create(client, "snapshots", {"projectId": project_id, "label": "S1"})
    node_a = _create(client, "graph-nodes", {"type": "project", "label": "A"})
    node_b = _create(client, "graph-nodes", {"type": "paper", "label": "B"})
    _create(
        client,
        "graph-edges",
        {"fromNodeId": node_a["id"], "toNodeId": node_b["id"], "type": "cites"},
    )
    research_log = _create(
        client, "research-log", {"mode": "analysis", "title": "Log 1", "projectId": project_id}
    )
    _create(
        client,
        "activity",
        {
            "category": "project",
            "action": "created",
            "target": "Something",
            "projectId": project_id,
            "researchLogId": research_log["id"],
        },
    )
    _create(client, "notifications", {"kind": "mention", "title": "Ping"})
    _create(client, "templates", {"kind": "protocol", "name": f"{MARK} Template"})

    assert milestone["id"]

    for collection in (
        "projects",
        "tasks",
        "milestones",
        "notebooks",
        "notebook-entries",
        "papers",
        "files",
        "folders",
        "experiments",
        "experiment-runs",
        "hypotheses",
        "evidence",
        "decisions",
        "snapshots",
        "graph-nodes",
        "graph-edges",
        "activity",
        "research-log",
        "notifications",
        "templates",
        "trash",
    ):
        response = client.get(_url(collection), params={"pageSize": 200})
        assert response.status_code == 200, (collection, response.text)
        payload = response.json()
        assert "items" in payload
        assert payload["page"] == 1

    assert (
        client.patch(
            _url("notebook-entries", "not-real"),
            json={"title": "x"},
        ).status_code
        == 422
    )


def test_system_templates_are_read_only(client: TestClient) -> None:
    application = cast(Any, client.app)
    factory = application.state.session_factory
    system_id = uuid4()
    with factory() as session:
        session.execute(
            text(
                "INSERT INTO templates (id, workspace_id, kind, name, description, "
                "is_system, accent, definition, version) VALUES "
                "(:id, :workspace_id, 'project', :name, '', true, 'teal', '{}'::jsonb, 1)"
            ),
            {"id": system_id, "workspace_id": WORKSPACE_ID, "name": f"{MARK} system"},
        )
        session.commit()

    listed = client.get(_url("templates"), params={"search": f"{MARK} system"})
    assert listed.status_code == 200
    assert any(item["id"] == str(system_id) for item in listed.json()["items"])

    fetched = client.get(_url("templates", system_id))
    assert fetched.status_code == 200
    assert fetched.json()["system"] is True

    assert client.patch(_url("templates", system_id), json={"name": "nope"}).status_code == 404
    assert client.delete(_url("templates", system_id)).status_code == 404


def test_project_reads_hydrate_embedded_members(client: TestClient) -> None:
    """A project row loaded by the ETL has no ORM relationship for members.

    The list/get response must still expose the ``project_members`` snapshots in
    source order, otherwise WP-11 shadow reads report an empty array.
    """
    project = _create(client, "projects", _project_payload(f"{MARK} members"))
    person = {
        "id": str(uuid4()),
        "name": "Ada Lovelace",
        "initials": "AL",
        "role": "editor",
        "color": "#0D9488",
    }
    application = cast(Any, client.app)
    with application.state.session_factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace_id, false)"),
            {"workspace_id": str(WORKSPACE_ID)},
        )
        session.add(
            ProjectMember(
                id=uuid4(),
                workspace_id=WORKSPACE_ID,
                project_id=UUID(project["id"]),
                user_id=None,
                person=person,
                role="viewer",
                created_by=DEV_USER_ID,
                updated_by=DEV_USER_ID,
            )
        )
        session.commit()

    fetched = client.get(_url("projects", project["id"]))
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["members"] == [person]

    listed = client.get(_url("projects"), params={"search": f"{MARK} members"})
    assert listed.status_code == 200
    rows = [item for item in listed.json()["items"] if item["id"] == project["id"]]
    assert len(rows) == 1
    assert rows[0]["members"] == [person]


def test_notebook_reads_hydrate_entries_in_position_order(client: TestClient) -> None:
    project = _create(client, "projects", _project_payload(f"{MARK} notebook project"))
    notebook = _create(
        client,
        "notebooks",
        {"title": f"{MARK} notebook", "projectId": project["id"]},
    )
    _create(
        client,
        "notebook-entries",
        {
            "notebookId": notebook["id"],
            "title": "Second",
            "content": "<p>second</p>",
            "order": 1,
        },
    )
    _create(
        client,
        "notebook-entries",
        {
            "notebookId": notebook["id"],
            "title": "First",
            "content": "<p>first</p>",
            "order": 0,
        },
    )

    fetched = client.get(_url("notebooks", notebook["id"]))
    assert fetched.status_code == 200, fetched.text
    entries = fetched.json()["entries"]
    assert [entry["title"] for entry in entries] == ["First", "Second"]
    assert [entry["order"] for entry in entries] == [0, 1]
    assert entries[0]["content"] == "<p>first</p>"

    listed = client.get(_url("notebooks"), params={"search": f"{MARK} notebook"})
    assert listed.status_code == 200
    rows = [item for item in listed.json()["items"] if item["id"] == notebook["id"]]
    assert len(rows) == 1
    assert [entry["title"] for entry in rows[0]["entries"]] == ["First", "Second"]
