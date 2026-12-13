# Phase 8.1 WP-5 verification and corrections

WP-5's workspace mirror isolation and cursor corrections passed the browser
and PostgreSQL regressions. This is the approval gate for WP-5. The original
implementation report follows as historical evidence.

## A. Work package

WP-5, Multi-Workspace and Synchronization Architecture.

## B. Findings verified

- The original runtime context used the shared demo document for each workspace.
  The Chrome regression gives B an exact copy of A's cutover storage on launch
  and verifies B's data, checkpoint recovery, and isolation through reload.
- The original audit cursor used event timestamps assigned before commit.
  The PostgreSQL regression holds an earlier transaction open, commits a later
  transaction, and reads the feed and snapshot before committing the first.
  The feed waits at the safe frontier. Both updates are then delivered across
  paginated pulls from either checkpoint.

## C. Changes

- Added Alembic revision `e6f2c8a4d901_wp5_sync_transaction_cursor.py` and the
  two-browser Playwright scenario `e2e/workspace-sync.spec.ts`.
- Updated the audit model, sync API and integration tests, application transport
  selector, browser mirror and cutover stores, and Playwright configuration.
- No files removed. The existing WP-6 operational changes and migration were
  preserved. The new revision follows the existing WP-6 revision in the checkout.

## D. Technical implementation

Each browser mirror, ID map, mutation journal and checkpoint is scoped to the
configured API URL and workspace ID. The browser starts from a snapshot and
pulls deltas on reload. An invalid cursor triggers a fresh snapshot. Workspace
configuration changes take effect through a new page load with a fresh query
cache.

The server uses a workspace-bound cursor ordered by PostgreSQL transaction ID
and audit event ID. Repeatable-read requests capture PostgreSQL's snapshot
frontier and page only below it, where an older transaction can no longer
appear later. The snapshot uses the same view for its cursor and rows.

## E. Data safety

The migration adds a nullable column and a partial index to audit events.
It adds a default for future audit inserts. Historical audit rows are untouched
and their current domain state appears in the initial snapshot. Migration
execution was limited to the disposable `researchos_wp5_e2e` database. The
demo database and legacy cutover storage are retained. An unresolved legacy
journal blocks automatic cutover initialization pending manual reconciliation.

The rollback path is configuration-based and requires a controlled rebuild
and redeployment. The schema was not downgraded during verification.

## F. Security

The sync API resolves workspace scope using the existing backend tenancy
dependency. Chrome verified HTTP 404 when workspace B requested workspace A's
snapshot with B's workspace scope. PostgreSQL integration verified that a
checkpoint issued for A is rejected when supplied to B. This release still
uses development identity.

## G. Testing

Database commands used the disposable `researchos_wp5_e2e` connection URL.
Backend commands ran from `backend` unless a root-relative path is shown.

| Command | Result |
| --- | --- |
| `backend/.venv/Scripts/python.exe backend/scripts/prepare_e2e_database.py` | Passed. Fresh database migrated through the existing WP-6 revision and the WP-5 correction. |
| `.venv/Scripts/python.exe -m pytest tests/test_sync_integration.py -q` | 7 passed. Includes out-of-order COMMIT, snapshot replay, pagination and cross-workspace cursor rejection. |
| `npx playwright test` | Final run 2 passed. Covers both the prior browser write test and the new two-browser isolation regression. Earlier run had a login timeout and missing date fields in the new fixture. |
| `.venv/Scripts/python.exe -m pytest -q` | 613 passed, 2 skipped. The skipped WP-3 migration tests require a separate migration-test URL. |
| `.venv/Scripts/python.exe -m ruff check .` | Passed after fixing the test import order. |
| `.venv/Scripts/python.exe -m mypy app` | Passed, 89 files. |
| `.venv/Scripts/python.exe -m alembic check` | Passed, no schema drift. |
| `npm test` | 341 passed, 2 opt-in evidence tests skipped. |
| `npm run typecheck` | Passed. |
| `npm run lint` | Passed. |
| `npm run build` | Passed with Vite chunk warnings. |

Hosted CI, production migration, live cutover and representative load testing
were not run.

## H. Regression

The existing browser test still created a project through the actual server
transport, checked the server record and CORS headers, and confirmed the project
remained visible after reload. The test suites exercised the existing local
adapter, backend and WP-6 changes.

## I. Documentation

Updated the WP-5 sections of `API_DOCUMENTATION.md` and `ARCHITECTURE.md`.
The section below records the original WP-5 implementation.

## J. Remaining limitations

Workspace selection is deployment-configured. Sync runs at startup or reload,
and retained browser data remains visible to that browser profile. A long-lived
PostgreSQL transaction can delay delta publication until it finishes. Server
authority covers the existing 20 writable streams; full collection coverage,
continuous sync, and field-level conflict handling remain outside this
verification.

