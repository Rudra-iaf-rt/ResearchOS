# Phase 8.1 WP-3 — Scoped Idempotency and Workspace `id_map` Report

**Status:** Implemented and verified. Awaiting acceptance.
**Phase:** 8.1 (backend reliability)
**WP:** WP-3 — operation/principal-scoped idempotency and workspace-scoped `id_map`
**Migration gate:** Approved before implementation; see `PHASE_8_1_WP3_MIGRATION_PROPOSAL.md`.
**WP-4:** Not started. No WP-4 artifacts were created.

---

## 1. Scope delivered

WP-3 closes the four defects named in the risk register:

1. Idempotency records are scoped by `(workspace_id, actor_id, method, path, key)` instead of `(workspace_id, key)`.
2. Request hashes are validated on every replay; a different body under the same scope returns `409 IDEMPOTENCY_KEY_REUSED`.
3. Legitimate replays still return the stored status, body, and headers with `Idempotency-Replayed: true`.
4. A crashed or abandoned in-progress request is reclaimable after a five-minute lease, without deleting the row.
5. A create replay whose record was deleted returns `409 IDEMPOTENCY_REPLAY_STALE` instead of the stale `201` body.
6. `id_map` is a tenant table: workspace FK/cascade, full audit contract, forced RLS, unique `(workspace_id, collection, legacy_id)`.
7. ETL mapping write, precheck, and cleanup are workspace-scoped.
8. The retention purge remains workspace-scoped and now has an isolation test.
9. Multi-workspace tests use identical legacy IDs to prove independent migration.
10. WP-1 atomic batch and WP-2 retry/recovery behavior are unchanged.

No local DB reset, no user-data deletion, no change to `researchos.demo.db.v1`, no schema v8 downgrade, no migration rewrite, no dropped graph edges/citations, no automatic merge, no production auth/object storage, and no dependency upgrades were performed.

---

## 2. Migration

**Revision:** `b3f7c1d9e2a4`
**Down revision:** `e9b2d7c4a110`
**File:** `backend/alembic/versions/b3f7c1d9e2a4_wp3_scoped_idempotency_and_id_map.py`

### 2.1 `id_map`

Added:

- `workspace_id uuid NOT NULL` with `ON DELETE CASCADE` to `workspaces`.
- `created_by`, `updated_by`, `deleted_by` (`users.id`, `ON DELETE SET NULL`).
- `updated_at`, `version`, `deleted_at`.
- Unique `uq_id_map_workspace_collection_legacy (workspace_id, collection, legacy_id)` replacing `uq_id_map_legacy (collection, legacy_id)`.
- Index `ix_id_map_workspace_id`.
- Forced RLS with policy `tenant_isolation`.

Backfill resolves `new_id` per collection:

- Tenant tables by primary key.
- `documents` through `artifact_versions(artifact_type = 'document', artifact_id = new_id)`.
- `users` through `workspace_members.workspace_id`.
- `templates` through `templates.workspace_id`; system templates (`workspace_id IS NULL`) are unassignable.

The upgrade runs a read-only preflight before any DDL. Any mapping that resolves to zero or more than one workspace aborts the migration with a per-row report. No row is guessed, merged, or deleted.

### 2.2 `idempotency_keys`

Added:

- `in_progress_until timestamptz NULL` (five-minute execution lease).
- `result_id uuid NULL` (created record for a single-resource create).
- Unique `uq_idempotency_keys_scope (workspace_id, actor_id, method, path, key)` replacing `uq_idempotency_keys_workspace_key (workspace_id, key)`.

Backfill sets the lease from `COALESCE(updated_at, created_at) + 5 minutes`. `result_id` is derived only for a valid `POST`/`201` single-create body and stays `NULL` for batches, other operations, and unparseable rows. No idempotency row is deleted.

### 2.3 Downgrade

Both tables have fail-closed preflights:

- `id_map` downgrade aborts if any `(collection, legacy_id)` now exists in more than one workspace.
- `idempotency_keys` downgrade aborts if any `(workspace_id, key)` now exists for more than one actor/operation.

