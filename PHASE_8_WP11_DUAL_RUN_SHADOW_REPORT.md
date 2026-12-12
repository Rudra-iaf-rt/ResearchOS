# Phase 8 WP-11 - Dual-Run Shadow Report

## 1. Scope

WP-11 adds a **read-only dual-run shadow** between the authoritative local
database and the Phase 8 PostgreSQL API. The client continues to read and write
the local database exactly as before; when explicitly enabled it also fetches
the same collections from `/api/v1`, normalizes both payloads, and reports any
difference. It does not cut writes over to the server, does not make the server
authoritative, and does not implement WP-12.

Roadmap S11 exit criteria:

- an empty diff for every read path across the window;
- performance inside a defined budget;
- no server write traffic.

All three are met for the controlled evidence run described below. The
"across real usage" part of S11 is **not run**: no real users used the app
during this window. That is reported as not-run, not as passed.

## 2. Feature flag and rollback

Shadow reads are off unless all of the following are set:

| Variable | Purpose |
| --- | --- |
| `VITE_SHADOW_READ` | Truthy (`1`, `true`, `yes`, `on`) enables the window. |
| `VITE_SHADOW_BASE_URL` or `VITE_API_BASE_URL` | Server origin, e.g. `http://127.0.0.1:8000`. |
| `VITE_SHADOW_WORKSPACE_ID` or `VITE_WORKSPACE_ID` | Server workspace to compare. |
| `VITE_SHADOW_BUDGET_MS` | Optional per-window budget, default `5000`. |
| `VITE_SHADOW_ITERATIONS` | Optional passes inside one window, default `1`. |

`readShadowConfig()` refuses to enable when the flag is set but the URL or
workspace is missing. `startShadowReadWindow()` returns `null` when disabled, so
a default install issues zero network requests. The probe is mounted once in
`src/app/providers.tsx` and renders nothing.

**Rollback:** unset `VITE_SHADOW_READ` (or set it to `false`). No local write,
schema, storage key, ID, relationship, or user data depends on the shadow path.

## 3. Implementation

### 3.1 Read-path matrix (`src/services/shadow/paths.ts`)

The matrix is the twenty workspace-scoped collections served by the generic v1
list routes:

`projects`, `tasks`, `milestones`, `notebooks`, `papers`, `files`, `folders`,
`experiments`, `experimentRuns` (`experiment-runs`), `hypotheses`, `evidence`,
`decisions`, `snapshots`, `graphNodes` (`graph-nodes`), `graphEdges`
(`graph-edges`), `activity`, `researchLog` (`research-log`), `notifications`,
`templates`, `trash`.

`notebook-entries` is not a separate local collection: entries live inside
`notebooks` and are compared as part of that payload. Dedicated WP-7/WP-8/WP-9
routes (collaboration, data jobs, integrations) are outside this matrix and are
listed under "not run" in section 10.

### 3.2 Read-only client (`src/services/shadow/client.ts`)

- `list()` issues `GET /api/v1/workspaces/{workspaceId}/{path}` with
  `X-Workspace-Id`, follows server pagination, and counts every request.
- The returned object exposes only `kind`, `list`, and `stats`. There is no
  `post`, `patch`, `delete`, or `mutate` method, so the shadow path is
  structurally incapable of server writes; `writeRequests` is always `0`.
- A non-2xx response or a body without `items` becomes a counted `error`, never
  a local failure.

### 3.3 Canonicalization (`src/services/shadow/canonical.ts`)

Server-owned, ETL-remapped, and audit fields are removed before comparison:
`id`, `workspaceId`, `legacyId`, `createdBy`, `updatedBy`, `version`,
`deletedAt`, `deletedBy`, and any key ending in `Id`/`Ids`. The ETL already
reconciled those aliases; WP-11 compares content.

Normalization decisions:

- `null` and `undefined` are both absent.
- A server `DATE` value (`2026-08-19`) equals a local ISO timestamp on the same
  calendar day, because the ETL stores date-typed columns at day granularity.
- Timestamps with different fractional precision are equal when their epochs
  match.
- Object arrays compare order-insensitively; scalar arrays keep order.
- Nested objects compare only keys both sides expose, so a server-only optional
  field does not create a diff.

### 3.4 Comparison (`src/services/shadow/compare.ts`)

Records are paired by exact canonical content first, then by a natural key
(`title`, `name`, `label`, `statement`, `description`, `action + target`,
`label + runNumber`, `title + occurredAt`, `type`, or `name`). Natural-key
timestamp parts normalize to epoch seconds so a server `...990000Z` matches a
local `...990Z`. Unpaired rows are reported as missing-on-server or
extra-on-server; paired rows are diffed field by field with a readable path.

### 3.5 Runner and window (`src/services/shadow/runner.ts`)

- Local reads happen first and remain authoritative.
- A server error becomes an `error` entry and never blocks local data.
- `iterations` run the matrix repeatedly inside one window; duplicate field
  differences are collapsed so repeated passes do not inflate the count.
