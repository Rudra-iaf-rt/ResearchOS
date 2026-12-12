# Phase 8.1 WP-2 — Reliability, Retry, Conflict, and Pagination Report

Status: **Complete, awaiting approval**
Date: **December 11, 2026**
Scope: Phase 8.1 work package 2 only (findings C-1…C-7 and B-9…B-13). WP-3 and later were not started.

---

## 1. Problem addressed

WP-1 made each local mutation one atomic, journaled server batch. That removed partial commits, but the client still had no bounded request deadline, no cancellation, no safe retry policy, no circuit breaker, no typed conflict surface, and an unbounded pagination loop. A hung request could block the mutation queue forever, a transient 503 surfaced as a hard failure, a version conflict was buried in a generic HTTP error, and a malformed pagination response could spin indefinitely.

WP-2 hardens the transport around the WP-1 guarantees without changing them: one batch per mutation, one idempotency key per batch, a durable journal, and a recoverable local mirror.

## 2. Outcome

1. **Bounded deadline (C-1).** Every attempt is raced against an `AbortController` deadline. A timeout throws `CutoverTimeoutError` and is treated as an *unknown outcome*, never as proof the server did not commit.
2. **Cancellation (C-2).** `mutate(updater, { signal })` and `batch(operations, key, { signal })` accept an `AbortSignal`. A pre-sent cancellation is distinguished from an after-send cancellation.
3. **Safe retry (C-3).** Retries are bounded, back off exponentially with `Retry-After` support, and reuse the exact same method, body, and `Idempotency-Key`. Only reads, creates, and whole batches retry. Updates and deletes are never blind-retried.
4. **Circuit breaker (C-4).** Repeated transient failures open the circuit; after a cooldown a single half-open probe is allowed. An open circuit refuses to send but never discards a pending journal.
5. **Conflict surface (C-6).** `409 VERSION_CONFLICT` raises `CutoverConflictError` carrying the current server row, the attempted payload, and the pre-change local record. The local mirror and the caller's form state are never overwritten.
6. **Bounded pagination (B-13).** A page budget plus strict metadata validation rejects malformed `totalPages`/`hasNextPage`, repeated pages, duplicate ids, and empty pages that claim more data.
7. **No offline queue (C-5).** Explicitly accepted and documented rather than silently implied.

## 3. Client implementation (`src/services/cutover/client.ts`)

| Concern | Behaviour |
| --- | --- |
| Deadline | `timeoutMs` (default 15,000 in production wiring; client default also 15,000). `AbortController` + `Promise.race`; `0` disables. |
| Errors | `CutoverTimeoutError`, `CutoverAbortedError` (`requestSent`), `CutoverCircuitOpenError`, all extending `CutoverHttpError`. |
| Retry budget | `retry.maxAttempts` (default 1 in the client; production wiring uses 3), `baseDelayMs` (250), `maxDelayMs` (2,000). |
| Retryable | Status `0` (network), `408`, `425`, `429`, `500`, `502`, `503`, `504`, and `409 CONFLICT` (in-flight key). |
| Never retried | `401`, `403`, `409 VERSION_CONFLICT`, `422`, `428`, and any other definitive 4xx. Updates/deletes never retry. |
| Backoff | Exponential with a cap; honours `Retry-After` seconds or HTTP date. |
| Circuit | `failureThreshold` (5), `cooldownMs` (10,000); `closed → open → half-open → closed`; one in-flight half-open probe. |
| Stats | `retries` added to `CutoverWriteStats`; breaker snapshot exposed via `breaker()`. |
| Pagination | `maxPages` (default 1,000). Validates `totalPages` is a finite non-negative integer, `hasNextPage` is boolean, rejects repeated pages, duplicate ids, and empty pages with `hasNextPage`. |

## 4. Transport implementation (`src/services/cutover/transport.ts`)