Data is preserved; the old global constraints cannot represent the new multi-workspace data.

### 2.4 Migration evidence

- Live database advanced from `e9b2d7c4a110` to `b3f7c1d9e2a4`.
- `id_map` columns observed: `id, collection, legacy_id, new_id, created_at, workspace_id, created_by, updated_at, updated_by, version, deleted_at, deleted_by`.
- `id_map` constraints observed: `pk_id_map`, `uq_id_map_workspace_collection_legacy`, and the three user FKs plus the workspace FK. `uq_id_map_legacy` is gone.
- `id_map` RLS observed: `(relrowsecurity, relforcerowsecurity) = (true, true)`.
- `idempotency_keys` observed constraints include `uq_idempotency_keys_scope`; `in_progress_until` and `result_id` exist.
- Disposable-database round-trip test passed: seed representative mappings, upgrade, assert assignment/constraints/RLS, downgrade, assert old shape and preserved row count.
- Disposable-database fail-closed test passed: an unassignable system-template mapping aborts the upgrade with the expected error and leaves `id_map` unchanged.

The migration tests use a disposable database only. The guard rejects any URL that equals `RESEARCHOS_TEST_DATABASE_URL` or whose database name does not contain `migration` or `wp3`.

---

## 3. Behavior changes

### 3.1 Idempotency scope and concurrency

- Scope is `(workspace_id, actor_id, method, path, key)`.
- Lookup uses `SELECT ... FOR UPDATE` on all five fields.
- Same scope + same hash → replay.
- Same scope + different hash → `409 IDEMPOTENCY_KEY_REUSED`.
- Different actor, workspace, method, or path → independent record.
- A first request writes `status = 0` and `in_progress_until = now + 5 minutes` in the domain transaction.
- A live in-progress lease returns `409 CONFLICT`.
- An expired lease is reclaimed by refreshing the lease and executing; the row is never deleted.
- The unique constraint plus the existing `IntegrityError` → rollback → re-read loop remains the final arbiter.

### 3.2 Stale create replay

- Single-resource creates pass an existence check to `begin_idempotent` and store `result_id`.
- If the record is missing or soft-deleted, replay returns `409 IDEMPOTENCY_REPLAY_STALE` with `{ "key": ..., "resultId": ... }`.
- Batch creates keep `result_id = NULL` and replay the whole stored batch response unchanged.
- No automatic re-execution under the same key.

### 3.3 ETL and retention

- `_id_map_rows` writes `workspace_id` on every alias.
- `_precheck_id_map` filters by workspace, so a prior import in workspace A no longer blocks workspace B.
- `cleanup_staging` deletes `id_map` rows by `workspace_id`, deletes workspace-owned templates, and deletes only the system-template IDs allocated by that run.
- Retention purge remains per workspace; a new test proves one workspace's purge does not touch another's rows.

---

## 4. Changed files

### Backend — implementation

| File | Change |
| --- | --- |
| `backend/alembic/versions/b3f7c1d9e2a4_wp3_scoped_idempotency_and_id_map.py` | New migration: preflight, backfill, tenancy/RLS, idempotency scope/lease/result, downgrade guards. |
| `backend/app/models/identity.py` | `IdMap` now inherits `TenantMixin`; workspace-scoped unique constraint. |
| `backend/app/models/idempotency.py` | Five-field unique constraint; `in_progress_until` and `result_id`. |
| `backend/app/api/concurrency.py` | Five-field lookup, lease takeover, stale-check hook, `result_id` on completion. |
| `backend/app/api/resources.py` | Create passes the stale check and records `result_id`. |
| `backend/app/core/errors.py` | `IDEMPOTENCY_REPLAY_STALE` (409). |
| `backend/app/etl/service.py` | Workspace-scoped row write, precheck, and cleanup. |

### Backend — tests

