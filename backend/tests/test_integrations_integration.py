"""WP-9 integration tests for connections, syncs, keys, and webhooks.

Every test gets a fresh workspace, so tests are independent and repeated runs
never collide with earlier data. The suite is skipped unless
``RESEARCHOS_TEST_DATABASE_URL`` points at the Phase 8 schema.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.main import create_app
from app.models.audit import AuditEvent
from app.models.integrations import (
    ApiKey,
    Integration,
    IntegrationExternalRecord,
    IntegrationSyncJob,
    Webhook,
    WebhookDelivery,
)
from app.models.knowledge import Paper, ResearchFile
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

ZOTERO_SECRET = "zotero-api-key-ABCD1234"


def _settings(database_url: str, workspace: UUID, role: str, *, other: UUID | None = None) -> Any:
    workspaces = (workspace, other) if other is not None else (workspace,)
    return build_test_settings(
        database_url=database_url,
        database_pool_size=3,
        dev_workspace_id=workspace,
        dev_workspace_ids=workspaces,
        dev_identity_autoprovision=True,
        dev_user_role=role,
    )


def _build_client(database_url: str, workspace: UUID, role: str, **kwargs: Any) -> Any:
    return create_app(_settings(database_url, workspace, role, **kwargs), db_probe=lambda: 0.1)


@pytest.fixture
def workspace() -> UUID:
    return uuid4()


@pytest.fixture
def clients(database_url: str, workspace: UUID) -> Iterator[dict[str, TestClient]]:
    stack = ExitStack()
    mapping: dict[str, TestClient] = {}
    try:
        for role in ("owner", "editor", "viewer"):
            mapping[role] = stack.enter_context(
                TestClient(_build_client(database_url, workspace, role))
            )
        yield mapping
    finally:
        stack.close()


@pytest.fixture
def owner(clients: dict[str, TestClient]) -> TestClient:
    return clients["owner"]


@contextmanager
def _session(client: TestClient, workspace: UUID) -> Iterator[Any]:
    application = cast(Any, client.app)
    with application.state.session_factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace_id, false)"),
            {"workspace_id": str(workspace)},
        )
        yield session


def _vault(client: TestClient) -> Any:
    return cast(Any, client.app).state.secret_vault


def _url(path: str, workspace: UUID) -> str:
    return f"/api/v1/workspaces/{workspace}/{path}"


def _connect(
    client: TestClient,
    workspace: UUID,
    provider: str,
    config: dict[str, str],
    scopes: list[str] | None = None,
) -> dict[str, Any]:
    body: dict[str, Any] = {"config": config}
    if scopes is not None:
        body["scopes"] = scopes
    response = client.post(_url(f"integrations/{provider}/connect", workspace), json=body)
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def _connection(client: TestClient, workspace: UUID, provider: str) -> Integration:
    with _session(client, workspace) as session:
        return cast(
            Integration,
            session.execute(
                select(Integration).where(
                    Integration.workspace_id == workspace,
                    Integration.integration_id == provider,
                )
            ).scalar_one(),
        )


def _audit_events(
    client: TestClient, workspace: UUID, action: str, target_id: UUID
) -> list[AuditEvent]:
    with _session(client, workspace) as session:
        return list(
            session.execute(
                select(AuditEvent).where(
                    AuditEvent.workspace_id == workspace,
                    AuditEvent.action == action,
                    AuditEvent.target_id == target_id,
                )
            ).scalars()
        )


def test_connection_secret_lives_only_in_the_vault(owner: TestClient, workspace: UUID) -> None:
    connection = _connect(
        owner,
        workspace,
        "zotero",
        {"apiKey": ZOTERO_SECRET, "libraryId": "1234567", "libraryType": "user"},
    )
    assert connection["integrationId"] == "zotero"
    assert connection["simulated"] is True
    assert connection["environment"] == "demo"
    assert connection["data"]["secretLastFour"] == "1234"
    assert "apiKey" not in connection["data"]["config"]
    assert ZOTERO_SECRET not in json.dumps(connection)

    row = _connection(owner, workspace, "zotero")
    assert row.status == "connected"
    assert row.account_label == "1234567"
    serialized = json.dumps(row.data, default=str)
    assert ZOTERO_SECRET not in serialized
    assert "apiKey" not in serialized

    assert _vault(owner).retrieve(workspace, f"integration:{row.id}:apiKey") == ZOTERO_SECRET

    events = _audit_events(owner, workspace, "integration.connect", row.id)
    assert len(events) == 1
    assert ZOTERO_SECRET not in json.dumps(events[0].metadata_json)


def test_short_provider_secret_is_rejected_and_omitted(owner: TestClient, workspace: UUID) -> None:
    secret = "q7K3"
    response = owner.post(
        _url("integrations/zotero/connect", workspace),
        json={"config": {"apiKey": secret, "libraryId": "1234567", "libraryType": "user"}},
    )
    assert response.status_code == 422
    assert secret not in response.text


def test_provider_credentials_can_be_reentered_after_vault_restart(
    owner: TestClient, workspace: UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.integrations.vault import InMemorySecretVault

    connection = _connect(
        owner,
        workspace,
        "zotero",
        {"apiKey": ZOTERO_SECRET, "libraryId": "1234567", "libraryType": "user"},
    )
    restarted = InMemorySecretVault()
    monkeypatch.setattr(cast(Any, owner.app).state, "secret_vault", restarted)
    ref = f"integration:{connection['id']}:apiKey"
    assert restarted.retrieve(workspace, ref) is None
    assert restarted.retrieve(uuid4(), ref) is None

    missing = owner.patch(
        _url("integrations/zotero", workspace),
        json={"config": {"libraryId": "7654321"}},
    )
    assert missing.status_code == 422
    response = owner.patch(
        _url("integrations/zotero", workspace),
        json={"config": {"apiKey": ZOTERO_SECRET}},
    )
    assert response.status_code == 200, response.text
    assert ZOTERO_SECRET not in response.text
    assert restarted.retrieve(workspace, ref) == ZOTERO_SECRET
    assert restarted.retrieve(uuid4(), ref) is None


def test_connect_validation_unknown_provider_and_permissions(
    clients: dict[str, TestClient], workspace: UUID
) -> None:
    owner = clients["owner"]
    invalid = owner.post(
        _url("integrations/orcid/connect", workspace),
        json={"config": {"orcidId": "not-an-orcid"}},
    )
    assert invalid.status_code == 422, invalid.text
    assert invalid.json()["code"] == "VALIDATION_ERROR"
    assert any(error["field"] == "orcidId" for error in invalid.json()["errors"])

    missing = owner.post(_url("integrations/zotero/connect", workspace), json={"config": {}})
    assert missing.status_code == 422
    assert {error["field"] for error in missing.json()["errors"]} >= {
        "apiKey",
        "libraryId",
        "libraryType",
    }

    unknown = owner.post(_url("integrations/bitbucket/connect", workspace), json={"config": {}})
    assert unknown.status_code == 404

    editor = clients["editor"]
    forbidden = editor.post(
        _url("integrations/github/connect", workspace),
        json={"config": {"username": "lab"}},
    )
    assert forbidden.status_code == 403
    assert editor.get(_url("integrations", workspace)).status_code == 200
    assert clients["viewer"].get(_url("integrations", workspace)).status_code == 200


def test_api_key_lifecycle_never_leaks_secret_material(owner: TestClient, workspace: UUID) -> None:
    created = owner.post(
        _url("api-keys", workspace),
        json={"name": "CI pipeline", "scopes": ["papers:read"], "expiresInDays": 30},
    )
    assert created.status_code == 201, created.text
    assert created.headers["Cache-Control"] == "no-store"
    body = created.json()
    token = body["token"]
    record = body["record"]
    assert token.startswith("ros_key_")
    assert record["prefix"] == "ros_key"
    assert record["lastFour"] == token[-4:]
    assert record["expiresAt"] is not None
    assert "keyHash" not in json.dumps(record)
    assert token not in json.dumps(record)

    with _session(owner, workspace) as session:
        key = session.execute(select(ApiKey).where(ApiKey.id == UUID(record["id"]))).scalar_one()
        assert key.key_hash == hashlib.sha256(token.encode("utf-8")).hexdigest()
        assert key.key_hash != token

    events = _audit_events(owner, workspace, "integration.key.create", UUID(record["id"]))
    assert len(events) == 1
    assert token not in json.dumps(events[0].metadata_json)

    listed = owner.get(_url("api-keys", workspace))
    assert listed.status_code == 200
    assert token not in listed.text
    assert "keyHash" not in listed.text
    assert "key_hash" not in listed.text

    used = owner.post(_url(f"api-keys/{record['id']}/usage", workspace))
    assert used.status_code == 200
    assert used.json()["usageCount"] == 1
    assert used.json()["lastUsedAt"] is not None

    revoked = owner.delete(_url(f"api-keys/{record['id']}", workspace))
    assert revoked.status_code == 200
    assert revoked.json()["revokedAt"] is not None

    blocked = owner.post(_url(f"api-keys/{record['id']}/usage", workspace))
    assert blocked.status_code == 409

    rejected_scope = owner.post(
        _url("api-keys", workspace),
        json={"name": "Bad scope", "scopes": ["admin:everything"]},
    )
    assert rejected_scope.status_code == 422
    short_name = owner.post(
        _url("api-keys", workspace), json={"name": "ab", "scopes": ["papers:read"]}
    )
    assert short_name.status_code == 422


def test_zotero_sync_persists_provenance_and_is_idempotent(
    owner: TestClient, workspace: UUID
) -> None:
    _connect(
        owner,
        workspace,
        "zotero",
        {"apiKey": ZOTERO_SECRET, "libraryId": "1234567", "libraryType": "user"},
    )
    selection = ["ZOTERO-DEMO-0001", "ZOTERO-DEMO-0002"]
    preview = owner.post(
        _url("integrations/zotero/sync-preview", workspace), json={"selection": selection}
    )
    assert preview.status_code == 200, preview.text
    preview_body = preview.json()
    assert preview_body["simulated"] is True
    assert preview_body["environment"] == "demo"
    assert [item["externalId"] for item in preview_body["items"]] == selection

    first = owner.post(_url("integrations/zotero/sync", workspace), json={"selection": selection})
    assert first.status_code == 201, first.text
    job = first.json()
    assert job["simulated"] is True
    assert job["summary"]["total"] == 2
    assert job["summary"]["created"] == 2
    assert len(job["externalRecordIds"]) == 2

    with _session(owner, workspace) as session:
        papers = list(
            session.execute(
                select(Paper).where(
                    Paper.workspace_id == workspace,
                    Paper.external_id.in_(selection),
                )
            ).scalars()
        )
        assert len(papers) == 2
        paper = next(item for item in papers if item.external_id == "ZOTERO-DEMO-0001")
        assert paper.provenance["source"] == "zotero"
        assert paper.provenance["sourceExternalId"] == "ZOTERO-DEMO-0001"
        assert paper.authors
        assert paper.doi

        records = list(
            session.execute(
                select(IntegrationExternalRecord).where(
                    IntegrationExternalRecord.workspace_id == workspace,
                    IntegrationExternalRecord.provider_id == "zotero",
                )
            ).scalars()
        )
        assert len(records) == 2
        assert {record.external_id for record in records} == set(selection)

    second = owner.post(_url("integrations/zotero/sync", workspace), json={"selection": selection})
    assert second.status_code == 201, second.text
    assert second.json()["summary"]["created"] == 0
    assert second.json()["summary"]["skipped"] == 2

    with _session(owner, workspace) as session:
        paper_count = session.execute(
            select(func.count())
            .select_from(Paper)
            .where(
                Paper.workspace_id == workspace,
                Paper.external_id.in_(selection),
            )
        ).scalar_one()
        record_count = session.execute(
            select(func.count())
            .select_from(IntegrationExternalRecord)
            .where(
                IntegrationExternalRecord.workspace_id == workspace,
                IntegrationExternalRecord.provider_id == "zotero",
            )
        ).scalar_one()
    assert paper_count == 2
    assert record_count == 2


def test_orcid_and_drive_syncs_are_idempotent(owner: TestClient, workspace: UUID) -> None:
    _connect(owner, workspace, "orcid", {"orcidId": "0000-0002-1825-0098"})

    orcid_first = owner.post(_url("integrations/orcid/sync", workspace))
    assert orcid_first.status_code == 201, orcid_first.text
    orcid_job = orcid_first.json()
    assert orcid_job["summary"]["total"] == 5
    # ORCID records link as external provenance only; no paper rows are created.
    assert orcid_job["summary"]["created"] == 0
    assert len(orcid_job["externalRecordIds"]) == 5
    orcid_second = owner.post(_url("integrations/orcid/sync", workspace))
    assert orcid_second.status_code == 201, orcid_second.text
    assert orcid_second.json()["summary"]["skipped"] == 5

    _connect(
        owner,
        workspace,
        "google-drive",
        {
            "folderId": "https://drive.google.com/drive/folders/simulated-folder",
            "folderName": "Shared datasets",
        },
    )
    drive_first = owner.post(_url("integrations/google-drive/sync", workspace))
    assert drive_first.status_code == 201, drive_first.text
    assert drive_first.json()["summary"]["total"] == 5
    assert drive_first.json()["summary"]["created"] == 4

    with _session(owner, workspace) as session:
        files = list(
            session.execute(
                select(ResearchFile).where(ResearchFile.workspace_id == workspace)
            ).scalars()
        )
        drive_files = [
            row for row in files if (row.provenance or {}).get("source") == "google-drive"
        ]
        assert len(drive_files) == 4
        assert all((row.provenance or {}).get("metadataOnly") is True for row in drive_files)
        assert all(row.size > 0 for row in drive_files)

    drive_second = owner.post(_url("integrations/google-drive/sync", workspace))
    assert drive_second.status_code == 201, drive_second.text
    assert drive_second.json()["summary"]["skipped"] == 5


def test_sync_rejects_unknown_project_and_unsupported_provider(
    owner: TestClient, workspace: UUID
) -> None:
    _connect(
        owner,
        workspace,
        "zotero",
        {"apiKey": ZOTERO_SECRET, "libraryId": "1234567", "libraryType": "user"},
    )
    unknown_project = owner.post(
        _url("integrations/zotero/sync", workspace), json={"projectId": str(uuid4())}
    )
    assert unknown_project.status_code == 404

    _connect(owner, workspace, "slack", {"channel": "#lab"})
    unsupported = owner.post(_url("integrations/slack/sync", workspace))
    assert unsupported.status_code == 422
    assert "does not support sync" in unsupported.json()["detail"]


def test_webhook_lifecycle_and_idempotent_retry(owner: TestClient, workspace: UUID) -> None:
    for bad in (
        {"name": "Bad", "url": "http://example.com/hook", "events": ["review.approved"]},
        {"name": "Bad", "url": "https://localhost/hook", "events": ["review.approved"]},
        {"name": "Bad", "url": "https://example.com/hook", "events": []},
        {"name": "Bad", "url": "https://example.com/hook", "events": ["unknown.event"]},
    ):
        response = owner.post(_url("webhooks", workspace), json=bad)
        assert response.status_code == 422, response.text

    created = owner.post(
        _url("webhooks", workspace),
        json={
            "name": "Lab hook",
            "url": "https://hooks.example.com/researchos",
            "events": ["review.approved", "integration.synced"],
            "enabled": True,
        },
    )
    assert created.status_code == 201, created.text
    webhook = created.json()

    tested = owner.post(_url(f"webhooks/{webhook['id']}/test", workspace))
    assert tested.status_code == 200, tested.text
    tested_body = tested.json()
    assert tested_body["ok"] is True
    assert tested_body["simulated"] is True
    assert tested_body["delivery"]["status"] == "simulated_success"
    assert tested_body["delivery"]["attempt"] == 1
    delivery_id = tested_body["delivery"]["id"]

    first_retry = owner.post(
        _url(f"webhook-deliveries/{delivery_id}/retry", workspace),
        headers={"Idempotency-Key": "retry-once"},
    )
    assert first_retry.status_code == 200, first_retry.text
    assert first_retry.json()["attempt"] == 2
    retried_id = first_retry.json()["id"]

    replay = owner.post(
        _url(f"webhook-deliveries/{delivery_id}/retry", workspace),
        headers={"Idempotency-Key": "retry-once"},
    )
    assert replay.status_code == 200
    assert replay.json()["id"] == retried_id
    assert replay.json()["attempt"] == 2

    with _session(owner, workspace) as session:
        deliveries = list(
            session.execute(
                select(WebhookDelivery).where(
                    WebhookDelivery.workspace_id == workspace,
                    WebhookDelivery.webhook_id == UUID(webhook["id"]),
                )
            ).scalars()
        )
        assert len(deliveries) == 2

    retries = _audit_events(owner, workspace, "integration.webhook.retry", UUID(retried_id))
    assert len(retries) == 1
    assert retries[0].metadata_json["attempt"] == 2

    disabled = owner.patch(_url(f"webhooks/{webhook['id']}", workspace), json={"enabled": False})
    assert disabled.status_code == 200
    blocked = owner.post(_url(f"webhook-deliveries/{retried_id}/retry", workspace))
    assert blocked.status_code == 409

    deleted = owner.delete(_url(f"webhooks/{webhook['id']}", workspace))
    assert deleted.status_code == 200
    with _session(owner, workspace) as session:
        remaining = session.execute(
            select(func.count())
            .select_from(WebhookDelivery)
            .where(WebhookDelivery.webhook_id == UUID(webhook["id"]))
        ).scalar_one()
    assert remaining == 0


def test_workspace_isolation_and_write_permissions(
    database_url: str, clients: dict[str, TestClient], workspace: UUID
) -> None:
    other = uuid4()
    with ExitStack() as stack:
        owner = stack.enter_context(
            TestClient(_build_client(database_url, workspace, "owner", other=other))
        )
        other_headers = {"X-Workspace-Id": str(other)}
        other_overview = owner.get(_url("integrations", other), headers=other_headers)
        assert other_overview.status_code == 200
        body = other_overview.json()
        assert all(item["connection"] is None for item in body["providers"])
        assert body["syncJobs"] == []
        assert body["externalRecords"] == []
        assert owner.get(_url("api-keys", other), headers=other_headers).json() == []
        assert owner.get(_url("webhooks", other), headers=other_headers).json() == []

        mismatched = owner.get(_url("integrations", other))
        assert mismatched.status_code == 404

    editor = clients["editor"]
    assert editor.get(_url("integrations", workspace)).status_code == 200
    assert (
        editor.post(
            _url("integrations/github/connect", workspace),
            json={"config": {"username": "lab"}},
        ).status_code
        == 403
    )
    assert (
        editor.post(
            _url("api-keys", workspace), json={"name": "Editor key", "scopes": ["papers:read"]}
        ).status_code
        == 403
    )
    assert (
        editor.post(
            _url("webhooks", workspace),
            json={
                "name": "Editor hook",
                "url": "https://example.com/hook",
                "events": ["review.approved"],
            },
        ).status_code
        == 403
    )
    assert editor.post(_url("integrations/zotero/sync", workspace), json={}).status_code == 403

    viewer = clients["viewer"]
    assert viewer.get(_url("integration-records", workspace)).status_code == 200
    assert viewer.get(_url("integration-providers", workspace)).status_code == 200
    assert viewer.post(_url("integrations/zotero/sync", workspace), json={}).status_code == 403


def test_disconnect_removes_secrets_and_records(owner: TestClient, workspace: UUID) -> None:
    _connect(
        owner,
        workspace,
        "zotero",
        {"apiKey": ZOTERO_SECRET, "libraryId": "1234567", "libraryType": "user"},
    )
    connection = _connection(owner, workspace, "zotero")
    connection_id = connection.id

    synced = owner.post(_url("integrations/zotero/sync", workspace))
    assert synced.status_code == 201, synced.text
    assert synced.json()["summary"]["created"] == 4

    disconnected = owner.delete(_url("integrations/zotero", workspace))
    assert disconnected.status_code == 200
    assert disconnected.json() == {"id": "zotero"}

    with _session(owner, workspace) as session:
        remaining = session.execute(
            select(Integration).where(
                Integration.workspace_id == workspace,
                Integration.integration_id == "zotero",
            )
        ).scalar_one_or_none()
        records = session.execute(
            select(func.count())
            .select_from(IntegrationExternalRecord)
            .where(
                IntegrationExternalRecord.workspace_id == workspace,
                IntegrationExternalRecord.provider_id == "zotero",
            )
        ).scalar_one()
    assert remaining is None
    assert records == 0
    assert _vault(owner).retrieve(workspace, f"integration:{connection_id}:apiKey") is None


def test_overview_reports_explicit_simulation_status(owner: TestClient, workspace: UUID) -> None:
    _connect(
        owner,
        workspace,
        "github",
        {"username": "my-lab", "token": "ghp_secret_token_9876"},
    )
    _connect(
        owner,
        workspace,
        "zotero",
        {"apiKey": ZOTERO_SECRET, "libraryId": "1234567", "libraryType": "user"},
    )
    synced = owner.post(_url("integrations/zotero/sync", workspace))
    assert synced.status_code == 201, synced.text

    overview = owner.get(_url("integrations", workspace))
    assert overview.status_code == 200
    body = overview.json()
    assert all(provider["simulated"] is True for provider in body["providers"])
    assert all(provider["environment"] == "demo" for provider in body["providers"])
    github = next(item for item in body["providers"] if item["providerId"] == "github")
    assert github["status"] == "connected"
    assert github["configComplete"] is True
    assert github["connection"]["accountLabel"] == "my-lab"
    assert "ghp_secret_token_9876" not in json.dumps(body)

    with _session(owner, workspace) as session:
        row = session.execute(
            select(Integration).where(
                Integration.workspace_id == workspace,
                Integration.integration_id == "github",
            )
        ).scalar_one()
        jobs = session.execute(
            select(func.count())
            .select_from(IntegrationSyncJob)
            .where(IntegrationSyncJob.workspace_id == workspace)
        ).scalar_one()
        webhooks = session.execute(
            select(func.count()).select_from(Webhook).where(Webhook.workspace_id == workspace)
        ).scalar_one()
    assert row.account_label == "my-lab"
    assert jobs == 1
    assert webhooks == 0
