# Phase 9 WP-9.1 Completion Report: Document Upload & Storage Infrastructure

**Status:** WP-9.1 implementation and verification complete. Changes are uncommitted on `main` and this work package is stopped for approval. No WP-7 or later work was started.

## 1. Outcome

WP-9.1 adds server-backed document binary storage behind the existing workspace-scoped Files API and upgrades the existing File Manager to use it when the deployment opts into the server-authoritative mode.

Implemented:

- Streaming multipart upload with size, type, content, empty-file, interruption, checksum, duplicate, and workspace validation.
- Binary persistence through a storage-provider abstraction: local filesystem for development/testing, and an S3-compatible/MinIO adapter using AWS SigV4.
- SHA-256 checksum computation, storage verification, response headers, and browser-side download verification when Web Crypto is available.
- Workspace-scoped metadata on the existing `files` table via one Alembic migration; existing rows are preserved and classified as `metadata_only`.
- Download streaming with safe `Content-Disposition`, immutable integrity headers, and no exposure of internal storage keys or storage IDs.
- Existing soft-delete/Trash delete behavior retained; stored binaries are kept for restore semantics.
- Upgraded File Manager upload queue, drag-and-drop, file picker, progress, status display, retry of retryable failures, duplicate-conflict handling, details panel, download, and delete.
- Default local demo mode preserved as metadata-only without network requests.

## 2. Architecture inspected

- Backend layering: FastAPI application factory and middleware in `backend/app/main.py` and `backend/app/core/security.py`; workspace authentication and permissions in `backend/app/identity` and `backend/app/permissions`; generic workspace CRUD and serialization in `backend/app/api/resources.py` and `backend/app/schemas/resources.py`; idempotency in `backend/app/api/concurrency.py`; audit events in `backend/app/audit`; SQLAlchemy models in `backend/app/models/knowledge.py`; Alembic migrations under `backend/alembic/versions/`.
- Frontend layering: React Query and local demo storage, transport/cutover configuration in `src/services/cutover`, typed local APIs in `src/features/files/api.ts`, File Manager page and dialogs under `src/features/files`, shared UI primitives, and existing dialogs/navigation.
- Reused the existing `ResearchFile` (`files`) model, resource endpoint conventions, soft-delete/Trash flow, and `ResourceSpec` labels. Registered the document routes before the generic `files` collection so `/files/upload` is not captured as a file ID.
- Added document routes that read `request.app.state.settings` rather than a process-global settings cache, so injected deployment/test settings govern upload limits, storage roots, and staging directories.
- Extended `RequestSizeMiddleware` with a bounded streaming-upload path allowance for `/api/v1/workspaces/{workspace_id}/files/upload` while keeping authentication ahead of body buffering.

## 3. Files changed

### Backend modified

- `backend/app/models/knowledge.py` - storage metadata fields, `has_content` helper, unique `storage_id`, workspace/checksum index, upload-status check constraint.
- `backend/app/schemas/resources.py` - `UploadStatus` and response fields `uploadStatus`, `contentType`, `checksumSha256`, `storageProvider`, `hasContent`.
- `backend/app/api/resources.py` - Files resource label and soft-delete/Trash integration.
- `backend/app/api/router.py` - registers the document router before generic collection routes.
- `backend/app/core/config.py` - storage provider, local root, S3/MinIO settings, upload size/chunking, and staging configuration.
- `backend/app/core/security.py` - streaming upload request-size allowance.
- `backend/app/main.py` - middleware wiring for the streaming upload route and storage settings.
- `backend/.env.example` - document/storage environment variables.
- `backend/.gitignore` - ignores `var/`.
- `docker-compose.yml` - optional `minio` Compose profile and volume.

### Backend added

- `backend/alembic/versions/f8a2d6c4b731_wp9_document_storage_metadata.py` - WP-9.1 migration.
- `backend/app/api/documents.py` - upload and download routes.
- `backend/app/documents/__init__.py` - document service package.
- `backend/app/documents/service.py` - validation, duplicate lookup, persistence orchestration, and download stream opening.
- `backend/app/storage/__init__.py`
- `backend/app/storage/base.py` - provider protocol and typed storage errors.
- `backend/app/storage/factory.py` - provider selection from settings.
- `backend/app/storage/local.py` - local filesystem provider.
- `backend/app/storage/s3.py` - S3-compatible provider using stdlib HTTP and AWS SigV4.
- `backend/app/storage/multipart.py` - streaming multipart parser and staging cleanup.
- `backend/app/storage/paths.py` - workspace-scoped key construction, path-traversal guards, filename sanitization, and safe `Content-Disposition`.
- `backend/app/storage/validation.py` - supported document types, declared MIME checks, and safe signature/structure checks for PDF, DOCX, TXT, CSV, and JSON.
- `backend/tests/test_documents_integration.py` - 12 integration tests.
- `backend/tests/test_storage_units.py` - storage/path/validation/multipart/S3 unit tests (18 executed cases).

