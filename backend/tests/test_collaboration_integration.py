"""WP-7 collaboration integration tests.

Covers the effective-permission deny matrix, owner-share materialization,
last-owner protection, share/link/invitation/comment/review lifecycles, audit
emission, and workspace isolation. Skipped unless ``RESEARCHOS_TEST_DATABASE_URL``
points at a PostgreSQL instance with the Phase 8 schema.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.audit.events import snapshot_record
from app.core.config import DEFAULT_DEV_USER_ID
from app.main import create_app
from app.models.audit import AuditEvent
from app.models.collaboration import ReviewRequest, Share
from app.models.identity import User, WorkspaceMember
from app.models.knowledge import Notebook
from app.models.projects import Project
from app.models.reasoning import Experiment, ResearchDecision
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000e1")
OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000e2")
DEV_USER_ID = DEFAULT_DEV_USER_ID
SECOND_USER_ID = UUID("0192f5c0-0000-7000-8000-0000000000e3")
THIRD_USER_ID = UUID("0192f5c0-0000-7000-8000-0000000000e4")
ROLES = ("owner", "admin", "editor", "commenter", "viewer")


def _settings(database_url: str, role: str) -> Any:
    return build_test_settings(
        database_url=database_url,
        database_pool_size=3,
        dev_workspace_id=WORKSPACE_ID,
        dev_workspace_ids=(WORKSPACE_ID, OTHER_WORKSPACE_ID),
        dev_identity_autoprovision=True,
        dev_user_role=role,
    )


@pytest.fixture(scope="module")
def clients(database_url: str) -> Iterator[dict[str, TestClient]]:
    stack = ExitStack()
    mapping: dict[str, TestClient] = {}
    try:
        for role in ROLES:
            application = create_app(_settings(database_url, role), db_probe=lambda: 0.1)
            mapping[role] = stack.enter_context(TestClient(application))
        yield mapping
    finally:
        stack.close()


@contextmanager
def _session(client: TestClient) -> Iterator[Any]:
    application = cast(Any, client.app)
    with application.state.session_factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace_id, false)"),
            {"workspace_id": str(WORKSPACE_ID)},
        )
        yield session


@pytest.fixture(scope="module", autouse=True)
def seeded_members(clients: dict[str, TestClient]) -> None:
    with _session(clients["owner"]) as session:
        people = (
            (SECOND_USER_ID, "Collaborator Two", "collab2@example.test", "editor"),
            (THIRD_USER_ID, "Collaborator Three", "collab3@example.test", "commenter"),
        )
        for user_id, name, email, role in people:
            if session.get(User, user_id) is None:
                session.add(
                    User(
                        id=user_id,
                        name=name,
                        email=email,
                        initials="C2" if user_id == SECOND_USER_ID else "C3",
                        role=role,
                        institution="ResearchOS",
                        avatar_color="indigo",
                    )
                )
        session.flush()
        for user_id, name, email, role in people:
            existing = session.execute(
                select(WorkspaceMember).where(
                    WorkspaceMember.workspace_id == WORKSPACE_ID,
                    WorkspaceMember.user_id == user_id,
                )
            ).scalar_one_or_none()
            if existing is None:
                session.add(
                    WorkspaceMember(
                        workspace_id=WORKSPACE_ID,
                        user_id=user_id,
                        name=name,
                        email=email,
                        initials="C2" if user_id == SECOND_USER_ID else "C3",
                        role=role,
                        status="active",
                        avatar_color="indigo",
                        created_by=DEV_USER_ID,
                        updated_by=DEV_USER_ID,
                    )
                )
        session.commit()


def _url(collection: str, record_id: object | None = None, workspace: UUID = WORKSPACE_ID) -> str:
    base = f"/api/v1/workspaces/{workspace}/{collection}"
    return base if record_id is None else f"{base}/{record_id}"


def _create_project(client: TestClient, title: str) -> dict[str, Any]:
    response = client.post(
        _url("projects"),
        json={
            "title": title,
            "description": "collaboration",
            "objectives": ["objective"],
            "status": "active",
            "progress": 5,
            "tags": ["collaboration"],
            "startDate": "2026-01-01",
            "targetDate": "2026-12-31",
            "accent": "teal",
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _create_notebook(client: TestClient, title: str) -> dict[str, Any]:
    response = client.post(_url("notebooks"), json={"title": title})
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _create_entry(client: TestClient, notebook_id: str, title: str, content: str) -> dict[str, Any]:
    response = client.post(
        _url("notebook-entries"),
        json={"notebookId": notebook_id, "title": title, "content": content, "order": 0},
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _shares(client: TestClient, artifact_type: str, artifact_id: str) -> list[dict[str, Any]]:
    response = client.get(
        _url("shares"),
        params={"artifactType": artifact_type, "artifactId": artifact_id},
    )
    assert response.status_code == 200, response.text
    return cast(list[dict[str, Any]], response.json())


def _matrix_artifact(
    client: TestClient,
    artifact_type: str,
    share_role: str | None,
    label: str,
) -> dict[str, Any]:
    """Create an artifact owned by another user plus a dev-user share."""
    artifact_id = uuid4()
    with _session(client) as session:
        if artifact_type == "project":
            session.add(
                Project(
                    id=artifact_id,
                    workspace_id=WORKSPACE_ID,
                    title=label,
                    description="",
                    objectives=[],
                    status="active",
                    progress=0,
                    tags=[],
                    start_date=date(2026, 1, 1),
                    target_date=date(2026, 12, 31),
                    accent="teal",
                    owner_id=SECOND_USER_ID,
                    created_by=SECOND_USER_ID,
                    updated_by=SECOND_USER_ID,
                )
            )
        elif artifact_type == "notebook":
            session.add(
                Notebook(
                    id=artifact_id,
                    workspace_id=WORKSPACE_ID,
                    title=label,
                    description="",
                    tags=[],
                    favorite=False,
                    author_id=SECOND_USER_ID,
                    created_by=SECOND_USER_ID,
                    updated_by=SECOND_USER_ID,
                )
            )
        else:
            project_id = uuid4()
            session.add(
                Project(
                    id=project_id,
                    workspace_id=WORKSPACE_ID,
                    title=f"{label} project",
                    description="",
                    objectives=[],
                    status="active",
                    progress=0,
                    tags=[],
                    start_date=date(2026, 1, 1),
                    target_date=date(2026, 12, 31),
                    accent="teal",
                    owner_id=SECOND_USER_ID,
                    created_by=SECOND_USER_ID,
                    updated_by=SECOND_USER_ID,
                )
            )
            if artifact_type == "experiment":
                session.add(
                    Experiment(
                        id=artifact_id,
                        workspace_id=WORKSPACE_ID,
                        project_id=project_id,
                        title=label,
                        description="",
                        status="draft",
                        parameters=[],
                        notes="",
                        artifact_refs=[],
                        owner_id=SECOND_USER_ID,
                        created_by=SECOND_USER_ID,
                        updated_by=SECOND_USER_ID,
                    )
                )
            else:
                session.add(
                    ResearchDecision(
                        id=artifact_id,
                        workspace_id=WORKSPACE_ID,
                        project_id=project_id,
                        title=label,
                        context="",
                        decision="",
                        alternatives=[],
                        artifacts=[],
                        status="proposed",
                        owner_id=SECOND_USER_ID,
                        created_by=SECOND_USER_ID,
                        updated_by=SECOND_USER_ID,
                    )
                )
        if share_role is not None:
            session.add(
                Share(
                    workspace_id=WORKSPACE_ID,
                    artifact_type=artifact_type,
                    artifact_id=artifact_id,
                    person_id=DEV_USER_ID,
                    person={
                        "id": str(DEV_USER_ID),
                        "name": "Development User",
                        "initials": "DU",
                        "role": "owner",
                        "color": "teal",
                    },
                    email=None,
                    role=share_role,
                    invited_by=SECOND_USER_ID,
                    created_by=SECOND_USER_ID,
                    updated_by=SECOND_USER_ID,
                )
            )
        session.commit()
    return {"id": str(artifact_id)}


@pytest.mark.parametrize("workspace_role", ROLES)
@pytest.mark.parametrize("share_role", ["owner", "editor", "commenter", "viewer", None])
@pytest.mark.parametrize("artifact_type", ["project", "notebook", "experiment", "decision"])
def test_deny_matrix_for_every_workspace_share_and_artifact(
    clients: dict[str, TestClient],
    workspace_role: str,
    share_role: str | None,
    artifact_type: str,
) -> None:
    client = clients[workspace_role]
    artifact = _matrix_artifact(
        client,
        artifact_type,
        share_role,
        f"matrix {workspace_role} {share_role} {artifact_type} {uuid4().hex[:6]}",
    )
    params = {"artifactType": artifact_type, "artifactId": artifact["id"]}

    read = client.get(_url("comments"), params=params)
    assert read.status_code == (200 if share_role is not None else 403), read.text

    write = client.post(
        _url("comments"),
        json={
            "artifactType": artifact_type,
            "artifactId": artifact["id"],
            "body": f"probe {workspace_role} {share_role} {artifact_type}",
        },
    )
    write_allowed = workspace_role in {"owner", "admin", "editor", "commenter"} and share_role in {
        "owner",
        "editor",
        "commenter",
    }
    assert write.status_code == (201 if write_allowed else 403), write.text


@pytest.mark.parametrize("workspace_role", ROLES)
@pytest.mark.parametrize("share_role", ["owner", "editor", "commenter", "viewer", None])
def test_share_management_requires_both_roles(
    clients: dict[str, TestClient],
    workspace_role: str,
    share_role: str | None,
) -> None:
    client = clients[workspace_role]
    artifact = _matrix_artifact(
        client,
        "project",
        share_role,
        f"share-manage {workspace_role} {share_role} {uuid4().hex[:6]}",
    )
    response = client.put(
        _url("share-links"),
        json={
            "artifactType": "project",
            "artifactId": artifact["id"],
            "enabled": True,
            "access": "view",
            "expiresAt": None,
        },
    )
    allowed = workspace_role in {"owner", "admin", "editor"} and share_role in {
        "owner",
        "editor",
    }
    assert response.status_code == (200 if allowed else 403), response.text


def test_owner_share_is_materialized_and_listing_is_read_only(
    clients: dict[str, TestClient],
) -> None:
    project = _create_project(clients["owner"], "owner materialization")
    shares = _shares(clients["owner"], "project", project["id"])
    assert len(shares) == 1
    assert shares[0]["role"] == "owner"
    assert shares[0]["personId"] == str(DEV_USER_ID)

    with _session(clients["owner"]) as session:
        owner_share = session.execute(
            select(Share).where(
                Share.artifact_id == UUID(project["id"]),
                Share.role == "owner",
            )
        ).scalar_one()
        session.delete(owner_share)
        session.commit()

    denied = clients["owner"].get(
        _url("shares"),
        params={"artifactType": "project", "artifactId": project["id"]},
    )
    assert denied.status_code == 403
    with _session(clients["owner"]) as session:
        remaining = (
            session.execute(select(Share).where(Share.artifact_id == UUID(project["id"])))
            .scalars()
            .all()
        )
    assert remaining == []


def test_share_crud_last_owner_and_physical_delete(clients: dict[str, TestClient]) -> None:
    client = clients["owner"]
    project = _create_project(client, "share crud")
    owner = _shares(client, "project", project["id"])[0]

    created = client.post(
        _url("shares"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "personId": str(SECOND_USER_ID),
            "role": "viewer",
        },
    )
    assert created.status_code == 201, created.text
    share = created.json()
    assert share["role"] == "viewer"
    assert share["person"]["name"] == "Collaborator Two"

    duplicate = client.post(
        _url("shares"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "personId": str(SECOND_USER_ID),
            "role": "editor",
        },
    )
    assert duplicate.status_code == 409

    missing_precondition = client.patch(_url("shares", share["id"]), json={"role": "editor"})
    assert missing_precondition.status_code == 428

    stale = client.patch(
        _url("shares", share["id"]),
        json={"role": "editor"},
        headers={"If-Match": '"99"'},
    )
    assert stale.status_code == 409

    updated = client.patch(
        _url("shares", share["id"]),
        json={"role": "editor"},
        headers={"If-Match": created.headers["etag"]},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["role"] == "editor"
    assert updated.headers["etag"] == '"2"'

    listed = _shares(client, "project", project["id"])
    assert [item["role"] for item in listed] == ["owner", "editor"]

    owner_downgrade = client.patch(
        _url("shares", owner["id"]),
        json={"role": "editor"},
        headers={"If-Match": '"1"'},
    )
    assert owner_downgrade.status_code == 409
    owner_delete = client.delete(_url("shares", owner["id"]), headers={"If-Match": '"1"'})
    assert owner_delete.status_code == 409

    promoted = client.patch(
        _url("shares", share["id"]),
        json={"role": "owner"},
        headers={"If-Match": updated.headers["etag"]},
    )
    assert promoted.status_code == 200, promoted.text
    assert promoted.json()["role"] == "owner"

    downgraded_owner = client.patch(
        _url("shares", owner["id"]),
        json={"role": "editor"},
        headers={"If-Match": '"1"'},
    )
    assert downgraded_owner.status_code == 200, downgraded_owner.text
    last_owner_delete = client.delete(
        _url("shares", share["id"]), headers={"If-Match": promoted.headers["etag"]}
    )
    assert last_owner_delete.status_code == 409

    temporary = client.post(
        _url("shares"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "personId": str(THIRD_USER_ID),
            "role": "viewer",
        },
    )
    assert temporary.status_code == 201, temporary.text
    no_header = client.delete(_url("shares", temporary.json()["id"]))
    assert no_header.status_code == 428
    deleted = client.delete(
        _url("shares", temporary.json()["id"]),
        headers={"If-Match": temporary.headers["etag"]},
    )
    assert deleted.status_code == 200
    assert client.get(_url("shares", temporary.json()["id"])).status_code == 404

    readded = client.post(
        _url("shares"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "personId": str(THIRD_USER_ID),
            "role": "viewer",
        },
    )
    assert readded.status_code == 201, readded.text


def test_invitation_lifecycle(clients: dict[str, TestClient]) -> None:
    client = clients["owner"]
    project = _create_project(client, "invitations")

    created = client.post(
        _url("share-invitations"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "email": "New.Reviewer@Example.Edu",
            "role": "commenter",
        },
    )
    assert created.status_code == 201, created.text
    invitation = created.json()
    assert invitation["status"] == "pending"
    assert invitation["email"] == "new.reviewer@example.edu"

    duplicate = client.post(
        _url("share-invitations"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "email": "new.reviewer@example.edu",
            "role": "viewer",
        },
    )
    assert duplicate.status_code == 409

    invalid = client.post(
        _url("share-invitations"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "email": "not-an-email",
            "role": "viewer",
        },
    )
    assert invalid.status_code == 422

    listed = client.get(
        _url("share-invitations"),
        params={"artifactType": "project", "artifactId": project["id"]},
    )
    assert listed.status_code == 200
    assert any(item["id"] == invitation["id"] for item in listed.json())

    cancelled = client.post(_url("share-invitations", f"{invitation['id']}/cancel"))
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert client.post(_url("share-invitations", f"{invitation['id']}/cancel")).status_code == 409

    again = client.post(
        _url("share-invitations"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "email": "new.reviewer@example.edu",
            "role": "viewer",
        },
    )
    assert again.status_code == 201, again.text

    shared = client.post(
        _url("shares"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "personId": str(SECOND_USER_ID),
            "role": "viewer",
        },
    )
    assert shared.status_code == 201, shared.text
    existing_member = client.post(
        _url("share-invitations"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "email": "collab2@example.test",
            "role": "viewer",
        },
    )
    assert existing_member.status_code == 409


def test_share_link_upsert_and_token_redaction(clients: dict[str, TestClient]) -> None:
    client = clients["owner"]
    project = _create_project(client, "share link")
    expires = (datetime.now(UTC) + timedelta(days=1)).isoformat()

    created = client.put(
        _url("share-links"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "enabled": True,
            "access": "comment",
            "expiresAt": expires,
        },
    )
    assert created.status_code == 200, created.text
    link = created.json()
    assert link["enabled"] is True
    assert link["access"] == "comment"
    assert link["token"].startswith("demo_share_")

    listed = client.get(
        _url("share-links"),
        params={"artifactType": "project", "artifactId": project["id"]},
    )
    assert listed.status_code == 200
    assert len(listed.json()) == 1
    assert listed.json()[0]["id"] == link["id"]
    assert listed.json()[0]["token"] is None

    updated = client.put(
        _url("share-links"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "enabled": False,
            "access": "view",
            "expiresAt": None,
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["id"] == link["id"]
    assert updated.json()["enabled"] is False
    assert updated.json()["token"] != link["token"]


def test_comment_lifecycle_and_anchor_validation(clients: dict[str, TestClient]) -> None:
    client = clients["owner"]
    project = _create_project(client, "comments")

    created = client.post(
        _url("comments"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "body": "General project comment for the thread lifecycle test.",
        },
    )
    assert created.status_code == 201, created.text
    root = created.json()
    assert root["parentId"] is None
    assert root["author"]["id"] == str(DEV_USER_ID)

    reply = client.post(
        _url("comments", f"{root['id']}/reply"),
        json={"body": "A reply in the same thread."},
    )
    assert reply.status_code == 201, reply.text
    assert reply.json()["parentId"] == root["id"]

    nested = client.post(
        _url("comments", f"{reply.json()['id']}/reply"),
        json={"body": "A nested reply flattens to the root."},
    )
    assert nested.status_code == 201, nested.text
    assert nested.json()["parentId"] == root["id"]

    resolved = client.post(_url("comments", f"{root['id']}/resolve"))
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["resolved"] is True
    assert resolved.json()["resolvedBy"] == str(DEV_USER_ID)
    assert client.post(_url("comments", f"{reply.json()['id']}/resolve")).status_code == 409

    reopened = client.post(_url("comments", f"{root['id']}/reopen"))
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["resolved"] is False

    missing = client.patch(
        _url("comments", root["id"]), json={"body": "edited without precondition"}
    )
    assert missing.status_code == 428
    edited = client.patch(
        _url("comments", root["id"]),
        json={"body": "edited body"},
        headers={"If-Match": reopened.headers["etag"]},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["body"] == "edited body"

    deleted = client.delete(
        _url("comments", root["id"]), headers={"If-Match": edited.headers["etag"]}
    )
    assert deleted.status_code == 200
    assert client.get(_url("comments", root["id"])).status_code == 404
    remaining = client.get(
        _url("comments"),
        params={"artifactType": "project", "artifactId": project["id"]},
    )
    assert remaining.json() == []

    notebook = _create_notebook(client, "anchored notebook")
    entry = _create_entry(client, notebook["id"], "Entry", "<p>Theta-gamma coupling</p>")
    anchored = client.post(
        _url("comments"),
        json={
            "artifactType": "notebook",
            "artifactId": notebook["id"],
            "body": "This passage needs the cohort split called out.",
            "anchor": {
                "entryId": entry["id"],
                "from": 0,
                "to": 12,
                "quote": "Theta-gamma",
            },
        },
    )
    assert anchored.status_code == 201, anchored.text
    assert anchored.json()["anchor"]["entryId"] == entry["id"]
    assert anchored.json()["anchor"]["from"] == 0

    for anchor, detail in (
        (
            {"entryId": str(uuid4()), "from": 0, "to": 5, "quote": "text"},
            "entry no longer exists",
        ),
        (
            {"entryId": entry["id"], "from": 10, "to": 10, "quote": "text"},
            "range is invalid",
        ),
    ):
        invalid = client.post(
            _url("comments"),
            json={
                "artifactType": "notebook",
                "artifactId": notebook["id"],
                "body": "invalid anchor",
                "anchor": anchor,
            },
        )
        assert invalid.status_code == 422, invalid.text
        assert detail in invalid.text

    wrong_artifact = client.post(
        _url("comments"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "body": "projects do not support anchors",
            "anchor": {
                "entryId": entry["id"],
                "from": 0,
                "to": 5,
                "quote": "text",
            },
        },
    )
    assert wrong_artifact.status_code == 422


def test_review_lifecycle_and_conflicts(clients: dict[str, TestClient]) -> None:
    client = clients["owner"]
    project = _create_project(client, "reviews")

    created = client.post(
        _url("reviews"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "reviewerId": str(SECOND_USER_ID),
            "message": "Please check the analysis thresholds.",
        },
    )
    assert created.status_code == 201, created.text
    review = created.json()
    assert review["status"] == "open"
    assert review["reviewer"]["id"] == str(SECOND_USER_ID)
    assert review["requester"]["id"] == str(DEV_USER_ID)

    self_review = client.post(
        _url("reviews"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "reviewerId": str(DEV_USER_ID),
            "message": "Self review is not allowed.",
        },
    )
    assert self_review.status_code == 422

    duplicate = client.post(
        _url("reviews"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "reviewerId": str(SECOND_USER_ID),
            "message": "A second active request for the same reviewer.",
        },
    )
    assert duplicate.status_code == 409

    cannot_approve_open = client.post(
        _url("reviews", f"{review['id']}/transitions"), json={"status": "approved"}
    )
    assert cannot_approve_open.status_code == 409

    started = client.post(
        _url("reviews", f"{review['id']}/transitions"), json={"status": "in_review"}
    )
    assert started.status_code == 200, started.text
    assert started.json()["status"] == "in_review"

    changes = client.post(
        _url("reviews", f"{review['id']}/transitions"),
        json={"status": "changes_requested"},
    )
    assert changes.status_code == 200, changes.text
    assert changes.json()["status"] == "changes_requested"
    assert changes.json()["completedAt"] is not None

    reopened = client.post(
        _url("reviews", f"{review['id']}/transitions"), json={"status": "in_review"}
    )
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["completedAt"] is None

    approved = client.post(
        _url("reviews", f"{review['id']}/transitions"), json={"status": "approved"}
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["completedAt"] is not None

    listed = client.get(
        _url("reviews"),
        params={"artifactType": "project", "artifactId": project["id"]},
    )
    assert listed.status_code == 200
    assert any(item["id"] == review["id"] for item in listed.json())

    preview = client.get(_url("reviews", f"{review['id']}/preview"))
    assert preview.status_code == 200
    assert preview.json()["id"] == review["id"]

    discussion = client.post(
        _url("comments"),
        json={
            "artifactType": "review",
            "artifactId": review["id"],
            "body": "Discussion on the review.",
        },
    )
    assert discussion.status_code == 201, discussion.text

    missing = client.delete(_url("reviews", review["id"]))
    assert missing.status_code == 428
    deleted = client.delete(
        _url("reviews", review["id"]),
        headers={"If-Match": approved.headers["etag"]},
    )
    assert deleted.status_code == 200, deleted.text
    assert client.get(_url("reviews", review["id"])).status_code == 404
    assert client.get(_url("comments", discussion.json()["id"])).status_code == 404


def test_review_transition_actor_is_explicit(clients: dict[str, TestClient]) -> None:
    project = _create_project(clients["owner"], "review actors")
    review_id = uuid4()
    with _session(clients["owner"]) as session:
        session.add(
            ReviewRequest(
                id=review_id,
                workspace_id=WORKSPACE_ID,
                artifact_type="project",
                artifact_id=UUID(project["id"]),
                artifact_label=project["title"],
                project_id=UUID(project["id"]),
                requester_id=SECOND_USER_ID,
                requester_person={
                    "id": str(SECOND_USER_ID),
                    "name": "Collaborator Two",
                    "initials": "C2",
                },
                reviewer_id=THIRD_USER_ID,
                reviewer_person={
                    "id": str(THIRD_USER_ID),
                    "name": "Collaborator Three",
                    "initials": "C3",
                },
                message="Actor rules",
                status="open",
                created_by=SECOND_USER_ID,
                updated_by=SECOND_USER_ID,
            )
        )
        session.commit()

    unrelated_editor = clients["editor"].post(
        _url("reviews", f"{review_id}/transitions"), json={"status": "in_review"}
    )
    assert unrelated_editor.status_code == 403

    owner = clients["owner"].post(
        _url("reviews", f"{review_id}/transitions"), json={"status": "in_review"}
    )
    assert owner.status_code == 200, owner.text
    assert owner.json()["status"] == "in_review"


def test_collaboration_routes_are_workspace_scoped(clients: dict[str, TestClient]) -> None:
    project = _create_project(clients["owner"], "workspace isolation")
    foreign = {"X-Workspace-Id": str(OTHER_WORKSPACE_ID)}
    params = {"artifactType": "project", "artifactId": project["id"]}

    denied = clients["owner"].get(
        _url("shares", workspace=OTHER_WORKSPACE_ID),
        params=params,
        headers=foreign,
    )
    assert denied.status_code == 404

    denied_write = clients["owner"].post(
        _url("shares", workspace=OTHER_WORKSPACE_ID),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "personId": str(SECOND_USER_ID),
            "role": "viewer",
        },
        headers=foreign,
    )
    assert denied_write.status_code == 404


def test_derived_owner_share_is_not_audited_and_share_writes_are(
    clients: dict[str, TestClient],
) -> None:
    client = clients["owner"]
    project = _create_project(client, "audit collaboration")
    owner = _shares(client, "project", project["id"])[0]
    with _session(client) as session:
        derived_events = (
            session.execute(select(AuditEvent).where(AuditEvent.target_id == UUID(owner["id"])))
            .scalars()
            .all()
        )
    assert derived_events == []

    created = client.post(
        _url("shares"),
        json={
            "artifactType": "project",
            "artifactId": project["id"],
            "personId": str(SECOND_USER_ID),
            "role": "viewer",
        },
    )
    assert created.status_code == 201, created.text
    share_id = UUID(created.json()["id"])
    with _session(client) as session:
        events = (
            session.execute(
                select(AuditEvent)
                .where(AuditEvent.target_id == share_id)
                .order_by(AuditEvent.occurred_at)
            )
            .scalars()
            .all()
        )
        snapshot = session.execute(select(Share).where(Share.id == share_id)).scalar_one()
        expected_snapshot = snapshot_record(snapshot)
    assert [event.action for event in events] == ["share.create"]
    assert events[0].target_type == "share"
    assert events[0].before_hash is None
    assert events[0].after_hash is not None
    assert isinstance(expected_snapshot, dict)
