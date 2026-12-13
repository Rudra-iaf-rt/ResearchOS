# ResearchOS — Development Log

Newest entries first. This log records scope, decisions, problems, and verification for each implementation phase.

---

## December 13, 2026 - Phase 8.1 WP-6 operational hardening

### Scope completed

- Added `backend/app/core/rate_limit.py`: fixed-window per-client limiter returning `429 RATE_LIMITED` with `Retry-After` and rate headers. Health, readiness, OpenAPI, docs, and preflight are exempt. The store is process-local behind a `RateLimitStore` protocol.
- Added `backend/app/core/security.py`: security-header middleware (HSTS, `X-Content-Type-Options`, frame denial, CSP, referrer, permissions, opener policy) and an application-level request timeout returning `504 GATEWAY_TIMEOUT`.
- Wired `TrustedHostMiddleware` from `RESEARCHOS_TRUSTED_HOSTS` and the new middleware into `backend/app/main.py`. The stack is now security headers, request context, timeout, rate limit, trusted host, CORS, authentication (outermost first).
- Added `backend/app/core/startup.py`: production startup refuses a development backup key, an empty trusted-host list, or a deployment with no retention owner (`RESEARCHOS_BACKGROUND_JOBS_ENABLED` or `RESEARCHOS_BACKGROUND_JOBS_EXTERNAL`).
- Extended the engine pool settings with `database_pool_overflow` and `database_pool_recycle_seconds` and wired them into `build_engine`.
- Added `consumer_receipts` plus `app/jobs/consumers.py`: `process_once` / `idempotent_handler` commit one receipt per `(workspace, consumer, dedupe_key)` in the same savepoint as the handler side effect, making at-least-once delivery duplicate-safe. Retention purges receipts after 30 days.
- Migration `d4e6a9c1f205` creates `consumer_receipts` with forced RLS and fixes E-10: the append-only ledger no longer has user foreign keys, and its workspace foreign key is `RESTRICT`, so actor deletes and workspace deletes never require disabling the audit trigger.
- Added backend tests for every finding plus config and pool coverage; updated `backend/README.md`, `TESTING.md`, `API_DOCUMENTATION.md`, `ARCHITECTURE.md`, and this log. E-2 was confirmed by the existing WP-4 CORS suite.

### Decisions and trade-offs

- Rate limiting is in-process because the approved Phase 8 topology is a single API process. A horizontally scaled deployment must supply a shared store; that limitation is documented rather than hidden.
- The timeout bounds handler time before the first response byte. If a response already started, the request is logged and left truncated instead of writing a second response.
- Workspaces remain soft-deleted. A hard workspace delete with audit history now fails explicitly (`RESTRICT`) rather than silently deleting or disabling the ledger trigger.
- `consumer_receipts` is a new tenant table (44 tenant tables, 48 total), so `test_schema` moved from 43 to 44.
- No local DB reset, no user-data deletion, no change to `researchos.demo.db.v1`, no schema v8 downgrade, no migration rewrite, no production auth/object storage, and no irreversible cutover.

### Verification

- Backend: `pytest` **611 passed, 2 skipped**; `tests/test_sync_integration.py` **5 passed**; migration suite **2 passed**; `ruff check` clean; `mypy app` **89 files clean**; `alembic check` **no new operations**.
- Frontend was not changed; the WP-5 frontend result (**341 passed, 2 skipped**) stands.
- The migration was applied to the local test database (`researchos`) and the disposable migration database; `alembic current` is `d4e6a9c1f205`.

### Follow-ups

- WP-7 and later work are not started. Stop after WP-6 and await explicit approval.
- A shared rate-limit store, audit-ledger archival, and a privileged hard-purge procedure remain later work.


## December 13, 2026 - Phase 8.1 WP-5 coverage, cursor sync, and workspace context

### Scope completed

- Added `backend/app/api/sync.py`: a cursor-based change feed over the append-only `audit_events` ledger plus a full snapshot resync route. Exactly the 20 writable cutover collections are covered; `trash` is excluded because it derives from a soft delete. Cursors are opaque base64url `(version, occurred_at, event id)` values. Invalid cursors return `400 INVALID_CURSOR`. Both routes are workspace-scoped and registered in `app/api/router.py`.
- Added `backend/tests/test_sync_integration.py` (5 database tests) for cursor round-trip, create/update/delete replay, snapshot continuation, invalid cursors, workspace isolation, and the exact 20-path scope.
- Added `src/services/cutover/coverage.ts` with an exhaustive classification of every database collection (`writable`, `read-only`, or `local-only`), explicit deferral reasons, `coverageSummary()`, and a drift assertion. `cutoverStatus()` now reports `authority: "partial"` plus the summary.
- Added `src/services/cutover/sync.ts`: explicit `pull()`/`resync()`, copy-on-write apply helpers, workspace-scoped localStorage checkpoints, cursor rejection handling, and a page budget. The real client and test fake implement `sync()` / `syncSnapshot()`.
- Added `src/services/cutover/context.ts`: one client, id map, journal, checkpoint, and sync client per workspace; a registry that switches the active workspace and rejects unknown or mismatched workspaces. `index.ts` resolves the default transport through this context.
- Added frontend tests: `coverage.test.ts` (4), `sync.test.ts` (6), and `context.test.ts` (5). Extended `client.ts`, `testing.ts`, `types.ts`, and `index.ts` with the sync and coverage contracts.
- Added `PHASE_8_1_WP5_REPORT.md`; updated `backend/README.md`, `TESTING.md`, `API_DOCUMENTATION.md`, `ARCHITECTURE.md`, and this log.

### Decisions and trade-offs

- The audit ledger is the change feed, so WP-5 adds no table, column, or migration. The feed cannot include writes that intentionally emit no audit event.
- A page returns the current authoritative row for each touched record rather than before/after snapshots. Upserts apply parent-first and deletes child-first.
- Sync is explicit. Reads stay local, and no UI read triggers hidden network I/O. There is no background poller or push channel.
- Checkpoints are stored under `researchos.cutover.sync.v1:<workspaceId>`. A cursor from another workspace is ignored, and the checkpoint advances only after the mirror write succeeds.
- The snapshot removes only rows mapped to a server id absent from the snapshot; unmapped local drafts are retained. A rejected cursor requires `resync()` rather than a guessed position.
- The demo app still has a single local mirror. The context API accepts per-workspace read/write callbacks and the tests prove store isolation, but multi-workspace local storage is not implemented.
- No schema change, no migration, no local DB reset, no user-data deletion, no production auth/object storage, and no irreversible cutover.

### Verification

- Backend: `pytest` **543 passed, 2 skipped**, `tests/test_sync_integration.py` **5 passed**, migration suite **2 passed**, `ruff check` clean, `mypy app` **84 files clean**, `alembic check` **no new operations**.
- Frontend: `npx vitest run` **341 passed, 2 skipped**, `npx tsc -b --noEmit` clean, `npx eslint . --max-warnings=0` clean, `npm run build` passed.
- The first cold dynamic import in `src/services/transport/index.test.ts` received a 20-second timeout because the parallel OneDrive-backed suite can exceed the 5-second default; its assertion is unchanged.

### Follow-ups

- WP-6 is not started. Stop after WP-5 and await explicit approval.
- Continuous sync, multi-workspace local storage, field-level conflict handling, and a two-browser sync E2E remain later work.
- The snapshot watermark race is documented: a write committing between the watermark and the row read may require one more resync.

---

## December 13, 2026 - Phase 8.1 WP-4 browser E2E, real selector, and CORS

### Scope completed

- Added explicit CORS settings to `backend/app/core/config.py`: `cors_allowed_origins`, `cors_allow_credentials`, `cors_allowed_methods`, `cors_allowed_headers`, `cors_expose_headers`, and `cors_max_age_seconds`. Origins must be exact `http(s)://host[:port]` values; a wildcard is rejected while credentials are enabled.
- Wired `CORSMiddleware` in `backend/app/main.py` only when an allow-list is configured, between request-context and authentication so preflight is answered before default-deny auth.
- Added backend config and CORS tests, including allowed/disallowed preflight, credentialed headers, disabled-by-default behaviour, and wildcard-without-credentials.
- Added `src/services/transport/index.test.ts`, which imports the real `@/services/transport` selector and proves local selection for missing/partial config and HTTP selection for complete config.
- Added `@playwright/test` as a devDependency and a browser E2E that starts real Uvicorn and Vite processes, creates a project through the UI, asserts the CORS response headers and server row, and reloads the app.
- Added an isolated E2E database preparation script (`backend/scripts/prepare_e2e_database.py`) and `test:e2e*` scripts. The live `researchos` database is not used by the browser test.
- Added `PHASE_8_1_WP4_REPORT.md`; updated `backend/README.md`, `backend/.env.example`, `TESTING.md`, and this log.

### Decisions and trade-offs

- CORS is opt-in: an empty allow-list installs no middleware, preserving the pre-WP-4 response shape for default installs.
- A credentialed wildcard is rejected at startup rather than relying on browser behaviour.
- The E2E uses installed Chrome (`channel: "chrome"`) to avoid downloading Playwright browser binaries.
- The browser test uses a dedicated `researchos_wp4_e2e` database so it never accumulates or deletes rows in the shared live database.
- No schema change, no migration, no production auth/object storage, no irreversible cutover, and no broad dependency upgrade.

### Verification

- Backend: `pytest` **538 passed, 2 skipped**, migration suite **2 passed**, `ruff check` clean, WP-4 files format clean, `mypy app tests scripts` **116 files clean**, `alembic check` **no new operations**.
- Frontend: `npm test` **326 passed, 2 skipped**, `npm run typecheck` clean, `npm run lint` clean, `npm run build` passed.
- Browser E2E: `npm run test:e2e` **1 passed** in installed Chrome.

### Follow-ups

- Real identity provider, credentialed cookie sessions, server-authoritative reads, and multi-browser coverage remain later work.
- Four pre-existing backend files remain unformatted under the current Ruff version; they were not reformatted in WP-4.
- Stop after WP-4 and await explicit approval for WP-5.

---

## December 11, 2026 - Phase 8.1 WP-2 reliability, retry, conflict, and pagination

### Scope completed

- Hardened `src/services/cutover/client.ts`: per-attempt deadline via `AbortController` + `Promise.race` (`CutoverTimeoutError`), caller cancellation (`CutoverAbortedError` with `requestSent`), bounded same-key retry/backoff with `Retry-After`, a closed/open/half-open circuit breaker (`CutoverCircuitOpenError`), and a `retries` stat.
- Retries reuse the exact method, body, and `Idempotency-Key`; only reads, creates, and whole batches retry. `401`/`403`/`409 VERSION_CONFLICT`/`422`/`428` and all other definitive 4xx never retry; updates and deletes never blind-retry.
- Bounded pagination with a page budget and strict validation: malformed `totalPages`/`hasNextPage`, repeated pages, duplicate ids, and empty pages that claim more data are rejected instead of looping.
- Hardened `src/services/cutover/transport.ts`: `409 VERSION_CONFLICT` raises `CutoverConflictError` carrying the server row, attempted payload, and pre-change local record without overwriting local state; timeouts and circuit-open refusals retain the pending journal; after-send cancellation raises `CutoverCancellationError` and retains the journal, while pre-send cancellation clears it; `mutate(updater, { signal })` added.
- Wired production defaults in `src/services/cutover/index.ts`: 15 s timeout, 3 attempts (250 ms base / 2 s cap), 5-failure / 10 s circuit.
- Added 20 frontend tests: 11 client reliability tests and 9 transport reliability tests.
- Added `PHASE_8_1_WP2_RELIABILITY_REPORT.md`; updated `IMPLEMENTATION_STATUS.md`, `TESTING.md`, and this log.

### Decisions and trade-offs

- A timeout is an unknown outcome, never proof that the server did not commit. The pending journal stays and recovery replays the same key.
- `IDEMPOTENCY_KEY_REUSED` and an in-flight `409 CONFLICT` retain the journal, because the key may already have committed a different body.
- No offline write queue was added (C-5). Writes still require a live server; the local mirror stays complete and flipping the flag back to local remains the rollback path.
- The circuit breaker is in-memory and per client instance. A reload resets it; the durable journal still governs recovery.
- No conflict-dialog UI was added. The typed error and its details are available, but wiring a feature-level merge/reapply flow is a later UI task.
- No backend change, no schema change, and no migration. `src/services/shadow/client.ts` pagination remains unbounded and is recorded as a later candidate.

### Verification

- Frontend: `tsc -b --noEmit`, `eslint .`, `npm test` (**317 passed, 2 env-gated skips**), `npm run build` all pass.
- Backend: `ruff check`, `ruff format --check` (115 files), `mypy app tests` (113 files), `pytest` (**508 passed** against PostgreSQL 16, serial), and `alembic check` (head `e9b2d7c4a110`, no new operations) pass.
- Required WP-2 cases are covered: retry after server commit + lost response, reload recovery with persisted stores, in-flight timeout, and single-mutation serialization.

### Follow-ups

- Phase 8.1 WP-3 (operation-specific idempotency and workspace-scoped `id_map`) requires explicit approval. It is expected to need a schema migration; stop and request approval before adding one.
- Conflict-dialog UI, offline queue, shadow-client pagination hardening, and browser-to-API E2E remain out of scope.

---

## December 11, 2026 - Phase 8.1 WP-1 mutation atomicity and recovery

### Scope completed

