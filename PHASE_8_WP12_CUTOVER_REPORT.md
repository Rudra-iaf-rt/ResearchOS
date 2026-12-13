# Phase 8 WP-12 - Cutover Report

## 1. Scope

WP-12 makes the server authoritative for writes **behind a feature flag**, while
keeping the local database as the durable read mirror. It implements roadmap S12
and blueprint WP-12 only. It does **not** implement S13 decommission: local mode
remains a first-class fallback.

Roadmap S12 exit criteria:

- a single-client write rehearsal lasting approximately one second;
- rollback rehearsed successfully;
- an on-call runbook published.

Status of each:

- **Single-client write rehearsal lasting approximately one second:** passed at the transport level with
  **0 conflicts and 0 errors** over 11 writes. A real-user window has **not** run
  and is reported as not-run, not passed.
- **Rollback rehearsed:** passed. Rollback issued no server request and the local
  mirror retained every cut-over write plus a local-only post-rollback write.
- **Runbook published:** `PHASE_8_WP12_CUTOVER_RUNBOOK.md`.

## 2. Feature flag and rollback

Cutover is off by default and turns on only when the flag is truthy **and** a
base URL and workspace are present.

| Variable | Purpose |
| --- | --- |
| `VITE_SERVER_AUTHORITATIVE` (alias `VITE_CUTOVER_WRITE`) | Truthy (`1`, `true`, `yes`, `on`) enables write-through. |
| `VITE_CUTOVER_BASE_URL` or `VITE_API_BASE_URL` | API origin (trailing slashes trimmed). |
| `VITE_CUTOVER_WORKSPACE_ID` or `VITE_WORKSPACE_ID` | Target server workspace UUID. |

`readCutoverConfig()` returns `enabled: false` with a reason when any piece is
missing, so a half-configured deploy can never write to an unintended server.
`maybeCreateCutoverTransport()` returns `null` when disabled, and
`src/services/transport/index.ts` then keeps the unchanged local adapter. The
cutover module is imported lazily, only when fully configured, so a default
install keeps the pre-cutover import graph.

**Rollback:** unset `VITE_SERVER_AUTHORITATIVE` / `VITE_CUTOVER_WRITE` (or set it
to `false`) and redeploy. No migration, schema change, storage-key change, ID
change, or data repair is required. The local mirror already holds every accepted
write.

## 3. Implementation

### 3.1 Module (`src/services/cutover/`)

- `types.ts` — config, specs, changes, id map, stats, run report types.
- `config.ts` — environment resolution with safe defaults.
- `scope.ts` — 21-collection matrix (20 writable + read-only `trash`), field
  lists, date fields, FK references, execution order, synthetic
  `notebookEntries`, and the `LOCAL_ONLY_COLLECTIONS` list.
- `diff.ts` — stable serialization of a cloned database into ordered
  create/update/delete changes, soft-delete detection, restore detection, and
  changed-field extraction that ignores audit-only changes.
- `client.ts` — `GET`/`POST`/`PATCH`/`DELETE` against `/api/v1`, following
  pagination, sending `X-Workspace-Id`, `Idempotency-Key` on create and
  `If-Match` on update/delete, with typed `CutoverHttpError` and stats
  (requests, writes, creates, updates, deletes, conflicts, errors).
- `idmap.ts` — natural-key reconciliation with canonical-content fallback,
  persisted `researchos.cutover.idmap.v1:<workspaceId>`, notebook-entry reverse
  mapping, and a memory store for tests.
- `transport.ts` — the write-through `WorkspaceTransport`: clone → diff →
  validate → server writes → commit local mirror; throws without touching the
  mirror on failure.
- `index.ts` — `maybeCreateCutoverTransport`, `selectTransport`, `cutoverStatus`,
  and re-exports.
- `testing.ts` — shared in-memory server double and database fixture (test-only;
  not imported by the app).

### 3.2 Write path

- **Create:** parent-first ordering per spec; `POST` with
  `Idempotency-Key: {ws}:{collection}:{localId}`; new server id/version stored in
  the id map.