| Scenario | Behaviour |
| --- | --- |
| Version conflict (`409 VERSION_CONFLICT`) | Clears the journal (the batch applied nothing) and throws `CutoverConflictError` with `collection`, `operation`, `serverId`, `localId`, `serverRecord`, `attempted`, and `localRecord`. |
| Timeout | Journal stays `pending`; the original `CutoverTimeoutError` propagates; `recover()` replays the same key. |
| Circuit open | No request sent; journal stays `pending`; `CutoverCircuitOpenError` propagates; `recover()` retries when the circuit closes. |
| Cancellation before send | `CutoverAbortedError.requestSent === false`; journal is cleared because nothing can have committed. |
| Cancellation after send | `CutoverCancellationError`; journal is retained; `recover()` replays the same idempotent batch. |
| `IDEMPOTENCY_KEY_REUSED` / `409 CONFLICT` | Journal retained: the key may already have committed a different body. |
| Other definitive 4xx | Journal cleared; nothing was applied for that attempt. |
| Mutation options | `mutate(updater, { signal })`; a pre-aborted signal creates no journal and sends no request. |

### Production wiring (`src/services/cutover/index.ts`)

```ts
createCutoverClient({
  baseUrl,
  workspaceId,
  timeoutMs: 15_000,
  retry: { maxAttempts: 3, baseDelayMs: 250, maxDelayMs: 2_000 },
  circuit: { failureThreshold: 5, cooldownMs: 10_000 },
});
```

New errors and types are exported from the cutover barrel: `CutoverAbortedError`, `CutoverCircuitOpenError`, `CutoverTimeoutError`, `CutoverCancellationError`, `CutoverConflictError`, `CutoverConflictDetails`, and `CutoverMutationOptions`.

## 5. Required WP-2 checks

| Required check | Result | Evidence |
| --- | --- | --- |
| Retry after server commit + lost response | Pass | Client: "retries a batch after a lost response with the exact same key and body". Transport: "retries a batch after the server committed and the response was lost, reusing the key" — one server row, `replays: 1`, two batches with the same key, local mirror committed once. |
| Recovery after browser reload and transport recreation | Pass | "recovers after a browser reload with persisted journal and id-map stores" uses `createLocalStorageJournalStore` / `createLocalStorageIdMapStore`, a new transport instance, and a replayed committed batch; local snapshot installed, journal cleared. |
| Timeout during an in-flight batch | Pass | Client: "times out an in-flight batch without claiming the server did not commit". Transport: "keeps the journal pending after an in-flight timeout, then replays the same key" — no local commit, journal `pending`, `recover()` returns `replayed: true`. |
| Only one mutation at a time when the journal requires serialization | Pass | "processes only one mutation at a time while the journal requires serialization" — max concurrent batch calls stays `1` while two mutations are queued. |
| Same-key retry | Pass | Lost-response and 503 tests assert identical `Idempotency-Key` and identical request body. |
| No retry on validation/auth/version conflict | Pass | Table-driven test covers `401`, `403`, `409 VERSION_CONFLICT`, `422`, `428`; one call each, zero retries. |
| Cancellation safety | Pass | Pre-sent abort clears the journal; after-send abort throws `CutoverCancellationError` and retains it; recovery replays. |
| Circuit open/half-open | Pass | Opens after the threshold, fails fast without network traffic, probes once after cooldown, and closes on success. |
| Pagination bounds | Pass | Max-page guard, malformed metadata, repeated page, duplicate id, and empty-page guards all reject instead of looping. |

## 6. Verification results

| Gate | Command | Result |
| --- | --- | --- |
| Typecheck | `npx tsc -b --noEmit` | **Pass** |
| Lint | `npm run lint` | **Pass**, no warnings |
| Frontend tests | `npm test` | **317 passed, 2 skipped** (35 passed files, 2 env-gated skips) |
| Build | `npm run build` | **Pass**; pre-existing chunk warnings only |
| Backend lint | `.venv/Scripts/python.exe -m ruff check .` | **Pass** |
| Backend format | `.venv/Scripts/python.exe -m ruff format --check .` | **115 files already formatted** |
| Backend types | `.venv/Scripts/python.exe -m mypy app tests` | **Success: no issues in 113 source files** |
| Backend tests | `.venv/Scripts/python.exe -m pytest -q` | **508 passed** against PostgreSQL 16, serial |
| Migration drift | `.venv/Scripts/python.exe -m alembic check` | **No new upgrade operations detected**; head `e9b2d7c4a110` |

The two skips are `src/services/cutover/evidence.test.ts` and `src/services/shadow/evidence.test.ts`, both env-gated and unchanged.

