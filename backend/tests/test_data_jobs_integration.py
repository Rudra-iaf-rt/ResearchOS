"""WP-8 integration tests for import, export, backup, restore, and retention.

The suite runs against a dedicated workspace so it never collides with the
development workspace or other integration modules. It is skipped unless
``RESEARCHOS_TEST_DATABASE_URL`` points at the Phase 8 schema.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.core.config import DEFAULT_BACKUP_SIGNING_KEY
from app.data.envelope import payload_checksum, payload_signature
from app.jobs.retention import purge_workspace
from app.main import create_app
from app.models.audit import AuditEvent
from app.models.data_jobs import BackupManifest, ExportJob
from app.models.knowledge import Paper
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000f1")
OTHER_WORKSPACE_ID = UUID("0192f5c0-0000-7000-8000-0000000000f2")
MARK = "wp8"


def _settings(database_url: str, role: str) -> Any:
    return build_test_settings(
        database_url=database_url,
        database_pool_size=3,
        backup_signing_key=DEFAULT_BACKUP_SIGNING_KEY,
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
        for role in ("owner", "editor", "viewer"):
            application = create_app(_settings(database_url, role), db_probe=lambda: 0.1)
            mapping[role] = stack.enter_context(TestClient(application))
        yield mapping
    finally:
        stack.close()


@pytest.fixture(scope="module")
def owner(clients: dict[str, TestClient]) -> TestClient:
    return clients["owner"]


@contextmanager
def _session(client: TestClient) -> Iterator[Any]:
    application = cast(Any, client.app)
    with application.state.session_factory() as session:
        session.execute(
            text("SELECT set_config('app.workspace_id', :workspace_id, false)"),
            {"workspace_id": str(WORKSPACE_ID)},
        )
        yield session


def _url(path: str, workspace: UUID = WORKSPACE_ID) -> str:
    return f"/api/v1/workspaces/{workspace}/{path}"


def _create_project(client: TestClient, title: str) -> dict[str, Any]:
    response = client.post(
        _url("projects"),
        json={
            "title": title,
            "description": "wp8",
            "objectives": ["restore"],
            "status": "active",
            "progress": 0,
            "tags": ["wp8"],
            "startDate": "2026-01-01",
            "targetDate": "2026-12-31",
            "accent": "teal",
        },
    )
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _create_backup(client: TestClient) -> dict[str, Any]:
    response = client.post(_url("backups"))
    assert response.status_code == 201, response.text
    return cast(dict[str, Any], response.json())


def _records(*rows: dict[str, str]) -> list[dict[str, Any]]:
    return [{"sourceIndex": index, "values": values} for index, values in enumerate(rows)]


def test_import_validate_ignores_client_status_and_mapped(owner: TestClient) -> None:
    response = owner.post(
        _url("imports/validate"),
        json={
            "mapping": {"title": "Title", "year": "Year"},
            "records": [
                {
                    "sourceIndex": 0,
                    "values": {"Title": "", "Year": "2020"},
                    "status": "valid",
                    "mapped": {"title": "Client says this is fine"},
                },
                {
                    "sourceIndex": 1,
                    "values": {"Title": "A real paper", "Year": "2021"},
                    "status": "invalid",
                    "mapped": {"title": "Ignored"},
                },
            ],
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert [record["status"] for record in body["records"]] == ["invalid", "valid"]
    assert body["records"][0]["mapped"]["title"] == ""
    assert body["records"][1]["mapped"]["title"] == "A real paper"
    assert body["summary"]["invalid"] == 1
    assert body["summary"]["valid"] == 1


def test_import_execute_is_server_validated_and_idempotent(owner: TestClient) -> None:
    token = uuid4().hex[:12]
    duplicate_doi = f"10.1000/{MARK}-dup-{token}"
    with _session(owner) as session:
        session.add(
            Paper(
                workspace_id=WORKSPACE_ID,
                title=f"Existing {token}",
                authors=[],
                year=2020,
                journal="",
                doi=duplicate_doi,
                abstract="",
                tags=[],
            )
        )
        session.commit()

    response = owner.post(
        _url("imports"),
        json={
            "source": "csv",
            "fileName": f"{MARK}.csv",
            "mapping": {"title": "Title", "year": "Year", "doi": "DOI"},
            "records": _records(
                {"Title": f"New {token}", "Year": "2024", "DOI": f"10.1000/{MARK}-new-{token}"},
                {"Title": f"Existing {token}", "Year": "2020", "DOI": duplicate_doi},
                {"Title": "", "Year": "2024", "DOI": ""},
            ),
        },
    )
    assert response.status_code == 201, response.text
    job = response.json()
    assert job["status"] == "ready"
    assert job["summary"]["valid"] == 1
    assert job["summary"]["duplicates"] == 1
    assert job["summary"]["invalid"] == 1
    import_id = job["id"]

    fetched = owner.get(_url(f"imports/{import_id}"))
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "ready"

    executed = owner.post(_url(f"imports/{import_id}/execute"), json={})
    assert executed.status_code == 200, executed.text
    first = executed.json()
    assert first["status"] == "completed"
    assert first["summary"]["imported"] == 1
    assert first["summary"]["skipped"] == 2

    again = owner.post(_url(f"imports/{import_id}/execute"), json={})
    assert again.status_code == 200
    assert again.json()["summary"]["imported"] == 1
    with _session(owner) as session:
        titles = list(
            session.execute(select(Paper.title).where(Paper.workspace_id == WORKSPACE_ID)).scalars()
        )
    assert titles.count(f"New {token}") == 1


def test_import_cancellation_persists_across_reloads(owner: TestClient) -> None:
    token = uuid4().hex[:12]
    created = owner.post(
        _url("imports"),
        json={
            "source": "bibtex",
            "fileName": f"{MARK}-cancel.bib",
            "mapping": {"title": "Title"},
            "records": _records({"Title": f"Cancelled {token}"}),
        },
    )
    assert created.status_code == 201, created.text
    import_id = created.json()["id"]

    cancelled = owner.post(_url(f"imports/{import_id}/cancel"))
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"

    reloaded = owner.get(_url(f"imports/{import_id}"))
    assert reloaded.status_code == 200
    assert reloaded.json()["status"] == "cancelled"

    executed = owner.post(_url(f"imports/{import_id}/execute"), json={})
    assert executed.status_code == 200
    assert executed.json()["status"] == "cancelled"
    assert executed.json()["summary"]["imported"] == 0


def test_csv_export_guards_spreadsheet_formulas(owner: TestClient) -> None:
    token = uuid4().hex[:12]
    with _session(owner) as session:
        session.add(
            Paper(
                workspace_id=WORKSPACE_ID,
                title=f"=SUM(A1) {token}",
                authors=["=cmd"],
                year=2024,
                journal="",
                doi="",
                abstract="",
                tags=[],
            )
        )
        session.commit()

    response = owner.post(
        _url("exports"),
        json={"scope": "library", "format": "csv"},
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["fileName"].endswith(".csv")
    assert body["mimeType"] == "text/csv"
    assert "'=SUM(A1)" in body["content"]
    assert "\"'=SUM(A1)" in body["content"]


def test_backup_preview_verifies_and_rejects_tampering(owner: TestClient) -> None:
    _create_project(owner, f"Backup subject {uuid4().hex[:8]}")
    backup = _create_backup(owner)
    manifest = backup["manifest"]
    assert manifest["signature"]
    assert len(manifest["signature"]) == 64
    assert manifest["checksum"]
    assert len(manifest["checksum"]) == 64
    assert manifest["complete"] is True

    preview = owner.post(
        _url("backups/preview"),
        json={"content": backup["content"]},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["checksumVerified"] is True
    assert preview.json()["complete"] is True
    assert preview.json()["workspaceMatch"] is True

    by_id = owner.post(
        _url("backups/preview"),
        json={"backupId": manifest["id"]},
    )
    assert by_id.status_code == 200, by_id.text

    envelope = json.loads(backup["content"])
    envelope["payload"]["projects"][0]["title"] = "tampered"
    tampered = owner.post(
        _url("backups/preview"),
        json={"content": json.dumps(envelope)},
    )
    assert tampered.status_code == 422
    assert tampered.json()["code"] == "VALIDATION_ERROR"

    envelope = json.loads(backup["content"])
    envelope["manifest"]["signature"] = ""
    unsigned = owner.post(
        _url("backups/preview"),
        json={"content": json.dumps(envelope)},
    )
    assert unsigned.status_code == 422


def test_failed_restore_leaves_workspace_unchanged(owner: TestClient) -> None:
    title = f"Atomic restore {uuid4().hex[:8]}"
    project = _create_project(owner, title)
    backup = _create_backup(owner)
    manifest_id = backup["manifest"]["id"]

    # Rewrite the stored payload with a valid signature/checksum but a row that
    # violates the database's NOT NULL constraint. Validation passes; the
    # insert fails after the clean delete, which must roll back atomically.
    with _session(owner) as session:
        manifest = session.get(BackupManifest, UUID(manifest_id))
        assert manifest is not None
        payload = copy.deepcopy(manifest.payload)
        for row in payload["projects"]:
            if row["id"] == project["id"]:
                row.pop("title", None)
        manifest.payload = payload
        manifest.checksum = payload_checksum(payload)
        manifest.signature = payload_signature(payload, DEFAULT_BACKUP_SIGNING_KEY)
        session.commit()

    response = owner.post(
        _url(f"backups/{manifest_id}/restore"),
        json={"strategy": "clean", "confirm": True},
    )
    assert response.status_code == 422, response.text
    assert "left unchanged" in response.json()["detail"]

    reloaded = owner.get(_url(f"projects/{project['id']}"))
    assert reloaded.status_code == 200, reloaded.text
    assert reloaded.json()["title"] == title


def test_restore_emits_data_restore_audit(owner: TestClient) -> None:
    backup = _create_backup(owner)
    manifest_id = backup["manifest"]["id"]

    response = owner.post(
        _url(f"backups/{manifest_id}/restore"),
        json={"strategy": "merge", "confirm": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["strategy"] == "merge"

    with _session(owner) as session:
        event = (
            session.execute(
                select(AuditEvent)
                .where(
                    AuditEvent.workspace_id == WORKSPACE_ID,
                    AuditEvent.action == "data.restore",
                    AuditEvent.target_id == WORKSPACE_ID,
                )
                .order_by(AuditEvent.occurred_at.desc(), AuditEvent.id.desc())
            )
            .scalars()
            .first()
        )
        assert event is not None
        metadata = event.metadata_json or {}
        assert metadata.get("backupId") == manifest_id
        assert metadata.get("strategy") == "merge"


def test_clean_restore_replaces_selected_collections(owner: TestClient) -> None:
    keep_title = f"Clean keep {uuid4().hex[:8]}"
    keep = _create_project(owner, keep_title)
    backup = _create_backup(owner)
    manifest_id = backup["manifest"]["id"]

    removed_title = f"Clean remove {uuid4().hex[:8]}"
    removed = _create_project(owner, removed_title)

    response = owner.post(
        _url(f"backups/{manifest_id}/restore"),
        json={"strategy": "clean", "confirm": True},
    )
    assert response.status_code == 200, response.text
    assert response.json()["strategy"] == "clean"

    assert owner.get(_url(f"projects/{keep['id']}")).status_code == 200
    assert owner.get(_url(f"projects/{removed['id']}")).status_code == 404


def test_retention_purges_expired_backup_and_export(owner: TestClient) -> None:
    backup = _create_backup(owner)
    manifest_id = UUID(backup["manifest"]["id"])
    export_id = UUID(backup["job"]["id"])

    with _session(owner) as session:
        results = purge_workspace(session, WORKSPACE_ID)
        session.commit()
    assert any(result.category == "backup_manifests" for result in results)

    with _session(owner) as session:
        assert session.get(BackupManifest, manifest_id) is not None
        assert session.get(ExportJob, export_id) is not None

    with _session(owner) as session:
        later = datetime.now(UTC) + timedelta(days=120)
        results = purge_workspace(session, WORKSPACE_ID, now=later)
        session.commit()
    deleted = {result.category: result.deleted for result in results}
    assert deleted.get("backup_manifests", 0) >= 1
    assert deleted.get("export_jobs", 0) >= 1

    with _session(owner) as session:
        assert session.get(BackupManifest, manifest_id) is None
        assert session.get(ExportJob, export_id) is None


def test_export_and_restore_permissions(clients: dict[str, TestClient]) -> None:
    viewer = clients["viewer"]
    editor = clients["editor"]

    assert (
        viewer.post(_url("exports"), json={"scope": "library", "format": "json"}).status_code == 403
    )
    assert (
        viewer.post(
            _url("imports"),
            json={
                "source": "csv",
                "mapping": {"title": "Title"},
                "records": _records({"Title": "Nope"}),
            },
        ).status_code
        == 403
    )

    assert editor.post(_url("backups")).status_code == 201
    restore = editor.post(
        _url(f"backups/{uuid4()}/restore"),
        json={"strategy": "merge", "confirm": True},
    )
    assert restore.status_code == 403


def test_workspace_isolation(owner: TestClient) -> None:
    foreign = owner.get(_url("backups", workspace=OTHER_WORKSPACE_ID))
    assert foreign.status_code == 404

    missing = owner.post(
        _url(f"backups/{uuid4()}/restore"),
        json={"strategy": "merge", "confirm": True},
    )
    assert missing.status_code == 404