- **Update:** `PATCH` with only changed spec fields and `If-Match: "<version>"`;
  version bumped from the response. Audit-only changes produce no request
  (`skipped`).
- **Delete:** local removal or non-empty `deletedAt` maps to `DELETE` with
  `If-Match`; the mapping is dropped and the local row keeps `deletedAt`.
- **Dates** truncate to `YYYY-MM-DD`; **foreign keys** remap local ids to server
  ids.
- **Missing identity** aborts before any write request (`CutoverMappingError`).
- **Restore** of a soft-deleted row is rejected (`CutoverUnsupportedError`); the
  server has no undelete.

### 3.3 Scope

Writable: `projects`, `folders`, `milestones`, `tasks`, `notebooks`,
`notebookEntries`, `papers`, `files`, `experiments`, `experimentRuns`,
`hypotheses`, `evidence`, `decisions`, `snapshots`, `graphNodes`, `graphEdges`,
`activity`, `researchLog`, `notifications`, `templates`. Read-only: `trash`.

Local-only during cutover: collaboration (`shares`, `shareLinks`,
`shareInvitations`, `reviews`, `comments`, `members`, `memberInvitations`),
history (`versions`, `citations`), data jobs (`importJobs`, `exportJobs`,
`backupManifests`), and integrations (`integrations`, `apiKeys`, `webhooks`,
`webhookDeliveries`, `integrationSyncJobs`, `integrationExternalRecords`).

### 3.4 Transport seam

`src/services/transport/index.ts` keeps the local adapter as the default. When
the flag is fully configured it exposes a lazy facade that resolves
`maybeCreateCutoverTransport()` on first use. `readDb`/`mutateDb` boundaries
delegate through the selected transport, so every feature service follows the
flag in one place.

The WP-11 fix (lazy transport import in `src/services/shadow/start.ts`) is
preserved: a disabled shadow window stays cheap and does not pull the seed or
cutover graph at import time.

## 4. Files

New frontend module:

- `src/services/cutover/types.ts`
- `src/services/cutover/config.ts`
- `src/services/cutover/scope.ts`
- `src/services/cutover/diff.ts`
- `src/services/cutover/client.ts`
- `src/services/cutover/idmap.ts`
- `src/services/cutover/transport.ts`
- `src/services/cutover/index.ts`
- `src/services/cutover/testing.ts` (test-only fixture)

Tests:

- `src/services/cutover/config.test.ts` (5)
- `src/services/cutover/scope.test.ts` (5)
- `src/services/cutover/diff.test.ts` (7)
- `src/services/cutover/client.test.ts` (5)
- `src/services/cutover/idmap.test.ts` (4)
- `src/services/cutover/transport.test.ts` (9)
- `src/services/cutover/evidence.test.ts` (1, gated real-server rehearsal)

Modified:

- `src/services/transport/index.ts`: default local adapter plus lazy, flag-gated
  cutover selection.
- `src/services/shadow/start.ts`: transport import deferred to a live window
  (preserves the WP-11 no-cost disabled path).
- Documentation: this report, the runbook, and the status/log/migration/mapping
  docs.

## 5. Evidence setup

The Node rehearsal ran the browser transport implementation against a local v1 API
and a fresh committed WP-10 staging workspace.

| Item | Value |
| --- | --- |
| Server | local uvicorn `127.0.0.1:8011`, development principal |
| Database | PostgreSQL 16 at `localhost:55432` (head `e9b2d7c4a110`) |
| Staging workspace | `01a25e76-a0a7-76a2-8dfa-97f8e042f256` |
| Staging slug | `etl-staging-northlight-cognition-f830ff2b` |
| ETL result | `commit`, passed, 12/12 checks, 0 errors / 42 known warnings |
| Harness | `src/services/cutover/evidence.test.ts` (env-gated) |
| Env | `RESEARCHOS_CUTOVER_BASE_URL`, `RESEARCHOS_CUTOVER_WORKSPACE_ID`, optional report/mirror paths |
| Report | `wp12_cutover_report.json` |
| Mirror | `wp12_cutover_mirror.json` |

