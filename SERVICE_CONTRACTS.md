# ResearchOS - Service Contracts

Phase 7.2 deliverable | December 4, 2026
Scope: the frontend service boundary that a Phase 8 HTTP adapter must implement
Status: **contract and local adapter exist. No HTTP adapter, server, or network call was added.**

---

## 1. Layering

```
page / hook
  -> feature service   src/features/<feature>/api.ts
    -> transport       src/services/transport (WorkspaceTransport)
      -> local adapter src/services/mock/client.ts -> storage.ts -> localStorage
      -> (future)      HttpTransport -> /api/v1
```

Rules:

- Feature services import `@/services/transport`, never `@/services/mock/client`.
- Domain event helpers import `@/services/domain/events`; directory helpers import `@/services/domain/directory`.
- Only the transport adapter may touch the mock client. As of Phase 7.2 the sole non-test import of `@/services/mock/client` is `src/services/transport/index.ts`.
- Components never import persistence or seed modules.

Verified: `grep "services/mock/(client|directory|seed)" src --glob "!**/*.test.*"` returns only the transport adapter.

---

## 2. WorkspaceTransport

```ts
export interface WorkspaceTransport {
  readonly kind: "local" | "http";
  readonly apiVersion: "v1";
  read<T>(selector: (db: ResearchDatabase) => T): Promise<T>;
  mutate<T>(updater: (db: ResearchDatabase) => T): Promise<T>;
}
```

- `read` is side-effect free.
- `mutate` is atomic at the local adapter level: load, update, validate, write, read back.
- A future `HttpTransport` replaces both methods with request/response calls; feature signatures stay unchanged.
- `API_V1_PREFIX = "/api/v1"`.

Boundary aliases `readDb`/`mutateDb` are re-exported from the transport module so existing services keep their call shape without importing the mock client.

---

## 3. List query contract

`src/services/contracts/list-query.ts` defines the shape the HTTP list endpoints accept.

```ts
interface ListQuery {
  page?: number;            // 1-based, default 1
  pageSize?: number;        // default 25, max 200
  sortBy?: string;          // allow-listed only
  sortOrder?: "asc" | "desc";
  search?: string;          // case-insensitive, allow-listed fields
  filters?: Record<string, ListFilterValue>;
}

type ListFilterValue =
  | string | number | boolean | null
  | { eq?: ...; neq?: ...; in?: ...[]; contains?: string };

interface PaginatedResponse<T> {
  items: T[];
  page: number;
  pageSize: number;
  totalItems: number;
  totalPages: number;
  hasNextPage: boolean;
  hasPreviousPage: boolean;
}
```

Behaviour:

- Unknown `sortBy` or filter fields throw `ValidationError`; they never fall through to an arbitrary query.
- Unknown operators (`like`, `gt`, raw SQL, etc.) throw.
- `pageSize > MAX_PAGE_SIZE` throws.
- Search without declared searchable fields throws.
- Sorting is stable: ties break on `id`.
- Empty result sets report `totalPages: 0`.

Implemented list endpoints:

| Service | Method | Allow-listed sort | Allow-listed filters | Search fields |
| --- | --- | --- | --- | --- |
| `libraryApi` | `listPage(query)` | title, year, addedAt, citations, readStatus | readStatus, projectId, favorite, year | title, journal, doi, abstract, authors, tags |
| `projectsApi` | `listPage(query)` | title, status, progress, startDate, targetDate, updatedAt | status, accent | title, description, tags |

`list()` remains for callers that need the complete collection; pagination is added only where it is meaningful.

---

## 4. Validation

- Zod schemas live in `src/services/validation`.
- `parseInput(schema, value, label)` throws `ValidationError` with a field path and issue list.
- Schemas are strict about identity, enums, and persisted relationship fields; `.passthrough()` keeps extra display fields.
- All mutating feature services validate before writing.

---

## 5. Errors

`src/lib/errors.ts` defines `AppError` and `ErrorCode`:

`VALIDATION_ERROR`, `PERMISSION_DENIED`, `NOT_FOUND`, `CONFLICT`, `PERSISTENCE_ERROR`, `STORAGE_QUOTA_EXCEEDED`, `STORAGE_UNAVAILABLE`, `SERIALIZATION_ERROR`, `DATABASE_VALIDATION_ERROR`, `MIGRATION_ERROR`, `RESTORE_VALIDATION_ERROR`, `WORKSPACE_SCOPE_ERROR`, `INTEGRATION_ERROR`, `UNKNOWN_ERROR`.

Contract:

- `code` is stable and safe for programmatic branching.
- `message` is human-readable and safe to display.
- `details` carries field/row context, never secrets.
- The HTTP adapter maps server statuses: 400/422 -> validation, 401/403 -> permission, 404 -> not found, 409 -> conflict, 5xx -> persistence/unknown.

---

## 6. Authorization

- The service boundary is authoritative; UI affordances are hints only.
- `assertPermissionFor(permission)` and `mutateAuthorized(permission, updater)` live in `src/features/collaboration/access.ts`.
- Workspace ownership is enforced by `assertActiveWorkspaceRecord` and `isActiveWorkspaceRecord`.
- Permissions are declared in `src/services/identity/types.ts`.
- Restore is separated from export by `data:restore`.

Phase 8 must enforce the same checks server-side and in PostgreSQL RLS. The local role model has one workspace role plus unused per-artifact share roles (C-04).

---

## 7. Versioning and idempotency headers

Defined in `src/services/contracts/index.ts`:

```ts
const IDEMPOTENCY_KEY_HEADER = "Idempotency-Key";
const IF_MATCH_HEADER = "If-Match";

interface VersionedRecord {
  id: string;
  version: number;
  updatedAt: string;
}
```

- Mutating POSTs accept `Idempotency-Key`; replays return the original result.
- PATCH/PUT accept `If-Match: "<version>"`; stale writes return `409 CONFLICT` with the current entity.
- The local demo does not yet enforce either header; see `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md`.

---

## 8. Service inventory

| Service | Read | Write | Permission |
| --- | --- | --- | --- |
| `projectsApi` | list, listPage, summaries, get | create, update, remove | artifact:write/delete |
| `tasksApi` | list, assignees | create, update, setStatus, rename, reparent, remove | artifact:write/delete |
| `milestonesApi` | list | create, update, remove | artifact:write/delete |
| `notebooksApi` | list, get | create, update, remove, entry CRUD | artifact:write/delete |
| `libraryApi` | list, listPage | create, update, setReadStatus, toggleFavorite, remove | artifact:write/delete |
| `filesApi` | list | create, remove | file:upload, artifact:delete |
| `experimentsApi` | list, get | create, update, transition, remove | artifact:write/delete |
| `runsApi` | list | create, finish | artifact:write |
| `hypothesesApi` | list | create, update, status, remove | artifact:write/delete |
| `evidenceApi` | list | create, remove | artifact:write/delete |
| `decisionsApi` | list | create, update, remove | artifact:write/delete |
| `snapshotsApi` | list | create, restore, remove | artifact:write/delete |
| `historyApi` | list, diff | restore | artifact:write |
| `commentsApi` | list | create, reply, resolve, reopen, remove | comment:write/moderate |
| `reviewsApi` | list | create, transition | review:submit |
| `sharingApi` | list | create, revoke | share:manage |
| `membersApi` | list | invite, role, remove | member:manage |
| `settingsApi` | profile, preferences, workspace | update | artifact:read / workspace:manage |
| `dataApi` | preview, manifests | export, backup, restore | data:export / data:restore |
| `importApi` | jobs | create, validate, execute, cancel | artifact:write |
| `integrationsApi` | list | connect, sync, disconnect | integration:manage |
| `graphApi` | list | rebuild | graph:write |
| `searchApi` | search | - | artifact:read |
| `dashboardApi` | get | - | artifact:read |
| `insightsApi` | get | - | artifact:read |
| `feedApi` | list | - | artifact:read |
| `notificationsApi` | list | markRead | artifact:read |
| `workspaceApi` | members | - | artifact:read |

Exact method signatures remain authoritative in each `api.ts`.

---

## 9. HTTP adapter obligations

A Phase 8 `HttpTransport` must:

1. Serialise `read`/`mutate` into explicit REST calls; it cannot send a selector function.
2. Preserve `PaginatedResponse` shape and validation errors.
3. Send `Idempotency-Key` on POST and `If-Match` on PATCH/PUT.
4. Map 409 to `ConflictError` and refresh the entity.
5. Never leak secrets into error messages or logs.
6. Keep `API_V1_PREFIX` and field names identical to the TypeScript models.

Because `read`/`mutate` take closures, Phase 8 should introduce a typed request layer per service rather than a literal closure-over-HTTP adapter. The list-query contract is the first such typed request.

---

## 10. Known contract gaps

- `read`/`mutate` closures cannot cross a network boundary; per-service request DTOs are required.
- Query keys are global (E-04), not workspace/query-scoped.
- No `version` column exists on local records, so `If-Match` is design-only.
- `sharingApi.listShares` writes on read (C-05).
- Templates are not workspace-filtered (C-06).
- Import trusts client-supplied status/mapped values (B-09).
- Review transitions do not assert `review:submit` consistently (C-08).
