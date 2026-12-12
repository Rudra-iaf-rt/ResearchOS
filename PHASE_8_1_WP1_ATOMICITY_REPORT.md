# Phase 8.1 WP-1 — Mutation Atomicity and Recovery Report

Status: **Complete, awaiting approval**
Date: **December 11, 2026**
Scope: Phase 8.1 work package 1 only. WP-2 and later were not started.

---

## 1. Problem addressed

Before WP-1, the cutover transport pushed each changed record as its own HTTP request. A multi-record local save could partially succeed on the server: if the third of five requests failed, the first two stayed committed while the local mirror remained unchanged. The id map was saved after each row, so a lost response or a quota failure could also leave the two sides disagreeing with no durable recovery record. That is a silent server/local divergence and was the critical finding behind this work package.

## 2. Outcome

Every server-bound local mutation is now one atomic batch:

1. The local mutation runs against a clone and is diffed against the current document.
2. The whole change becomes an ordered `create → update → delete` operation list. References to rows created earlier in the same batch use `{"$ref": "<clientRef>"}`.
3. The exact operations, the id-map baseline, and the complete target local database are written to a durable, workspace-scoped journal **before** any request. A journal write failure aborts with no server call.
4. One request reaches `POST /api/v1/workspaces/{workspaceId}/batch-mutations` with one whole-batch `Idempotency-Key`.
5. The server validates the whole batch, applies every operation in **one database transaction** (including audit, Trash, and owner-share rows), and commits once. Any failure rolls everything back.
6. Only after a per-operation server result is received does the local mirror commit and the journal clear.

The artifact documents one outcome: **all-or-nothing on the server, with an explicitly recoverable local completion**. Independent HTTP calls are never described as atomic.

## 3. Backend implementation

| Piece | Change |
| --- | --- |
| Endpoint | `build_batch_router()` in `backend/app/api/resources.py`, registered alongside the CRUD routers |
| DTOs | `backend/app/schemas/batch.py`: `BatchOperation`, `BatchRequest`, `BatchResultItem`, `BatchResponse` |
| Validation pass | `_validate_batch()` checks the collection, operation shape, DTO payloads, duplicate/forward/unknown refs, and `If-Match` presence without writing |
| Apply pass | `_apply_batch()` performs the same create/update/delete work as the single-record routes, including version checks, soft delete, Trash, audit, and owner shares |
| Commit | One `session.commit()` after every operation; request-scoped session rollback on any exception |
| Idempotency | Existing `begin_idempotent` / `complete_idempotent` primitives; the key row and stored response commit with the domain writes |
| Limit | 200 operations per batch |

`Idempotency-Key` behaviour: the same key and body returns the stored `results` array with `Idempotency-Replayed: true`; the same key with a different body returns `409 IDEMPOTENCY_KEY_REUSED`; a failed validation rolls back the reserved key, so retrying it is allowed.

### Backend evidence

`backend/tests/test_batch_integration.py` — 16 tests against PostgreSQL 16:

- Parent project + task + milestone creates with `$ref` resolution.
- Failure on the first operation: zero project rows, zero audit rows.
- Failure in the middle (bad foreign key): earlier create rolled back.
- Failure on the final operation (missing delete target): earlier update rolled back; title/version/audit unchanged.
- Version conflict on a later operation rolls back an earlier create.
- Update + delete commit together; Trash row exists for the deleted row.
- Replay returns the stored response without duplicates.
- Replay survives a new application instance (durable DB-backed idempotency).
- Same key with a different body returns 409.
- A failed batch does not poison the key.
- Read-only collection (`trash`) rejected with 400.
- Duplicate `clientRef` and unknown `clientRef` rejected before writes.
- Update/delete without `If-Match` returns 428.
- 201 operations rejected by the request schema.
- Empty operation list rejected.
- Audit actor/workspace/action recorded once per created row.

Result: **508 backend tests passed** (492 prior + 16 new). `ruff check`, `ruff format --check`, `mypy app tests`, and `alembic check` pass. No migration was added or rewritten; Alembic head remains `e9b2d7c4a110`.

## 4. Frontend implementation

| Piece | Change |
| --- | --- |
| Client | `batch(operations, idempotencyKey)` in `src/services/cutover/client.ts`; posts to `batch-mutations`, counts one write, and validates the `results` array |
| Journal | `src/services/cutover/journal.ts`: memory and localStorage stores, workspace-scoped key, verified synchronous writes, typed quota/unavailable/serialization errors, corrupt-entry detection |
| Transport | One batch per mutation, serialized mutations, journal lifecycle, `recover()`, `pending()`, shared in-flight recovery |
| Wiring | `src/services/cutover/index.ts` installs `createLocalStorageJournalStore(workspaceId)` |
| Test double | `testing.ts` implements atomic batch apply, `$ref` resolution, version checks, same-key replay, 409 on key reuse, and `failBatchAfterCommit` for lost-response tests |

### Journal lifecycle

