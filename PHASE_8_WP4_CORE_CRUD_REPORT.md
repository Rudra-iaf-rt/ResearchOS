# Phase 8 WP-4 - Core CRUD and List Contract Report

Date: **December 8, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-5 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-4 delivers the first workspace-owned domain routes and the shared list contract:

- Generic CRUD (list, create, get, patch, delete) for 21 collections.
- Allow-listed `ListQuery`: page, pageSize, sortBy, sortOrder, search, and filters.
- Typed camelCase DTOs matching `src/types/index.ts`.
- Workspace scoping, same-workspace reference validation, and 404 for foreign workspaces/records.
- Server-owned audit fields and version increments.
- Soft delete into `TrashItem` with a serialized snapshot and 30-day expiry.
- `ETag: "<version>"` on single resources and `Location` on create.
- Idempotent development identity bootstrap for real writes.
- Contract tests mirroring the existing service tests.

Out of scope: concurrency/idempotency middleware (WP-5), audit/outbox and retention jobs (WP-6), collaboration (WP-7), data jobs (WP-8), integrations (WP-9), ETL/shadow/cutover (WP-10).

---

## 2. Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/workspaces/{workspaceId}/{collection}` | Paginated list. |
| `POST` | `/api/v1/workspaces/{workspaceId}/{collection}` | Create. |
| `GET` | `/api/v1/workspaces/{workspaceId}/{collection}/{id}` | Read one. |
| `PATCH` | `/api/v1/workspaces/{workspaceId}/{collection}/{id}` | Partial update. |
| `DELETE` | `/api/v1/workspaces/{workspaceId}/{collection}/{id}` | Soft delete + Trash. |

Collections: `projects`, `tasks`, `milestones`, `notebooks`, `notebook-entries`, `papers`, `files`, `folders`, `experiments`, `experiment-runs`, `hypotheses`, `evidence`, `decisions`, `snapshots`, `graph-nodes`, `graph-edges`, `activity`, `research-log`, `notifications`, `templates`, `trash`.

`trash` is list/get only. `templates` also returns global system templates; system rows are read-only (PATCH/DELETE return 404).

---

## 3. List contract

| Parameter | Rules |
| --- | --- |
| `page` | 1-based positive integer, default 1. |
| `pageSize` | Positive integer, default 25, maximum 200. |
| `sortBy` | Per-collection allow-list. |
| `sortOrder` | `asc` or `desc`; per-collection default. |
| `search` | Case-insensitive substring on allow-listed columns. |
| `filters` | JSON object, or `filter.<field>` / `filter[<field>]`. |
| Filter values | Scalars compare for equality; operator objects accept `eq`, `neq`, `in`, `contains`. |

- Unknown sort/filter fields, unsupported operators, search on a non-searchable collection, malformed JSON, and `pageSize > 200` return 422 `VALIDATION_ERROR`.
- Sorting is stable with `id` as the tie-breaker.
- Response: `items`, `page`, `pageSize`, `totalItems`, `totalPages`, `hasNextPage`, `hasPreviousPage`.

---

## 4. Write behaviour

- `workspaceId`, audit fields, `version`, and soft-delete fields are rejected by `StrictRequestModel`; unknown fields are rejected too.
- Referenced project/notebook/experiment/hypothesis/graph records must exist in the same workspace; otherwise 422 with `INVALID_REFERENCE`.
- Created rows receive `createdBy`/`updatedBy`, version 1, timestamps, and person snapshots for owner/author/actor/assignee.
- `PATCH` applies only supplied fields, increments `version`, and updates `updatedBy`.
- `DELETE` soft-deletes, increments `version`, and creates a `TrashItem` with `artifactType` (`project`, `task`, `notebook`, `paper`, `file`, `experiment`, `decision`, `hypothesis`), serialized `artifact`, and `expiresAt` 30 days out.
- No migration was added; the schema remains at `8f1c2b7a4d90`.

---

## 5. Development identity bootstrap

`backend/app/db/bootstrap.py` creates the configured development user, workspace(s), and membership with `ON CONFLICT DO NOTHING` when:

- `RESEARCHOS_DEV_PRINCIPAL_ENABLED=true`, and
- `RESEARCHOS_DEV_IDENTITY_AUTOPROVISION=true`.

The bootstrap is best-effort: a database error logs a warning and does not stop startup; readiness reports the real problem. Unit tests set autoprovision to `false` and never require PostgreSQL.