The rehearsal wrote only rows it created itself (a project, task, notebook, and
nested notebook entry), never ETL-imported rows.

## 6. Verification evidence

`npx vitest run src/services/cutover/evidence.test.ts` with env passed.

| Step | Result |
| --- | --- |
| create | `ok` — 4 rows created with remapped FKs and nested entry |
| update | `ok` — project + task + entry updated, versions bumped |
| soft-delete | `ok` — task gone from active list, present in `trash` |
| rollback | `ok` — server counts and request count unchanged; local-only write applied |
| mirror | `ok` — local mirror retained updates, soft delete, and rollback write |
| cleanup | `ok` — 3 active rows removed, 0 errors |

| Metric | Result |
| --- | --- |
| Requests / writes | 50 / 11 |
| Creates / updates / deletes | 4 / 3 / 4 |
| Conflicts | **0** |
| Errors | **0** |
| Skipped | 0 |
| Total client duration | 977 ms |
| Rollback request baseline | 41 (unchanged across rollback) |
| Local mirror writes | 4 |
| Cleanup removed / errors | 3 / 0 |
| `passed` | `true` |

Server access log for the window shows `201` on creates, `200` on updates and
soft delete, and no `409`, `428`, or `5xx` responses. Audit events for the
workspace rose in step with writes (22 total at the end of the controlled run
including the earlier fixed-assertion attempt).

The cleanup removed the active notebook entry, notebook, and project. The
soft-deleted task had already left the id map on delete, so it is not re-removed.

## 7. Tests

| Suite | Command | Result |
| --- | --- | --- |
| Cutover unit | `npx vitest run src/services/cutover` | **35 passed** (6 files) |
| Real-server rehearsal | `npx vitest run src/services/cutover/evidence.test.ts` with env | **1 passed** |
| Frontend full | `npm test` | **283 passed, 2 skipped**, 36 files (34 passed / 2 skipped) |
| Backend full | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **492 passed** |

The 35 unit tests cover: flag gating (all partial configurations, aliases,
falsey values); the 21-collection matrix, unique names/orders, synthetic
notebook entries, reference closure, and local-only list; stable serialization;
soft-delete vs restore detection; parent-first create ordering; audit-only change
suppression; create/update/delete planning; client POST/PATCH/DELETE headers,
`Idempotency-Key`, `If-Match`, pagination, 409 conflict counting, and status-0
network errors; natural-key pairing, notebook-entry reverse mapping, ambiguity
reporting, and system-template exclusion; and transport create/update/delete,
mirror atomicity on failure, missing-identity abort, restore rejection, date
truncation, FK remapping, and local reads.

The 2 skipped tests are the WP-11 and WP-12 env-gated real-server harnesses
without credentials. They are skipped by design, not disabled.

## 8. Quality gates

| Gate | Command | Result |
| --- | --- | --- |
| TypeScript | `npx tsc -b --noEmit` | Pass |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size/circular-chunk warnings only |
| Ruff lint | `ruff check .` | Pass |
| Ruff format | `ruff format --check .` | Pass, 113 files |
| Type checking | `mypy app tests` | Pass, 111 source files |
| Migration drift | `alembic check` | Pass; no new operations at `e9b2d7c4a110` |
| Backend tests | `pytest -q` | 492 passed |

No database migration was added for WP-12; the head remains `e9b2d7c4a110`.

## 9. Preservation

- No change to the storage key `researchos.demo.db.v1`, schema v8, IDs,
  relationships, the local adapter, or user data.
- Reads remain local and durable; the local mirror is written before a mutation
  returns, and a server failure leaves the mirror untouched.
- The default path is unchanged local behavior; cutover requires an explicit flag
  plus full configuration.
- Rollback is a flag flip and needs no data repair.
- No test was weakened or skipped; the rehearsal test is gated by environment and
  skipped otherwise, as designed.
