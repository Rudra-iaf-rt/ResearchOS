"""WP-9.1 storage unit tests: paths, validation, local/S3 providers, multipart."""

from __future__ import annotations

import hashlib
import io
import threading
import zipfile
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

import pytest
from app.core.errors import AppError, register_exception_handlers
from app.storage.base import (
    StorageIntegrityError,
    StorageObjectNotFoundError,
    StorageSecurityError,
)
from app.storage.local import LocalStorageProvider
from app.storage.multipart import parse_streaming_multipart
from app.storage.paths import (
    build_storage_key,
    safe_content_disposition,
    sanitize_display_filename,
    sanitize_storage_filename,
    validate_storage_key,
)
from app.storage.s3 import S3StorageProvider
from app.storage.validation import (
    SUPPORTED_DOCUMENTS,
    validate_document_content,
    validate_document_declaration,
)
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from tests.conftest import build_test_settings

WORKSPACE_ID = uuid4()
OTHER_WORKSPACE_ID = uuid4()
PDF_BYTES = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"


def _write(tmp_path: Path, name: str, data: bytes) -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


def _docx_bytes() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<document/>")
    return buffer.getvalue()


@pytest.fixture
def local_provider(tmp_path: Path) -> LocalStorageProvider:
    return LocalStorageProvider(tmp_path / "storage", chunk_size=8)


def test_paths_build_workspace_scoped_key_and_reject_traversal() -> None:
    storage_id = uuid4()
    key = build_storage_key(WORKSPACE_ID, storage_id, "Étude final.pdf")
    assert key.startswith(f"workspaces/{WORKSPACE_ID}/documents/{storage_id}/")
    assert key.endswith(".pdf")
    assert ".." not in key
    assert validate_storage_key(key, expected_workspace_id=WORKSPACE_ID) == key

    with pytest.raises(AppError):
        build_storage_key(WORKSPACE_ID, storage_id, "../escape.pdf")
    with pytest.raises(StorageSecurityError):
        validate_storage_key(key, expected_workspace_id=OTHER_WORKSPACE_ID)
    with pytest.raises(StorageSecurityError):
        validate_storage_key(f"workspaces/{WORKSPACE_ID}/documents/../../etc/passwd")
    with pytest.raises(StorageSecurityError):
        validate_storage_key(f"workspaces/{WORKSPACE_ID}/documents/{storage_id}/a\\b.pdf")


@pytest.mark.parametrize(
    "raw",
    ["../secret.pdf", "..\\secret.pdf", "C:\\temp\\a.pdf", "/etc/passwd", "a\x00b.pdf", " "],
)
def test_filename_sanitizers_reject_unsafe_names(raw: str) -> None:
    with pytest.raises(AppError):
        sanitize_display_filename(raw)


def test_filename_is_normalized_and_ascii_safe() -> None:
    assert sanitize_display_filename("  my   report  .pdf ") == "my report .pdf"
    assert sanitize_storage_filename("données final.pdf") == "donn_es_final.pdf"
    long_name = "x" * 400 + ".pdf"
    assert len(sanitize_display_filename(long_name)) == 255


def test_content_disposition_is_header_injection_safe() -> None:
    header = safe_content_disposition('report"\r\nX-Evil: 1.pdf')
    assert "\r" not in header
    assert "\n" not in header
    assert 'filename="report__X-Evil_1.pdf"' in header
    assert "filename*=UTF-8''" in header
    # The quoted ASCII fallback carries no embedded quote that could break the header.
    fallback = header.split(";", 1)[1].split(";", 1)[0]
    assert fallback.count('"') == 2


def test_supported_document_declarations_and_content(tmp_path: Path) -> None:
    cases = {
        "pdf": PDF_BYTES,
        "docx": _docx_bytes(),
        "txt": b"plain text\n",
        "csv": b"a,b\n1,2\n",
        "json": b'{"ok": true}\n',
    }
    for extension, data in cases.items():
        spec = SUPPORTED_DOCUMENTS[extension]
        path = _write(tmp_path, f"sample.{extension}", data)
        declared = validate_document_declaration(f"sample.{extension}", spec.canonical_mime)
        assert declared.kind == spec.kind
        validate_document_content(path, declared, len(data), max_bytes=1024)


def test_document_declaration_rejects_unknown_extension_and_mismatched_mime() -> None:
    with pytest.raises(AppError) as unknown:
        validate_document_declaration("malware.exe", "application/octet-stream")
    assert unknown.value.status_code == 415
    assert unknown.value.errors
    assert unknown.value.errors[0].code == "UNSUPPORTED_FILE_TYPE"

    with pytest.raises(AppError) as mismatch:
        validate_document_declaration("report.pdf", "text/plain")
    assert mismatch.value.status_code == 415
    assert mismatch.value.errors
    assert mismatch.value.errors[0].code == "INVALID_CONTENT_TYPE"

    with pytest.raises(AppError) as missing:
        validate_document_declaration("report.pdf", None)
    assert missing.value.status_code == 415