- Added `POST /api/v1/workspaces/{workspaceId}/batch-mutations` (`backend/app/api/resources.py`, `backend/app/schemas/batch.py`). One request validates the whole batch, applies every operation in one session, records audit/trash/owner-share rows in that same transaction, and commits once.
- Whole-batch `Idempotency-Key` uses the existing concurrency primitives; replay returns the stored `results` array, and a reused key with a different body returns `409 IDEMPOTENCY_KEY_REUSED`.
- Batch creates may reference an earlier create with `{"$ref": "<clientRef>"}`. Forward/unknown/duplicate refs are rejected before any write. Updates and deletes require `If-Match`; version conflicts roll the whole batch back.
- `BatchRequest` caps a batch at 200 operations. Failed batches leave zero domain rows, zero audit rows, and no poisoned idempotency key.
- Added `src/services/cutover/journal.ts`: a durable, workspace-scoped mutation journal storing the pending operations, id-map baseline, and the complete target local database. Writes are synchronous and verified; quota/unavailable/silently-dropped writes throw before any request is sent.
- Rewrote the cutover transport to send one atomic batch per local mutation, write the journal before the request, mark `server-committed` only after a server response, then install the local mirror and clear the journal. Mutations are serialized so two journal entries cannot overlap.
- Recovery: `recover()` resends a `pending` batch with the same key (server replays if it had committed) or installs a `server-committed` snapshot without another request. It runs automatically before the next mutation and is shared across concurrent callers.
- Error classification: definitive 4xx clears the journal (nothing was applied); network errors, 5xx, 408/425/429, and local quota failures retain it. A local failure after server commit throws `CutoverRecoveryPendingError` and leaves the journal as the recovery source.
- Batch operations are derived from the same diff planner: creates first, updates second, deletes last, with `$ref` for references to rows created in the same batch. Changes above the 200-operation limit abort before the journal/network instead of splitting.
- Added 16 backend integration tests, 6 journal tests, 2 client batch tests, and 7 transport batch/recovery tests; updated the existing cutover tests from per-row calls to the batch contract.
- Added `PHASE_8_1_WP1_ATOMICITY_REPORT.md`; updated `IMPLEMENTATION_STATUS.md` and `TESTING.md`.

### Decisions and trade-offs

- The server endpoint is the only atomicity claim. Independent create/update/delete HTTP calls are never described as atomic.
- The journal stores the whole target database. It is larger than a compact delta but makes recovery exact, including the synthetic `notebookEntries` stream.
- A definitive 4xx is treated as proof that the batch did not commit. A lost response (status 0) is not; it must be retried with the same key.
- If the id-map write or the `server-committed` journal update fails after the batch response, the pending journal remains valid and an idempotent replay repairs both.
- No production deployment, schema change, migration rewrite, reset, or cutover was performed.

### Verification

- Frontend: `tsc -b --noEmit`, `eslint .`, `npm test` (297 passed, 2 env-gated skips), `npm run build` all pass.
- Backend: `ruff check`, `ruff format --check`, `mypy app tests`, `alembic check` pass; `pytest` 508 passed against PostgreSQL 16.
- The running API container was not rebuilt or migrated; verification used the FastAPI test client against the real PostgreSQL instance.

### Follow-ups

- Phase 8.1 WP-2 has not started and requires approval.
- The WP-12 documents still contain wording to correct in WP-12: "one-click rollback", "stable write window", and the unverified browser-to-API cutover claim.

---

## December 10, 2026 - Phase 8 WP-12 cutover

### Scope completed

- Added a feature-flagged write-through cutover module under `src/services/cutover/`: types, config, the 21-collection scope matrix, diff planner, HTTP client, natural-key id map, write-through transport, barrel export, and a test-only fixture.
- Reworked `src/services/transport/index.ts` to keep the unchanged local adapter as the default and lazily resolve the cutover transport only when the flag, base URL, and workspace are all present.
- Added 35 unit tests across six files plus one gated real-server rehearsal harness.
- Rehearsed create, update, soft-delete, rollback, mirror verification, and cleanup against a fresh committed WP-10 staging workspace.
- Published `PHASE_8_WP12_CUTOVER_RUNBOOK.md` and `PHASE_8_WP12_CUTOVER_REPORT.md`.

### Decisions

- **Local is still the read authority.** Cutover changes writes only; reads always come from the local mirror, so the UI never depends on server availability.
- **Clone-then-commit.** The mutation runs on a structured clone, the server is written first, and the clone is saved only on success. A failure throws and leaves the mirror untouched.
- **Natural keys, not ids.** Local rows pair to server rows by natural key (canonical-content fallback) into `researchos.cutover.idmap.v1:<workspaceId>`, because the WP-10 ETL allocated new UUIDv7 keys.
- **Synthetic notebook entries.** `notebookEntries` is flattened from `notebooks[].entries` and mapped back through its notebook's server id.
- **Explicit unsupported restore.** Clearing `deletedAt` raises `CutoverUnsupportedError`; the server has no undelete and cutover must not silently drop the intent.
- **Flag flip rollback.** Unsetting the flag returns to local mode with no migration or data repair; the local mirror already holds every accepted write.
- **Lazy module import.** The cutover module is only imported when fully configured, preserving the default import graph and the WP-11 disabled-shadow performance fix.

### Problems and fixes

- The first rehearsal assertion counted its own verification reads when checking that rollback issued no request. The request count is now captured before the server re-read and compared immediately after the rollback write.
- The server delete cascades into append-only `audit_events`, so staging cleanup disables only `audit_events_append_only` for the cleanup transaction and re-enables it before commit.

### Verification

- Controlled real-server rehearsal: all six steps `ok`; **50 requests, 11 writes, 4 creates, 3 updates, 4 deletes, 0 conflicts, 0 errors**; rollback left server counts and request count unchanged; local mirror retained all writes.
- Cutover unit suite: **35 passed**; gated rehearsal: **1 passed** with env.
- Frontend full: **283 passed, 2 skipped**, 36 files (the two skips are the gated WP-11/WP-12 harnesses).
- Backend full: **492 passed** against PostgreSQL 16.
- Staging cleanup after evidence: staging workspaces `0`, `id_map` `0`, ETL global templates `0`.
- TypeScript, ESLint, build, Ruff lint/format, mypy (`app tests`), and `alembic check` pass at `e9b2d7c4a110`.
- GitHub Actions has not run locally; no real-user window, E2E, Playwright, axe, device, or viewport verification is claimed.

### Follow-ups

- A real-user cutover window and a longer stability soak are still required before production readiness; the current evidence is a controlled rehearsal.
- WP-13/S13 decommission remains gated on explicit approval; local mode and the flag stay in place.
- Collaboration, history versions, data jobs, and integrations remain local-only cutover steps.
- Soft-delete restore needs a supported server flow before it can be cut over.

---

## December 10, 2026 - Phase 8 WP-11 dual-run shadow

### Scope completed

- Added a feature-flagged shadow module under `src/services/shadow/`: types, the twenty-collection read-path matrix, canonicalizer, comparator, read-only HTTP client, runner, environment config, window starter, and barrel export.
- Added `ShadowReadProbe` and mounted it once in `src/app/providers.tsx`; it renders nothing and is inert unless explicitly configured.
- Added 34 unit tests plus one gated real-server evidence test covering identity removal, date equivalence, array ordering, natural-key pairing, field diffs, known exclusions, read-only surface, pagination/stats, budget failure, iteration deduplication, and write-traffic failure.
- Fixed a real backend read bug: `ProjectResponse.members` and `NotebookResponse.entries` returned `[]` because they were embedded DTO lists with no ORM relationship. `ResourceSpec` gained an optional `hydrate` hook; projects load `project_members` and notebooks load `notebook_entries` for list and get.
- Added two backend integration tests for hydrated project members and position-ordered notebook entries.

### Decisions

- **Read-only by construction.** The client exposes only `list` (GET) and `stats`; there is no write method to misuse, so `writeRequests` is always zero.
- **Compare content, not identity.** `id`, `workspaceId`, `legacyId`, audit actors, version, and soft-delete fields are stripped; any `*Id`/`*Ids` key is treated as remapped. The ETL already reconciled aliases.
- **Date and array semantics.** A server `DATE` equals a same-day local timestamp; timestamps compare by epoch; object arrays are order-insensitive while scalar arrays are ordered; nested objects compare shared keys only.
- **Natural keys are normalized too.** `occurredAt` keys compare by epoch so server microseconds (`...990000Z`) match fixture milliseconds (`...990Z`).
- **Warnings are explicit exclusions.** The 36 graph-edge and 6 citation ids the ETL quarantined are supplied as known exclusions, so expected server-absent rows are not diffs.
- **One window per page load.** Repeated iterations deduplicate identical differences and fold into one budgeted report.
- **Rollback is a flag flip.** `VITE_SHADOW_READ=false` or absent leaves local behaviour untouched.

### Problems and fixes

- The first real-server run reported 64 differences. Forty-eight were field diffs on empty `members`/`entries` arrays, which exposed the backend hydration bug; the remaining class was the `researchLog.occurredAt` precision mismatch. Both were fixed rather than suppressed.
- The evidence harness initially failed on a UTF-8 BOM written by PowerShell; it now strips `^\uFEFF` before parsing exclusions.
- Strict TypeScript rejected a generic `readLocal` mock; the mock was replaced with a typed closure and a read counter.
- Strict mypy surfaced three pre-existing test typing errors; they were fixed with annotations and `cast` without changing assertions.

### Verification

- Controlled real-server evidence (2 iterations, 15,000 ms budget): **20/20 collections, 0 differences, 0 errors, 40 GET requests, 0 writes**, 1,074 ms, passed.
- Backend full: **492 passed** against PostgreSQL 16 (490 prior + 2 hydration tests).
- Frontend full: **248 passed, 1 skipped** (214 prior + 34 shadow unit tests; gated evidence test skipped without env).
- Shadow suite: **34 passed, 1 skipped**; real-server evidence: **1 passed**.
- Staging cleanup after evidence: `id_map=0`, staging workspaces `0`, ETL global templates `0`.
- TypeScript, ESLint, build, Ruff lint/format, mypy (`app tests`), and `alembic check` pass at `e9b2d7c4a110`.
- GitHub Actions has not run locally; no real-user window, E2E, Playwright, axe, device, or viewport verification is claimed.

### Follow-ups

- WP-12 cutover remains gated on explicit approval; it must stay behind a flag, keep local mirroring, and rehearse rollback.
- A real-user shadow window is still required before cutover; the current evidence is a controlled dual-run.

---

## December 10, 2026 - Phase 8 WP-10 ETL dry-run

### Scope completed

- Added a JavaScript-compatible JSON serializer and checksum verifier so the source file is checked with the same `sha256(JSON.stringify(...))` semantics the browser used (`app/etl/jsjson.py`).
- Added a declarative 38-collection registry: 37 collections map to target tables and `backupManifests` is an explicit exclusion; `analytics`, `user`, `workspace`, and `preferences` are documented non-payload exclusions (`app/etl/spec.py`).
- Added source loading, manifest/count verification, relationship validation, and quarantine classification (`app/etl/source.py`).
- Added two-pass record validation and transformation: coercion, required-reference checks, person-directory resolution, preserved snapshots, nested-reference rewriting, trash fallback, and share-token regeneration (`app/etl/transform.py`).
- Added the staging loader with a dedicated workspace, new UUIDv7 primary keys, `id_map` aliases, deterministic insert order, dry-run rollback, commit, and explicit cleanup (`app/etl/service.py`).
- Added reconciliation of counts, field fidelity, target checksums, foreign keys, nested references, tenancy, duplicate ids, person snapshots, and unknown fields (`app/etl/reconcile.py`).
- Added an HMAC-SHA256 signed ETL report with digest and verification (`app/etl/report.py`).
- Added an operator CLI with dry-run default, `--commit`, workspace overrides, and `--quiet` (`app/etl/cli.py`). No HTTP route was added.
- Added `tests/fixtures/v8_workspace_backup.json`, a real 38-collection backup generated from the frontend `createBackup()` path.
- Added 45 unit tests and 7 integration tests covering checksum compatibility, accounting, coercion, validation severity, transforms, report tampering, source rejection, dry-run rollback, committed persistence, cleanup, repeated-import refusal, duplicate-id quarantine, and the CLI path.

### Decisions

- **Staging is a separate tenant.** Every row is written under a new staging workspace, and the source `workspaceId` is provenance only. This proves the loader cannot accidentally reuse local tenant identifiers.
- **Aliases, not reused ids.** Source ids remain text keys in `id_map(collection, legacy_id, new_id)`; new rows use UUIDv7 values.
- **Errors block, warnings account.** Missing/duplicate ids, missing required references, and unknown artifact types are structural errors that refuse a committed run. Unresolvable graph-edge and citation endpoints are warnings because their namespaced artifacts were never persisted; every dropped row is still reported with its id and reason.
- **Explicit exclusions.** `backupManifests` is excluded because it refers to the export job that produced the file; the other four exclusions are documented as not part of the payload.
- **Snapshots stay snapshots.** Embedded person data is copied unchanged while live foreign keys resolve through the people directory, so display history survives even when an identity changes.
- **Rollback by default.** A dry-run performs the entire load and reconciliation and rolls it back in one transaction; `--commit` is opt-in and requires explicit cleanup before the same source can be imported again.
- **Signed evidence.** The report uses the backup signing key, a canonical body, and a digest, so a reviewer can detect edits after the run.

### Problems and fixes

- Python's `json.dumps` renders `1.0` as `"1.0"` while JavaScript renders `"1"`; the source checksum only matched after adding a JavaScript-compatible number writer and exponent normalization.
- The initial mapping test assumed `EXCLUDED_COLLECTIONS` exactly matched payload exclusions; the assertion now distinguishes the one payload exclusion from the four documented non-payload collections.
- Ruff rejected compound assertions and nested `with` blocks in the new tests; they were split, and a repeated-import helper kept the assertion inside the committed context so cleanup could not run first.
- Strict mypy rejected `insert()` on a `FromClause`; the id-map table is now typed as `Any` at the load boundary.
- The repeated-import test originally exited the committed context before checking the first workspace; the assertion now runs before cleanup, and the refused run still rolls back its half-created workspace.

### Verification

- Backend full: **490 passed** against PostgreSQL 16 (438 prior + 52 new).
- WP-10 units: **45 passed**; integration: **7 passed**.
- Real-fixture dry-run: all 12 reconciliation checks pass; 0 critical / 42 warning quarantines (36 graph edges and 6 citations); 6 users and 138 person snapshots resolve with 1 alias and 0 unresolved; projectMembers 16, notebookEntries 8, documents 0.
- Committed staging evidence: staging workspace persisted, 6 project rows and 6 project `id_map` rows, report signature verified; cleanup removed the workspace, project rows, and aliases.
- Ruff format/lint and mypy pass (113 files formatted, 82 source files checked); `alembic check` reports no drift at `e9b2d7c4a110`.
- Frontend regression: **214 passed / 214**, lint pass, build pass (pre-existing chunk-size warning only).
- GitHub Actions has not run locally; no E2E, Playwright, axe, device, or viewport verification is claimed.

---

## December 9, 2026 - Phase 8 WP-9 integrations

