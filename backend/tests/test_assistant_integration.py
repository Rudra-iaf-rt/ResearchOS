"""Document-backed assistant behavior in disposable PostgreSQL."""

import os
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from app.db.bootstrap import ensure_dev_identity
from app.db.session import build_engine
from app.main import create_app
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration
WORKSPACE = uuid4()
OTHER = uuid4()
ROOT = f"/api/v1/workspaces/{WORKSPACE}"
ASSISTANT = f"{ROOT}/assistant"


@pytest.fixture(scope="module")
def client(database_url: str, tmp_path_factory: pytest.TempPathFactory) -> Iterator[TestClient]:
    storage: Path = tmp_path_factory.mktemp("assistant-objects")
    settings = build_test_settings(
        database_url=database_url,
        dev_workspace_id=WORKSPACE,
        dev_workspace_ids=(WORKSPACE, OTHER),
        dev_identity_autoprovision=True,
        storage_local_root=storage,
        assistant_provider="local",
    )
    runtime_url = os.environ.get("RESEARCHOS_RUNTIME_TEST_DATABASE_URL")
    if runtime_url:
        owner = build_engine(settings)
        try:
            assert ensure_dev_identity(owner, settings)
        finally:
            owner.dispose()
        settings = settings.model_copy(
            update={
                "database_url": runtime_url,
                "database_require_runtime_role": True,
                "dev_identity_autoprovision": False,
            }
        )
    with TestClient(create_app(settings)) as app:
        yield app


def _file(client: TestClient, text: str) -> str:
    uploaded = client.post(
        f"{ROOT}/files/upload", files={"file": ("notes.txt", text.encode(), "text/plain")}
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = str(uploaded.json()["id"])
    processed = client.post(f"{ROOT}/document-intelligence/files/{file_id}/runs")
    assert processed.status_code == 201, processed.text
    assert processed.json()["status"] == "completed"
    return file_id


def test_scoped_citations_and_idempotent_messages(client: TestClient) -> None:
    marker = f"quartz{uuid4().hex}"
    source = f"The {marker} sensor operated at 7 megahertz."
    included = _file(client, source)
    _file(client, f"The {marker} sensor operated at 41 megahertz.")
    row = client.post(
        f"{ASSISTANT}/conversations",
        json={
            "title": "Sensor",
            "scope": "document",
            "documents": [included],
        },
    )
    assert row.status_code == 201, row.text
    route = f"{ASSISTANT}/conversations/{row.json()['id']}/messages"
    headers = {"Idempotency-Key": str(uuid4())}
    prompt = {"question": f"What frequency did the {marker} sensor use?"}
    answer = client.post(route, headers=headers, json=prompt)
    assert answer.status_code == 201, answer.text
    body = answer.json()
    assert body["status"] == "completed"
    assert len(body["citations"]) == 1
    citation = body["citations"][0]
    assert citation["documentId"] == included
    assert citation["quote"] == source
    assert citation["page"] == 1
    assert client.post(route, headers=headers, json=prompt).json() == body
    assert len(client.get(route).json()) == 2
    foreign = route.replace(str(WORKSPACE), str(OTHER))
    assert client.get(foreign, headers={"X-Workspace-Id": str(OTHER)}).status_code == 404
    assert client.get(f"{ASSISTANT}/citations/{citation['id']}").status_code == 200
    detail = client.get(f"{ROOT}/files/{included}")
    deleted = client.delete(
        f"{ROOT}/files/{included}", headers={"If-Match": detail.headers["etag"]}
    )
    assert deleted.status_code in (200, 204), deleted.text
    assert client.get(f"{ASSISTANT}/citations/{citation['id']}").status_code == 404
    assert client.get(route).json()[-1]["status"] == "source_unavailable"


def test_invalid_scope_and_no_evidence(client: TestClient) -> None:
    invalid = client.post(
        f"{ASSISTANT}/conversations",
        json={
            "title": "Bad scope",
            "scope": "document",
            "documents": [str(uuid4())],
        },
    )
    assert invalid.status_code == 404
    created = client.post(f"{ASSISTANT}/conversations", json={"title": "No evidence"})
    assert created.status_code == 201
    conversation = created.json()["id"]
    answer = client.post(
        f"{ASSISTANT}/conversations/{conversation}/messages",
        json={"question": f"invoice{uuid4().hex}"},
    )
    assert answer.status_code == 201
    assert answer.json()["status"] == "insufficient_evidence"
    assert answer.json()["citations"] == []


def test_stream_delivers_completed_answer_and_saved_reference(client: TestClient) -> None:
    import json

    marker = f"magnetite{uuid4().hex}"
    _file(client, f"The {marker} specimen was 19 grams.")
    created = client.post(f"{ASSISTANT}/conversations", json={"title": "Specimen"})
    identifier = created.json()["id"]
    path = f"{ASSISTANT}/conversations/{identifier}/messages/stream"
    retry = {"Idempotency-Key": str(uuid4())}
    question = {"question": f"How heavy was the {marker} specimen?"}
    response = client.post(path, json=question, headers=retry)
    assert response.status_code == 200, response.text
    assert "event: accepted" in response.text
    assert "event: completed" in response.text
    answer = json.loads(response.text.split("event: completed\ndata: ")[1])
    assert answer["citations"][0]["quote"].endswith("19 grams.")
    assert client.post(path, json=question, headers=retry).text == response.text
    saved = client.post(
        f"{ASSISTANT}/saved-answers",
        json={
            "answer_id": answer["id"],
            "title": "Measured specimen",
            "tags": ["methods"],
        },
    )
    assert saved.status_code == 201, saved.text
    saved_path = f"{ASSISTANT}/saved-answers/{saved.json()['id']}"
    detail = client.get(saved_path)
    assert detail.json()["conversationId"] == identifier
    assert detail.json()["question"] == question["question"]
    assert client.get(f"{saved_path}/export").json() == detail.json()
    assert detail.json()["answer"]["citations"] == answer["citations"]
    assert client.patch(saved_path, json={"notes": "Review the sample scale."}).status_code == 200
    assert client.delete(f"{ASSISTANT}/conversations/{identifier}").status_code == 204
    assert client.get(saved_path).status_code == 404
