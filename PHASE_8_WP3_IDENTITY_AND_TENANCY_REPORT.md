# Phase 8 WP-3 - Identity and Tenancy Report

Date: **December 7, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-4 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-3 delivers authentication and server-side tenancy only:

- Default-deny authentication beneath the configured API prefix.
- Public health, readiness, and OpenAPI paths.
- Development-only principal behind a flag that production rejects.
- Server-derived user and workspace; clients cannot supply them in a body.
- `X-Workspace-Id` selection with 400 for malformed values and 404 for foreign workspaces.
- `GET /api/v1/me` identity introspection.
- `get_principal` / `require_workspace` dependencies.
- `StrictRequestModel` rejection of server-owned fields.
- Request-scoped `app.workspace_id` set/clear for RLS.
- Request IDs on authentication failures.

Out of scope: domain CRUD, real identity provider, permissions, audit/outbox, jobs, ETL, shadow mode, cutover.

---

## 2. Authentication model

| Path | Authentication |
| --- | --- |
| `/api/v1/health` | Public |
| `/api/v1/readiness` | Public |
| `/api/v1/openapi.json` | Public |
| Any other `/api/v1/...` | Required |
| Paths outside the API prefix | Not protected by this middleware |

- Authentication runs before routing, so an unknown protected path returns 401 instead of 404.
- Missing credentials return 401 `UNAUTHENTICATED` as `application/problem+json` with `WWW-Authenticate: Bearer`.
- Authentication failures carry `X-Request-Id` and echo a valid inbound request id.
- Production has no real provider yet, so protected requests return 401 until Phase 9.
- `RESEARCHOS_DEV_PRINCIPAL_ENABLED` is rejected when `RESEARCHOS_ENVIRONMENT=production`.

---

## 3. Principal and workspace resolution

The development principal defaults:

| Field | Default |
| --- | --- |
| User ID | `0192f5c0-0000-7000-8000-000000000001` |
| Display name | `Development User` |
| Role | `owner` |
| Workspace ID | `0192f5c0-0000-7000-8000-000000000002` |
| Allowed workspaces | The single default workspace unless `RESEARCHOS_DEV_WORKSPACE_IDS` is set |
| Workspace header | `X-Workspace-Id` |

Rules:

- Absent or blank header uses the default workspace.
- Malformed header returns 400 `BAD_REQUEST`.
- A workspace outside the configured set returns 404 `NOT_FOUND`.
- `require_workspace` returns 404 when a path workspace differs from the principal.
- A malformed path workspace returns 422 `VALIDATION_ERROR`.
- `StrictRequestModel` rejects `workspaceId`/`workspace_id`, audit fields, `version`, soft-delete fields, and unknown fields, including a field a DTO declares.

---

## 4. Endpoint

`GET /api/v1/me`:

```json
{
  "userId": "0192f5c0-0000-7000-8000-000000000001",
  "workspaceId": "0192f5c0-0000-7000-8000-000000000002",
  "displayName": "Development User",
  "role": "owner",
  "authMode": "dev"
}
```

| Status | Condition |
| --- | --- |
| 200 | Authenticated principal resolved |
| 400 | Workspace header is not a UUID |
| 401 | No credentials / development principal disabled |
| 404 | Workspace outside the principal's membership |

---

## 5. Request-scoped RLS context

`get_session`:

1. Reads the principal from `request.state`.
2. Writes `app.workspace_id` with `set_config(..., false)` and commits the setup.
3. Yields the session to the route.
4. Clears the setting after success or error, before the connection returns to the pool.
5. Invalidates the session if the setting cannot be written or cleared.

No RLS policy changed. The schema remains at `8f1c2b7a4d90`; WP-3 added no migration.

---

## 6. Files

| Area | Path |
| --- | --- |
| Identity package | `backend/app/identity/roles.py`, `principal.py`, `errors.py`, `resolver.py`, `middleware.py`, `tenancy.py` |
| Request boundary | `backend/app/api/requests.py` |
| Endpoint and DTO | `backend/app/api/v1/identity.py`, `backend/app/schemas/identity.py` |
| Wiring | `backend/app/main.py`, `backend/app/api/router.py`, `backend/app/core/config.py`, `backend/app/db/session.py` |
| Tests | `backend/tests/test_auth.py`, `test_tenancy.py`, `test_tenancy_integration.py`, `test_config.py` |
| Docs/config | `backend/README.md`, `backend/.env.example`, `docker-compose.yml` |

---

## 7. Tests

| Gate | Result |
| --- | --- |
| Backend unit | **80 passed / 47 skipped** without a test database |
| Backend integration | **48 passed** against PostgreSQL 16 |
| Authentication | 401 path, bearer challenge, problem+json, request id, public routes, custom prefix, production rejection |
| Workspace selection | Allowed selection, foreign 404, malformed 400, blank fallback |
| Path tenancy | Matching workspace, foreign 404, malformed 422 |
| Request boundary | Every server-owned field rejected, declared field rejected, unknown field rejected, valid accepted |
| RLS context | Setting present in-route, cleared after success and after a 500 |
| Ruff lint/format | Pass, 57 files |
| mypy strict | Pass, 57 files |
| `alembic check` | No drift; head `8f1c2b7a4d90` |
| Frontend tests | **214 passed / 214** |
| Frontend lint/build | Pass; chunk-size warning only |

### Live HTTP smoke test

| Scenario | Result |
| --- | --- |
| `/api/v1/me` with development principal | 200, `authMode: "dev"` |
| `/api/v1/me` with foreign `X-Workspace-Id` | 404 `NOT_FOUND` problem |
| `/api/v1/me` with development principal disabled | 401 `UNAUTHENTICATED`, `WWW-Authenticate: Bearer`, `application/problem+json`, `X-Request-Id` |
| `/api/v1/health` unauthenticated | 200 |

---

## 8. Limitations

- No real identity provider; production protected requests are rejected until Phase 9.
- No domain HTTP endpoints, permissions, or domain authorization.
- No audit/outbox, durable jobs, ETL, dual-run, shadow mode, or cutover.
- The local compose database user is a superuser; production must use a non-superuser role.
- E2E, Playwright, axe, and viewport tests remain uninstalled and unclaimed.
- GitHub Actions has not executed.

---

## 9. Preservation

- Frontend source and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the v1 -> ... -> v8 migration history unchanged.
- IDs, relationships, local adapter, and user data unchanged.
- Schema version unchanged at `8f1c2b7a4d90`.
- No test was weakened or skipped, and no dependency gate was removed.

---

## 10. Traceability

| WP-3 requirement | Evidence |
| --- | --- |
| Auth middleware, dev principal behind a flag | `AuthMiddleware`, `DevPrincipalResolver`, production config rejection |
| Server-derived workspace | `Principal.workspace_id`, resolver, `get_session` |
| Reject body workspace | `StrictRequestModel` parametrized rejection tests |
| Request IDs | `RequestContextMiddleware`; 401 smoke test header |
| Unauthenticated rejection | 401 tests and live smoke test |
| Cross-workspace 404 | Header and path tenancy tests |
| RLS context | Request-scoped set/clear integration tests |
| `GET /api/v1/me` | Endpoint, DTO, OpenAPI presence test |

---

## 11. Approval

WP-3 is complete. Work stops here.

**Requested decision:** approve WP-3 and authorize WP-4 (core CRUD and list contract). WP-4 must not begin without explicit approval.
