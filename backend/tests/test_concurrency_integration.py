"""Integration tests for ``If-Match`` concurrency and ``Idempotency-Key`` replay."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.api.concurrency import request_hash
from app.core.config import DEFAULT_DEV_USER_ID
from app.main import create_app
from app.models.idempotency import IdempotencyKey
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000c1")
OTHER_ACTOR_ID = UUID("0192f5c0-0000-7000-8000-0000000000c2")
OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000c3")
OTHER_WORKSPACE_USER_ID = UUID("0192f5c0-0000-7000-8000-0000000000c4")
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
def _client_for(
    database_url: str,
    *,
    workspace_id: UUID,
    user_id: UUID,
    user_name: str,
) -> Iterator[TestClient]:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=2,
        dev_workspace_id=workspace_id,
        dev_workspace_ids=(workspace_id,),
        dev_identity_autoprovision=True,
        dev_user_id=user_id,
        dev_user_name=user_name,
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
        "description": "concurrency",
        "objectives": ["objective"],
        "status": "active",
        "progress": 5,
        "tags": ["concurrency"],
        "startDate": "2026-01-01",
        "targetDate": "2026-12-31",
        "accent": "teal",
    }


def _create(client: TestClient, title: str, *, key: str | None = None) -> Any:
    headers = {"Idempotency-Key": key} if key is not None else {}
    return client.post(_url("projects"), json=_payload(title), headers=headers)


def test_two_writers_one_wins_and_loser_receives_current_entity(client: TestClient) -> None:
    created = _create(client, f"{MARK} two writers")
    assert created.status_code == 201, created.text
    record = created.json()
    record_id = record["id"]
    assert record["version"] == 1
    assert created.headers["etag"] == '"1"'

    first = client.patch(
        _url("projects", record_id),
        json={"title": f"{MARK} winner"},
        headers={"If-Match": '"1"'},
    )
    assert first.status_code == 200, first.text
    assert first.json()["version"] == 2
    assert first.headers["etag"] == '"2"'

    second = client.patch(
        _url("projects", record_id),
        json={"title": f"{MARK} loser"},
        headers={"If-Match": '"1"'},
    )
    assert second.status_code == 409, second.text
    problem = second.json()
    assert problem["code"] == "VERSION_CONFLICT"
    assert problem["current"]["id"] == record_id
    assert problem["current"]["version"] == 2
    assert problem["current"]["title"] == f"{MARK} winner"
    assert second.headers["etag"] == '"2"'

    fetched = client.get(_url("projects", record_id)).json()
    assert fetched["title"] == f"{MARK} winner"
    assert fetched["version"] == 2


def test_patch_and_delete_require_if_match(client: TestClient) -> None:
    created = _create(client, f"{MARK} preconditions").json()
    record_id = created["id"]

    missing_patch = client.patch(_url("projects", record_id), json={"title": "nope"})
    assert missing_patch.status_code == 428, missing_patch.text
    assert missing_patch.json()["code"] == "PRECONDITION_REQUIRED"

    malformed = client.patch(
        _url("projects", record_id),
        json={"title": "nope"},
        headers={"If-Match": "not-a-version"},
    )
    assert malformed.status_code == 400, malformed.text
    assert malformed.json()["code"] == "BAD_REQUEST"

    missing_delete = client.delete(_url("projects", record_id))
    assert missing_delete.status_code == 428, missing_delete.text

    unchanged = client.get(_url("projects", record_id)).json()
    assert unchanged["title"] == f"{MARK} preconditions"
    assert unchanged["version"] == 1


def test_stale_delete_is_rejected_then_current_delete_succeeds(client: TestClient) -> None:
    created = _create(client, f"{MARK} stale delete").json()
    record_id = created["id"]

    updated = client.patch(
        _url("projects", record_id),
        json={"title": f"{MARK} updated"},
        headers={"If-Match": '"1"'},
    )
    assert updated.status_code == 200, updated.text

    stale = client.delete(_url("projects", record_id), headers={"If-Match": '"1"'})
    assert stale.status_code == 409, stale.text
    assert stale.json()["code"] == "VERSION_CONFLICT"
    assert stale.json()["current"]["version"] == 2

    deleted = client.delete(_url("projects", record_id), headers={"If-Match": '"2"'})
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"id": record_id}
    assert client.get(_url("projects", record_id)).status_code == 404


def test_duplicate_post_replays_the_original_response(client: TestClient) -> None:
    title = f"{MARK} replay"
    key = f"{MARK}-replay-key"

    first = _create(client, title, key=key)
    assert first.status_code == 201, first.text
    assert "Idempotency-Replayed" not in first.headers

    second = _create(client, title, key=key)
    assert second.status_code == 201, second.text
    assert second.headers["idempotency-replayed"] == "true"
    assert second.headers["etag"] == first.headers["etag"]
    assert second.json() == first.json()

    listed = client.get(_url("projects"), params={"search": f"{MARK} replay"}).json()
    assert listed["totalItems"] == 1
    assert listed["items"][0]["id"] == first.json()["id"]

    assert first.json()["workspaceId"] == str(WORKSPACE_ID)
    assert first.json()["createdBy"] == str(DEV_USER_ID)


def test_same_key_with_different_body_is_rejected(client: TestClient) -> None:
    key = f"{MARK}-reuse-key"
    first = _create(client, f"{MARK} reuse one", key=key)
    assert first.status_code == 201, first.text

    reused = _create(client, f"{MARK} reuse two", key=key)
    assert reused.status_code == 409, reused.text
    problem = reused.json()
    assert problem["code"] == "IDEMPOTENCY_KEY_REUSED"
    assert problem["key"] == key

    listed = client.get(_url("projects"), params={"search": f"{MARK} reuse"}).json()
    assert listed["totalItems"] == 1


def test_posts_without_a_key_are_independent(client: TestClient) -> None:
    title = f"{MARK} no key"
    first = _create(client, title)
    second = _create(client, title)
    assert first.status_code == 201
    assert second.status_code == 201
    assert first.json()["id"] != second.json()["id"]

    listed = client.get(_url("projects"), params={"search": f"{MARK} no key"}).json()
    assert listed["totalItems"] == 2


def test_blank_idempotency_key_is_rejected(client: TestClient) -> None:
    response = _create(client, f"{MARK} blank key", key="")
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "BAD_REQUEST"


def test_replay_after_soft_delete_is_rejected_as_stale(client: TestClient) -> None:
    title = f"{MARK} replay after delete"
    key = f"{MARK}-replay-delete-key"
    first = _create(client, title, key=key)
    assert first.status_code == 201, first.text
    record_id = first.json()["id"]

    deleted = client.delete(_url("projects", record_id), headers={"If-Match": '"1"'})
    assert deleted.status_code == 200, deleted.text

    replay = _create(client, title, key=key)
    assert replay.status_code == 409, replay.text
    problem = replay.json()
    assert problem["code"] == "IDEMPOTENCY_REPLAY_STALE"
    assert problem["key"] == key
    assert problem["resultId"] == record_id

    # The stale response is not replayed and the deleted row is not restored.
    assert client.get(_url("projects", record_id)).status_code == 404
    listed = client.get(_url("projects"), params={"search": f"{MARK} replay after"}).json()
    assert listed["totalItems"] == 0


def test_same_key_is_scoped_by_actor(
    client: TestClient,
    database_url: str,
) -> None:
    key = f"{MARK}-actor-scope"
    title = f"{MARK} actor scope"
    with _client_for(
        database_url,
        workspace_id=WORKSPACE_ID,
        user_id=OTHER_ACTOR_ID,
        user_name="Other Actor",
    ) as other:
        first = _create(client, title, key=key)
        assert first.status_code == 201, first.text

        second = other.post(
            _url("projects"),
            json=_payload(title),
            headers={"Idempotency-Key": key},
        )
        assert second.status_code == 201, second.text
        assert "idempotency-replayed" not in second.headers
        assert second.json()["id"] != first.json()["id"]


def test_same_key_is_scoped_by_workspace(
    client: TestClient,
    database_url: str,
) -> None:
    key = f"{MARK}-workspace-scope"
    title = f"{MARK} workspace scope"
    with _client_for(
        database_url,
        workspace_id=OTHER_WORKSPACE_ID,
        user_id=OTHER_WORKSPACE_USER_ID,
        user_name="Other Workspace User",
    ) as other:
        first = _create(client, title, key=key)
        assert first.status_code == 201, first.text

        second = other.post(
            f"/api/v1/workspaces/{OTHER_WORKSPACE_ID}/projects",
            json=_payload(title),
            headers={"Idempotency-Key": key},
        )
        assert second.status_code == 201, second.text
        assert "idempotency-replayed" not in second.headers
        assert second.json()["workspaceId"] == str(OTHER_WORKSPACE_ID)
        assert second.json()["id"] != first.json()["id"]


def test_same_key_is_scoped_by_operation_path(client: TestClient) -> None:
    key = f"{MARK}-path-scope"
    created = _create(client, f"{MARK} path create", key=key)
    assert created.status_code == 201, created.text

    batch = client.post(
        f"/api/v1/workspaces/{WORKSPACE_ID}/batch-mutations",
        json={
            "operations": [
                {
                    "op": "create",
                    "collection": "projects",
                    "data": _payload(f"{MARK} path batch"),
                }
            ]
        },
        headers={"Idempotency-Key": key},
    )
    assert batch.status_code == 200, batch.text
    assert "idempotency-replayed" not in batch.headers


def test_expired_in_progress_lease_is_reclaimed(client: TestClient) -> None:
    title = f"{MARK} lease reclaim"
    key = f"{MARK}-lease-reclaim"
    path = _url("projects")
    payload = _payload(title)
    now = datetime.now(UTC)
    with _session(client) as session:
        session.add(
            IdempotencyKey(
                workspace_id=WORKSPACE_ID,
                key=key,
                actor_id=DEV_USER_ID,
                method="POST",
                path=path,
                request_hash=request_hash("POST", path, payload),
                status=0,
                in_progress_until=now - timedelta(seconds=1),
                expires_at=now + timedelta(hours=1),
            )
        )
        session.commit()

    response = _create(client, title, key=key)
    assert response.status_code == 201, response.text
    assert "idempotency-replayed" not in response.headers


def test_live_in_progress_lease_conflicts(client: TestClient) -> None:
    title = f"{MARK} lease live"
    key = f"{MARK}-lease-live"
    path = _url("projects")
    payload = _payload(title)
    now = datetime.now(UTC)
    with _session(client) as session:
        session.add(
            IdempotencyKey(
                workspace_id=WORKSPACE_ID,
                key=key,
                actor_id=DEV_USER_ID,
                method="POST",
                path=path,
                request_hash=request_hash("POST", path, payload),
                status=0,
                in_progress_until=now + timedelta(minutes=4),
                expires_at=now + timedelta(hours=1),
            )
        )
        session.commit()

    response = _create(client, title, key=key)
    assert response.status_code == 409, response.text
    assert response.json()["code"] == "CONFLICT"