### Scope completed

- Added the simulated provider catalogue, configuration validation, deterministic previews, and webhook URL safety (`app/integrations/providers.py`).
- Added a `SecretVault` protocol with a thread-safe process-local `InMemorySecretVault`; connection secrets never enter PostgreSQL or logs (`app/integrations/vault.py`).
- Added connection, sync, external-record, API-key, and webhook operations with workspace scoping and deterministic simulations (`app/integrations/service.py`).
- Added camelCase DTOs and workspace-scoped routes for providers, connections, syncs, records, keys, webhooks, deliveries, and idempotent retries (`app/schemas/integrations.py`, `app/api/integrations.py`).
- Wired the vault onto `app.state` and registered the integration router (`app/main.py`, `app/api/router.py`).
- Added `ApiKey.key_hash` and `WebhookDelivery.idempotency_key` plus migration `e9b2d7c4a110` revising `c4e8a1f6b920`.
- Added 24 unit tests and 10 integration tests covering vault isolation, demo-literal absence, validation, previews, secret non-disclosure, API-key hashing, sync idempotency, simulation metadata, URL safety, retries, permissions, and workspace isolation.

### Decisions

- **Vault-only secrets.** The database keeps non-secret configuration and the last four characters; the full secret lives behind a `SecretVault` protocol so a KMS implementation is a drop-in replacement.
- **Hash-only API keys.** Tokens use `ros_key_<token>`; only a SHA-256 hash, prefix, and last four characters are stored. The token is returned exactly once at creation.
- **Explicit simulation metadata.** Provider snapshots, previews, jobs, and deliveries carry `simulated: true` and `environment: "demo"` rather than demo literals in status values or account labels.
- **Idempotent retries.** A delivery retry keys on `Idempotency-Key` (default `retry:{original_delivery_id}`) with a per-workspace unique constraint; a replay returns the original delivery and emits no second audit event.
- **Deterministic, provider-scoped syncs.** Only Zotero papers and Google Drive files create domain rows; every provider links external provenance. Re-running a selection skips existing records.
- **Read versus manage.** `artifact:read` covers reads; `integration:manage` covers connect, update, disconnect, sync, keys, and webhooks; editors and viewers cannot write.

### Problems and fixes

- `run_sync` mutated the summary dict after passing it to the ORM constructor, so SQLAlchemy saw the JSONB value as unchanged and persisted zero counters. The summary is now copied and `flag_modified` marks the column dirty.
- Provider fixture items duplicated a `source_url` key, which Ruff flagged; the duplicate keys were removed.
- `str`/`Any` config access failed mypy; `connection_config`, `connection_last_four`, and `connection_last_sync_at` helpers were added and validation errors now use `FieldError`.
- The first integration draft shared one workspace across tests, so a stored secret changed later required-field results. Tests now create a fresh workspace per test and connect providers explicitly.

### Verification

- Backend full: **438 passed** against PostgreSQL 16.
- WP-9 units: **24 passed**; integration: **10 passed**.
- Ruff format/lint and mypy pass (73 source files); `alembic upgrade head`, downgrade, re-upgrade, and `alembic check` clean at `e9b2d7c4a110`.
- Frontend regression: **214 passed / 214**, lint pass, build pass (pre-existing chunk-size warning only).
- GitHub Actions has not run locally; no E2E, Playwright, axe, device, or viewport verification is claimed.

---

## December 9, 2026 - Phase 8 WP-8 data jobs

### Scope completed

- Added an explicit core collection registry, canonical JSON, SHA-256 checksums, and HMAC-SHA256 signatures (`app/data/registry.py`, `app/data/envelope.py`).
- Added export and backup creation for JSON/CSV/BibTeX/Markdown with manifest wire metadata and the CSV formula guard (`app/data/export.py`).
- Added durable import validation, creation, execution, and cancellation that rederive status, mapping, and duplicates server-side (`app/data/imports.py`).
- Added validate-first, savepoint-atomic backup restore with relationship checks, workspace remapping, and share-link token regeneration (`app/data/restore.py`).
- Added camelCase DTOs and workspace-scoped routes for imports, exports, backups, preview, and restore with permissions and audit (`app/schemas/data_jobs.py`, `app/api/data_jobs.py`).
- Added `ImportJob.project_id`, `BackupManifest.payload`, and `BackupManifest.signature` plus migration `c4e8a1f6b920` revising `9b1e4c7d2a63`.
- Added `RESEARCHOS_BACKUP_SIGNING_KEY` with an empty-key validator and a production startup guard against the built-in development key.
- Added 13 unit tests and 11 integration tests covering envelope integrity, import revalidation, atomic rollback, audit, retention, permissions, and isolation.

### Decisions

- **Server-authoritative imports.** Client `status` and `mapped` are accepted for wire compatibility and then ignored; validation and execution both derive them from source rows and the stored mapping.
- **Signed envelopes.** Every JSON export/backup carries a payload checksum, an HMAC signature, per-collection checksums, counts, identity, and explicit exclusions; restore verifies both before writing.
- **Validate-first atomic restore.** All validation happens before a savepoint, and every write is inside it, so a failure leaves the workspace unchanged. Clean restore is limited to complete backups.
- **Explicit core registry.** Only user-owned core collections are portable; identity, secrets/integrations, jobs, audit, outbox, and idempotency rows are excluded by design.
- **Dependency-ordered restore.** Rows are deleted in reverse registry order and inserted in forward order; self-referencing FKs are inserted null then updated.
- **Startup-only production key check.** The default-key rejection runs in the lifespan, not `Settings()`, so tests and tooling can import `app.main` while production cannot boot with the development key.

### Problems and fixes

- The production key check initially lived in `Settings()` and broke a production authentication fixture; it moved to the lifespan, the fixture now supplies a non-default key, and a dedicated startup-rejection test was added.
- Validation returned null record ids until it assigned a stable UUIDv7, which is now stored on the job.
- mypy flagged untyped summary/mapping dictionaries and a payload cast; explicit `cast` calls and a typed summary helper were added.
- Ruff flagged import order, line length, unused locals, and a compound assertion; all were corrected and the full gate re-run green.

### Verification

- Backend full: **404 passed** against PostgreSQL 16.
- WP-8 data-job units: **13 passed**; integration: **11 passed**.
- Ruff format/lint and mypy pass (93 formatted files); `alembic upgrade head` and `alembic check` clean at `c4e8a1f6b920`.
- Frontend regression: **214 passed / 214**, lint pass, build pass (pre-existing chunk-size warning only).
- GitHub Actions has not run locally; no E2E, Playwright, axe, device, or viewport verification is claimed.

---

## December 9, 2026 - Phase 8 WP-7 collaboration

### Scope completed

- Added the permission catalogue (`app/permissions/__init__.py`) with workspace and share-role matrices, the effective intersection, artifact families, and review transitions.
- Added artifact/comment-target resolution, member snapshots, effective-permission checks, and owner-share materialization (`app/permissions/artifacts.py`).
- Added camelCase request/response DTOs for shares, links, invitations, comments, anchors, reviews, and transitions (`app/schemas/collaboration.py`).
- Added five workspace-scoped routers with authorization, last-owner protection, `ETag`/`If-Match`, lifecycle validation, and one audit event per successful write (`app/api/collaboration.py`).
- Materialized owner shares on project, notebook, experiment, and decision creation (`app/api/resources.py`).
- Registered the collaboration router (`app/api/router.py`).
- Added the data-only owner-share backfill migration `9b1e4c7d2a63` for existing artifacts.
- Added 7 permission/DTO unit tests and 134 collaboration integration tests, including the 100-case role/artifact deny matrix and the 25-case share-management matrix.

### Decisions

- **Intersection, not union.** Effective permission is workspace role ∩ share role, matching the frontend. A workspace owner shared as viewer can read but not write.
- **Materialize owner shares at creation.** The share list shows the real owner without a second permission system. The derived row emits no audit event so WP-6 keeps one event per generated write.
- **Read-only share listing.** `GET /shares` never invents grants; a missing owner share denies because the check requires a grant.
- **Physical share delete, soft comment/review delete.** The global `(artifact_type, artifact_id, person_id)` uniqueness requires removing the row to allow re-adding; comments and reviews keep soft-delete history and cascade to their children.
- **Token handling.** Links store only a SHA-256 hash; the raw `demo_share_<hex>` token is returned only by the upsert that rotates it, and reads always show `token: null`.
- **Explicit review actors.** Transitions need workspace `review:submit` and the actor must be the reviewer, requester, or workspace owner; delete needs workspace `artifact:delete` plus requester or owner.
- **Versioned mutations, state actions.** Share/comment/review PATCH and DELETE use `If-Match`; transitions and resolve/reopen validate the current state instead.

### Problems and fixes

- A unit test compared an alias dump UUID against a string; it now compares against the UUID value.
- The comment edit test reused the create `ETag` after a resolve/reopen bumped the version; it now uses the reopened `ETag`.
- The invitation and duplicate-review lookups used `scalar_one_or_none`, which raises when duplicates already exist in shared test data; they now take the first row.
- Ruff flagged an unused `share_role_for` import, a line-length breach, a fixture `yield` without teardown, an import-sort issue, and a compound assertion; mypy flagged an untyped return in `_body`. All were corrected.
- `ruff format --check` found unformatted new code; the four touched files were formatted and the full verification was re-run green.

### Verification

- Backend full: **379 passed** against PostgreSQL 16.
- WP-7 collaboration: **134 passed**; permission units: **7 passed**.
- Ruff format/lint and mypy strict pass (85 formatted / 83 source files); `alembic upgrade head` and `alembic check` clean at `9b1e4c7d2a63`.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run locally; no E2E, Playwright, axe, device, or viewport verification is claimed.

---

## December 8-9, 2026 - Phase 8 WP-6 audit, outbox, and retention

### Scope completed

- Added the append-only `audit_events` tenant table and `AuditEvent` model.
- Added `record_change` and `record_system_change` with canonical JSON snapshots, SHA-256 before/after hashes, sorted changed-field diffs, and recursive metadata redaction.
- Emitted exactly one audit event per successful generated create, update, and delete inside the same transaction; a failed audit insert rolls back the domain write.
- Added a database trigger that rejects `UPDATE` and `DELETE` on `audit_events`.
- Added the `outbox_messages` tenant table with `(workspace_id, dedupe_key)` uniqueness, status, attempts, availability, delivery time, and last error.
- Added `enqueue`, `enqueue_notification`, `enqueue_webhook_delivery`, and `dispatch_pending` with `FOR UPDATE SKIP LOCKED`, independent commits, exponential backoff, retry, and dead-lettering.
- Added retention policies and `purge_workspace` / `run_retention_for_all_workspaces` for trash, notifications, exports, backups, webhook deliveries, idempotency keys, and finished outbox rows.
- Added `run_jobs_once` and `run_periodic` with opt-in background-job configuration.
- Added migration `7f3a1c9e2b60` for both tables, indexes, forced RLS, and the append-only trigger.
- Updated the schema tenant-table count from 40 to 42.

### Decisions

- **Hashes, not bodies.** Audit rows store SHA-256 digests of canonical snapshots so provenance survives without duplicating content or secrets.
- **Reserved system actor.** Job and retention events use `00000000-0000-7000-8000-000000000000` with `actor_role="system"` and `created_by=NULL`, avoiding a user foreign key for system work.
- **Savepoint per category.** A retention failure in one table does not abort the other categories; eligibility is timestamp-derived, so a failed category recovers on the next run.
- **Explicit workspace filters.** The local compose role is a superuser and bypasses RLS, so dispatch and purge filter by `workspace_id` in addition to the policy.
- **Opt-in scheduler.** Background jobs are disabled by default so tests and one-off processes never start a loop implicitly; production or an external scheduler opts in.
- **Generic outbox.** WP-6 ships delivery infrastructure and stub-handler tests; real notification and webhook producers belong to later work packages.

### Problems and fixes

- The audit rollback test initially failed because `TestClient` re-raises server exceptions instead of returning `500`, and its cleanup did not run. The test now accepts either shape and drops its temporary trigger in a `finally` block; leftover database state from the failed run was cleared manually.
- Dispatch tests captured `now` before enqueue, so the newly inserted row was not yet due. Tests now enqueue with an explicit `available_at` at the same instant used for dispatch.
- A workspace-independence assertion counted rows across all workspaces because the superuser bypasses RLS; it now filters by the target workspace.
- mypy flagged an unguarded optional person snapshot and two unused `type: ignore` comments in the new tests; all three were corrected.

### Verification

- Backend unit: **148 passed / 90 skipped** without `RESEARCHOS_TEST_DATABASE_URL`.
- Backend full: **238 passed** with PostgreSQL 16; integration-marked: **91 passed**.
- Ruff format/lint and mypy strict pass (80 formatted / 78 source files); `alembic upgrade head` and `alembic check` clean at `7f3a1c9e2b60`.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run locally; no E2E, Playwright, axe, device, or viewport verification is claimed.

---

## December 8, 2026 - Phase 8 WP-5 concurrency and idempotency

### Scope completed

- Added `version` + `ETag` precondition enforcement to every generated `PATCH` and `DELETE` handler.
- Added `parse_if_match` (accepts `"3"`, `3`, `W/"3"`), `require_version`, and problem responses for `428 PRECONDITION_REQUIRED`, `400 BAD_REQUEST`, and `409 VERSION_CONFLICT` with the current entity.
- Reserved rows with `SELECT ... FOR UPDATE` before the version check so concurrent writers serialise and the loser sees the winner's data.
- Added the `idempotency_keys` tenant table, model, and migration `5c7d9e1a3b42` with indexes and forced RLS.
- Added `Idempotency-Key` handling to `POST`: SHA-256 request hash, stored response, 24-hour expiry, `Idempotency-Replayed: true` on replay, and `409 IDEMPOTENCY_KEY_REUSED` for a different body.
- Added `VERSION_CONFLICT`, `IDEMPOTENCY_KEY_REUSED`, and `PRECONDITION_REQUIRED` error codes plus `AppError.extra` merging into the problem body.
- Updated WP-4 integration tests to send `If-Match` and the schema tenant count from 39 to 40.

### Decisions