| File | Change |
| --- | --- |
| `backend/tests/test_schema.py` | Tenant count 43; `id_map` RLS/unique/column assertions; idempotency scope uniqueness; fixture cleanup. |
| `backend/tests/test_concurrency_integration.py` | Stale replay, actor/workspace/path scope, lease reclaim/conflict. |
| `backend/tests/test_etl_integration.py` | Workspace-scoped lookups; two-workspace imports with identical legacy IDs; cleanup isolation. |
| `backend/tests/test_retention_integration.py` | Workspace-isolated idempotency purge. |
| `backend/tests/test_migration_wp3.py` | New disposable-DB backfill, failure, and downgrade tests. |

### Frontend — tests

| File | Change |
| --- | --- |
| `src/services/cutover/transport.test.ts` | `IDEMPOTENCY_REPLAY_STALE` is treated as a definitive rejection (journal cleared, no same-key retry). |

### Documentation

| File | Change |
| --- | --- |
| `PHASE_8_1_WP3_MIGRATION_PROPOSAL.md` | Approval status recorded. |
| `PHASE_8_1_WP3_REPORT.md` | This report. |
| `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md` | Five-field scope, lease, stale replay, workspace-scoped `id_map`. |
| `DATA_MIGRATION_STRATEGY.md` | Workspace-scoped `id_map` semantics. |
| `backend/README.md` | `id_map` tenancy. |
| `API_DOCUMENTATION.md` | `id_map` tenancy. |
| `ARCHITECTURE.md` | `id_map` tenant-owned; scoped idempotency; RLS scope. |
| `DOMAIN_MODEL_AND_DATABASE_MAPPING.md` | `id_map` tenant-owned; RLS scope. |
| `DEVELOPMENT_LOG.md` | Five-field idempotency scope; `id_map` tenant-owned. |

---

## 5. Verification results

All commands were run from `backend/` unless noted.

| Check | Command | Result |
| --- | --- | --- |
| Backend full suite | `$env:RESEARCHOS_TEST_DATABASE_URL="postgresql+psycopg://researchos:researchos@localhost:55432/researchos"; .\.venv\Scripts\python.exe -m pytest -q` | **517 passed, 2 skipped** |
| Migration suite | `$env:RESEARCHOS_MIGRATION_TEST_DATABASE_URL="postgresql+psycopg://researchos:researchos@localhost:55432/researchos_wp3_migration"; .\.venv\Scripts\python.exe -m pytest tests/test_migration_wp3.py -q` | **2 passed** |
| Targeted suites | `pytest tests/test_schema.py tests/test_concurrency_integration.py tests/test_etl_integration.py tests/test_retention_integration.py tests/test_batch_integration.py -q` | **98 passed** |
| Ruff | `.\.venv\Scripts\python.exe -m ruff check app tests` | **All checks passed** |
| Mypy | `.\.venv\Scripts\python.exe -m mypy app tests` | **No issues in 114 source files** |
| Alembic drift | `.\.venv\Scripts\python.exe -m alembic check` | **No new upgrade operations detected** |
| Frontend suite | `npm test -- --run` | **318 passed, 2 skipped** (35 passed files, 2 skipped) |
| Frontend typecheck | `npm run typecheck` | **Clean** |
| Transport file | `npx vitest run src/services/cutover/transport.test.ts` | **25 passed** |

The two full-suite skips are the migration tests, which skip unless `RESEARCHOS_MIGRATION_TEST_DATABASE_URL` is set. They pass when the disposable URL is provided.

---

## 6. Live database state (read-only check)

The shared local `researchos` database is used as the integration test database in this environment. After verification:

| Item | Observed |
| --- | --- |
| `alembic_version` | `b3f7c1d9e2a4` |
| `id_map` RLS | `(true, true)` |
| `id_map` rows | 6 |
| `idempotency_keys` rows | 107 (14 in progress) |
| Workspaces | 190 |

Counts move between test runs because the integration suite uses this shared database. The values above are the final read-only observation after verification.

Notes:

- The 6 `id_map` rows are `('projects', 'same-legacy')` in random test workspaces created by earlier runs of the new uniqueness test before its fixture cleanup was added. New runs no longer add rows (verified: count stayed at 6 after a fresh run).
- The extra workspaces and idempotency rows are integration-test fixtures created across this and earlier phases. No user data was deleted by WP-3.
- The pre-existing stale in-progress row `c0e89fc1-fresh-key` lived in workspace `0192f5c0-0000-7000-8000-0000000000e3`, which is the retention test's `WORKSPACE_ID`. The existing `test_retention_integration` cleanup fixture deletes idempotency rows for that workspace at module setup, so the row was removed by that pre-existing test behavior during the full-suite run, not by WP-3 code or the migration.
- The migration itself only added columns, backfilled derived values, swapped constraints, and enabled RLS. It deleted no rows.
- No destructive cleanup of the residual test rows was performed, because the non-negotiables forbid unapproved data deletion.

---

## 7. Remaining limitations

1. **Shared test database.** Integration tests run against the shared local `researchos` database, so test fixtures accumulate there. The new schema tests now clean up after themselves; older residue remains and was not deleted without approval. A dedicated test database should be used before any production-like run.
2. **`documents` mappings require an artifact version.** A legacy document alias with no `artifact_versions(artifact_type='document', artifact_id=...)` row is unassignable and aborts the migration by design.
3. **Ambiguous `users` mappings abort.** A user reachable from more than one workspace is reported and blocks the migration; it is never auto-merged.
4. **System templates abort.** A system-template alias (`workspace_id IS NULL`) is unassignable and blocks the migration by design.
5. **Downgrades fail closed.** Cross-workspace duplicate legacy IDs or cross-actor duplicate keys prevent a downgrade; data is preserved.
6. **Lease takeover.** A legitimate request that exceeds the five-minute lease could be taken over. The WP-2 client timeout is bounded below the lease, and the transaction/unique constraint still prevent duplicate key rows.
7. **Frontend surface.** The cutover transport sends batch mutations, which always have `result_id = NULL`. The new transport test documents that `IDEMPOTENCY_REPLAY_STALE` is a definitive rejection, but there is no browser-level single-create flow in that transport.
8. **API container not rebuilt.** Browser-to-API end-to-end cutover remains unverified. The Node/transport rehearsal is green; the container and browser cutover were not part of WP-3.
9. **WP-12 documentation overclaims remain.** `IMPLEMENTATION_STATUS.md`, `PHASE_8_WP12_CUTOVER_REPORT.md`, and related text still use “one-click rollback”, “stable write window”, and an unqualified “cutover works” claim. These are tracked as WP-12 documentation corrections and were not changed in WP-3.
10. **WP-4 not started.** No Phase 8.1 WP-4 report, code, or migration exists.

---

## 8. Acceptance criteria mapping

| Criterion | Result |
| --- | --- |
| Idempotency scoped by workspace, principal, operation | Done: five-field unique constraint and lookup. |
| Request hashes validated | Done: same hash replays, different hash returns `IDEMPOTENCY_KEY_REUSED`. |
| Legitimate replays preserved | Done: stored status/body/headers with `Idempotency-Replayed`. |
| Concurrent duplicates prevented | Done: `FOR UPDATE`, unique constraint, `IntegrityError` retry. |
| Stale create replay blocked | Done: `409 IDEMPOTENCY_REPLAY_STALE`. |
| TTL and cleanup defined | Done: 24-hour TTL, five-minute lease, per-workspace retention purge. |
| `id_map` scoped by workspace/collection/legacy ID | Done: unique `(workspace_id, collection, legacy_id)`. |
| Existing mappings preserved | Done: fail-closed backfill, no deletion. |
| Cross-workspace collisions prevented | Done: two-workspace tests with identical legacy IDs. |
| Cleanup workspace-specific | Done: ETL cleanup and retention tests. |
| Ambiguous mappings never auto-merged | Done: migration preflight aborts. |
| Multi-workspace identical legacy-ID tests | Done: ETL and schema tests. |
| WP-1 atomic batch preserved | Done: batch tests green; batch replay unchanged. |
| WP-2 retry/recovery preserved | Done: full suite green. |

WP-3 is ready for acceptance. WP-4 and later remain blocked until explicitly authorized.