## K. Acceptance

Passed for workspace mirror isolation, workspace authorization and cursor
binding, real browser synchronization, and concurrent-commit replay from both
checkpoint paths. The results apply to the tested project flow and the
documented Phase 8.1 sync scope.

## L. Next approval

WP-6, Backend Operational Hardening. Resume review only after approval.

---

## Original WP-5 implementation report

**Status:** Implemented and verified. Awaiting acceptance.
**Phase:** 8.1 (reliability remediation)
**WP:** WP-5 — collection coverage matrix, cursor sync contract, workspace-scoped transport context
**Findings addressed:** A-7, A-8, A-9, A-10
**Migration:** None. No schema change, no revision added.
**WP-6:** Not started. No WP-6 artifacts were created.

---

## 1. Scope delivered

WP-5 removes the remaining silent assumptions around what the cutover actually
covers and how a second client could ever converge:

1. **A-7 / A-8 — collection coverage.** `src/services/cutover/coverage.ts`
   classifies every `ResearchDatabase` key exactly once as `writable`,
   `read-only`, or `local-only`. The 20 writable streams, the read-only Trash
   mirror, 23 explicitly deferred local collections, the derived `analytics`
   projection, and the four singleton documents are all named. A test fails if a
   new database key is added without a classification. `cutoverStatus()` now
   returns `authority: "partial"` with the coverage summary; no code or report
   claims full server authority.
2. **A-9 — cursor sync contract.** The backend exposes an append-only change feed
   and a full snapshot resync. The frontend implements an explicit `pull()` /
   `resync()` client with durable, workspace-scoped checkpoints. Applying a page
   is idempotent; the checkpoint advances only after the mirror write succeeds.
   Two independent sessions are exercised against one feed.
3. **A-10 — workspace-scoped transport context.** `context.ts` binds one
   workspace id to one client, id map, journal, sync checkpoint, and sync client.
   Every store key includes the workspace id, and a registry switches the active
   workspace without reusing the previous context. A workspace switch cannot read
   or write another workspace's identities, recovery journal, or sync position.

Preservation constraints were honoured: no local DB reset, no user-data deletion,
no change to `researchos.demo.db.v1`, no schema v8 downgrade, no migration rewrite,
no dropped quarantined graph edges or citations, no automatic merge, no production
authentication or object storage, and no irreversible cutover.

---

## 2. Backend changes

### 2.1 Change feed endpoint

