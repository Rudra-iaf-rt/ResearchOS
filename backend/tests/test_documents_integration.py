"""WP-9.1 document upload, download, and storage integration tests.

Skipped unless ``RESEARCHOS_TEST_DATABASE_URL`` points at a migrated PostgreSQL
instance. Each module run uses fresh workspace ids so its checksum-duplicate and
trash assertions never collide with another module.

The suite covers the contract the UI depends on: streaming upload, declared type
and content validation, size limits, SHA-256 checksums, duplicate detection,
idempotent retries, download, soft delete, workspace isolation, viewer
permissions, storage failure compensation, and legacy metadata-only records.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from app.core.config import DEFAULT_DEV_USER_ID
from app.intelligence.worker import process_workspace_job
from app.main import create_app
from app.models.intelligence import ProcessingJob
from app.storage.base import StorageProvider, StorageUnavailableError
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from tests.conftest import build_test_settings

pytestmark = pytest.mark.integration

WORKSPACE_ID = uuid4()
OTHER_WORKSPACE_ID = uuid4()
VIEWER_WORKSPACE_ID = uuid4()
DEV_USER_ID = DEFAULT_DEV_USER_ID
MAX_BYTES = 4096
MARK = uuid4().hex[:8]


def _pdf(marker: str | None = None) -> bytes:
    tag = marker or uuid4().hex
    return b"%PDF-1.4\n%" + tag.encode("ascii") + b"\n1 0 obj\n<<>>\nendobj\n%%EOF\n"


def _url(workspace: UUID = WORKSPACE_ID, suffix: str = "") -> str:
    base = f"/api/v1/workspaces/{workspace}/files"
    return base if not suffix else f"{base}/{suffix}"


def _upload(
    client: TestClient,
    *,
    filename: str,
    data: bytes,
    content_type: str,
    workspace: UUID = WORKSPACE_ID,
    headers: dict[str, str] | None = None,
    fields: dict[str, str] | None = None,
) -> Any:
    return client.post(
        _url(workspace, "upload"),
        files={"file": (filename, data, content_type)},
        data=fields or {},
        headers=_workspace_headers(workspace, headers),
    )


def _workspace_headers(workspace: UUID, headers: dict[str, str] | None) -> dict[str, str]:
    merged = dict(headers or {})
    if workspace != WORKSPACE_ID and "X-Workspace-Id" not in merged:
        merged["X-Workspace-Id"] = str(workspace)
    return merged


@pytest.fixture(scope="module")
def storage_roots(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    return {
        "storage": tmp_path_factory.mktemp("wp9-storage"),
        "staging": tmp_path_factory.mktemp("wp9-staging"),
    }


@pytest.fixture(scope="module")
def client(database_url: str, storage_roots: dict[str, Path]) -> Iterator[TestClient]:
    settings = build_test_settings(
        database_url=database_url,
        database_pool_size=3,
        dev_workspace_id=WORKSPACE_ID,
        dev_workspace_ids=(WORKSPACE_ID, OTHER_WORKSPACE_ID),
        dev_identity_autoprovision=True,
        storage_provider="local",
        storage_local_root=storage_roots["storage"],
        document_staging_dir=storage_roots["staging"],
        document_max_upload_bytes=MAX_BYTES,
    )
    application = create_app(settings, db_probe=lambda: 0.1)
    with TestClient(application) as test_client:
        yield test_client


@pytest.fixture(scope="module")
def settings_for_storage(database_url: str, storage_roots: dict[str, Path]) -> dict[str, Any]:
    return {
        "database_url": database_url,
        "dev_workspace_id": WORKSPACE_ID,
        "dev_workspace_ids": (WORKSPACE_ID, OTHER_WORKSPACE_ID),
        "dev_identity_autoprovision": True,
        "storage_provider": "local",
        "storage_local_root": storage_roots["storage"],
        "document_staging_dir": storage_roots["staging"],
        "document_max_upload_bytes": MAX_BYTES,
    }


def test_upload_valid_pdf_records_metadata_and_checksum(client: TestClient) -> None:
    data = _pdf()
    digest = hashlib.sha256(data).hexdigest()
    name = f"{MARK} paper.pdf"

    response = _upload(
        client,
        filename=name,
        data=data,
        content_type="application/pdf",
        fields={"description": "Pilot PDF"},
    )

    assert response.status_code == 201, response.text
    body = cast(dict[str, Any], response.json())
    assert body["name"] == name
    assert body["kind"] == "pdf"
    assert body["size"] == len(data)
    assert body["contentType"] == "application/pdf"
    assert body["checksumSha256"] == digest
    assert body["uploadStatus"] == "completed"
    assert body["hasContent"] is True
    assert body["storageProvider"] == "local"
    assert body["description"] == "Pilot PDF"
    assert body["workspaceId"] == str(WORKSPACE_ID)
    assert body["uploadedBy"]["id"] == str(DEV_USER_ID)
    assert response.headers["X-Checksum-Sha256"] == digest
    assert response.headers["ETag"] == '"1"'
    assert response.headers["Location"].endswith(f"/{body['id']}")

    # Internal object keys and storage ids never cross the wire.
    assert "storageKey" not in body
    assert "storage_key" not in body
    assert "storageId" not in body

    fetched = client.get(_url(suffix=body["id"]))
    assert fetched.status_code == 200
    assert fetched.json()["uploadStatus"] == "completed"


def test_upload_rejects_invalid_type_empty_and_oversized(client: TestClient) -> None:
    bad_type = _upload(
        client,
        filename=f"{MARK} payload.exe",
        data=b"MZ executable",
        content_type="application/octet-stream",
    )
    assert bad_type.status_code == 415
    assert bad_type.json()["code"] == "UNSUPPORTED_MEDIA_TYPE"
    assert bad_type.json()["errors"][0]["code"] == "UNSUPPORTED_FILE_TYPE"

    wrong_mime = _upload(
        client,
        filename=f"{MARK} report.pdf",
        data=_pdf(),
        content_type="text/plain",
    )
    assert wrong_mime.status_code == 415
    assert wrong_mime.json()["errors"][0]["code"] == "INVALID_CONTENT_TYPE"

    spoofed = _upload(
        client,
        filename=f"{MARK} fake.pdf",
        data=b"<html>not a pdf</html>",
        content_type="application/pdf",
    )
    assert spoofed.status_code == 415

    empty = _upload(
        client,
        filename=f"{MARK} empty.txt",
        data=b"",
        content_type="text/plain",
    )
    assert empty.status_code == 422
    assert empty.json()["errors"][0]["code"] == "EMPTY_FILE"

    oversized = _upload(
        client,
        filename=f"{MARK} big.txt",
        data=b"x" * (MAX_BYTES + 10),
        content_type="text/plain",
    )
    assert oversized.status_code == 413
    assert oversized.json()["code"] == "PAYLOAD_TOO_LARGE"


def test_upload_detects_duplicate_checksum_in_workspace(client: TestClient) -> None:
    data = _pdf()
    first = _upload(
        client,
        filename=f"{MARK} original.pdf",
        data=data,
        content_type="application/pdf",
    )
    assert first.status_code == 201, first.text
    first_id = first.json()["id"]

    duplicate = _upload(
        client,
        filename=f"{MARK} copy.pdf",
        data=data,
        content_type="application/pdf",
    )
    assert duplicate.status_code == 409
    problem = duplicate.json()
    assert problem["code"] == "CONFLICT"
    assert problem["errors"][0]["code"] == "DUPLICATE_CHECKSUM"
    assert problem["existingFileId"] == first_id

    # The same bytes are accepted in a different workspace.
    other = _upload(
        client,
        filename=f"{MARK} other.pdf",
        data=data,
        content_type="application/pdf",
        workspace=OTHER_WORKSPACE_ID,
    )
    assert other.status_code == 201, other.text


def test_upload_is_idempotent_with_the_same_key(client: TestClient) -> None:
    data = _pdf()
    key = f"upload-{uuid4().hex}"
    headers = {"Idempotency-Key": key}

    first = _upload(
        client,
        filename=f"{MARK} idempotent.pdf",
        data=data,
        content_type="application/pdf",
        headers=headers,
    )
    assert first.status_code == 201, first.text

    second = _upload(
        client,
        filename=f"{MARK} idempotent.pdf",
        data=data,
        content_type="application/pdf",
        headers=headers,
    )
    assert second.status_code == 201, second.text
    assert second.headers["Idempotency-Replayed"] == "true"
    assert second.json()["id"] == first.json()["id"]


def test_interrupted_upload_returns_400_and_writes_nothing(
    client: TestClient, settings_for_storage: dict[str, Any]
) -> None:
    boundary = f"----researchos-{uuid4().hex}"
    body = (
        (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="cut.pdf"\r\n'
            "Content-Type: application/pdf\r\n\r\n"
        ).encode()
        + _pdf()
        + f"\r\n--{boundary}".encode()
    )
    # The closing `--\r\n` is deliberately absent: a client disconnected mid-flight.

    response = client.post(
        _url(suffix="upload"),
        content=body,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert response.status_code == 400
    assert "interrupted" in response.json()["detail"].lower()

    staging = Path(cast(str, settings_for_storage["document_staging_dir"]))
    assert not [path for path in staging.iterdir() if path.suffix == ".part"]


def test_download_returns_bytes_and_integrity_headers(client: TestClient) -> None:
    data = _pdf()
    digest = hashlib.sha256(data).hexdigest()
    uploaded = _upload(
        client,
        filename=f"{MARK} download.pdf",
        data=data,
        content_type="application/pdf",
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["id"]

    download = client.get(_url(suffix=f"{file_id}/download"))
    assert download.status_code == 200, download.text
    assert download.content == data
    assert download.headers["content-type"] == "application/pdf"
    assert download.headers["X-Checksum-Sha256"] == digest
    assert download.headers["Content-Length"] == str(len(data))
    assert download.headers["ETag"] == f'"{digest}"'
    assert download.headers["Content-Disposition"].startswith("attachment;")
    assert "no-store" in download.headers["Cache-Control"]


def test_delete_soft_deletes_and_blocks_download(client: TestClient) -> None:
    uploaded = _upload(
        client,
        filename=f"{MARK} deleted.pdf",
        data=_pdf(),
        content_type="application/pdf",
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["id"]

    fetched = client.get(_url(suffix=file_id))
    deleted = client.delete(_url(suffix=file_id), headers={"If-Match": fetched.headers["etag"]})
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"id": file_id}

    assert client.get(_url(suffix=file_id)).status_code == 404
    assert client.get(_url(suffix=f"{file_id}/download")).status_code == 404

    trash = client.get(f"/api/v1/workspaces/{WORKSPACE_ID}/trash", params={"search": MARK})
    assert trash.status_code == 200
    assert any(item["artifactId"] == file_id for item in trash.json()["items"])


def test_workspace_isolation_blocks_uploaded_binary(client: TestClient) -> None:
    uploaded = _upload(
        client,
        filename=f"{MARK} isolated.pdf",
        data=_pdf(),
        content_type="application/pdf",
    )
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["id"]

    foreign_headers = {"X-Workspace-Id": str(OTHER_WORKSPACE_ID)}
    assert client.get(_url(suffix=file_id), headers=foreign_headers).status_code == 404
    assert (
        client.get(_url(suffix=f"{file_id}/download"), headers=foreign_headers).status_code == 404
    )
    # A foreign path workspace is rejected even with a matching header.
    assert (
        client.get(
            f"/api/v1/workspaces/{OTHER_WORKSPACE_ID}/files/{file_id}/download",
            headers=foreign_headers,
        ).status_code
        == 404
    )


def test_storage_failure_returns_503_and_leaves_no_record(
    settings_for_storage: dict[str, Any],
) -> None:
    class FailingProvider(StorageProvider):
        provider_name = "local"

        def put_file(self, **_kwargs: Any) -> Any:
            raise StorageUnavailableError("simulated object store outage")

        def open_stream(self, *_args: Any, **_kwargs: Any) -> Iterator[bytes]:
            raise StorageUnavailableError("simulated object store outage")

        def head(self, *_args: Any, **_kwargs: Any) -> Any:
            raise StorageUnavailableError("simulated object store outage")

        def verify_checksum(self, *_args: Any, **_kwargs: Any) -> bool:
            raise StorageUnavailableError("simulated object store outage")

        def delete(self, *_args: Any, **_kwargs: Any) -> None:
            return None

    settings = build_test_settings(**settings_for_storage)
    application = create_app(settings, db_probe=lambda: 0.1, storage_provider=FailingProvider())
    name = f"{MARK} storage-down.pdf"

    with TestClient(application) as failing_client:
        response = _upload(
            failing_client,
            filename=name,
            data=_pdf(),
            content_type="application/pdf",
        )
        assert response.status_code == 503, response.text
        assert response.json()["code"] == "UNAVAILABLE"

        listed = failing_client.get(_url(), params={"search": name})
        assert listed.status_code == 200
        assert listed.json()["totalItems"] == 0

    staging = Path(cast(str, settings_for_storage["document_staging_dir"]))
    assert not [path for path in staging.iterdir() if path.suffix == ".part"]


def test_viewer_cannot_upload(database_url: str, tmp_path_factory: pytest.TempPathFactory) -> None:
    settings = build_test_settings(
        database_url=database_url,
        dev_workspace_id=VIEWER_WORKSPACE_ID,
        dev_workspace_ids=(VIEWER_WORKSPACE_ID,),
        dev_user_role="viewer",
        dev_identity_autoprovision=True,
        storage_local_root=tmp_path_factory.mktemp("wp9-viewer-storage"),
        document_max_upload_bytes=MAX_BYTES,
    )
    application = create_app(settings, db_probe=lambda: 0.1)
    with TestClient(application) as viewer_client:
        response = _upload(
            viewer_client,
            filename=f"{MARK} viewer.pdf",
            data=_pdf(),
            content_type="application/pdf",
            workspace=VIEWER_WORKSPACE_ID,
        )
    assert response.status_code == 403, response.text


def test_metadata_only_record_cannot_be_downloaded(client: TestClient) -> None:
    created = client.post(
        _url(),
        json={
            "name": f"{MARK} imported.pdf",
            "kind": "pdf",
            "size": 120,
            "description": "Imported metadata only",
        },
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert body["uploadStatus"] == "metadata_only"
    assert body["hasContent"] is False
    assert body["checksumSha256"] is None

    download = client.get(_url(suffix=f"{body['id']}/download"))
    assert download.status_code == 409
    assert download.json()["code"] == "CONFLICT"


def test_supported_text_formats_round_trip(client: TestClient) -> None:
    cases = [
        ("notes.txt", b"plain notes\n", "text/plain", "document"),
        ("data.csv", b"a,b\n1,2\n", "text/csv", "spreadsheet"),
        ("config.json", b'{"ok": true}\n', "application/json", "dataset"),
    ]
    for filename, data, content_type, kind in cases:
        unique_name = f"{MARK} {filename}"
        uploaded = _upload(
            client,
            filename=unique_name,
            data=data,
            content_type=content_type,
        )
        assert uploaded.status_code == 201, uploaded.text
        body = uploaded.json()
        assert body["kind"] == kind
        assert body["size"] == len(data)

        download = client.get(_url(suffix=f"{body['id']}/download"))
        assert download.status_code == 200
        assert download.content == data


def test_processing_versions_and_tenant_isolation(client: TestClient) -> None:
    title = f"Research fixture {uuid4()}"
    original = f"{title}\n\nSearchable quartz observation. DOI: 10.1000/example"
    upload = _upload(
        client, filename="paper.txt", data=original.encode(), content_type="text/plain"
    )
    assert upload.status_code == 201, upload.text
    file_id = upload.json()["id"]
    namespace = f"/api/v1/workspaces/{WORKSPACE_ID}/document-intelligence"
    path = f"{namespace}/files/{file_id}"
    first = client.post(f"{path}/runs")
    assert first.status_code == 201, first.text
    run = first.json()
    assert run["status"] == "completed"
    assert run["pageCount"] == 1
    page = client.get(f"{path}/runs/{run['id']}/pages/1")
    assert page.status_code == 200, page.text
    assert "Searchable quartz observation" in page.json()["text"]
    assert client.get(f"{path}/metadata").json()["doi"] == "10.1000/example"
    corrected = client.patch(f"{path}/metadata", json={"title": "Corrected literature title"})
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["provenance"]["title"]["origin"] == "manual"
    second = client.post(f"{path}/runs")
    assert second.status_code == 201
    assert second.json()["version"] == 2
    assert [row["current"] for row in client.get(f"{path}/runs").json()] == [True, False]
    assert client.get(_url(suffix=f"{file_id}/download")).content == original.encode()
    assert client.get(f"{path}/metadata").json()["title"] == "Corrected literature title"
    result = client.get(f"{namespace}/search", params={"q": "quartz"})
    assert result.status_code == 200, result.text
    found = result.json()["items"]
    assert found[0]["documentId"] == file_id
    assert found[0]["page"] == 1
    foreign = path.replace(str(WORKSPACE_ID), str(OTHER_WORKSPACE_ID))
    headers = {"X-Workspace-Id": str(OTHER_WORKSPACE_ID)}
    assert client.get(f"{foreign}/runs", headers=headers).status_code == 404
    assert client.get(f"{foreign}/metadata", headers=headers).status_code == 404


def test_dataset_analysis_and_background_job(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload = _upload(
        client,
        filename="observations.csv",
        content_type="text/csv",
        data=f"sample,measure\n{uuid4()},1\nother,\n".encode(),
    )
    assert upload.status_code == 201, upload.text
    file_id = upload.json()["id"]
    root = f"/api/v1/workspaces/{WORKSPACE_ID}/document-intelligence"
    dataset = client.post(f"{root}/datasets", json={"name": "Synthetic observations"})
    assert dataset.status_code == 201, dataset.text
    version_path = f"{root}/datasets/{dataset.json()['id']}/versions"
    result = client.post(version_path, json={"file_id": file_id})
    assert result.status_code == 201, result.text
    assert result.json()["stats"] == {"rowCount": 2, "missing": {"sample": 0, "measure": 1}}
    assert client.post(version_path, json={"file_id": file_id}).json()["id"] == result.json()["id"]

    upload = _upload(
        client,
        filename="methods.txt",
        content_type="text/plain",
        data=f"Methodology: We measured frequency response on a quartz sensor.\n{uuid4()}".encode(),
    )
    file_id = upload.json()["id"]
    runtime = cast(Any, client.app).state
    runtime.settings.embeddings_provider = "hash"
    try:
        path = f"{root}/files/{file_id}"
        response = client.post(f"{path}/jobs", headers={"Idempotency-Key": "phase9-worker-test"})
        assert response.status_code == 202, response.text
        job_id = response.json()["id"]
        assert (
            client.post(f"{path}/jobs", headers={"Idempotency-Key": "phase9-worker-test"}).json()[
                "id"
            ]
            == job_id
        )
        with runtime.session_factory.begin() as session:
            session.execute(
                text("SELECT set_config('app.workspace_id', :scope, true)"),
                {"scope": str(WORKSPACE_ID)},
            )
            stale = session.scalar(select(ProcessingJob).where(ProcessingJob.id == UUID(job_id)))
            assert stale is not None
            stale.attempts = 1
            stale.status = "running"
            stale.lease_owner = "stopped-worker"
            stale.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)

        def outage(_storage_key: str) -> None:
            raise StorageUnavailableError("synthetic storage outage")

        with monkeypatch.context() as patch:
            patch.setattr(runtime.storage_provider, "head", outage)
            assert process_workspace_job(
                runtime.session_factory,
                WORKSPACE_ID,
                runtime.settings,
                runtime.storage_provider,
                "test-worker",
            )
        with runtime.session_factory.begin() as session:
            session.execute(
                text("SELECT set_config('app.workspace_id', :scope, true)"),
                {"scope": str(WORKSPACE_ID)},
            )
            retry = session.scalar(select(ProcessingJob).where(ProcessingJob.id == UUID(job_id)))
            assert retry is not None
            assert retry.status == "queued"
            assert retry.error_code == "STORAGE_UNAVAILABLE"
            retry.available_at = datetime.now(UTC) - timedelta(seconds=1)
        assert process_workspace_job(
            runtime.session_factory,
            WORKSPACE_ID,
            runtime.settings,
            runtime.storage_provider,
            "test-worker",
        )
        jobs = client.get(f"{root}/jobs").json()
        job = next(row for row in jobs if row["id"] == job_id)
        assert job["status"] == "succeeded", job
        assert job["attempts"] == 3
        semantic = client.get(f"{root}/semantic-search", params={"q": "quartz sensor"})
        assert semantic.status_code == 200, semantic.text
        assert any(item["documentId"] == file_id for item in semantic.json()["items"])
        hybrid = client.get(f"{root}/hybrid-search", params={"q": "quartz sensor"})
        assert hybrid.status_code == 200, hybrid.text
        assert any(item["documentId"] == file_id for item in hybrid.json()["items"])
        analyses = client.get(f"{path}/analyses").json()
        field = next(row for row in analyses[0]["fields"] if row["field"] == "methodology")
        assert field["page"] == 1
        assert "quartz" in field["source"]
        review = client.patch(
            f"{path}/analyses/{analyses[0]['id']}/fields/{field['id']}",
            json={"status": "approved"},
        )
        assert review.status_code == 200, review.text
        assert review.json()["status"] == "approved"
    finally:
        runtime.settings.embeddings_provider = "disabled"