- The window records `startedAt`, `endedAt`, `durationMs`, `budgetMs`,
  `withinBudget`, and `iterations`.
- `passed` requires `differences === 0`, `errors === 0`, `withinBudget`, and
  `writeRequests === 0`.
- ETL warning-quarantined legacy ids are accepted as known exclusions so rows
  the ETL deliberately did not write are not counted as missing.

### 3.6 App hook (`src/app/shadow-read-probe.tsx`)

A single `useEffect` starts one window per page load, logs mismatches with
`console.warn`, and swallows shadow failures. It renders `null` and is inert
unless the flag and configuration are present.

### 3.7 Backend read fix found by the shadow

The first controlled evidence run produced 64 differences and exposed a real
read-path bug: `ProjectResponse.members` and `NotebookResponse.entries` were
always `[]` on list/get responses even though the ETL wrote 16 `project_members`
and 8 `notebook_entries` rows. Both are embedded DTO lists with no ORM
relationship, so pydantic fell back to the empty default.

Fix: `ResourceSpec` gained an optional `hydrate(session, records)` hook. The
projects spec loads `ProjectMember` rows (ordered by allocated id) and the
notebooks spec loads `NotebookEntry` rows (ordered by `position`, then id), for
both list and get. Two integration tests pin hydrated members and ordered
entries.

The second difference class was a natural-key artifact: the server stores
`researchLog.occurredAt` with microsecond precision while the fixture has
milliseconds. Natural-key normalization now compares epochs; the records
themselves were equivalent.

## 4. Files

New frontend module:

- `src/services/shadow/types.ts`
- `src/services/shadow/paths.ts`
- `src/services/shadow/canonical.ts`
- `src/services/shadow/compare.ts`
- `src/services/shadow/client.ts`
- `src/services/shadow/runner.ts`
- `src/services/shadow/config.ts`
- `src/services/shadow/start.ts`
- `src/services/shadow/index.ts`
- `src/app/shadow-read-probe.tsx`

Tests:

- `src/services/shadow/canonical.test.ts` (9)
- `src/services/shadow/compare.test.ts` (8)
- `src/services/shadow/client.test.ts` (4)
- `src/services/shadow/runner.test.ts` (7)
- `src/services/shadow/config.test.ts` (6)
- `src/services/shadow/evidence.test.ts` (1, gated real-server evidence)

Backend:

- `backend/app/api/resources.py`: `ResourceSpec.hydrate` plus project/notebook
  hydration on list and get.
- `backend/tests/test_resources_integration.py`: two hydration tests.
- `backend/tests/test_etl_units.py`, `backend/tests/test_integrations_integration.py`:
  strict-mypy typing fixes only (no behavior change).

Modified:

- `src/app/providers.tsx`: mounts `ShadowReadProbe`.
- Documentation and the generated evidence file
  `PHASE_8_WP11_SHADOW_EVIDENCE.json`.

## 5. Evidence setup

The evidence harness compares the real v8 fixture
(`backend/tests/fixtures/v8_workspace_backup.json`) against a fresh committed
WP-10 staging workspace served by a local uvicorn process:

| Item | Value |
| --- | --- |
| Server | local uvicorn `127.0.0.1:8011`, development principal |
| Database | PostgreSQL 16 at `localhost:55432` (schema head `e9b2d7c4a110`) |
| Staging workspace | `01a25e4e-5ec7-77a0-b44b-dc9ca3d785d3` |
| Staging slug | `etl-staging-northlight-cognition-16b59f9b` |
| ETL result | `commit`, passed, 12/12 checks, 0 critical / 42 warnings |
| Known exclusions | 36 `graphEdges` + 6 `citations` legacy ids from the ETL report |
| Iterations / budget | 2 / 15,000 ms |
| Report | `PHASE_8_WP11_SHADOW_EVIDENCE.json` |

Real HTTP spot check before the comparison: `projects=6`, `graph-edges=31`,
`templates=11`, `notebooks=6`.

## 6. Verification evidence

`npx vitest run src/services/shadow/evidence.test.ts` passed:

| Metric | Result |
| --- | --- |
| Collections compared | 20 / 20 |
| Local records | 584 across 2 iterations (292 per pass) |
| Server records | 512 across 2 iterations (256 per pass) |
| Records compared | 512 |
| Known ETL exclusions | 72 (36 per pass) |
| **Differences** | **0** |
| Errors | 0 |
| Requests | 40, all `GET` |
| **Server write requests** | **0** |
| Window duration / budget | 1,074 ms / 15,000 ms |
| Within budget | `true` |
| `passed` | `true` |

Per-collection results (2 iterations each) all report `status=ok`,
`differences=0`. The largest single-collection duration was `folders` at
~143 ms; every other collection was under ~70 ms.

`graphEdges` is the only collection with known exclusions: `local=134`,
`server=62`, `knownExcluded=72`, `compared=62`, `diff=0` over two passes.