WP-2 added 20 frontend tests: 11 to `client.test.ts` (7 → 18) and 9 to `transport.test.ts` (15 → 24). The 6 journal tests and all backend tests are unchanged from WP-1.

## 7. Limitations and honest boundaries

1. **No offline write queue (C-5).** Writes still require a reachable server. Failure throws and leaves the local mirror untouched; flipping the flag back to local mode restores a complete local database. An offline queue was explicitly out of WP-2 scope.
2. **No new conflict dialog UI.** The transport now produces a typed `CutoverConflictError` with the server row, attempted payload, and pre-change local record, and never overwrites local state. Wiring that into a feature-level merge/reapply dialog is a UI task outside WP-2.
3. **Circuit breaker is in-memory and per client instance.** A browser reload resets breaker state; the durable journal still governs recovery.
4. **Retries are bounded per mutation, not per session.** A persistent outage surfaces after the configured attempts; recovery remains manual or via the next `recover()`.
5. **`src/services/shadow/client.ts` pagination is still unbounded.** B-13 concerns the cutover evidence path, which is fixed here. Hardening the shadow client is a candidate for a later work package and is not claimed as done.
6. **No browser-to-API end-to-end verification.** Client tests use injected fake `fetch`; transport tests use the atomic fake client. The running API container was not rebuilt, so it does not yet serve the batch route.
7. **No schema or migration change.** Local schema stays v8, `researchos.demo.db.v1` is untouched, and Alembic head remains `e9b2d7c4a110`.
8. **Auth and tenancy unchanged.** The development principal and workspace scoping remain as in WP-1.

## 8. Files changed

Frontend:

- `src/services/cutover/client.ts`
- `src/services/cutover/client.test.ts`
- `src/services/cutover/transport.ts`
- `src/services/cutover/transport.test.ts`
- `src/services/cutover/types.ts`
- `src/services/cutover/testing.ts`
- `src/services/cutover/index.ts`

Documentation:

- `PHASE_8_1_WP2_RELIABILITY_REPORT.md` (this file)
- `IMPLEMENTATION_STATUS.md`
- `TESTING.md`
- `DEVELOPMENT_LOG.md`

Backend: **none.** No route, schema, model, or migration changed in WP-2.

## 9. A–L verification summary

| Letter | Area | Result |
| --- | --- | --- |
| A | Scope delivered | Timeout/cancellation, safe retry/backoff, circuit breaker, conflict surface, bounded pagination, no-offline-queue documentation, tests, docs. |
| B | Functional correctness | **PASS**; 317 frontend tests pass, 508 backend tests pass. |
| C | Cancellation safety | **PASS**; pre-sent abort clears the journal, after-send abort retains it, no false "cancelled" for a possibly committed mutation. |
| D | Recovery correctness | **PASS**; timeout, circuit-open, and after-send cancellation all retain a `pending` journal that `recover()` replays with the same key. |
| E | Retry safety | **PASS**; same key/body on retry, no retry for validation/auth/version-conflict, updates/deletes never blind-retried. |
| F | Conflict handling | **PASS**; typed conflict with server row, attempted payload, and pre-change local record; local state never overwritten. |
| G | Pagination bounds | **PASS**; page budget and malformed/repeated/duplicate/empty-page guards. |
| H | Circuit breaker | **PASS**; open/half-open/closed transitions, single probe, journal retained while open. |
| I | Preservation | **PASS**; WP-1 batch/journal/atomicity unchanged; schema v8, storage key, ids, relationships, and user data unchanged. |
| J | Quality gates | **PASS**; TS, ESLint, build, Ruff format/lint, mypy, pytest, and `alembic check` pass. |
| K | Not run / not claimed | Browser E2E, API container rebuild, shadow pagination hardening, conflict-dialog UI, offline queue, GitHub Actions, load/soak. |
| L | Readiness | **NOT READY**; WP-3 and later remain, and the backend is not production-ready. |

## 10. Next step

Phase 8.1 WP-3 must not begin until the user approves this report. WP-3 is expected to address operation-specific idempotency and the workspace-scoped `id_map` (D-1…D-10), which will likely require a schema migration and therefore explicit approval before any code change.