- The staging workspace, its ETL templates, and all 336 `id_map` rows were removed
  after evidence capture. Post-cleanup: staging workspaces `0`, `id_map` `0`,
  global templates `0`.
- Backend remains **NOT READY** for production.

## 10. Not run / not claimed

- **No real-user cutover window.** Evidence is one controlled rehearsal against a
  single v8 staging workspace; no real users or production traffic participated.
- **No S13 decommission.** Local mode is intentionally retained behind the flag.
- **No server-authoritative reads.** Reads always come from the local mirror; the
  WP-11 shadow remains the read-parity check.
- **No GitHub Actions run.** The workflow has not executed on GitHub or locally.
- **No E2E, Playwright, axe, device, or viewport verification.** Dependencies
  remain uninstalled pending explicit approval.
- **No dedicated-route cutover.** Collaboration, history versions, data jobs, and
  integrations stay local-only and were not sent to the server.
- **No restore of soft-deleted rows.** Unsupported by design; no server undelete.
- **No long-duration stability measurement.** The window was a short controlled
  rehearsal, not a multi-day soak.

## 11. Traceability

- Roadmap S12: server authoritative behind a flag; keep local mirroring; monitor
  errors/409s/audit volume; configuration-based rollback requiring a controlled
  rebuild and redeployment. See the Phase 8.1 completion report for browser evidence.
- Blueprint WP-12: cutover behind a flag with rehearsed rollback. Gate: rollback
  restores local mode with no data loss.
- WP-12 depends on WP-11 dual-run shadow for read parity; both flags are
  independent and may run together.
- S13 decommission and later remain outside this work package.

## 12. Approval

**Requested decision:** approve WP-12 (cutover) and authorize the next step.

WP-13 / S13 decommission must not begin until explicit approval is given. A
real-user cutover window, a longer stability soak, and the E2E/axe gates remain
open items before production readiness.

## 13. A-L verification summary

| Letter | Area | Result |
| --- | --- | --- |
| A | Scope delivered | Feature-flagged write-through cutover module (9 files), lazy transport seam, 35 unit tests, 1 gated real-server rehearsal, runbook and report. |
| B | Functional correctness | **PASS** for the controlled rehearsal: create/update/soft-delete/mirror/cleanup all `ok`, 0 conflicts, 0 errors. Real-user window not run. |
| C | Authorization correctness | **PASS**; writes use the existing workspace-scoped routes with `X-Workspace-Id`, server-derived principals, and the same permission checks as the API. |
| D | Lifecycle correctness | **PASS**; parent-first creates, If-Match updates/deletes, id-map persistence, rollback flag flip, and unsupported-restore rejection. |
| E | Data-integrity safety | **PASS**; clone-then-commit ensures no partial local writes, missing identities abort before any request, no local data is lost on rollback. |
| F | Concurrency / idempotency | **PASS**; `Idempotency-Key` on create, `If-Match` version on update/delete, 409s counted and typed; 0 conflicts in rehearsal. |
| G | Audit integration | **PASS**; every accepted write flows through the WP-6 audit/outbox path; audit volume moved with writes; runbook documents the volume check. |
| H | Workspace isolation | **PASS**; every request is scoped to the configured workspace; rehearsal ran against one staging workspace. |
| I | Preservation | **PASS**; schema v8, storage key, IDs, relationships, local adapter, and user data unchanged; staging cleaned; frontend 283/283 (2 gated skips). |
| J | Quality gates | **PASS**; tsc, ESLint, build, Ruff lint/format, mypy, `alembic check`, backend 492. |
| K | Not run / not claimed | Real-user cutover, S13 decommission, server-authoritative reads, GitHub Actions, E2E/Playwright/axe/device/viewport, dedicated-route cutover, soft-delete restore, long soak. |
| L | Readiness | **NOT READY**; real-user cutover window, stability soak, identity (Phase 9), and E2E/axe gates remain. |