`backend/app/api/sync.py` adds two protected routes under the authenticated,
workspace-scoped prefix:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/workspaces/{workspaceId}/sync` | Changes after an optional opaque `cursor`; `limit` defaults to 200 and is capped at 500. |
| `GET` | `/api/v1/workspaces/{workspaceId}/sync/snapshot` | Every live row for the 20 writable collections plus a continuation cursor. |

The feed is built from the existing append-only `audit_events` ledger, which is
written in the same transaction as every covered domain write (Phase 8 WP-6). No
new table, column, or migration was added.

- **Scope.** `SYNC_PATHS` is exactly the 20 writable cutover paths. `trash` is
  excluded because the server derives it from a soft delete; a deletion arrives
  as a `delete` change on the owning collection.
- **Ordering.** Events are ordered by `(occurred_at, id)`. Within a page, only
  the newest event per `(collection, row)` is emitted, and the page is re-sorted
  parent-first for upserts and child-first for deletes using `SYNC_ORDER`, which
  mirrors `src/services/cutover/scope.ts`.
- **Authoritative rows.** Each upsert carries the current serialized row, not a
  before/after pair. A delete carries a tombstone with no `record`.
- **Cursor.** The cursor is an opaque base64url JSON value containing a version,
  the `occurred_at` timestamp, and the ledger event id. It round-trips exactly and
  is rejected with `400 BAD_REQUEST` (`INVALID_CURSOR`) when unreadable or stale.
- **Snapshot watermark.** The snapshot cursor is captured from the newest audit
  event (or a watermark when the ledger is empty) before the rows are read, so a
  write committed after the cursor replays through the normal feed.
- **Tenancy.** Both routes depend on `require_workspace`, every event query is
  filtered by the resolved workspace, and a foreign workspace path returns `404`.

`backend/app/api/router.py` registers the router. The module docstring points to
the frontend coverage matrix and this report, so the two scopes stay linked.

### 2.2 Backend tests

`backend/tests/test_sync_integration.py` (5 database tests, fresh random
workspaces per run):

- create → checkpoint → update → delete with cursor round-trip and idempotent
  replay;
- snapshot live rows, the exact 20-path key set, and continuation after a
  post-snapshot write;
- invalid cursor → `INVALID_CURSOR`, requiring a snapshot resync;
- workspace isolation: each workspace sees only its own changes, and a foreign
  snapshot path returns `404`;
- the sync scope is exactly the writable matrix (`20` specs, no `trash`, unique
  audit type per spec).

---

## 3. Frontend changes

### 3.1 Coverage matrix (A-7/A-8)

`src/services/cutover/coverage.ts` exports:

- `COLLECTION_COVERAGE` — one entry per local stream with a disposition
  (`writable` / `read-only` / `local-only`), storage shape, and reason.
- `coverageSummary()` — counts plus the collection lists; `authority` is always
  `"partial"`.
- `coverageFor(collection)` and `assertCoverageComplete(keys)`.
- `SYNCED_COLLECTIONS` / `SYNCED_PATHS` — the 20 writable streams.

The local-only reasons are explicit for collaboration (shares, links,
invitations, reviews, comments, members), versions, citations, integrations,
API keys, webhooks, and every data job (import/export/backup/sync/delivery),
plus the `analytics` projection and the `version`/`user`/`workspace`/
`preferences` documents. `cutoverStatus()` now reports:

```ts
{ mode, config, authority: "partial", coverage: { writable: 20, readOnly: 1, localOnly: 23, total: 44, ... } }
```

### 3.2 Cursor sync engine (A-9)

`src/services/cutover/sync.ts` adds:

- `createCutoverSyncClient({ workspaceId, source, read, write, idMapStore, checkpointStore })`
  with `checkpoint()`, `pull()`, and `resync()`.
- `applySyncChanges()` / `applySyncSnapshot()` as pure copy-on-write helpers.
- `createLocalStorageSyncCheckpointStore()` storing
  `researchos.cutover.sync.v1:<workspaceId>` with a version, workspace id,
  cursor, and timestamp. A cursor written by another workspace is ignored.
- `CutoverSyncCursorError` when the server rejects a checkpoint; only an explicit
  `resync()` is safe after that.
- A page budget (`maxPages`, default 1000) so a broken feed cannot loop forever.

`pull()` reads the checkpoint, applies pages in order, writes the mirror, saves
the id map, and only then advances the checkpoint. `resync()` replaces every row
mapped to a server id absent from the snapshot while retaining unmapped local
drafts. Reads remain local; sync runs only when explicitly called, so a UI read
performs no hidden network I/O.

The real client (`client.ts`) and the test fake (`testing.ts`) implement
`sync()` / `syncSnapshot()`; response parsing validates the change shape, the
record presence on upserts, the cursor, and `hasMore`/snapshot collections.

### 3.3 Workspace context and registry (A-10)

`src/services/cutover/context.ts` exports
`createCutoverWorkspaceContext()` and `createCutoverWorkspaceRegistry()`:

- A context owns `config`, `client`, `transport`, `sync`, `idMapStore`,
  `journalStore`, and `checkpointStore`, all derived from one workspace id.
- `idMap`, journal, and checkpoint keys are workspace-scoped, so switching the
  active workspace cannot read another workspace's identities or recovery state.
- The registry creates at most one context per allowed workspace, rejects an
  unknown workspace, and rejects a factory that returns a different workspace id.
- `index.ts` now resolves the default transport through a context and exports the
  new coverage, sync, and context APIs.

### 3.4 Frontend tests

- `coverage.test.ts` (4): every key classified once; `20 / 1 / 23 / 44` summary;
  local-only collections excluded from writable specs; missing/unknown/duplicate
  keys fail.
- `sync.test.ts` (6): two independent sessions converge from one feed; multi-page
  updates and deletes advance the checkpoint; a rejected checkpoint preserves the
  old position and requires resync; resync removes deleted mapped rows but keeps
  local drafts; the embedded `notebookEntries` stream hydrates in parent order;
  an unmapped local row survives a snapshot replacement.
- `context.test.ts` (5): per-workspace client and store keys; mutations write only
  to the active workspace without id-map leakage; registry switching restores the
  correct checkpoint; a mismatched factory is rejected; empty ids and URLs are
  rejected.

`src/services/transport/index.test.ts` received a 20-second timeout on its first
cold dynamic import only. Under the fully parallel suite on the OneDrive-backed
workspace that import can exceed Vitest's 5-second default; the assertion itself
is unchanged.

---

## 4. Verification results

All commands were run from the stated directory.

| Check | Command | Result |
| --- | --- | --- |
| Backend full suite | `$env:RESEARCHOS_TEST_DATABASE_URL="postgresql+psycopg://researchos:researchos@localhost:55432/researchos"; .\.venv\Scripts\python.exe -m pytest -q` | **543 passed, 2 skipped** |
| Backend sync suite | `$env:RESEARCHOS_TEST_DATABASE_URL="postgresql+psycopg://researchos:researchos@localhost:55432/researchos"; .\.venv\Scripts\python.exe -m pytest tests/test_sync_integration.py -q` | **5 passed** |
| Migration suite | `$env:RESEARCHOS_MIGRATION_TEST_DATABASE_URL="postgresql+psycopg://researchos:researchos@localhost:55432/researchos_wp3_migration"; .\.venv\Scripts\python.exe -m pytest tests/test_migration_wp3.py -q` | **2 passed** |
| Ruff | `.\.venv\Scripts\python.exe -m ruff check .` | **All checks passed** |
| Mypy | `.\.venv\Scripts\python.exe -m mypy app` | **No issues in 84 source files** |
| Alembic drift | `.\.venv\Scripts\python.exe -m alembic check` | **No new upgrade operations detected** |
| Frontend suite | `npx vitest run` | **341 passed, 2 skipped** (39 passed files, 2 skipped) |
| Frontend typecheck | `npx tsc -b --noEmit` | **Clean** |
| ESLint | `npx eslint . --max-warnings=0` | **Clean** |
| Production build | `npm run build` | **Built successfully** (pre-existing chunk-size/circular-chunk warnings only) |

The two full-suite skips are the migration tests, which skip unless
`RESEARCHOS_MIGRATION_TEST_DATABASE_URL` is set. They passed when the disposable
URL was provided.

---

## 5. Data and environment preservation

- No schema change and no new Alembic revision. `alembic check` reports no new
  upgrade operations.
- The live `researchos` database was used only by the existing integration suite.
  No reset, schema drop, or user-data deletion was performed.
- `researchos.demo.db.v1` was not edited or migrated; schema v8 is unchanged.
- The migration suite ran against the disposable `researchos_wp3_migration`
  database.
- Quarantined graph edges and citations were not dropped; no automatic merge was
  performed.
- No production authentication, object storage, or irreversible cutover was
  added.

---

## 6. Remaining limitations

1. **Partial authority is intentional.** Only 20 writable streams persist
   server-side; the read-only Trash mirror is derived, and 23 collections plus
   four documents and `analytics` remain local-only. The report and status API
   say `partial`, never full authority.
2. **Sync is explicit, not continuous.** There is no background poller, push
   channel, or automatic pull on read. A caller must invoke `pull()` or
   `resync()`.
3. **Single local mirror.** The demo app still has one local database, so
   `maybeCreateCutoverContext()` reads and writes that mirror regardless of the
   workspace id. The context API accepts per-workspace read/write callbacks and
   the tests prove isolation, but multi-workspace local storage is not
   implemented.
4. **Snapshot watermark race.** The snapshot cursor is captured before the row
   read. A concurrent write that commits between the watermark and the row read
   can require one more `resync()`; the normal `pull()` path remains idempotent.
   This is acceptable for the rehearsal and is not an irreversible cutover.
5. **Audit feed granularity.** The feed reflects covered audit verbs
   (`create`/`update`/`delete`). An operation that intentionally emits no audit
   event (for example a derived owner-share row) is also absent from the feed.
6. **Conflict policy.** A server row always wins during sync upserts. There is no
   field-level merge or conflict dialog; a local unsynced draft is retained only
   when it has no server mapping.
7. **No production identity provider.** The routes rely on the existing
   development principal; A-11/A-12 remain later work.
8. **No browser E2E for sync.** WP-5 is covered by backend integration and
   frontend unit/integration tests, not a two-browser Playwright scenario.
9. **WP-6 not started.** No later work package was begun.

---

## 7. Acceptance mapping

| Criterion | Result |
| --- | --- |
| Every collection classified | Done: `COLLECTION_COVERAGE` covers every `ResearchDatabase` key plus the embedded stream; a drift test fails on an unclassified key. |
| Local-only collections explicitly deferred | Done: 23 collections, `analytics`, and four documents each carry a reason. |
| No "full authority" claim | Done: `cutoverStatus().authority` is `"partial"` and the coverage summary is returned with it. |
| Cursor defined | Done: opaque base64url `(version, occurred_at, event id)`; ordered and round-tripped. |
| Checkpoint defined | Done: workspace-scoped localStorage cursor saved only after the mirror write succeeds. |
| Resync defined | Done: snapshot endpoint plus `resync()`, with `INVALID_CURSOR` forcing an explicit snapshot. |
| Two sessions tested | Done: frontend two-session convergence and backend workspace-isolated feed tests. |
| Workspace-scoped transport context | Done: context binds client, id map, journal, checkpoint, and sync per workspace. |
| Workspace switch without cache leakage | Done: registry switching test and per-workspace store-key assertions. |
| No schema/migration rewrite | Done: no revision added; `alembic check` clean. |
| No local DB reset or user-data deletion | Done: live database untouched by WP-5; migration suite used a disposable database. |
| Stop before WP-6 | Done: WP-5 stops here pending explicit approval. |

---

## 8. WP-6 gate

WP-5 is complete. WP-6 has not been started, no WP-6 files were created, and no
later package should begin without explicit approval.