- **Per-workspace keys.** `(workspace_id, actor_id, method, path, key)` is unique so one tenant, principal, or operation cannot observe or block another key namespace.
- **Same transaction.** The key reservation, domain write, and stored response commit together; a failed write leaves the key reusable.
- **Lock before compare.** `SELECT ... FOR UPDATE` makes the version check and update atomic per row instead of relying on a post-write assertion.
- **Preconditions after immutability.** System templates still return 404 rather than 428 so their existence is not confirmed.
- **Replay is exact.** The stored status, body, and headers are returned unchanged, with only `Idempotency-Replayed` added.
- **Expiry deferred.** The 24-hour `expires_at` is stored, but the purge belongs to WP-6 retention jobs.

### Problems and fixes

- The first replay implementation wrapped the stored body in an extra object; the helper now returns the stored payload directly.
- mypy rejected assigning a `dict[str, str]` into the JSONB-typed response headers; the completion helper now accepts `dict[str, Any]`.
- Ruff reformatted three new files; `alembic check` confirmed the migration matches the ORM metadata with no drift.

### Verification

- Backend unit: **141 passed / 64 skipped** without `RESEARCHOS_TEST_DATABASE_URL`.
- Backend full: **205 passed** with PostgreSQL 16; integration-marked: **65 passed** (64 require PostgreSQL).
- Ruff format/lint and mypy strict pass (70 formatted / 68 source files); `alembic upgrade head` and `alembic check` clean at `5c7d9e1a3b42`.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run locally; no E2E, Playwright, axe, device, or viewport verification is claimed.

---

## December 8, 2026 - Phase 8 WP-4 core CRUD and list contract

### Scope completed

- Added a declarative resource router used by 21 workspace collections under `/api/v1/workspaces/{workspaceId}/{collection}` with list, create, get, patch, and delete (trash is read-only).
- Implemented the allow-listed `ListQuery`: `page`, `pageSize` (max 200), `sortBy`, `sortOrder`, `search`, JSON `filters`, and `filter.<field>`/`filter[<field>]` with `eq`, `neq`, `in`, and `contains`.
- Added camelCase response/create/update DTOs matching `src/types/index.ts`; request DTOs inherit `StrictRequestModel`.
- Added workspace scoping, same-workspace reference validation, server-owned audit fields, version increments, `ETag`, `Location`, and soft delete into `TrashItem` with a 30-day expiry and serialized artifact.
- Added best-effort idempotent development identity provisioning (`ResearchOS/db/bootstrap.py`) gated by `RESEARCHOS_DEV_IDENTITY_AUTOPROVISION`; unit tests disable it so they never need PostgreSQL.
- No migration was added; the schema remains at `8f1c2b7a4d90`.

### Decisions

- **One generic router, declarative specs.** Every collection shares validation, tenancy, audit, trash, and pagination behaviour; per-resource differences are data, not code.
- **Allow-lists, never raw columns.** Sort and filter names map through a per-collection dictionary, so a query string cannot become a column name or SQL fragment.
- **Stable ordering.** Every sorted query appends `id` as a tie-breaker for deterministic pagination.
- **Singular trash artifact types.** Trashable resources map paths to the `TrashArtifactType` union (`project`, `task`, `notebook`, `paper`, `file`, `experiment`, `decision`, `hypothesis`).
- **Bootstrap without seeding migrations.** Development identity rows are created at startup only when explicitly enabled, keeping production and unit tests free of implicit data.
- **System templates stay read-only.** Global templates are readable through the workspace list but PATCH/DELETE return 404.

### Problems and fixes

- The list response initially returned camelCase keys to a model that validates snake_case names, which failed FastAPI response validation. `paginated_response` now returns snake_case and the response model serialises aliases.
- A second-page integration assertion omitted `sortOrder`, so it compared against the collection's default descending order; the test now passes `sortOrder=asc` explicitly.
- Provisioning the development identity in every unit-test lifespan initially slowed the suite by attempting a refused connection repeatedly. Autoprovision is now opt-in for integration fixtures and off in `build_test_settings`.
- Ruff flagged a `Generic` subclass and `datetime.timezone`; the router uses PEP 695 type parameters and `datetime.UTC`.

### Verification

- Backend unit: **122 passed / 55 skipped** without `RESEARCHOS_TEST_DATABASE_URL`.
- Backend full: **177 passed** with PostgreSQL 16; integration-only: **56 passed**.
- Ruff format/lint and mypy strict pass (64 files); `alembic check` clean at `8f1c2b7a4d90`.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run locally; no E2E, Playwright, axe, device, or viewport verification is claimed.

---

## December 7, 2026 - Phase 8 WP-3 identity and tenancy middleware

### Scope completed

- Added default-deny authentication beneath the configured API prefix. Only `/api/v1/health`, `/api/v1/readiness`, and `/api/v1/openapi.json` are public.
- Added a development-only principal resolver behind `RESEARCHOS_DEV_PRINCIPAL_ENABLED`; the flag is rejected in production.
- Added server-side workspace selection through `X-Workspace-Id` (configurable header name), with 400 for malformed values and 404 for foreign workspaces.
- Added `GET /api/v1/me` returning `userId`, `workspaceId`, `displayName`, `role`, and `authMode`.
- Added `get_principal` and `require_workspace`; a path workspace that does not match the principal returns 404.
- Added `StrictRequestModel`, which rejects `workspaceId`, audit fields, `version`, soft-delete fields, and unknown fields.
- Request-scoped sessions set `app.workspace_id` for RLS and clear it before the connection returns to the pool.
- No migration was added; the schema remains at `8f1c2b7a4d90`.

### Decisions

- **Default deny before routing.** An unknown protected path returns 401, not 404, so the API cannot leak route existence.
- **404 for foreign workspaces.** Returning 403 would confirm that another workspace exists; 404 keeps workspace IDs unenumerable.
- **Server-owned identity.** The client selects only among its allowed workspaces; `userId`, `workspaceId`, role, and audit values are never read from a body.
- **Production stays closed.** Without a real identity provider, production returns 401 for protected requests until Phase 9. The development principal cannot be enabled in production.
- **Session-scoped RLS context.** `set_config(..., false)` binds the workspace to the connection; the value is explicitly cleared after success and error paths.
- **Strict request boundary now, not later.** `StrictRequestModel` exists before WP-4 so domain DTOs inherit the rejection rules instead of retrofitting them.

### Problems and fixes

- mypy flagged an untyped `scalar_one()` result in the tenancy integration test; it now assigns an explicit `str | None`.
- Ruff reordered imports and reformatted the new identity modules; all fixes were applied rather than suppressed.
- The initial OpenAPI and public-path checks required the OpenAPI URL to be added to the public set; it is included from settings so a custom path stays public.

### Verification

- Backend unit: **80 passed / 47 skipped** without `RESEARCHOS_TEST_DATABASE_URL`.
- Backend integration: **48 passed**.
- Live smoke test: `/me` 200 as the development principal, foreign workspace 404, development principal disabled 401 with `WWW-Authenticate: Bearer` and `X-Request-Id`, `/health` 200 unauthenticated.
- Ruff lint/format and mypy strict pass (57 files); `alembic check` clean at `8f1c2b7a4d90`.
- Frontend: **214 passed / 214**, lint pass, build pass (chunk-size warning only).
- Not run: GitHub Actions, E2E, Playwright, axe, and the viewport matrix.

### Preservation

Storage key `researchos.demo.db.v1`, schema v8, the migration history, IDs, relationships, local adapter, frontend behavior, and user data are unchanged. No frontend source or test was modified.

### Next

Stop after WP-3 and await explicit approval for WP-4 (core CRUD and list contract).

## December 7, 2026 - Phase 8 WP-2 relational schema and RLS

### Scope completed

- Implemented the PostgreSQL schema from `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`; no domain HTTP routes were added.
- 44 application tables: 39 workspace-owned tables, the global `templates` exception, and `users`, `workspaces`, `user_preferences`, and `id_map`.
- Every tenant table has `id`, `workspace_id`, `created_at`, `created_by`, `updated_at`, `updated_by`, `version`, `deleted_at`, and `deleted_by`.
- Foreign keys cover projects, tasks, milestones, notebooks/entries, papers, files, folders, experiments/runs, hypotheses/evidence, decisions, snapshots, versions, graph nodes/edges, citations, comments, reviews, shares, integrations, jobs, webhooks, and backup manifests.
- RLS is enabled and forced on 39 tenant tables and on `templates`; the policy reads `app.workspace_id`.
- `templates` allows global system-template reads but only workspace-owned writes.
- Added Alembic revisions `2d5f833c0997` (initial schema) and `8f1c2b7a4d90` (RLS).

### Decisions

- **UUIDv7 application IDs with a database fallback.** `app.models.common.uuid7()` issues time-ordered IDs; `gen_random_uuid()` keeps raw SQL inserts valid.
- **One common tenant contract.** `TenantMixin` supplies identity, tenancy, audit, version, and soft-delete columns so the schema cannot drift table by table.
- **Forced RLS.** `FORCE ROW LEVEL SECURITY` makes the table owner subject to policies, so the test does not depend on a superuser bypass.
- **Connection-local workspace setting.** `app.workspace_id` is set with `set_config(..., false)`; WP-3 will set it per request. A missing setting yields no tenant rows.
- **Templates are the only global exception.** System templates have `workspace_id IS NULL` and `is_system = true`; the check constraint prevents anonymous global rows.
- **Polymorphic artifact references stay untyped.** `artifact_type` + `artifact_id` cannot be a single FK; typed relationships use FKs instead.
- **Explicit migration split.** Schema and RLS are separate revisions so the RLS gate is reviewable and reversible.

### Problems and fixes

- Autogenerate produced the 44-table migration successfully but did not represent RLS; a second revision adds policies explicitly.
- The compose `researchos` user is a superuser and bypasses RLS, so the integration test creates a non-superuser role, grants table privileges, uses `SET ROLE`, and drops the role afterward.
- Ruff and mypy surfaced import ordering, test fixture typing, and unsafe dict-comprehension rewrites; all were fixed rather than suppressed.
- `alembic check` initially ran against a clean database; after the round trip it reports no model/migration drift.

### Verification

- Backend unit: **39 passed / 45 skipped** without `RESEARCHOS_TEST_DATABASE_URL`.
- Backend integration: **46 passed** (45 schema/RLS tests + readiness).
- Migration round trip: `upgrade head -> downgrade base -> upgrade head`; `alembic check` clean.
- PostgreSQL reports 44 application tables and 40 tables with RLS enabled and forced.
- Cross-workspace reads, inserts, updates, deletes, and global-template inserts are denied for the test role; system templates are readable.
- Dangling project/workspace and task/project foreign keys are rejected.
- Ruff lint/format and mypy strict pass.
- Frontend: **214 passed / 214**, lint pass, build pass (chunk-size warning only).
- Not run: GitHub Actions, E2E, Playwright, axe, and the viewport matrix.

### Preservation

Storage key `researchos.demo.db.v1`, schema v8, the v1 -> ... -> v8 migration history, IDs, relationships, local adapter, frontend behavior, and user data are unchanged. No frontend source or test was modified.

### Next

Stop after WP-2 and await explicit approval for WP-3.

## December 7, 2026 - Phase 8 WP-1 backend foundation

### Scope completed

- Implemented the Phase 8 WP-1 backend foundation. No domain CRUD, real authentication, tenancy/RLS, domain tables, audit/outbox, jobs, ETL, shadow mode, or cutover was added.
- Backend process: FastAPI app factory, lifespan-managed SQLAlchemy 2 engine/session factory, sync psycopg 3, versioned `/api/v1` router, OpenAPI, docs.
- Cross-cutting: `pydantic-settings` configuration with secure defaults, JSON/console structured logging, recursive secret redaction, request-ID ASGI middleware, RFC 7807-style problem+json error boundary, stable error codes.
- Operations: liveness `/api/v1/health`, PostgreSQL readiness `/api/v1/readiness`, versioned `/api/v1/openapi.json`.
- Database: declarative base with naming convention, bounded engine pool, per-app engine on `app.state`, Alembic scaffold with no revisions.
- Delivery: hash-locked Python requirements, non-root Dockerfile, Docker Compose PostgreSQL and optional API profile, pytest suite, Ruff, mypy strict, four-job GitHub Actions workflow, npm audit baseline gate, `AUDIT_BASELINE.md`, backend README.

### Decisions

- **Sync SQLAlchemy 2 + psycopg 3.** FastAPI can run sync dependencies in its thread pool, and the Phase 8 workload is ordinary CRUD and jobs. This avoids a second async database stack before it is needed.
- **No global connection pool.** Each app instance owns its engine and session factory on `app.state`; the lifespan disposes it. Tests can build isolated apps.
- **Production is the default environment.** A process with no configuration must not silently enable development behavior. `.env.example` opts into development.
- **Development principal stays off.** The switch exists for WP-3 and is rejected in production together with `debug`.
- **Host PostgreSQL conflict handled without touching it.** An unrelated host PostgreSQL already listens on 5432, so the compose database publishes host port 55432 while remaining 5432 inside the compose network.
- **Base `uvicorn` instead of `uvicorn[standard]`.** Windows-generated hash locks included `uvloop`, which broke `pip install --require-hashes` in Linux Docker. Base uvicorn keeps the hash lock portable.
- **`httpx2` for the Starlette test client.** Starlette 1.10 deprecates `httpx`; `httpx2` removes the warning without changing test behavior.
- **Baseline-aware npm audit gate.** A hard `--audit-level=high` gate cannot pass without semver-major upgrades. `scripts/audit-gate.mjs` fails on any new package, new advisory, or severity increase instead of deleting the control.
- **Operations paths under the versioned prefix.** Health/readiness/OpenAPI live under `/api/v1` so the versioning rule has no exceptions.

### Problems and fixes

- Docker initially failed on `uvicorn[standard]` because `uvloop` was unpinned in hash mode; switched to base `uvicorn` and regenerated both hash locks.
- Alembic could not reach PostgreSQL on 5432 because the host service owns it; recreated the container on 55432 and updated defaults, `.env.example`, Alembic, and README.
- Starlette's outer `ServerErrorMiddleware` bypasses inner middleware, so the 500 handler now adds `X-Request-Id` from `request.state` explicitly.
- A 500 raised through `HTTPException` could have returned its detail; the handler now replaces all 5xx details with the generic title.
- Ruff and mypy surfaced import ordering, formatter selection, and a redundant cast; all were fixed rather than suppressed.