### Frontend modified

- `src/types/index.ts` - `UploadStatus` and storage metadata fields on `ResearchFile`; no internal storage keys in client types.
- `src/features/files/lib.ts` - `isStoredFile` helper.
- `src/features/files/api.ts` - metadata-only local creation, idempotent `mirrorServerFile`, and server-aware `remove`.
- `src/features/files/components/upload-dialog.tsx` - upload queue, drag/drop plus file picker, progress, status, error/retry handling, duplicate link, abort, and server/local modes.
- `src/features/files/components/file-preview-sheet.tsx` - stored vs metadata-only state, details rows, processing placeholder, download, and failure handling.
- `src/features/files/pages/files-page.tsx` - stored/metadata-only indicators, content-type display, drag/drop queueing, server-aware download/delete, and local-mode preservation.
- `src/services/cutover/index.ts` - `writeCutoverMirror` helper for cutover mirror writes.
- `src/components/navigation/create-dialogs-provider.tsx` - Files creation option compatibility.

### Frontend added

- `src/features/files/document-api.ts` - binary upload XHR client with `Idempotency-Key`, download fetch/checksum verification, and server delete with `If-Match`.
- `src/features/files/document-api.test.ts` - 26 client/API tests.
- `src/features/files/files.test.tsx` - 13 UI/integration tests.

### Untracked documents not produced by WP-9.1

Existing untracked `PHASE_9_*` discovery, mapping, prioritization, and related reports in the repository root predate this implementation and were left unchanged.

## 4. API endpoints

### Upload

`POST /api/v1/workspaces/{workspace_id}/files/upload`

- Requires `FILE_UPLOAD` permission and workspace access.
- `multipart/form-data` with one `file`, optional `folderId`, optional `projectId`, optional `description`.
- Optional `Idempotency-Key` header. When supplied, a successful response is stored and replayed for the same key and request body with status `201` and `Idempotency-Replayed: true`. A reused key with a different request follows the existing idempotency conflict behavior. Replay is checked before duplicate-checksum detection.
- Streams the incoming file into a staging `.part` file, validates it, computes SHA-256, writes the object through the configured provider, verifies storage integrity, then commits metadata and the idempotency receipt together.
- Success: `201` with `ResearchFileResponse` (`uploadStatus: completed`, `hasContent: true`, `contentType`, `checksumSha256`, `storageProvider`, and no `storageKey`/`storageId`), plus `ETag`, `Location`, and `X-Checksum-Sha256`.
- Failure behavior:
  - Unsupported extension, mismatched/unsupported declared MIME type, spoofed PDF/DOCX/JSON content: `415` (`UNSUPPORTED_MEDIA_TYPE` and field error codes such as `UNSUPPORTED_FILE_TYPE` or `INVALID_CONTENT_TYPE`).
  - Empty file: `422` with `EMPTY_FILE` field error.
  - Oversized file: `413` (`PAYLOAD_TOO_LARGE`) against `RESEARCHOS_DOCUMENT_MAX_UPLOAD_BYTES` (default 50 MiB).
  - Interrupted upload stream: `400` with an interruption detail and no completed metadata row.
  - Duplicate content in the same workspace: `409` (`CONFLICT`) with `errors[0].code = DUPLICATE_CHECKSUM` and `existingFileId`.
  - Storage unavailable/failure: `503` (`UNAVAILABLE`), transaction rollback, and compensating object deletion if an object was written; no file metadata row remains.
  - Missing permission: `403`.
- Failed attempts leave no `.part` staging files behind and do not create duplicate rows or activity on retry.

### Download

`GET /api/v1/workspaces/{workspace_id}/files/{file_id}/download`