| Phase | Meaning | Recovery action |
| --- | --- | --- |
| `pending` | Written before the request; the server may or may not have committed | Resend the same operations with the same key. A committed server replays its stored result; otherwise it applies once. |
| `server-committed` | A verifiable server response was received, but the local write has not completed | Install the stored `targetDatabase` locally; no second request. |
| absent | Both sides agree | None. |

Definitive 4xx responses clear the journal (the server applied nothing for that attempt) and leave the local mirror untouched. Network errors, 5xx, 408/425/429, and local quota failures retain it. A local failure after server commit surfaces `CutoverRecoveryPendingError`; the journal remains the recovery source.

Reads also attempt recovery before serving local state (unless a mutation owns the journal), so a restart does not silently show a stale mirror.

### Frontend evidence

- `src/services/cutover/journal.test.ts` (6): round-trip/clone, workspace scoping, quota failure, corrupt journal, unsupported shape, silently dropped write.
- `src/services/cutover/client.test.ts` (2 new): batch URL/header/body/stats, malformed response.
- `src/services/cutover/transport.test.ts` (15): one atomic batch per mutation, batch `$ref`, field-only updates, soft deletes, lost response, restart replay without duplicates, quota failure after commit recovered by a new transport, journal-save abort before network, definitive 4xx clears, transient 5xx retains, read-before-recovery, missing identity, restore guard, date truncation, local reads.

Result: **297 frontend tests passed, 2 env-gated skips**; `tsc -b --noEmit`, `eslint .`, and `npm run build` pass.

## 5. Required WP-1 checks

| Required check | Result | Evidence |
| --- | --- | --- |
| Failure on first change | Pass | `test_batch_failure_on_first_operation_writes_nothing` |
| Failure on middle change | Pass | `test_batch_failure_in_middle_rolls_back_earlier_create` |
| Failure on final change | Pass | `test_batch_failure_on_final_operation_rolls_back_updates` |
| DB transaction rollback | Pass | First/middle/final/version-conflict tests; one commit per batch |
| Audit transaction rollback | Pass | Audit count unchanged after every failed batch; one row per committed create |
| Lost response after server commit | Pass | Fake `failBatchAfterCommit` + restart replay test; no duplicate row, `replayed: true` |
| Local quota failure after server success | Pass | `CutoverRecoveryPendingError`, `server-committed` journal, recovery by a new transport |
| Duplicate batch submission | Pass | Same-key replay test (backend and fake client) |
| Recovery after process restart | Pass | New transport instance with the same journal/id map and server |
| Reconciliation after partial legacy operations | Pass (bounded) | Reconciliation still pairs by natural key/canonical content; unmapped rows abort before a write. See limitation 3. |
| No silent server/local divergence | Pass | Journal written before send; local commit requires a server result; pending/committed states are explicit and recoverable |

## 6. Acceptance statement

A multi-record batch operation now has a documented all-or-nothing server outcome and an explicitly recoverable local completion. There is no path that marks the local mirror committed after a failed server request, and no path that treats a server commit as local without a verifiable receipt.

## 7. Limitations and honest boundaries

1. **Not deployed.** The running API container was not rebuilt and no migration was run. Verification used the FastAPI test client against the real PostgreSQL instance. Browser-to-API end-to-end cutover remains unverified; WP-12's transport-level rehearsal is unchanged.
2. **Batch limit.** A mutation above 200 operations aborts before the journal and network instead of being split. Splitting would break the atomicity claim.
3. **Legacy/partial data.** Reconciliation pairs local and server rows by natural key/content. If a row cannot be paired, a mutation that needs it aborts before any request. Ambiguous rows are never auto-merged, and no data is deleted or reset.
4. **Journal size.** The journal stores the complete target database to make recovery exact. If it cannot fit in localStorage, the mutation is refused before the server call. The journal is removed on success.
5. **UI surfacing.** `pending()` and the typed recovery error are available to the app, but no new UI banner was added in WP-1. Recovery runs before the next read or mutation and retries explicitly through `recover()`.
6. **Auth/permissions unchanged.** The endpoint uses the existing development principal and workspace scoping. No production authentication was added.
7. **No schema changes.** No new tables, columns, migrations, or schema-version changes were introduced. The local schema remains v8 and `researchos.demo.db.v1` is untouched.

## 8. Files changed

Backend:

- `backend/app/schemas/batch.py` (new)
- `backend/app/api/resources.py`
- `backend/tests/test_batch_integration.py` (new)

Frontend:

- `src/services/cutover/types.ts`
- `src/services/cutover/client.ts`
- `src/services/cutover/journal.ts` (new)
- `src/services/cutover/journal.test.ts` (new)
- `src/services/cutover/testing.ts`
- `src/services/cutover/transport.ts`
- `src/services/cutover/transport.test.ts`
- `src/services/cutover/client.test.ts`
- `src/services/cutover/index.ts`

Documentation:

- `PHASE_8_1_WP1_ATOMICITY_REPORT.md` (this file)
- `IMPLEMENTATION_STATUS.md`
- `TESTING.md`
- `DEVELOPMENT_LOG.md`

## 9. Next step

Phase 8.1 WP-2 must not begin until the user approves this report.