### Verification

- Backend unit: **38 passed / 1 skipped**; the skip is the live-PostgreSQL test without `RESEARCHOS_TEST_DATABASE_URL`.
- Backend integration: **1 passed** against PostgreSQL 16 on host port 55432.
- Ruff lint/format and mypy strict: pass.
- Alembic `upgrade head` and `current`: exit 0; no revisions yet.
- Live uvicorn and Docker API: health 200, readiness 200, OpenAPI 200, docs 200, `X-Request-Id` present; JSON logs correlate requests and reveal no secrets.
- Frontend: **214 passed / 214**, lint pass, build pass (chunk-size warning only).
- npm audit gate: 12 baseline advisories, no new advisory. `pip-audit`: no known vulnerabilities.
- Compose config and CI YAML parse; CI jobs: `frontend`, `dependency-audit`, `backend`, `backend-database`.
- Not run: GitHub Actions, E2E, Playwright, axe, and the 390/768/1280 px viewport matrix.

### Preservation

Storage key `researchos.demo.db.v1`, schema v8, the v1 -> ... -> v8 migration history, IDs, relationships, local adapter, frontend behavior, and existing user data are unchanged. No frontend source or test was modified.

### Next

Stop after WP-1 and await explicit approval for WP-2.

---

## December 5, 2026 — Phase 7.2 final triage clarification (A-05, E-10)

### Scope

- Documentation and evidence verification only. No application source, tests, schema, storage key, dependency, migration, user data, or backend was changed.
- Resolved two scope inconsistencies in the recovered P2/P3 triage matrix: A-05 (retention/purge) and E-10 (demo markers in records/DTOs).

### Decisions

- **A-05 moved from Phase 9 to Phase 8.** The register remediation is "Server-side retention jobs"; blueprint §7 already requires retention/purge jobs for trash, notifications, deliveries, and exports; `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md` §4 defines the periods and §8 makes retention/purge tests a Phase 8 acceptance criterion. Phase 8 delivers durable, workspace-scoped jobs, default policy, purge audit events, and tests. No Phase 9 deliverable remains for the original finding, so it is counted once under Phase 8.
- **E-10 moved from Phase 9 to Phase 8.** The markers live in shared/persisted types (`IntegrationSyncJob.simulated`, `WebhookDelivery.simulated`, `WebhookDeliveryStatus`, `DemoApiKey`, `IntegrationDefinition.demoAccount`/`demoNote`, the `demo_not_a_real_key_` prefix). Phase 8 defines the v1 DTOs and simulated adapters, and `BACKEND_API_CONTRACT_PROPOSAL.md` §12 already lists E-10 as a v1 compatibility rule. Simulation status becomes explicit provider/environment metadata; no real OAuth or provider sync is required, so no Phase 9 remainder exists.
- No split was needed for either finding, and no other finding's disposition changed.

### Totals after clarification

- Closed 7.1: 2; Closed 7.2: 6; Partial 7.1: 4; Partial 7.2: 2; Phase 8: 32; Phase 9: 4 (A-02, A-04, F-04, F-07); Accepted: 1. Total **51** (P2 = 41, P3 = 10).

### Files updated

- `PHASE_7_REMAINING_FINDINGS_TRIAGE.md` - matrix rows, totals, deviations table, Phase 9 section, and new §7.1 decision record.
- `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md` - §8 rows/totals, §9 work packages, §10 definition of done, §13 checklist.
- `PHASE_8_MIGRATION_ROADMAP.md` - S6/S8/S9 actions and exits, gate summary, evidence plan, approval gate.
- `IMPLEMENTATION_STATUS.md` - §11 Phase 8/Phase 9 counts.
- `DEVELOPMENT_LOG.md` - this entry.

### Verification

- The standalone matrix has 51 rows with unique IDs; severity split is P2 = 41, P3 = 10.
- Disposition counts reconcile: 2 + 6 + 4 + 2 + 32 + 4 + 1 = 51.
- Blueprint §8 and the standalone matrix agree on every ID's disposition.
- No finding is `UNVERIFIED`; A-05 and E-10 are documented deviations from the register's original Phase 9 target.

### Preservation

Storage key `researchos.demo.db.v1`, schema v8, the v1 → … → v8 migration history, and existing user data are unchanged. No retention job, DTO change, FastAPI/PostgreSQL infrastructure, authentication, object storage, dependency, or Phase 8 work package was started.

---

## December 5, 2026 — Phase 7.2 portability, accessibility, and Phase 8 preparation

### Scope completed

- Stabilised the frontend/domain/service architecture and prepared a controlled Phase 8 backend migration. **No backend was implemented.**
- Transport and domain seams:
  - Every feature service now imports `@/services/transport` and `@/services/domain/*`; the only non-test importer of `@/services/mock/client` is `src/services/transport/index.ts`.
  - Added transport-boundary `readDb`/`mutateDb` aliases and domain helpers `events.ts`/`directory.ts`.
  - Added `VersionedRecord`, `IDEMPOTENCY_KEY_HEADER`, and `IF_MATCH_HEADER` to `src/services/contracts`.
- List query contract:
  - Added `src/services/contracts/list-query.ts` (`ListQuery`, `PaginatedResponse`, `normalizeListQuery`, `filterAndSort`, `paginate`) with allow-listed sort/filter/search fields, supported operators (`eq`, `neq`, `in`, `contains`), page-size caps, and stable sort.
  - Added `libraryApi.listPage` and `projectsApi.listPage` with per-feature allow-lists.
- Export safety:
  - Added `src/lib/csv.ts` formula-injection guard/restore; `papersToCsv` uses `toCsv`; `parseCSV` restores guarded cells.
- Accessibility:
  - Command palette: combobox/listbox/option semantics, `aria-activedescendant`, Home/End, option ids, guarded `scrollIntoView`.
  - Avatars: `role="img"` + `aria-label`, labelled group and overflow.
  - Charts: dashboard and research-log wrappers use `role="img"` + labels.
  - Reduced motion: `useAppReducedMotion`, `MotionSync`, `.reduce-motion` CSS, `AppShell` transition opt-out.
  - Contrast: light muted foreground darkened, placeholders raised, sidebar labels raised to `text-white/60`.
  - Graph: `data-graph-node`, arrow-key sibling focus, Escape blur, `nodesFocusable`, keyboard instructions.
- Tasks:
  - Added `tasksApi.assignees()` derived from the workspace person directory; the task form reads `queryKeys.taskAssignees`. Removed direct seed `people` imports.
- Tests:
  - Added `src/services/contracts/list-query.test.ts` (10), `src/lib/csv.test.ts` (5), `src/features/phase7-2.test.tsx` (9).
- Documentation:
  - Added `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`, `SERVICE_CONTRACTS.md`, `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md`, `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md`, `DEPENDENCY_AND_SECURITY_REVIEW.md`, `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md`, `PHASE_8_MIGRATION_ROADMAP.md`.
  - Added `PHASE_7_REMAINING_FINDINGS_TRIAGE.md`: the standalone, reconciled 51-finding P2/P3 matrix (provenance, reason, required action, acceptance criteria, partial-finding detail, four Phase 9 deferrals; A-05 and E-10 were later reclassified to Phase 8 in the final clarification). The blueprint section 8, roadmap approval gate, and `IMPLEMENTATION_STATUS.md` link to it.
  - Updated `DATA_MIGRATION_STRATEGY.md`, `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md`, `TESTING.md`, `API_DOCUMENTATION.md`, `ARCHITECTURE.md`, `IMPLEMENTATION_STATUS.md`, and this log.

### Decisions