- Requires `ARTIFACT_READ` permission and resolves the row inside the caller's workspace, excluding soft-deleted files.
- Success: `200` streaming response with `Content-Type`, safe `Content-Disposition: attachment; ...`, `Content-Length`, `X-Checksum-Sha256`, `Cache-Control: private, no-store`, and `ETag`.
- Cross-workspace, nonexistent, or soft-deleted files: `404`.
- Metadata-only legacy/local records with no binary: `409` (`CONFLICT`).

### Delete

Reuses the existing generic endpoint:

`DELETE /api/v1/workspaces/{workspace_id}/files/{file_id}`

- Uses the existing soft-delete/Trash behavior and optimistic concurrency (`If-Match` with version) rather than adding a parallel delete endpoint.
- The stored binary is retained for existing restore semantics.
- After soft-delete, the file and its download return `404`, and the item appears in Trash.
- Server-mode frontend delete calls this endpoint with the row version as `If-Match`; local metadata-only deletion continues through the local soft-delete path.

## 5. Storage providers and configuration

### Local provider (`local`)

- Default provider: `RESEARCHOS_STORAGE_PROVIDER=local`, root `RESEARCHOS_STORAGE_LOCAL_ROOT=var/storage`.
- Validates storage keys and confines resolved paths beneath the configured root, rejecting traversal/escape attempts.
- Streams writes to a temporary object in the destination directory, hashes while writing, checks byte size and SHA-256 against the staged upload, then uses an atomic replace.
- Removes partial/temporary objects on failure; rejects checksum mismatch with an integrity error.
- Supports streamed reads, `head`, checksum verification, and idempotent deletion.
- **Verification:** operational in the PostgreSQL integration tests and storage unit tests using a temporary local root.

### S3-compatible/MinIO provider (`s3` / `minio`)

- Implemented in `backend/app/storage/s3.py` as a self-contained stdlib HTTP client with AWS Signature Version 4 (no new backend dependency).
- Configurable endpoint URL, bucket, region, access key ID, secret access key, optional session token, path-style addressing, object prefix, TLS verification, and timeout.
- Supports put with SHA-256 metadata, streamed reads, head, checksum verification, and delete.
- Settings validation requires a bucket and credentials for `s3`/`minio`, and an endpoint URL for `minio`; rejects endpoint/prefix traversal and invalid configuration.
- An optional `minio` service profile exists in `docker-compose.yml` (ports `127.0.0.1:9000` and `9001`, persistent volume). It requires `MINIO_ROOT_USER` and `MINIO_ROOT_PASSWORD` and was not started or configured during WP-9.1.
- **Verification:** adapter operations were unit-tested against a local stub S3-compatible HTTP server (`_S3Stub`) that checks SigV4 authorization presence. It has **not** been run against a live MinIO or AWS S3 deployment. Do not treat S3/MinIO storage as operationally verified until it is configured with a real bucket and tested end to end.

### Relevant configuration

- `RESEARCHOS_STORAGE_PROVIDER` (`local`, `s3`, or `minio`; default `local`)
- `RESEARCHOS_STORAGE_LOCAL_ROOT` (default `var/storage`)
- `RESEARCHOS_DOCUMENT_MAX_UPLOAD_BYTES` (default `52428800`)
- `RESEARCHOS_DOCUMENT_STAGING_DIR` (optional; defaults to a temporary staging directory)
- `RESEARCHOS_STORAGE_S3_ENDPOINT_URL`
- `RESEARCHOS_STORAGE_S3_BUCKET`
- `RESEARCHOS_STORAGE_S3_REGION` (default `us-east-1`)
- `RESEARCHOS_STORAGE_S3_ACCESS_KEY_ID`
- `RESEARCHOS_STORAGE_S3_SECRET_ACCESS_KEY`
- `RESEARCHOS_STORAGE_S3_SESSION_TOKEN` (optional)
- `RESEARCHOS_STORAGE_S3_USE_PATH_STYLE` (default `true`)
- `RESEARCHOS_STORAGE_S3_PREFIX`
- `RESEARCHOS_STORAGE_S3_VERIFY_TLS` (default `true`)
- `RESEARCHOS_STORAGE_S3_TIMEOUT_SECONDS` (default `30`)

## 6. Database changes

Migration: `backend/alembic/versions/f8a2d6c4b731_wp9_document_storage_metadata.py`

- Revision: `f8a2d6c4b731`
- Down revision: `e6f2c8a4d901`
- Single Alembic head: `f8a2d6c4b731`

