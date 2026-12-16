# Phase 9 Document Intelligence implementation report

**Implementation advanced across WP-9.2–WP-9.9. Final acceptance remains open.** This report covers the document-intelligence development prompt. The separately named researcher-discovery reports are preserved.

## Architecture and APIs

Stored source objects remain attached to the existing `files` records. Intelligence tables hold processing runs, extracted pages, passages, metadata, bibliography, vectors, analyses, datasets and jobs. Temporary extraction verifies SHA-256 and dispatches parsers in a subprocess with a deadline. Publication keeps the last usable run visible when extraction fails. The optional PostgreSQL queue separates upload success from subsequent processing.

Under `/api/v1/workspaces/{workspaceId}/document-intelligence`:

| Routes | Purpose |
| --- | --- |
| `POST/GET /files/{fileId}/runs`, `GET /files/{fileId}/runs/{runId}/pages/{page}` | Run processing, inspect history and read extracted pages. |
| `GET/PATCH /files/{fileId}/metadata`, `POST /files/{fileId}/metadata/enrich` | Inspect and correct metadata, or request configured enrichment. |
| `GET /files/{fileId}/runs/{runId}/references` | Read source-run bibliography. |
| `GET /search`, `GET /semantic-search`, `GET /hybrid-search` | Retrieve current passages with source references and relevance scores. |
| `GET /files/{fileId}/analyses`, `PATCH /files/{fileId}/analyses/{analysisId}/fields/{fieldId}` | Inspect and review versioned suggestions. |
| `POST /datasets`, `PUT /datasets/{id}`, `POST/GET /datasets/{id}/versions`, `GET /datasets/{id}/compare` | Register, edit, attach, list and compare versions. Use the existing file download endpoint for the original. |
| `POST /files/{fileId}/jobs`, `GET /jobs`, `POST /jobs/{id}/cancel` | Queue work, inspect jobs and cancel queued work. |

The Files page provides source text inspection and keyword search. The complete document workspace, dataset interface, analysis review surface and Processing Center remain open.

## Migrations and security

Storage revision `f8a2d6c4b731` and intelligence revision `a9c4e7f2b815` were already present in the workspace. The new additive revisions `c91a8f24d730` and `d7b0a248fe13` add separate native/OCR text and search/workspace indexes. The test database migrated to head and Alembic reported no pending operations. Tenant models use forced PostgreSQL row-level security and the API scopes queries by workspace. Integrated document tests verify foreign-workspace reads are denied. No production schema or documents were changed.

## Local setup and deployment requirements

1. Install the existing hashed Python requirements and run `python -m alembic upgrade head` from `backend` against a disposable database. Use the documented migration-owner and restricted API runtime roles.
2. Configure local storage or a provisioned, private S3-compatible bucket in `backend/.env` using `.env.example`. Start the API in development mode with the demo identity and the frontend with the existing server-authoritative flags and an explicit CORS origin.
3. To enable automatic processing, set `RESEARCHOS_PROCESSING_WORKER_ENABLED=true`. Upload remains usable with the worker off. Optional providers are Tesseract, Crossref and HTTP embeddings/analysis. The local hash and rule-extraction providers support deterministic rehearsal. Keep provider tokens in backend environment configuration and use approved sources for any external provider request.
4. Use production-grade isolation and resource limits for untrusted parsing, validate backend startup, storage access, and background processing in the deployment environment, and qualify the configured external providers on approved documents.

## Verification

- Backend regression with integration, migration and non-owner runtime role fixtures enabled. **691 passed**. The final targeted extraction, storage, document and job regression suite passed 37 tests, including transient storage retry.
- Frontend suite. **380 passed, 2 opt-in historical cases skipped**. Frontend lint, type checking and the build passed. Backend Ruff and Mypy passed. Browser proof covers the existing project write-through regression and the new document upload → processing → search → source page flow.
- Early runs surfaced a stale schema table count, an eager browser preview fetch and smoke-test locator and artifact collisions. The schema assertion and preview fetch were corrected. The Chrome rerun used a separate artifact output directory.

The MinIO drill used a disposable server. Real upload/download, checksum equality, outage response, recovery after object-store restart and download after restarting a separate Uvicorn process passed. Legacy metadata-only and local storage behavior are covered by the document regression suite. The existing WP-9.1 completion report is preserved.

No load or soak test was run for the document-intelligence workloads. The parser has byte, page and text limits and a wall-clock deadline. PostgreSQL lexical indexing and bounded in-process vector ranking need corpus-size and concurrency measurements before a deployment commitment.

## Work packages

- [WP-9.1 Storage](PHASE_9_WP1_COMPLETION_REPORT.md)
- [WP-9.2 Extraction](PHASE_9_WP2_COMPLETION_REPORT.md)
- [WP-9.3 Metadata](PHASE_9_WP3_COMPLETION_REPORT.md)
- [WP-9.4 Page indexing](PHASE_9_WP4_COMPLETION_REPORT.md)
- [WP-9.5 Full-text search](PHASE_9_WP5_COMPLETION_REPORT.md)
- [WP-9.6 Semantic retrieval](PHASE_9_WP6_COMPLETION_REPORT.md)
- [WP-9.7 Structured analysis](PHASE_9_WP7_COMPLETION_REPORT.md)
- [WP-9.8 Dataset versions](PHASE_9_WP8_COMPLETION_REPORT.md)
- [WP-9.9 Processing orchestration](PHASE_9_WP9_COMPLETION_REPORT.md)

## Phase 10 readiness

File-backed, workspace-scoped passages are available as a foundation for future source-grounded retrieval. The original PDF page link was implemented using the verified download and browser page fragment. Its behavior in Chrome's PDF viewer remains unverified. The complete browser workflow, live provider verification and deployment failure and performance qualification remain open. Phase 10 conversational features were outside this implementation.