- Extend the existing `WorkspaceTransport`, `API_V1_PREFIX`, Zod validation, and `AppError`/`ErrorCode` rather than duplicate abstractions.
- Keep the local transport active through Phase 8; the future HTTP adapter implements the same contract.
- Add pagination only where meaningful; use allow-listed sort/filter fields and reject unknown ones.
- Playwright/axe are not installed; E2E/axe remains a documented blocker rather than adding heavy dependencies without approval.
- Major dependency upgrades are not approved; report vulnerabilities and priorities instead of blind upgrades.
- Triage all 51 P2/P3 findings explicitly (see `PHASE_7_REMAINING_FINDINGS_TRIAGE.md` and the blueprint's section 8); nothing is silently dropped.

### Problems and blockers

- `node?.scrollIntoView` is undefined in jsdom; guarded with optional call.
- `flatItems` was used before declaration in the palette; moved the `useEffect` after the derived value.
- The shared `queryClient` export broke Fast Refresh; moved it to `src/app/query-client.ts`.
- E2E/axe and the 390/768/1280 viewport matrix remain blocked on dependency approval.

### Verification

- `npm test`: **214 passed / 214**, 23 files.
- `npm run lint`: pass, no warnings or errors.
- `npm run build`: pass (`tsc -b` typecheck + Vite), pre-existing chunk-size warning only.
- `npm audit`: 11 advisories (1 low, 4 moderate, 3 high, 3 critical); recorded in `DEPENDENCY_AND_SECURITY_REVIEW.md`, no upgrades applied.

### Preservation

Storage key `researchos.demo.db.v1`, schema v8, the v1 → … → v8 migration history, and existing user data are unchanged. No reset, reseed, backend, database, ORM, object store, auth, external sync, webhook delivery, or new product feature was added.

---

## December 4, 2026 — Phase 7.1 P1 remediation

### Scope completed

- Closed exactly the 14 P1 findings from `PHASE_7_AUDIT_REPORT.md`; no P2/P3 remediation or feature work.
- Persistence and migration safety:
  - `saveDatabase` now validates shape, serializes, writes atomically, reads back, and throws typed quota/serialization/unavailable/persistence errors.
  - `mutateDb` propagates failures instead of reporting success.
  - Schema **v8** adds deterministic, idempotent `workspaceId`/`createdBy`/`updatedBy` backfill over workspace-owned collections; system templates remain global.
  - A failed v7 → v8 migration throws `MigrationError` and leaves the stored v7 document untouched; unreadable/forward-version data is not overwritten.
- Backup and restore:
  - Added `features/settings/backup-schema.ts`: 38 full-backup collections, declared exclusions, sensitive field list, record schemas, relationship/manifest validators, and envelope parsing.
  - Workspace backups are `researchos.backup` envelopes with `complete: true`, workspace metadata, counts, payload checksum, collection checksums, and redaction notes.
  - Restore validates envelope/schema/checksum/records/duplicate IDs/relationships, requires explicit `remapWorkspace` for foreign backups, remaps IDs and nested references on merge, and replaces only complete-backup collections on clean.
  - Restore is atomic: validation or write failure leaves persisted data unchanged.
- Project deletion and Trash:
  - Project soft-delete now snapshots project-owned tasks, milestones, experiments, runs, hypotheses, evidence, decisions, snapshots, versions, graph nodes/edges, reviews, and comments in one Trash item.
  - Notebooks, papers, files, and folders are unlinked, not deleted; restore re-links them when possible.
  - Trash list/get/count/restore/remove enforce active-workspace guards.
- Authorization and tenancy:
  - Added `src/lib/errors.ts` (`AppError`/`ErrorCode`) and `src/services/validation` (Zod + `parseInput`).
  - Added `src/services/contracts` (`WorkspaceTransport`, `API_V1_PREFIX`) and `src/services/transport` local adapter.
  - Core services now authorize through `mutateAuthorized`/`assertPermissionFor`; added `comment:write`, `comment:moderate`, `graph:write`, `file:upload`, `share:manage`, and `data:restore` to the permission catalogue and role matrix.
  - v8 ownership/audit fields added to types; mutations reject foreign-workspace records; `scopeDatabaseToWorkspace` filters dashboard, search, feed, insights, and graph reads.
  - Backup/export require `data:export`; restore requires `data:restore`; the command palette and Data & exports UI follow the same gates.
- Accessibility:
  - Added a skip link to `#main` and a focusable `<main id="main">` landmark in `AppShell`.
- Tests and docs:
  - Added `src/features/phase7-1.test.tsx` (18 tests) covering persistence/migration failures, project cascade/restore, backup completeness/redaction, restore validation/remap/merge/clean, permission matrix, workspace isolation, transport contract, and skip link/main.
  - Updated v7 expectations in existing storage/Phase 6 tests to v8 and `data:restore`.
  - Updated `IMPLEMENTATION_STATUS.md`, `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, `DATA_MIGRATION_STRATEGY.md`, `SECURITY_AND_PERMISSION_AUDIT.md`, and this log.

### Decisions

- Phase 7.1 is remediation, not feature work. The storage key stays `researchos.demo.db.v1`; the v1 → … → v7 migration history is preserved and v8 is additive.
- No user data was reset, reseeded, replaced, or destructively restored during implementation.
- Every workspace-owned record gains ownership/audit metadata only when missing; existing IDs and provenance are preserved.
- Foreign-workspace backups are rejected unless the caller explicitly opts into `remapWorkspace: true`.
- Full backup intentionally excludes `analytics`, `user`, `workspace`, and `preferences`; the manifest declares them, and credential-shaped fields are stripped and recorded.
- `data:restore` is distinct from `data:export`; editors can export but only owners/admins can restore.
- P2/P3 findings remain out of scope.

### Problems and findings

- The seed database has no API-key rows, so the redaction test injects a credential-shaped field into an existing project record to verify sanitization and manifest reporting.
- Existing tests that hard-coded v7 or `data:export` for restore were updated to v8/`data:restore`; this reflects the intended schema/permission change, not a weakened assertion.
- Build/typecheck must be verified with `npm run build` because `npm run typecheck` is a no-op in this repository.

### Verification

- `npm test`: **190 passed / 190**, 20 files (18 Phase 7.1 tests).
- `npm run lint`: pass.
- `npm run build`: pass; pre-existing chunk-size warnings only.
- Migration: v1 → v8 and v7 → v8 pass; IDs/user records preserved; v7 → v8 idempotent.
- No destructive action was performed against the user's existing database during the test run; database-sensitive suites isolate `localStorage`.

### Follow-ups

- Stop after Phase 7.1 and await explicit approval.
- Do not begin Phase 7.2, Phase 8, backend implementation, or P2/P3 remediation until approved.
- Remaining open work: 41 P2 and 10 P3 findings, including CSV formula escaping, full combobox semantics, global reduced motion, broader audit coverage, real E2E/axe automation, and server-side pagination/concurrency/idempotency.

---

## December 3, 2026 — Phase 7.0 post-Phase-6 audit

### Scope completed

- Audited Phases 1-6 from source, tests, and executed gates rather than trusting completion claims.
- Produced six audit deliverables:
  - `PHASE_7_AUDIT_REPORT.md`
  - `BACKEND_API_CONTRACT_PROPOSAL.md` (`/api/v1`)
  - `DATA_MIGRATION_STRATEGY.md`
  - `SECURITY_AND_PERMISSION_AUDIT.md`
  - `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md`
  - `TEST_COVERAGE_AND_RISK_REGISTER.md`
- Updated `IMPLEMENTATION_STATUS.md`, `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, and this log with the audit outcome only.

### Decisions

- Phase 7.0 is an audit, not remediation. No feature, schema, migration, seed, permission, or test was changed.
- Findings use P0-P3 severity and Verified/Probable/Unknown confidence; the canonical register is `TEST_COVERAGE_AND_RISK_REGISTER.md`.
- Verdict: **READY WITH CONDITIONS** for the audit gate; **NOT READY** for backend implementation.

### Problems and findings

- **65 findings: 0 P0, 14 P1, 41 P2, 10 P3.**
- P1 themes: silent persistence failure (B-05), incomplete backup (B-02), unsafe restore (B-03), project-deletion orphans (B-01), missing service-layer authorization (C-01), no tenant key (C-02), comment writes gated by `artifact:read` (C-03), no skip link/main (D-01), no transport/validation contract (E-01/E-02), no ETL/tenancy migration plan (F-01/F-02), and missing authz/restore tests (G-01/G-02).
- Alternate viewer/editor/commenter identities could not be exercised because the development provider always returns the owner; recorded as G-09 and not patched.
- Real 390/768/1280 and screen-reader checks were unavailable; recorded as audit limitations.

### Verification

- `npm test`: **171/171 passed**, 19 files.
- `npm run lint`: pass.
- `npm run build`: pass; circular `charts -> vendor -> charts` chunk and >500 kB warnings only.
- No data reset, reseed, restore, import overwrite, or destructive action was performed.

### Follow-ups

- Await explicit approval of the findings and remediation sequence. Do not start remediation, backend work, or Phase 8 before that approval.

---

## December 3, 2026 — Phase 6 completion and verification

### Scope completed

- Added Phase 6 domain and persistence:
  - `IntegrationCapability`, `ProviderStatus`, `IntegrationError`, `IntegrationData`, `IntegrationSyncJob`, `IntegrationExternalRecord`, `ExportJob`, `BackupManifest`, and `WebhookDelivery`
  - `DemoApiKey.expiresAt`, `lastUsedAt`, and `usageCount`
  - `ResearchDatabase.integrationSyncJobs`, `integrationExternalRecords`, `exportJobs`, `backupManifests`, and `webhookDeliveries`
  - Database version **7** with additive v6 → v7 migration; v7 collections initialize empty and existing API-key records are backfilled
- Built the reusable adapter architecture:
  - `features/integrations/types.ts` defines the adapter contract, status derivation, and error normalization
  - `registry.ts` owns provider definitions, capabilities, config fields, demo records, events, and scopes; `lib.ts` re-exports for compatibility
  - Pure adapters for Zotero, ORCID, GitHub, and Google Drive under `adapters/`; Slack retains its Phase 4 demo behavior
- Extended `integrationsApi`:
  - `overview`, `providerStatus`, `connect`, `saveProviderConfig`, `previewSync`, `listSyncJobs`, `listExternalRecords`
  - `importZotero`, `importOrcid`, `importDriveMetadata`, `linkRepository`, `unlinkExternalRecord`
  - API-key expiry and simulated usage; webhook delivery history, retry, and payload preview
  - Connection secrets are reduced to `secretLastFour`; full provider keys are never persisted
- Improved import and migration:
  - JSON and ResearchOS-export parsers, including backup `payload.papers` and `data/payload` containers
  - Mapping supports URL, citation, and external ID; provenance stores mapping, original values, external ID, and provider
  - Deterministic duplicate precedence: DOI → external provider ID → normalized title + year
  - Zotero imports reuse `createImportJob` + `executeImport`; Drive metadata is marked `metadataOnly`
- Added export, backup, and restore:
  - `features/settings/data-api.ts` supports workspace JSON, library CSV/BibTeX, notebook Markdown, and project JSON
  - Backup manifests include schema version, record counts, timestamp, and a pure SHA-256 checksum
  - `previewRestore` verifies integrity before writes; `restoreBackup` supports merge (new IDs) and explicit clean restore
  - Restore computes the replacement database inside `mutateDb`, so a thrown error leaves persisted data untouched
- Added the Data & exports UI at `/app/settings/data` with Export / Backup / Restore / History tabs and `?tab=` deep links.
- Completed the integration UI:
  - Registry-driven provider cards, status badges, connect dialog, manage/preview dialog, sync activity
  - API-key create modal with scopes, expiry, one-time token reveal, usage display, simulated use, revoke confirmation
  - Webhook create/edit, enable toggle, delete confirmation, per-webhook delivery history, retry, payload preview
  - GitHub linked repositories rendered on project detail
- Extended navigation and commands:
  - Sidebar “Data & exports”
  - Palette: Open integrations, Data & exports, Export workspace, Create backup, Restore backup, Manage API keys, Manage webhooks, with permission gating and hash scrolling
- Added `src/features/phase6.test.ts` (22 tests) and expanded `storage.test.ts` to v7 and v6 → v7 coverage.

### Decisions

- Reused `db.integrations` for provider connections instead of duplicating the collection.
- Kept `connectDemo` and Phase 4 webhook behavior intact while adding config-aware methods, so earlier tests and UI continue to pass.
- Stored only `secretLastFour` plus non-secret config fields; demo API tokens remain one-time display strings and are never persisted.
- Used SHA-256 over the serialized payload as an integrity check, explicitly not as authentication or encryption.
- Chose deterministic duplicate precedence over fuzzy matching to keep imports reproducible and testable.
- Computed restore inside `mutateDb` to obtain rollback-on-error without adding a separate transaction layer.
- Used `category: "integration"` for export/restore activity and `kind: "system"` notifications to avoid widening the activity/notification unions.
- Added deep links (`?tab=`, `#api-keys`, `#webhooks`) rather than duplicating pages or dialogs.

### Problems and fixes

- The production build initially failed because `integrations-page.tsx` imported `ProviderStatus` from the feature `types` barrel; corrected the import to `@/types`.
- `checksum.ts` failed lint for a `prefer-const` violation; corrected to `const`.
- The ResearchOS export parser initially missed backup envelopes whose records live under `payload.papers`; added `payload.papers`, `payload.library`, and `payload.items` candidates.
- Documentation files contain console-encoding mojibake for some dashes/quotes; edits used the UTF-8 read view and exact anchors instead of shell-rendered text.

### Verification

- `npm test` — **171 passed / 171**, 19 files (22 Phase 6 tests, 8 storage tests).
- `npm run lint` — pass, no warnings or errors.
- `npm run build` — pass; only pre-existing chunk-size warnings.
- Browser smoke test at 656 px on December 3, 2026:
  - `/app/settings/data` rendered all four tabs; JSON export downloaded 173 records; backup produced a v7 manifest with 172 records and a SHA-256 checksum; history listed both jobs; restore showed the JSON input and checksum caveat.
  - `/app/settings/integrations` rendered all providers with demo labels; Zotero connected with only the last four secret characters persisted; the preview showed four demo references/collections.
  - API-key creation showed a one-time `demo_not_a_real_key_token_…`; storage contained only prefix/last four and metadata; simulated use incremented the counter.
  - Webhook “Test (simulated)” created a `simulated_success` delivery with a typed payload containing `"simulated": true`.
  - Command palette search for “export” exposed the Data & integrations commands; “Export workspace” navigated to `/app/settings/data?tab=export`.
  - Project detail rendered the Linked repositories card.
  - No console errors were recorded on the checked surfaces.
- Responsive verification remains limited to the embedded 656 px width; 390/768/1280 px emulation is unavailable in this harness.

### Follow-ups

- Await explicit approval of Phase 6 before starting Phase 7.
- Real OAuth, provider sync, encrypted credential storage, signed backups, authenticating API keys, and outbound webhook delivery remain deferred to the backend/authentication phases.
- Browser smoke artifacts (one demo connection, one demo key, export/backup manifests, one simulated delivery) remain in the local demo database; no seeded record was reset or replaced.

---

## December 2, 2026 — Phase 5 completion and verification

### Scope completed

- Added the Phase 5 domain and persistence:
  - `ResearchTemplate`, `TemplateKind`, `TemplateDefinition`, and `TemplateEntrySeed`
  - `ResearchDatabase.templates` and `AppPreferences.gettingStartedDismissedAt`
  - Database version **6** with additive v5 → v6 migration
- Added 11 seeded system templates in `services/mock/template-seed.ts` (3 project, 3 notebook, 3 protocol, 2 experiment).
- Built the Insights feature:
  - `features/insights/lib.ts` for windows, metrics, trends, sparkline buckets, mode balance, current-state milestones, demo funnel, run success, and stalled projects
  - `features/insights/api.ts` and `/app/insights`
  - Filters for 7/30/90/custom ranges, project, and reset; exact empty copy; loading/error states
  - Stalled-project detection from logs, runs, notebooks, snapshots, and decisions (never project/task `updatedAt`)
- Built the Templates feature:
  - `templatesApi` CRUD with validation and system-template protection
  - Derivations from projects, notebooks, and experiments
  - `/app/templates` with four tabs, SVG preview cards, System/Yours badges
  - “Use template” prefills the existing project/notebook/experiment create dialogs
  - “Save as template” in project detail and notebook editor, with delete confirmation
- Added the Getting Started checklist:
  - Five steps derived from real records, progress ring, dismiss/restore via preferences
- Added the shortcut and command surfaces:
  - `ShortcutsSheet` on `?`, grouped catalogue, Escape close, focus restoration
  - `g`-prefix navigation, graph `+`/`-`/`0` zoom/fit
  - Pure command descriptor catalogue with permission filtering and duplicate detection
  - Palette additions: Insights, Templates, Show Shortcuts, Create Snapshot, Today’s Log, Feed, Knowledge Graph, Toggle Theme
- Added sidebar entries, lazy routes, and query keys for insights/templates.

### Decisions

- Insights are computed from existing records; no derived analytics collection is persisted.
- The milestone chart is labelled current-state because the schema stores only current milestone status.
- The publication funnel is explicitly a demo mapping of library reading status; `Published` stays at 0.
- Protocol templates reuse the existing notebook creation flow rather than adding a new editor.
- Notebook-derived templates copy entry titles only, never private note bodies.
- Stalled projects ignore project/task `updatedAt` so task churn cannot mask missing research activity.
- The command catalogue was extracted to a pure module so duplicates, navigation targets, and permissions are testable without rendering.

### Problems and resolutions

- The seed initially left no project stalled for 14 days; `log_19` was moved to `daysAgo(18)` so `proj_amr` qualifies at 16 days.
- The first contenteditable check relied only on `isContentEditable`, which is false for a detached test element; `isEditableTarget` now also checks the `contenteditable` attribute and closest editable ancestor.
- Radix Select/Tabs need synthetic pointer events in the embedded browser; verification used keyboard events on the focused option where pointer clicks did not commit.
- Template deletion appeared to lag because the mutation is async; re-reading localStorage after the toast confirmed persistence.

### Verification

- `npm test`: **148 tests in 18 files** pass (21 Phase 5 tests across insights, templates, getting started, shortcuts/command catalogue, and v6 migrations).
- `npm run lint`: clean.
- `npm run build`: **3,669 modules**; only the pre-existing chunk-size/circular-chunk warnings.
- Browser verified:
  - Insights 7/30/90/custom, invalid custom fallback, project filter, reset, exact empty copy, stalled row (`proj_amr`, 16 days)
  - Templates: 11 cards, prefill dialog, save from project detail, save from notebook editor, delete confirmation, system templates expose no delete action
  - Getting Started: 100% state, dismiss persistence, restore
  - `?` opens/closes the shortcut sheet, focus returns to the opener, typing in inputs/contenteditable is ignored
  - `g` then `i` navigates to Insights; command palette navigates to Templates and opens the shortcut sheet and theme toggle
  - No page-level overflow or console errors at the 656 px embedded width on dashboard, insights, templates, project detail, notebook editor, and research log

### Follow-ups

- Historical milestone analytics requires an event-history store and is deferred.
- Real publication tracking and AI-generated insights/templates remain out of scope.
- Shared/team template libraries wait for the Phase 9 backend.

---

## December 2, 2026 — Phase 4 completion and verification

### Scope completed

- Added the Collaboration & Trust domain and persistence:
  - `Share`, `ShareLink`, `ShareInvitation`, `ReviewRequest`, `Comment`, `IntegrationConnection`, `DemoApiKey`, `WebhookConfig`, `ImportJob`, `TrashItem`, `WorkspaceMember`, and `MemberInvitation`
  - Mock database **version 5** with the twelve Phase 4 collections
  - Additive v4 → v5 migration driven by `services/mock/collaboration-seed.ts`; no Stage 1/Phase 1/Phase 2/Phase 3 record is replaced
- Built sharing on projects, notebooks, experiments, and decisions:
  - Shared `ShareDialog` with People and Link tabs, role selects (Owner/Editor/Commenter/Viewer), email invitations, pending-only invitation list, cancel, remove confirmation, and last-owner protection
  - Link sharing with enable/disable, view/comment access, 7/30/never expiry, and local demo-link copy
  - `sharingApi` persists shares, invitations, and links; every mutation writes activity
- Built reviews at `/app/reviews`:
  - Assigned / Requested by me / Completed tabs, `ReviewRow`, URL-focused `ReviewSidePanel` (`?review=`), read-only artifact preview, discussion, and lifecycle actions
  - `RequestReviewModal` wired into notebook, project, experiment, and decision surfaces
  - Service-enforced lifecycle `open → in_review → approved / changes_requested`, with reopen and notification/activity on every transition
- Built comments:
  - Notebook text-selection anchoring using TipTap `from`/`to` positions, entry ID, and quote; floating selection action; composer, replies, resolve/reopen, and delete-own
  - Stale anchors are detected and reported, never silently reattached
  - Graph node comments scoped by node ID; review discussion reuses the same service
  - `commentsApi` with notification and activity writes
- Built `/app/settings/integrations`:
  - Zotero, ORCID, Google Drive, GitHub, and Slack demo connection cards with mock scopes, connect/manage/disconnect confirmations
  - One-time nonfunctional API tokens (`demo_not_a_real_key_…`) stored only as prefix + last four
  - Local webhook configuration and a deterministic “Test (simulated)” action with no network request
- Built `/app/import`:
  - Five-step Source → Upload → Map → Review → Import wizard
  - Real local BibTeX and CSV parsing (braced/nested fields, quoted fields, CRLF, embedded newlines)
  - Demo Zotero dataset, metadata-only folder fallback, editable mapping, validation, DOI-then-title duplicate detection, progress, summary, provenance, and history
  - Duplicates are skipped unless overwrite is explicitly confirmed
- Built `/app/trash`:
  - `softDeleteArtifact` is now the single deletion path for projects, notebooks, experiments, decisions, papers, files, and tasks
  - Type/project/date filters, bulk selection, restore, bulk restore, permanent-delete confirmation, and 30-day cleanup on page load
  - Snapshots preserve original IDs and owned relationships; restore reports warnings for changed links
- Built `/app/settings/members`:
  - Member table with role/status/joined columns, owner-only role changes, invite modal, pending-invitation resend/cancel, and removal confirmation
  - Service-layer enforcement of roles, last-owner protection, self-removal protection, and workspace isolation
- Integrated Phase 4 into the existing shell: sidebar Manage/Settings groups, command-palette entries, activity categories, notification kinds/icons/filters, and destructive copy that names Trash and 30-day recovery.
- Added `src/features/collaboration.test.ts` (22 tests) and updated storage tests for version 5 and the v4 → v5 migration.

### Decisions

1. **One additive v5 migration; never reset the user database.**
   Phase 4 appends twelve collections through a dedicated collaboration seed builder. The storage key stays `researchos.demo.db.v1`, and a v4 database keeps every earlier record while gaining the Phase 4 fixtures.

2. **One permission boundary for all collaboration mutations.**
   Services resolve the actor through `getCollaborationContext()` and call `assertPermissionFor()` before writing. UI disabling is a convenience, not the enforcement mechanism.

3. **Soft deletion is the only deletion path.**
   Existing remove APIs delegate to `softDeleteArtifact`. The trash snapshot stores the original artifact plus owned records so restore can preserve IDs and relationships.

4. **Anchors are validated positions, not fuzzy matches.**
   Notebook anchors store TipTap `from`/`to`, entry ID, and quote. The service rejects missing entries and invalid ranges; the UI reports stale anchors instead of guessing a new location.

5. **Demo tokens are obviously nonfunctional.**
   API keys use the `demo_not_a_real_key_` prefix, are shown once, and are stored only as prefix + last four. The full value is never logged or persisted.

6. **Simulated behavior is labeled at the point of use.**
   OAuth, email, provider sync, webhook delivery, and folder binary import all state that no external action occurs. The integration page has a “What stays local” trust-boundary panel.

7. **Duplicates require explicit confirmation.**
   Import skips duplicate DOI/title matches by default. Overwrite only runs when the operator enables it, and the overwritten paper keeps its ID while gaining provenance for the new import job.

8. **Reviews are service-enforced state machines.**
   `reviewTransitions` defines allowed moves; every transition stamps timestamps, writes activity, and pushes a notification. Reopen returns a terminal review to `in_review`.

### Problems and resolutions

| Problem | Resolution |
| --- | --- |
| `ShareDialog` crashed with `getFieldState … null` | Wrapped the invite fields in `<Form {...form}>` so `FormField` had the form context; browser-verified no console errors |
| Cancelled share invitations still appeared under pending | Filtered the rendered invitation list to `status === "pending"` |
| Review side panel showed stale data after a transition | Re-derived `activeReview` from the refreshed `reviews` query instead of holding a snapshot |
| Import overwrite could replace the paper title with a blank mapped value | Guarded overwrite so a blank mapped title falls back to the existing title |
| TypeScript build errors around mapped records and promoted subtasks | Exported `ParsedSourceRecord` and corrected the `promotedSubtasks` typing |
| Trash permanent-delete icon button had no accessible name | Added `aria-label={\`Delete ${item.label} permanently\`}` |
| Radix tabs/selects/dialogs did not open with plain automation clicks | Dispatched synthetic `pointerdown`/`pointerup`/`mousedown` events; selected options via pointer events or arrow keys |
| Text-selection floating comment action could not be triggered by synthetic selection | ProseMirror ignored the synthetic range; the anchored-comment service path is covered by automated tests, and the limitation is documented |
| Embedded browser content width is fixed at 656 px | Page-level overflow checked at 656 px (below the 768 px breakpoint); 390/768/1280 emulation unavailable in this harness |

### Verification

- `npm run lint` — pass, no warnings or errors.
- `npm test` — **111 tests across 14 files**, all passing (22 in `collaboration.test.ts`; storage suite 6 tests including v4 → v5).
- `npm run build` — pass; **3,653 modules transformed**; only the pre-existing >500 kB chunk-size warning.
- Browser smoke test on December 2, 2026:
  - **Reviews:** tabs and counts; request modal from the notebook editor; lifecycle start/approve/reopen; discussion; notification and activity updates.
  - **Sharing:** People invite, duplicate rejection, pending state, cancel, role change, remove confirmation; link enable/disable, access/expiry, copy; last-owner protection.
  - **Comments:** notebook create/reply/resolve/delete-own; graph-node sheet scoped to the node; review discussion.
  - **Import:** real 2-record BibTeX upload, mapping, validation (2 valid), execution (2 imported), provenance and history persisted; duplicate behavior covered by tests.
  - **Trash:** seeded item restored; imported paper moved to Trash from the library, listed with 30-day retention, then permanently deleted with confirmation.
  - **Members:** invite, resend counter, cancel confirmation, role change persisted, removal confirmation, last-owner/self-removal protection.
  - **Integrations:** connect/manage/disconnect for demo providers; API key shown once and only prefix/last-four persisted; webhook simulated test persisted `success` with no network.
  - **Integration surfaces:** sidebar Manage/Settings groups; command palette entries; notifications and activity reflected Phase 4 events.
  - **Regression:** Phase 1–3 routes and modified artifact surfaces loaded with no console errors.
  - **Responsive:** no page-level horizontal overflow at 656 px; wide member/integration tables scroll inside their cards. Full 390/768/1280 emulation is unavailable in this harness.

### Follow-ups

- Phase 5 is intentionally not started.
- Real multi-user accounts, email delivery, OAuth/provider sync, signed webhook delivery, server-side import workers, and scheduled trash cleanup remain deferred to the backend/authentication phases.
- Remaining accessibility findings are shared muted-text/avatar contrast and global header control names from earlier phases.

---

## November 24–25, 2026 — Phase 3 completion and verification

### Scope completed

- Added the Scientific Reasoning Engine domain and persistence:
  - `Experiment`, `ExperimentRun`, `Hypothesis`, `HypothesisEvidence`, `ResearchDecision`, `ResearchSnapshot`, `ArtifactVersion`, and their status/union types
  - Mock database **version 4** with `experiments`, `experimentRuns`, `hypotheses`, `evidence`, `decisions`, `snapshots`, and `versions`
  - Additive v3 → v4 migration that preserves every Stage 1/Phase 1/Phase 2 record
- Built Experiments at `/app/experiments` and `/app/experiments/:id`: search/filter/sort, table + grid, create/edit modal with key/value parameters, detail tabs, status transitions, notes, artifacts, history, and snapshots.
- Built the run workflow: queued → running → succeeded/failed, immutable parameter snapshots, timestamps/duration, logs, artifacts, expandable rows, and an explicitly mock Reproduce dialog.
- Built Hypotheses at `/app/hypotheses`: four-column Kanban with drag/menu movement, evidence side panel, supports/contradicts/neutral counts, linked experiments, and confirmation before final promotion.
- Built Decisions at `/app/decisions`: ADR-style cards grouped by project, dynamic alternatives, project-scoped artifact links, `?focus=` detail drawer, status controls, and edit modal.
- Built Snapshots at `/app/snapshots`: project grouping, candidate manifest, immutable manifest entries, detail table, real JSON export, optional DOI honesty, and delete confirmation.
- Built the shared `HistoryDrawer` and `DiffViewer`; wired notebook, experiment, and project history with compare and restore.
- Integrated reasoning events into activity, feed, and notifications; materialized reasoning nodes/edges into the existing Project DAG and Knowledge Graph; replaced Phase 3 graph placeholder actions with real navigation.
- Added the four command-palette quick actions and the sidebar entries (Workspace: Experiments, Hypotheses, Decisions; Insights: Snapshots).
- Added `src/features/reasoning.test.ts` (7 tests) and updated storage tests for version 4 and the v3 → v4 migration.

### Decisions

1. **Extend the database; never replace it.**
   Phase 3 is a v4 migration on top of the existing graph database. Seed reasoning records reuse existing graph IDs (`exp_*`, `run_*`, `hyp_*`, `dec_*`) so Phase 2 views remain coherent.

2. **Runs freeze parameters at creation.**
   `runsApi.create` clones the experiment parameter array. Editing the experiment later does not alter historical runs, which is the auditability requirement.

3. **Reproduction is deliberately mock.**
   The Reproduce dialog states that no computation, worker, or run is created. Real execution belongs behind the future backend, not a misleading UI claim.

4. **Snapshots are immutable metadata manifests.**
   Manifest entries are written once at creation. Detail views read the stored entries rather than live artifacts, so later edits cannot rewrite history. Export is a real JSON document, not a fake download.

5. **DOI is only shown when real.**
   The optional DOI field is stored as supplied; the UI says “Not assigned” otherwise and never invents a DOI.

6. **History uses content + structured data.**
   `ArtifactVersion.content` is plain text for diffs; `data` is a structured snapshot for lossless restore. Notebook autosave dedupes identical content, and restore always appends a new version.

7. **One history drawer for every artifact.**
   `HistoryDrawer` owns selection limits, the Current badge, Compare/Restore gating, and restore confirmation. Notebook, experiment, and project pages only supply the artifact identity.

8. **Markdown diffs are text diffs.**
   Markdown mode compares the plain-text rendering; table mode parses pipe-delimited rows and highlights added/removed/changed cells.

9. **Reasoning records become graph nodes, not a second graph.**
   `graphApi` materializes experiments, runs, hypotheses, and decisions from stored records and links them with existing edge types. `GraphCanvas` was not rewritten, and no relationship is invented without a stored reference.

10. **Notifications and activity are additive.**
    `pushNotification` and `logActivity` are shared helpers. Creates, run finishes, evidence, promotions, snapshots, and restores all flow into the existing Phase 1 surfaces.

11. **Table wrappers need positioning for `sr-only`.**
    Screen-reader-only labels are absolutely positioned. Inside a horizontally scrollable table, an unpositioned wrapper let those labels escape the scroll clip and created document-level horizontal overflow on mobile. Adding `relative` to each table wrapper fixed Experiments, Snapshots, run details, manifests, and diffs.

### Problems and resolutions

| Problem | Resolution |
| --- | --- |
| Seed experiment history existed for only two experiments | Documented the selective seed and verified history/compare on `exp_cortical_cohort_a`; other experiments gain versions when edited or restored |
| Browser session/localStorage reset during verification | Re-opened the demo workspace and repeated the affected checks; all mutations then survived reloads |
| Feed showed 0 events immediately after the environment reset | React Query had cached the pre-reset empty result; a reload rendered 45 events, including Phase 3 activity. Not a Phase 3 data bug |
| Mobile horizontal overflow on Experiments and Snapshots | `sr-only` table labels escaped the scroll container because the wrapper was static; added `relative` to table wrappers |
| Radix menus/dialogs did not open with a plain `.click()` in automation | Dispatched real pointer events and used the active element for Escape keydown |
| Hypothesis drag initially did not persist in automation | Dispatched `dragstart` and `dragover`/`drop` in separate evaluate calls; persistence then verified in storage |
| Graph node click did not select with a bare click | Clicked the inner `role="button"` node card; `?focus=` and the detail panel then behaved correctly |

### Verification

- `npm run typecheck` — pass.
- `npm run lint` — pass.
- `npm test` — **88 tests across 13 files**, all passing (7 in `reasoning.test.ts`, 5 storage tests).
- `npm run build` — pass; **3,622 modules transformed**; only pre-existing chunk-size/circular-chunk warnings.
- Browser smoke test on November 24–25, 2026:
  - **Experiments:** 8 seed rows; search/filter/sort; modal validation and creation; detail tabs; 2 seed runs; run transition controls and allowed-next copy; expandable run details; mock Reproduce dialog; history versions/Current/diff (+1/−1) across text/Markdown/Table modes.
  - **Hypotheses:** four columns; real drag persistence (`testing` stored, columns 0/4/5/0); side panel; evidence form added a supporting entry and incremented counts; final promotion opened the confirmation alert.
  - **Decisions:** 4 cards across project groups; `?focus=dec_ica_components` detail; dynamic alternatives and project-scoped artifact suggestions in the edit modal.
  - **Snapshots:** 3 seeded snapshots grouped by project; detail manifest table; real `application/json` export; created a 10-entry snapshot; delete confirmation removed it without touching source records.
  - **History:** notebook v1/v2 → restore created v3 and kept v1/v2; project v1/v2 with Current; experiment v1/v2 compare with +1/−1.
  - **Command palette:** New experiment, New hypothesis, New decision, and Create snapshot all opened their real dialogs.
  - **Integration:** activity gained hypothesis/evidence/snapshot/restore events; notifications gained “Evidence recorded”, “Hypothesis supported”, and “Version restored”; feed showed 45 events after reload; Project DAG rendered 25 nodes including reasoning nodes and navigated to the experiment.
  - **Phase 1/2 regression:** Dashboard, Projects, Project detail, Tasks, Notebooks, Notebook editor, Library, Files, Feed, Activity, Notifications, Knowledge Graph, Project DAG, Project Tree, Research Log, and Settings loaded with no console errors.
  - **Responsive:** 390, 768, and 1280 px via same-origin iframes; zero horizontal overflow on Experiments, Experiment detail, Hypotheses, Decisions, and Snapshots after the wrapper fix.
  - **Accessibility:** Lighthouse 0.95–0.96 on the four new list pages; remaining findings are shared muted-text/avatar contrast and global search/profile accessible-name mismatch.

### Follow-ups

- Phase 4 is intentionally not started.
- Document version restore, binary snapshot archives, and real run execution remain deferred (see `IMPLEMENTATION_STATUS.md`).
- Backend, authentication, realtime, workspace-scoped queries, and real sync remain deferred.

---

## November 23, 2026 — Phase 2 completion and verification

### Scope completed

- Added the shared research-knowledge graph layer:
  - `GraphNode`/`GraphEdge` domain types, validation, layout, filter, outline, task-tree, and file-tree helpers
  - `GraphCanvas` with custom node cards, directional/dashed edges, hover labels, filters/legend/toolbar/empty slots, zoom/fit, minimap, layout selector, and keyboard-accessible nodes
  - Shared `NodeDetailPanel`, graph filters, and `?focus=` URL state
- Built the Project DAG at `/app/projects/:id/graph`, including type/status filters, show/hide runs, experiment/run placeholders, snapshot placeholder, reset/fit, and real PNG export.
- Built the Project Tree at `/app/projects/:id/tree` with expand/collapse, inline rename, drag re-parent, status pills, due dates, and a details panel.
- Added `NotebookOutline` to the Notebook Editor right rail and `FileTree` to the File Manager left rail.
- Added the Library Citation Graph tab and the cross-artifact Knowledge Graph at `/app/knowledge`.
- Extended the mock database to **version 3** with `graphNodes`, `graphEdges`, and `citations`, plus a v2 → v3 migration that preserves all existing records.
- Added graph APIs, query keys, realistic connected seeds, and 28 graph-focused automated tests (80 total).

### Decisions

1. **One canvas, many graph views.**
   `GraphCanvas` owns layout computation, node/edge rendering, focus dimming, zoom/fit, minimap, and layout selection. Project DAG, Knowledge Graph, and Citation Graph supply data and slots rather than reimplementing the canvas.

2. **Layouts stay pure and deterministic.**
   `computeLayout` uses dagre for layered layouts and deterministic rings/grids for radial/manual. Layout, related IDs, and flow nodes/edges are memoized so only structural changes recalculate positions.

3. **Focus lives in the URL.**
   `useGraphFocus` validates `?focus=` against the current node IDs, pushes history for user selections, replaces history only to clean invalid IDs, and removes the parameter when focus is cleared. All graph views share it.

4. **Graph reads derive from database truth.**
   `graphApi` materializes artifact nodes from projects, papers, notebooks, and files, adds seeded graph nodes/edges, validates edges, and filters per view. Invalid references are dropped rather than rendered as broken connections.

5. **Decisions are a first-class node type.**
   The required node list was retained and extended with `decision`, represented in the seeded knowledge graph and type filters.

6. **External citation nodes are explicitly mock.**
   A small set of reference-only paper nodes (`inLibrary: false`) makes the library/year filters meaningful and are labelled “Reference only · not verified” in the detail panel.

7. **Manual layout is read-only.**
   Stored `metadata.position` coordinates and a deterministic grid are honoured, but dragging a node does not rewrite the seed. Graph editing is deferred.

8. **PNG export avoids animation frames.**
   `html-to-image`'s `toPng` waits on `requestAnimationFrame`, which is paused in the occluded automated window. Export now uses `toSvg` plus a manual canvas draw, producing a real PNG without that dependency.

9. **Tree and file mutations validate before writing.**
   `tasksApi.reparent` rejects self/descendant/cross-project/second-level parents before mutation; `filesApi.moveFolder` rejects self/descendant targets before mutation. Failed operations leave the stored record untouched.

10. **Outline reorder operates on serialized sections.**
    `moveOutlineSection` moves a heading and its full section in the document HTML, so formatting is preserved and autosave persists the reorder. Invalid “inside itself” moves are no-ops.

11. **Empty filters show intent, not a lone seed.**
    The citation filter keeps the seed visible by design. When filters reduce the neighbourhood to only the seed, the tab renders the empty-filter state instead of a disconnected card.

### Problems and resolutions

| Problem | Resolution |
| --- | --- |
| PNG export hung in the automated window | Replaced `toPng` with `toSvg` + manual canvas draw |
| Selecting nodes created duplicate `?focus=` history entries | Only push when the resolved focus actually changes; use replace for invalid-ID cleanup |
| Radial layout cards overlapped for small rings | Ring radius now scales with the number of nodes in the ring |
| Outline drag used stale indices after filtering | Reorder by heading ordinal resolved from the current HTML |
| Filtering citations could hide every neighbour but leave the seed | Treat “only the seed remains” as an empty-filter state |
| Snapshot/tree rename/filter Escape handling could lose focus | Explicit trigger refs restore focus; Radix Escape is handled with real keydown |
| Project DAG edge labels were pluralised incorrectly at 1 | Added singular/plural count helpers |
| Responsive verification was limited by the embedded viewport | Verified 900 px and 1280 px with same-origin iframes; direct viewport 656 px |

### Verification

- `npm run typecheck` — pass.
- `npm run lint` — pass.
- `npm test` — 80 tests across 12 files, all passing (28 in `graph.test.tsx`).
- `npm run build` — pass; 3,581 modules transformed; only pre-existing chunk warnings.
- Browser smoke test on November 23, 2026:
  - **Project DAG:** all four layouts (25 nodes), minimap toggle, wheel zoom, show/hide runs (25 → 18 → 25), reset/fit, singular labels, snapshot modal open/close with Escape focus restore, PNG export (82 KB `image/png`).
  - **Project Tree:** three-level rows, collapse/expand, selection/details, complete/reopen persisted, inline rename persisted, drag re-parent, invalid project drop prevented, rename dialog Escape focus restore.
  - **Notebook Outline:** three headings extracted, click-to-scroll, live sync to four headings, drag reorder with formatting preserved and autosave persisted, empty state, collapse/expand, hidden below `lg`.
  - **File Tree:** collapse/expand, file drag into/out of folders, size roll-up (7 MB), folder rename persisted and reverted, create/delete folder, move-to-project/unlink, invalid folder-into-descendant drop prevented.
  - **Citation Graph:** radius 1 (3 nodes), seed click opens the existing paper sheet, radius 2 (4 nodes including one reference-only node), “Only in my library” (3 of 4), year filter empty state + reset, seed change to Theta–gamma (4 of 4), topic filter (2 of 4), layout selector (Radial applied).
  - **Knowledge Graph:** 28 nodes across six types, project filter (5 nodes), paper-type filter (28 → 21 → 28), direct `?focus=` load and reload, invalid focus cleanup, details panel, URL clear on close, Escape focus restore.
  - **Phase 1 regression:** Today, Research Log, Research Feed, Notifications popover, Quick Capture (`C`), and all Sync simulator states verified with no console errors.
  - **Responsive:** 656 px direct (mobile), plus 900 px and 1280 px via same-origin iframes; zero horizontal overflow on Today, Project DAG, Project Tree, Knowledge Graph, Files, Library citation tab, Notebooks, and Feed. Sidebar is 260 px and visible at 1280, hidden with the nav trigger at 900/656.
  - **200-node stress:** 200 nodes / 228 edges laid out five times per layout in the browser; dagre-lr 49.7–86.9 ms, dagre-tb 48.0–69.4 ms, radial 0.1–1.5 ms. No FPS claim.

### Follow-ups

- Phase 3 is intentionally not started.
- Graph authoring and artifact linking are not implemented.
- Citation data remains mock and unverified.
- Backend, authentication, realtime, and workspace-scoped queries remain deferred.

---

## November 20, 2026 — Phase 1 completion and verification

### Scope completed

- Finished the Phase 1 Daily Research Experience:
  - Today dashboard extensions
  - Research Log
  - Research Feed
  - Notifications inbox
  - Global Quick Capture (`C`)
  - Sync Indicator with a demo state simulator
  - Development identity provider and centralized permissions
- Added Phase 1 automated tests and documentation.
- Re-ran all quality gates and completed browser smoke testing.

### Decisions

1. **Database version 2 with an in-place migration.**
   The existing `researchos.demo.db.v1` key is retained so Stage 1 data is not lost. `upgradeDatabase` adds the `researchLog` collection and review notifications, then writes version 2 back to storage. A database newer than the app is replaced with a fresh seed rather than parsed blindly.

2. **Research log entries are the source of truth for focus time.**
   Activity events are still written for the timeline, but they carry a `researchLogId` back-reference. The feed skips those activity events and renders the research log entry instead, preventing duplicate rows.

3. **One normalized feed shape.**
   `ResearchFeedItem` merges activity and log fields (`source`, `category`, `action`, `target`, `actor`, `artifact`, `mode`, `durationMinutes`). Pages filter one array instead of branching by source.

4. **Artifacts are resolved from database truth.**
   The form submits a `type:id` key. `resolveArtifact` validates it against projects, tasks, notebooks, papers, files, and milestones, so stale or fabricated references become `null` instead of broken links.

5. **Identity is injected, not referenced.**
   `identityProvider` is a singleton selected in one file. Feature APIs call `identityProvider.getIdentity()`; pages use `useIdentity`/`usePermissions`. The development provider resolves the demo profile from the database, and the owner role supplies permissions. Swapping in a Clerk provider in Phase 9 does not require feature changes.

6. **Quick Capture reuses the full form.**
   Instead of a second form, `ResearchLogFormDialog` supports a `quick` variant and is opened through the existing `CreateDialogsProvider` with kind `"log"`. The `C` handler ignores typing targets, modifier chords, and open dialogs.

7. **Sync is explicitly simulated.**
   `useSyncStore` is non-persisted and drives only the indicator. The popover exposes all four states so reviewers can inspect the design, and labels the simulation clearly.

8. **Momentum math is centralized.**
   `src/lib/momentum.ts` owns day bucketing, intensity, streaks, calendar weeks, totals, and active-day counts. Dashboard, Research Feed, and the calendar component share it, avoiding three subtly different implementations.

9. **Recently opened artifacts are UI state.**
   `ui-store` keeps up to ten recent projects/notebooks/papers with a timestamp. It is persisted because it is device UI state, not research data, and gives "Continue working" a useful fallback without extra API calls.

10. **Notifications stay in the mock provider.**
    The existing `AppNotification` shape was extended with the `review` kind. The header popover and the inbox share `notificationKindMeta` for consistent labels and tones.

### Problems and resolutions

| Problem | Resolution |
| --- | --- |
| Feed duplicated logged work because logging also created an activity event | Added `researchLogId` to activity events and filtered those events out of the feed |
| Existing Stage 1 databases had no `researchLog` collection | Added a v1 → v2 migration with seeded log/review data while preserving existing collections |
| Dashboard had no concept of "recently opened" items | Added persisted `recentArtifacts` to `ui-store` and recorded views on project, notebook, and paper open |
| Quick Capture could fire while typing in another form | Guard checks tag name, `contentEditable`, modifier keys, and open `role="dialog"` |
| Some dashboard cards were computed in multiple places | Extracted shared momentum helpers and reused the log view builder |
| Review notifications had no icon/tone mapping in the header | Replaced the local `kindTone` map with shared `notificationKindMeta` |
| Lazy routes initially appeared as "Loading page" during smoke tests | Waited for page-specific text; confirmed the lazy chunks load and no errors are logged |

### Verification

- `npm run typecheck` — pass.
- `npm run lint` — pass.
- `npm test` — 51 tests across 11 files, all passing.
- `npm run build` — pass; 3,234 modules transformed.
- Browser smoke test on November 20, 2026:
  - Demo login succeeded.
  - Today dashboard showed momentum, scored focus totals, today's log, review requests, overdue tasks, and deadlines.
  - Research Log rendered 27 entries after the smoke-test entry, correct summary cards, chart, and filters.
  - Research Feed rendered 42 events, filtered to 26 research-log events, and opened a day drawer.
  - Notifications rendered 7 items; the `?tab=reviews` deep link activated the Reviews tab; tab switching worked.
  - Pressing `C` opened Quick Capture. A 45-minute Analysis entry was created, appeared on Today/Log/Feed, and persisted after reload. The entry was removed afterward, restoring the seeded demo.
  - Create menu → Log research activity, command palette entries, the help shortcut card, and the sync simulator states were verified.
  - No console errors or warnings were recorded.

### Follow-ups

- Phase 2 is intentionally not started.
- Browser tests did not cover narrow mobile widths; see `TESTING.md` for the outstanding manual checklist.
- Notification creation is still seed-only.

---

## November 19, 2026 — Phase 1 foundations

### Scope completed

- Added Phase 1 domain types: `ResearchMode`, `ArtifactType`, `ArtifactRef`, `ResearchLogEntry`, `ResearchFeedSource`, `ResearchFeedItem`; extended `ActivityCategory` and `NotificationKind`.
- Extended `ActivityEvent` with optional `workspaceId`, `mode`, `artifact`, and `researchLogId`.
- Built the development identity layer (`types`, `development-provider`, singleton selection, React hooks).
- Added `src/lib/momentum.ts` and the shared momentum calendar.
- Upgraded seed data with 26 research log entries and 3 review notifications.
- Implemented database v2 and the v1 → v2 migration.
- Added API services for artifacts, workspace members, research log, feed, and notifications.
- Built the Research Log page and form, Research Feed page and items, day drawer, Notifications page, and sync indicator.
- Integrated routing, sidebar, header, Create menu, command palette, help menu, notifications popover, and Quick Capture.
- Extended the dashboard API and page with Phase 1 sections.

### Notes

- Stage 1 behavior and routes were preserved throughout.
- The mock provider stayed the only persistence mechanism; no network requests were introduced.

---

## Stage 1 baseline (before Phase 1)

- React + TypeScript + Vite workspace shell with local demo authentication.
- Dashboard, projects, tasks, milestones, notebooks, library, files, activity, settings, and onboarding.
- Shared design system (Tailwind tokens, Radix primitives, shared cards/tables/empty states).
- Local demo database seeded with six projects, notebooks, papers, files, tasks, milestones, and activity.
- Lazy-loaded app routes and manual vendor chunks.
- Baseline automated tests for demo APIs, login, routing, library helpers, and formatting.