Added to `files`:

- `storage_id` UUID, nullable, unique constraint `uq_files_storage_id`
- `storage_key` varchar(1024), nullable (internal only, never serialized)
- `storage_provider` varchar(30), nullable
- `content_type` varchar(255), nullable
- `checksum_sha256` varchar(64), nullable
- `upload_status` varchar(20), not null, server default `metadata_only`
- Index `ix_files_workspace_checksum` on `(workspace_id, checksum_sha256)`
- Check constraint `ck_files_upload_status`: `upload_status IN ('completed', 'metadata_only')`

Data preservation:

- No tables or rows were dropped, reset, or rewritten.
- Existing `files` rows receive `upload_status = metadata_only` from the non-null server default because legacy prototype records never had stored binaries. Their original metadata is preserved.
- New uploads become `completed` only after successful object persistence and checksum verification.
- Duplicate checksum lookup is scoped to the workspace; the unique storage ID prevents two records from sharing an object identity.

Migration checks performed:

- `alembic heads` reports `f8a2d6c4b731 (head)`.
- `alembic check` reports no new operations.
- Migration test suite (`tests/test_migration_wp3.py`) passed 2 tests against the configured migration test database.
- No production or existing developer database reset was performed.

## 7. Frontend changes

- **Default local demo mode preserved:** when `VITE_SERVER_AUTHORITATIVE`, `VITE_CUTOVER_BASE_URL`, or `VITE_CUTOVER_WORKSPACE_ID` is not fully configured, uploads still create metadata-only records in the local demo database with no XHR/fetch network calls and are labeled Metadata only.
- **Server-backed upload mode:** when the cutover configuration is enabled, the upgraded `UploadDialog` sends binaries with `XMLHttpRequest` progress events, workspace header, and a per-file `Idempotency-Key`.
- **File Manager UI:** drag-and-drop anywhere on the files panel and file picker both queue files into the dialog; queue shows file name, type/size, `Queued`, `Uploading` with percent/progress bar, `Stored`, `Metadata only`, or `Failed` states.
- **Retry and error behavior:** network/timeout/abort and retryable server failures expose Retry. Retrying reuses the same `Idempotency-Key` so a response that committed on the server replays instead of duplicating data. Validation, type, oversized, empty, and duplicate failures are not offered a blind retry. Duplicate checksum conflicts display a `View existing file` link using `existingFileId`.
- **Server mirroring:** successful server uploads are mapped through `mapServerDocument` (excluding internal storage fields) and mirrored into local state with the server ID. Mirroring is idempotent: replaying or re-mirroring the same response does not create duplicate file rows or activity entries. Foreign-workspace server rows are rejected.
- **Abort/cancel:** an in-flight upload can be cancelled; retry uses the same key and does not leave a completed row or duplicate metadata.
- **Details panel:** `FilePreviewSheet` shows Stored vs Metadata-only badges and banners, upload status details, content type, SHA-256 checksum, storage provider, project/folder/kind/size/uploader/date metadata, processing placeholder (`Not started`; extraction/indexing not implemented), and a Download action for stored files. Metadata-only records show `Not recorded`/`Not available` and never issue a download request.
- **Download:** server-mode download fetches the binary with the workspace header, parses the server filename, verifies `X-Checksum-Sha256` when Web Crypto is available, and triggers a browser save only after success. Server error responses surface through typed toasts and do not save partial files.
- **Delete:** stored server-mode files call the server delete endpoint with `If-Match`, then remove the local mirror only after server confirmation. Local metadata-only files keep existing local soft-delete/Trash behavior.
- **Visual language and navigation:** existing components, badges, dialogs, toast patterns, File Manager layout, and local demo behavior are reused; no new navigation architecture was introduced.

## 8. Tests and verification results

All commands below were run from the repository root unless noted.

### Backend

- `backend/tests/test_documents_integration.py`: **12 passed** against PostgreSQL on `localhost:55432` with local storage.
  - Covers valid PDF upload/metadata/checksum, invalid type/mismatched MIME/spoofed content, empty and oversized uploads, duplicate checksum detection within a workspace (and allowed in another workspace), idempotent replay, interrupted upload cleanup, download bytes/headers, delete/soft-delete/Trash and blocked download, workspace isolation, simulated storage outage (`503`, no metadata), viewer upload denial (`403`), metadata-only download conflict (`409`), and TXT/CSV/JSON round trips.