def test_document_content_rejects_empty_oversized_and_spoofed_binaries(tmp_path: Path) -> None:
    spec = SUPPORTED_DOCUMENTS["pdf"]
    empty = _write(tmp_path, "empty.pdf", b"")
    with pytest.raises(AppError) as empty_error:
        validate_document_content(empty, spec, 0, max_bytes=1024)
    assert empty_error.value.status_code == 422
    assert empty_error.value.errors
    assert empty_error.value.errors[0].code == "EMPTY_FILE"

    too_big = _write(tmp_path, "big.pdf", PDF_BYTES)
    with pytest.raises(AppError) as size_error:
        validate_document_content(too_big, spec, len(PDF_BYTES), max_bytes=5)
    assert size_error.value.status_code == 413

    not_pdf = _write(tmp_path, "fake.pdf", b"<html>not a pdf</html>")
    with pytest.raises(AppError) as header_error:
        validate_document_content(not_pdf, spec, not_pdf.stat().st_size, max_bytes=1024)
    assert header_error.value.status_code == 415

    text_spec = SUPPORTED_DOCUMENTS["txt"]
    png = _write(tmp_path, "fake.txt", b"\x89PNG\r\n\x1a\nnot text")
    with pytest.raises(AppError) as binary_error:
        validate_document_content(png, text_spec, png.stat().st_size, max_bytes=1024)
    assert binary_error.value.status_code == 415

    invalid_utf8 = _write(tmp_path, "bad.csv", b"a,b\n\xff\n")
    with pytest.raises(AppError) as utf8_error:
        validate_document_content(
            invalid_utf8,
            SUPPORTED_DOCUMENTS["csv"],
            invalid_utf8.stat().st_size,
            max_bytes=1024,
        )
    assert utf8_error.value.status_code == 415


def test_local_provider_round_trip_and_integrity(
    tmp_path: Path, local_provider: LocalStorageProvider
) -> None:
    storage_id = uuid4()
    key = build_storage_key(WORKSPACE_ID, storage_id, "report.pdf")
    source = _write(tmp_path, "source.pdf", PDF_BYTES)
    digest = hashlib.sha256(PDF_BYTES).hexdigest()

    stored = local_provider.put_file(
        storage_key=key,
        file_path=source,
        size=len(PDF_BYTES),
        checksum_sha256=digest,
        content_type="application/pdf",
    )
    assert stored.checksum_sha256 == digest
    assert stored.provider == "local"
    assert local_provider.head(key) is not None
    assert b"".join(local_provider.open_stream(key, chunk_size=5)) == PDF_BYTES
    assert local_provider.verify_checksum(key, digest) is True
    assert local_provider.verify_checksum(key, "0" * 64) is False

    local_provider.delete(key)
    assert local_provider.head(key) is None
    # Deleting again is deliberately idempotent.
    local_provider.delete(key)
    with pytest.raises(StorageObjectNotFoundError):
        list(local_provider.open_stream(key))


def test_local_provider_rejects_bad_checksum_and_removes_partial_object(
    tmp_path: Path, local_provider: LocalStorageProvider
) -> None:
    key = build_storage_key(WORKSPACE_ID, uuid4(), "report.pdf")
    source = _write(tmp_path, "source.pdf", PDF_BYTES)

    with pytest.raises(StorageIntegrityError):
        local_provider.put_file(
            storage_key=key,
            file_path=source,
            size=len(PDF_BYTES),
            checksum_sha256="f" * 64,
            content_type="application/pdf",
        )
    assert local_provider.head(key) is None


class _S3Stub(BaseHTTPRequestHandler):
    objects: dict[str, dict[str, bytes | str]] = {}

    def log_message(self, format: str, *args: object) -> None:
        return

    def _authorized(self) -> bool:
        return str(self.headers.get("Authorization", "")).startswith("AWS4-HMAC-SHA256 ")

    def do_PUT(self) -> None:  # noqa: N802 - stdlib handler API
        if not self._authorized():
            self.send_error(403)
            return
        length = int(self.headers.get("Content-Length", "0"))
        body = self.rfile.read(length)
        self.objects[self.path] = {
            "body": body,
            "content_type": self.headers.get("Content-Type", ""),
            "sha": self.headers.get("x-amz-meta-sha256", ""),
        }
        self.send_response(200)
        self.send_header("ETag", f'"{hashlib.sha256(body).hexdigest()}"')
        self.end_headers()

    def do_HEAD(self) -> None:  # noqa: N802
        record = self.objects.get(self.path)
        if record is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(record["body"])))
        self.send_header("x-amz-meta-sha256", str(record["sha"]))
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        record = self.objects.get(self.path)
        if record is None:
            self.send_error(404)
            return
        body = record["body"]
        assert isinstance(body, bytes)
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_DELETE(self) -> None:  # noqa: N802
        self.objects.pop(self.path, None)
        self.send_response(204)
        self.end_headers()