---

## 6. Files

| Area | Path |
| --- | --- |
| List contract | `backend/app/api/list_query.py` |
| Generic router and specs | `backend/app/api/resources.py` |
| DTOs | `backend/app/schemas/resources.py` |
| Bootstrap | `backend/app/db/bootstrap.py` |
| Wiring | `backend/app/main.py`, `backend/app/api/router.py`, `backend/app/core/config.py` |
| Tests | `backend/tests/test_list_query.py`, `test_resource_schemas.py`, `test_resources_integration.py`, `backend/tests/conftest.py` |
| Docs/config | `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, `IMPLEMENTATION_STATUS.md`, `DEVELOPMENT_LOG.md`, `backend/README.md`, `backend/.env.example` |

---

## 7. Tests

| Gate | Result |
| --- | --- |
| Backend unit | **122 passed / 55 skipped** without a test database |
| Backend full | **177 passed** against PostgreSQL 16 |
| Backend integration | **56 passed** |
| List contract | Defaults, bounds, sort allow-list, sort order, JSON and individual filters, operators, search rules, pagination metadata |
| DTO contract | camelCase aliases, `read`/`system` renames, trash shape, server-owned/unknown rejection, date order, self-loops |
| CRUD lifecycle | Create/read/update/delete, ETag/version progression, trash snapshot |
| Tenancy | Foreign workspace 404, missing record 404, cross-workspace isolation |
| All collections | Minimal create payloads for every writable collection plus trash list |
| Templates | Global/system reads, system read-only |
| Ruff lint/format | Pass, 64 files |
| mypy strict | Pass, 64 files |
| `alembic check` | No drift; head `8f1c2b7a4d90` |
| Frontend tests | **214 passed / 214** |
| Frontend lint/build | Pass; chunk-size warning only |

### Live smoke test

| Scenario | Result |
| --- | --- |
| `POST /projects` | 201, `ETag: "1"`, camelCase body, audit fields |
| `GET /projects?search=...&sortBy=title&filter[status]=active` | 200, correct pagination |
| `GET /projects/{id}` | 200, `ETag: "1"` |
| `PATCH /projects/{id}` | 200, `ETag: "2"`, version 2 |
| `DELETE /projects/{id}` then `GET` | 200 then 404 |
| `GET /trash?filter[artifactType]=projects` | 200, serialized artifact and `deletedBy` |
| Unknown `sortBy` | 422 `VALIDATION_ERROR` problem document |

---

## 8. Limitations

- No real identity provider; production protected requests remain rejected until Phase 9.
- No `If-Match` enforcement or idempotency replay (WP-5).
- No audit/outbox, retention/purge jobs, collaboration, data jobs, integrations, ETL, dual-run, shadow mode, or cutover.
- No frontend HTTP adapter; the local adapter remains authoritative.
- The compose database user is a superuser; production must use a non-superuser role.
- E2E, Playwright, axe, device, and viewport tests remain uninstalled and unclaimed.
- GitHub Actions has not executed.

---

## 9. Preservation

- Frontend source and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the v1 -> ... -> v8 migration history unchanged.
- IDs, relationships, local adapter, and user data unchanged.
- Schema version unchanged at `8f1c2b7a4d90`; no migration was added.
- No test was weakened or skipped, and no dependency gate was removed.

---

## 10. Traceability

| WP-4 requirement | Evidence |
| --- | --- |
| Projects/Knowledge/Reasoning CRUD | Generic router over 21 `RESOURCE_SPECS`; minimal-payload integration test |
| Allow-listed `ListQuery` | `list_query.py`; unit tests for every allow-list and operator |
| Typed shared DTOs | `schemas/resources.py`; alias/DTO tests |
| Contract tests mirror service tests | Sort/filter/search/pagination and CRUD tests |
| Graph, Activity, Templates, Trash (S4) | Collections present; system-template read-only test; trash lifecycle test |
| Workspace scoping | `require_workspace`, query filters, cross-workspace isolation test |
| Audit/version/ETag | Server-owned audit test, version/ETag assertion |
| Soft delete + Trash | Delete lifecycle and trash listing test |

---

## 11. Approval

WP-4 is complete. Work stops here.

**Requested decision:** approve WP-4 and authorize WP-5 (concurrency and idempotency middleware). WP-5 must not begin without explicit approval.