- `backend/tests/test_storage_units.py`: **18 passed** (13 test functions with parametrized cases).
  - Covers path/key traversal rejection, filename sanitization, header-injection-safe `Content-Disposition`, supported declarations/content validation, local provider round trip/checksum verification/partial cleanup, S3-compatible provider round trip against the stub server, and streaming multipart parsing, multiple-file rejection, oversized rejection, and interruption.
- Full backend regression suite:
  - Command (from `backend`): `RESEARCHOS_TEST_DATABASE_URL=postgresql+psycopg://researchos:researchos@localhost:55432/researchos .\.venv\Scripts\python.exe -m pytest -q`
  - Result: **670 passed, 3 skipped** (environment-gated skips).
- Migration suite:
  - Command (from `backend`): `RESEARCHOS_MIGRATION_TEST_DATABASE_URL=postgresql+psycopg://researchos:researchos@localhost:55432/researchos_wp3_migration .\.venv\Scripts\python.exe -m pytest tests/test_migration_wp3.py -q`
  - Result: **2 passed**.
- Static checks (from `backend`):
  - `ruff check app tests`: clean.
  - `mypy app`: clean (105 files).
  - `alembic heads`: `f8a2d6c4b731 (head)`.
  - `alembic check`: no new operations.

### Frontend

- New targeted tests:
  - `src/features/files/document-api.test.ts`: **26 passed** - target resolution, server row mapping without internal storage fields, upload headers/FormData/progress/success, validation/size/duplicate/network/timeout/abort error handling, invalid response/missing key/unconfigured handling, download URL/headers/filename parsing/checksum pass/mismatch/skip, `triggerBrowserDownload`, and delete `If-Match`/error paths.
  - `src/features/files/files.test.tsx`: **13 passed** - server upload progress and mirror, failed upload retry with the same key and single mirror/activity, duplicate conflict link without retry, invalid type/oversized/empty no-retry states, cancel/retry safety, local metadata-only upload with no XHR, mirror idempotency, foreign workspace rejection, preview details/download success and failure, metadata-only preview with no fetch.
- Full frontend suite (`npm test`): **380 passed, 2 skipped** (pre-existing environment-gated skips).
- `npm run typecheck`: clean.
- `npm run lint`: clean.
- `npm run build`: succeeded (only the pre-existing chunk-size warning).

## 9. Security and data-integrity checks

- **Tenant/workspace isolation:** upload and download resolve paths and rows through `require_workspace` and workspace predicates. Cross-workspace metadata and download attempts return `404`; foreign workspace paths are rejected even with a matching header. Duplicate detection is workspace-scoped.
- **Permissions:** upload requires `FILE_UPLOAD`; download requires `ARTIFACT_READ`; viewer upload is denied with `403`.
- **Content validation and non-execution:** only PDF, DOCX, TXT, CSV, and JSON are accepted. Extension/declared MIME must match, and content is checked as data (PDF header, bounded DOCX ZIP inspection, JSON syntax) without executing, rendering, evaluating, or interpreting uploaded files.
- **Path safety:** storage keys are generated from workspace + random storage ID, validated, and confined under the provider root/prefix. Traversal segments are rejected. Display filenames are sanitized separately from storage keys, and `Content-Disposition` is header-injection safe.
- **Integrity:** SHA-256 is computed during streaming staging, supplied to the provider, and verified during local persistence; download responses include `X-Checksum-Sha256`. Browser download verification checks received bytes when Web Crypto is available. Local storage rejects mismatched size/digest and removes temporary objects.
- **No internal identifier leakage:** API schema and frontend mapper omit `storageKey` and `storageId`; tests assert they are absent from responses and mapped records. Frontend `writeCutoverMirror` and local mirroring only receive allow-listed response fields.
- **No false completion:** metadata is inserted only after the object write and checksum verification succeed. A failure after an object write triggers compensating deletion. Storage failure returns `503` and leaves no metadata row.
- **Interrupted/failed upload hygiene:** staging uses `.part` files removed in `finally`; interrupted multipart returns `400`; tests assert no `.part` residue. Retried uploads reuse the same idempotency key in server mode and idempotent mirroring prevents duplicate rows/activity.
- **Request safeguards:** auth remains ahead of body buffering; the upload route has a bounded streaming body limit (upload max + 1 MiB multipart allowance) instead of buffering arbitrary bodies in memory.
- **Duplicate content:** same-workspace SHA-256 duplicate returns structured `409` with `existingFileId`; idempotent replay of the same request is evaluated before duplicate detection so retries of a committed response are safe.
- **Soft delete:** deletion remains scoped, version-checked via `If-Match` in server mode, and block downloads of deleted files while preserving Trash/restore semantics.
- **Dependency surface:** no new backend dependency was added; S3 signing uses the Python standard library.