@pytest.fixture
def s3_stub() -> Iterator[tuple[S3StorageProvider, str]]:
    _S3Stub.objects = {}
    server = ThreadingHTTPServer(("127.0.0.1", 0), _S3Stub)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = int(server.server_address[1])
    provider = S3StorageProvider(
        provider_name="minio",
        bucket="documents",
        region="us-east-1",
        access_key_id="test-access",
        secret_access_key="test-secret",
        endpoint_url=f"http://127.0.0.1:{port}",
        use_path_style=True,
        chunk_size=7,
    )
    try:
        yield provider, f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


def test_s3_compatible_provider_round_trip(
    tmp_path: Path, s3_stub: tuple[S3StorageProvider, str]
) -> None:
    provider, endpoint = s3_stub
    assert endpoint.startswith("http://")
    key = build_storage_key(WORKSPACE_ID, uuid4(), "dataset.json")
    source = _write(tmp_path, "dataset.json", b'{"value": 1}\n')
    digest = hashlib.sha256(source.read_bytes()).hexdigest()

    stored = provider.put_file(
        storage_key=key,
        file_path=source,
        size=source.stat().st_size,
        checksum_sha256=digest,
        content_type="application/json",
    )
    assert stored.checksum_sha256 == digest
    assert stored.etag == digest
    info = provider.head(key)
    assert info is not None
    assert info.size == source.stat().st_size
    assert b"".join(provider.open_stream(key, chunk_size=3)) == source.read_bytes()
    assert provider.verify_checksum(key, digest) is True
    provider.delete(key)
    assert provider.head(key) is None


def _multipart_app() -> FastAPI:
    app = FastAPI()
    app.state.settings = build_test_settings()
    register_exception_handlers(app)

    @app.post("/upload")
    async def upload(request: Request) -> dict[str, object]:
        staged = await parse_streaming_multipart(request, max_file_bytes=64)
        try:
            return {
                "filename": staged.filename,
                "contentType": staged.content_type,
                "size": staged.size,
                "checksum": staged.checksum_sha256,
                "fields": staged.fields,
            }
        finally:
            staged.cleanup()

    return app


def test_streaming_multipart_parses_file_and_fields() -> None:
    data = b"a,b\n1,2\n"
    with TestClient(_multipart_app()) as client:
        response = client.post(
            "/upload",
            files={"file": ("data.csv", data, "text/csv")},
            data={"folderId": "folder-1", "description": "pilot"},
        )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["filename"] == "data.csv"
    assert body["size"] == len(data)
    assert body["checksum"] == hashlib.sha256(data).hexdigest()
    assert body["fields"] == {"folderId": "folder-1", "description": "pilot"}


def test_streaming_multipart_rejects_missing_multiple_and_oversized_files() -> None:
    app = _multipart_app()
    with TestClient(app) as client:
        missing = client.post("/upload", files={"folderId": (None, "folder-1")})
        assert missing.status_code == 422
        assert missing.json()["code"] == "VALIDATION_ERROR"

        multiple = client.post(
            "/upload",
            files=[
                ("file", ("one.txt", b"one", "text/plain")),
                ("file", ("two.txt", b"two", "text/plain")),
            ],
        )
        assert multiple.status_code == 422

        oversized = client.post(
            "/upload",
            files={"file": ("big.txt", b"x" * 80, "text/plain")},
        )
        assert oversized.status_code == 413
        assert oversized.json()["code"] == "PAYLOAD_TOO_LARGE"

        wrong_media = client.post(
            "/upload",
            content=b"not multipart",
            headers={"Content-Type": "application/json"},
        )
        assert wrong_media.status_code == 415


def test_streaming_multipart_rejects_interrupted_stream() -> None:
    boundary = "----researchos-test"
    body = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="report.pdf"\r\n'
        "Content-Type: application/pdf\r\n\r\n"
    ).encode() + b"%PDF-1.4\n" + f"\r\n--{boundary}".encode()
    # Missing the closing `--` and the trailing CRLF: a truncated upload.
    with TestClient(_multipart_app()) as client:
        response = client.post(
            "/upload",
            content=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
    assert response.status_code == 400
    assert "interrupted" in response.json()["detail"].lower()