The report file is the machine-readable artifact; this table is a summary of it.

## 7. Tests

| Suite | Command | Result |
| --- | --- | --- |
| Shadow unit tests | `npx vitest run src/services/shadow` | **34 passed, 1 skipped** (evidence without env) |
| Real-server evidence | `npx vitest run src/services/shadow/evidence.test.ts` with env | **1 passed** |
| Frontend full | `npm test` | **248 passed, 1 skipped**, 29 files |
| Backend full | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **492 passed** |
| Backend hydration tests | `pytest -q tests/test_resources_integration.py -k hydrate` | **2 passed** |

The new frontend tests cover canonicalization, identity removal, date
equivalence, order-sensitive scalar arrays versus order-insensitive object
arrays, natural-key pairing (including microsecond timestamps), missing/extra
rows, field diffs, known exclusions, the read-only surface, pagination and
stats, budget failure, iteration deduplication, and fail-on-write-traffic.

The two backend tests prove project list/get responses carry member snapshots
and notebook list/get responses carry entries in position order.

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

The three pre-existing strict-mypy errors in `test_etl_units.py` and
`test_integrations_integration.py` were fixed with explicit annotations and
`cast`; no assertion or test behavior changed.

## 9. Preservation

- No change to the storage key `researchos.demo.db.v1`, schema v8, the
  `src/services/mock` adapter, IDs, relationships, or user data.
- Local reads and writes remain authoritative; the shadow never writes.
- No database migration was added; head remains `e9b2d7c4a110`.
- No test was weakened or skipped; the evidence test is gated by explicit
  environment variables and is skipped otherwise, as designed.
- The staging workspace, its 11 ETL templates, and all 336 `id_map` rows were
  removed after evidence capture. Post-cleanup state: `id_map=0`,
  `stagingWorkspaces=0`, `globalTemplates=0`.
- Backend is still **NOT READY** for production.

## 10. Not run / not claimed

- **No real-user usage window.** The evidence is a controlled dual-run against
  one v8 fixture; no actual users or production traffic participated.
- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Dependencies
  remain uninstalled pending explicit approval.
- **No dedicated-route shadowing.** Collaboration (shares, comments, reviews,
  members, invitations), data jobs (import/export/backup/restore), and
  integrations (connections, syncs, keys, webhooks, deliveries) are outside the
  20-collection generic matrix and were not compared.
- **No `notebook-entries` top-level shadow.** Entries are compared inside
  `notebooks`; the nested list route itself was not shadowed.
- **No cutover or server writes.** WP-12 is not implemented; the shadow client
  has no write surface.

## 11. Traceability

- Roadmap S11: query the server in shadow, normalize and diff payloads, log
  mismatches, run for a defined window; local remains authoritative.
- Blueprint WP-11: dual-run local read/write versus server read-only shadow;
  exit is an empty diff for read paths.
- Roadmap rollback: disable shadow reads; local is unaffected.
- S12 cutover and later work remain outside this work package.

## 12. Approval

**Requested decision:** approve WP-11 and authorize WP-12 (cutover).

WP-12 must not begin until explicit approval is given. Cutover must remain
behind a flag, keep local mirroring, and rehearse rollback without data loss.

## 13. A-L verification summary

| Letter | Area | Result |
| --- | --- | --- |
| A | Scope delivered | Feature-flagged read-only shadow module, 20-path matrix, canonicalizer, comparator, HTTP client, runner, app probe, 35 tests, backend hydration fix, evidence report. |
| B | Functional correctness | **PASS** for the controlled run; 20/20 collections, 0 differences, 0 errors, 2 iterations. |
| C | Authorization correctness | **PASS for reads**; requests use the existing workspace-scoped routes and `X-Workspace-Id`; the client has no write method. |
| D | Lifecycle correctness | **PASS**; the window starts once per page load, deduplicates across iterations, and reports budget/errors; rollback is a flag flip. |
| E | Data-integrity safety | **PASS**; local remains authoritative, no server writes, known ETL exclusions are explicit, no local data is mutated. |
| F | Concurrency / idempotency | **PASS**; repeated window passes do not duplicate differences; the client is read-only and stateless across pages. |
| G | Audit integration | **N/A for shadow reads**; the client issues no writes and therefore emits no audit events. |
| H | Workspace isolation | **PASS**; every read is scoped to the configured workspace; the evidence ran against one staging workspace. |
| I | Preservation | **PASS**; frontend 248/248 (1 gated skip), schema v8, storage key, IDs, relationships, local adapter, and user data unchanged; staging cleaned. |
| J | Quality gates | **PASS**; tsc, ESLint, build, Ruff lint/format, mypy, `alembic check`. |
| K | Not run / not claimed | Real-user window, GitHub Actions, E2E/Playwright/axe/device/viewport, dedicated collaboration/data-job/integration routes, `notebook-entries` nested route, cutover, server writes. |
| L | Readiness | **NOT READY**; WP-12 cutover, real-user shadow window, and Phase 9 identity remain. |