## 10. Limitations and explicitly not claimed

- WP-9.1 only; no work was started for WP-7 or later phases.
- The local demo mode intentionally remains metadata-only and does not store binaries. Stored binaries require the server-authoritative/cutover configuration.
- Metadata-only legacy/local records cannot be downloaded (`409`); no backfill of legacy binaries is possible because they were never stored.
- File preview remains an illustrative placeholder; inline rendering, text extraction, indexing, search/OCR, and document processing are not implemented. The details panel reports processing as `Not started`.
- Deletion is soft-delete/Trash, not hard purge; binaries are retained for restore semantics and there is no object garbage-collection/purge policy in WP-9.1.
- The S3/MinIO adapter is implemented and unit-tested against a stub server only; no live MinIO/AWS S3 bucket was configured or tested. The Compose MinIO profile is opt-in and requires credentials. Cloud object storage must not be described as operational until configured and end-to-end tested.
- Browser-side checksum verification depends on Web Crypto availability and is skipped gracefully where unavailable; server-side checksum verification remains authoritative.
- No malware/antivirus scanning, document sanitization/CDR, or OCR was added.
- No commits were created.

## 11. Local run instructions

### Backend with local storage

From the repository root:

```powershell
docker compose up -d db
```

From `backend`:

```powershell
# Use the existing backend virtual environment.
Copy-Item .env.example .env   # if not already created; set database credentials/URLs appropriately
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Ensure the API environment has at least:

```powershell
$env:RESEARCHOS_STORAGE_PROVIDER = "local"
$env:RESEARCHOS_STORAGE_LOCAL_ROOT = "var/storage"
# Optional: override the default 50 MiB upload limit.
$env:RESEARCHOS_DOCUMENT_MAX_UPLOAD_BYTES = "52428800"
```

Start the API using the repository's documented local command (see `backend/README.md` for development principal, runtime-role, and database URL setup):

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

### Optional MinIO profile (not verified in WP-9.1)

At the repository root, set credentials and start the profile:

```powershell
$env:MINIO_ROOT_USER = "replace-with-local-user"
$env:MINIO_ROOT_PASSWORD = "replace-with-local-password"
docker compose --profile minio up -d
```

Then configure `RESEARCHOS_STORAGE_PROVIDER=minio`, `RESEARCHOS_STORAGE_S3_ENDPOINT_URL=http://127.0.0.1:9000`, `RESEARCHOS_STORAGE_S3_BUCKET`, `RESEARCHOS_STORAGE_S3_ACCESS_KEY_ID`, `RESEARCHOS_STORAGE_S3_SECRET_ACCESS_KEY`, and optionally `RESEARCHOS_STORAGE_S3_REGION`/`RESEARCHOS_STORAGE_S3_USE_PATH_STYLE`. Treat this as unverified until a live round-trip download test is performed.

### Frontend

From the repository root:

```powershell
npm install   # if needed
npm run dev
```

The default local demo remains metadata-only. To enable server uploads/downloads, provide all three Vite variables for the local API and workspace, for example in `.env.local` or the shell:

```powershell
$env:VITE_SERVER_AUTHORITATIVE = "true"
$env:VITE_CUTOVER_BASE_URL = "http://127.0.0.1:8000"
$env:VITE_CUTOVER_WORKSPACE_ID = "<configured-dev-workspace-id>"
npm run dev
```

When any of the three values is missing, the File Manager stays in local metadata-only mode and makes no document network requests.

### Test commands

Backend (from `backend`):

```powershell
$env:RESEARCHOS_TEST_DATABASE_URL = "postgresql+psycopg://researchos:researchos@localhost:55432/researchos"
.\.venv\Scripts\python.exe -m pytest -q
```

Frontend (from repository root):

```powershell
npm test
npm run typecheck
npm run lint
npm run build
```

## 12. Approval gate

WP-9.1 is complete and awaiting review/approval. No subsequent work package has been started.
