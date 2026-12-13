# Phase 8.1 WP-4 — Browser Cutover, Real Selector, and CORS Report

**Status:** Implemented and verified. Awaiting acceptance.
**Phase:** 8.1 (reliability remediation)
**WP:** WP-4 — browser E2E, real transport selector, environment-based CORS
**Findings addressed:** A-1…A-6, E-2
**Migration:** None. No schema change, no revision added.
**WP-5:** Not started. No WP-5 artifacts were created.

---

## 1. Scope delivered

WP-4 replaces Node-only rehearsal claims with evidence from the real app:

1. **A-1 / A-3 — browser execution.** A Playwright test loads the actual Vite application in installed Chrome, signs into the demo workspace, and creates a project through the projects UI.
2. **A-2 / A-4 — real selector.** `src/services/transport/index.test.ts` imports `@/services/transport` (the real boundary), resets the module registry per case, and proves local selection for missing/partial configuration and HTTP selection for complete configuration. The test does not construct the cutover transport directly.
3. **A-5 / E-2 — CORS.** The API now installs `CORSMiddleware` only from an explicit, validated origin allow-list. Preflight is answered before authentication. A credentialed wildcard is rejected at settings validation.
4. **A-6 — user interaction creates a backend write.** The browser POSTs a real `batch-mutations` request, the test asserts the CORS response headers, reads the created row back from the server, checks its `ETag`, and reloads the app to confirm the project survives.

Preservation constraints were honoured: no local DB reset, no user-data deletion, no change to `researchos.demo.db.v1`, no schema v8 downgrade, no migration rewrite, no dropped graph edges or citations, no automatic merge, no production auth or object storage, and no irreversible cutover.

---

## 2. Backend changes

### 2.1 Explicit CORS settings

`backend/app/core/config.py` adds:

| Setting | Default | Validation |
| --- | --- | --- |
| `cors_allowed_origins` | `()` | Exact `http(s)://host[:port]`; normalized and deduplicated. Empty disables CORS. |
| `cors_allow_credentials` | `true` | `*` is rejected while this is true. |
| `cors_allowed_methods` | `GET, POST, PATCH, DELETE, OPTIONS` | Parsed from a comma-separated value or JSON array. |
| `cors_allowed_headers` | `Authorization, Content-Type, X-Workspace-Id, Idempotency-Key, If-Match, X-Request-Id` | Same parsing. |
| `cors_expose_headers` | `ETag, X-Request-Id, Retry-After, Location` | Same parsing. |
| `cors_max_age_seconds` | `600` | Non-negative. |

Origins with a path, query, fragment, userinfo, or a non-HTTP scheme are rejected. `cors_enabled` is true only when at least one origin is configured.

### 2.2 Middleware ordering

`backend/app/main.py` adds `CORSMiddleware` between `AuthMiddleware` and `RequestContextMiddleware` when `cors_enabled` is true. The resulting stack is:

```text
RequestContextMiddleware
  -> CORSMiddleware
    -> AuthMiddleware
      -> router
```

That order gives every response a request id, answers preflight `OPTIONS` before default-deny authentication, and still authenticates every actual request.

### 2.3 Tests

- `backend/tests/test_config.py`: environment parsing, normalization, wildcard/credential rejection, invalid-origin rejection, and max-age validation.
- `backend/tests/test_cors.py`: preflight before authentication, allowed actual requests, disallowed preflight/actual requests, disabled-by-default behaviour, wildcard-without-credentials behaviour, exposed headers, and method filtering.

---

## 3. Frontend changes

### 3.1 Real selector test

`src/services/transport/index.test.ts` covers:

- no flag keeps `kind: "local"`;
- flag off with server details keeps local;
- flag on with missing base URL or workspace keeps local;
- complete configuration selects the `http` facade;
- legacy `VITE_CUTOVER_WRITE` / `VITE_API_BASE_URL` / `VITE_WORKSPACE_ID` names work;
- module re-evaluation follows environment changes;
- read/mutate aliases route through the selected local adapter.

The test stubs `import.meta.env` with `vi.stubEnv`, resets modules, and dynamically imports the real boundary. It also asserts that importing the boundary does not issue a network request (selection stays lazy).

### 3.2 Playwright browser E2E

Added `@playwright/test@1.66.0` as a targeted **devDependency**. No production dependency changed. The config uses the installed Chrome channel (`channel: "chrome"`), so no browser download is required.

Files:

- `playwright.config.ts` — starts the real API with `python -m uvicorn app.main:app` on `127.0.0.1:8011` and Vite on `127.0.0.1:5174`, with cutover env vars and the matching CORS origin.
- `e2e/browser-cutover.spec.ts` — the browser flow and server-side assertions.
- `backend/scripts/prepare_e2e_database.py` — creates and migrates the isolated E2E database. It refuses any database whose name does not contain `e2e` or `test`, and never targets `researchos`.
- `package.json` — `test:e2e:prepare`, `test:e2e`, and `test:e2e:report`.
- `vitest.config.ts` — excludes `e2e/**` from Vitest so the Playwright spec is not collected by the wrong runner.

The E2E database is separate from the live `researchos` database:

```text
postgresql+psycopg://researchos:researchos@localhost:55432/researchos_wp4_e2e
```

The live API container was not rebuilt or used. The test runs the current source with the development principal enabled and `RESEARCHOS_CORS_ALLOWED_ORIGINS=http://127.0.0.1:5174`.

### 3.3 Documentation

- `backend/README.md` — CORS section and settings table.
- `backend/.env.example` — commented CORS configuration.
- `TESTING.md` — Playwright commands, current results, and CI pipeline addition.
- `DEVELOPMENT_LOG.md` — WP-4 entry.
- `PHASE_8_1_WP4_REPORT.md` — this report.

---

## 4. Browser E2E evidence

`npm run test:e2e` passed:

```text
Running 1 test using 1 worker
ok 1 [chrome-cutover] › e2e\browser-cutover.spec.ts:23:1
  a browser-created project is written through cutover, survives reload, and is CORS-visible (39.3s)
1 passed (50.9s)
```

The test verifies, in order:

1. The demo workspace opens in Chrome.
2. The projects page is rendered.
3. “New project” opens the real dialog.
4. “Create project” submits.
5. A browser `POST` to `/api/v1/workspaces/{workspaceId}/batch-mutations` returns 200.
6. The response carries `Access-Control-Allow-Origin: http://127.0.0.1:5174` and `Access-Control-Allow-Credentials: true`.
7. The batch response contains a `projects` create with a server UUID.
8. A direct server `GET` with `X-Workspace-Id` returns the same project.
9. A direct server `GET` of the project returns the matching `ETag`.
10. Reloading the app keeps the project visible.

Final isolated-database evidence:

```text
workspace: 0192f5c0-0000-7000-8000-000000000002
project:   01a26ddb-8ced-76a5-b5be-cc87e9014df7
title:     WP-4 browser E2E 1797139397513
version:   1
audit_events for project: 1
alembic head: b3f7c1d9e2a4
```

The E2E database is disposable test data. The live `researchos` database was not used by the browser test.

---

## 5. Verification results

All commands were run from the stated directory.

| Check | Command | Result |
| --- | --- | --- |
| Backend full suite | `$env:RESEARCHOS_TEST_DATABASE_URL="postgresql+psycopg://researchos:researchos@localhost:55432/researchos"; .\.venv\Scripts\python.exe -m pytest -q` | **538 passed, 2 skipped** |
| Migration suite | `$env:RESEARCHOS_MIGRATION_TEST_DATABASE_URL="postgresql+psycopg://researchos:researchos@localhost:55432/researchos_wp3_migration"; .\.venv\Scripts\python.exe -m pytest tests/test_migration_wp3.py -q` | **2 passed** |
| Ruff | `.\.venv\Scripts\python.exe -m ruff check app tests scripts` | **All checks passed** |
| Ruff format (changed files) | `.\.venv\Scripts\python.exe -m ruff format --check app\core\config.py app\main.py tests\test_config.py tests\test_cors.py scripts\prepare_e2e_database.py` | **5 files already formatted** |
| Mypy | `.\.venv\Scripts\python.exe -m mypy app tests scripts` | **No issues in 116 source files** |
| Alembic drift | `.\.venv\Scripts\python.exe -m alembic check` | **No new upgrade operations detected** |
| Frontend suite | `npm test` | **326 passed, 2 skipped** (36 passed files, 2 skipped) |
| Frontend typecheck | `npm run typecheck` | **Clean** |
| ESLint | `npm run lint` | **Clean** |
| Production build | `npm run build` | **Built successfully** (pre-existing chunk-size/circular-chunk warnings only) |
| Browser E2E | `npm run test:e2e` | **1 passed** |
| Transport selector | `npx vitest run src/services/transport/index.test.ts` | **8 passed** |

The two full-suite skips are the migration tests, which skip unless `RESEARCHOS_MIGRATION_TEST_DATABASE_URL` is set. They passed when the disposable URL was provided.

`ruff format --check` over the whole backend still reports four pre-existing files unrelated to WP-4 (`app/api/concurrency.py`, `tests/test_etl_integration.py`, `tests/test_migration_wp3.py`, `tests/test_schema.py`). They were not reformatted to avoid unrelated diffs. All WP-4 files are formatted.

---

## 6. Data and environment preservation

- No schema change and no new Alembic revision were made. Live and E2E heads both remain `b3f7c1d9e2a4`.
- The live `researchos` database was used only by the pre-existing backend integration suite. No reset, no schema drop, and no user-data deletion were performed.
- The browser E2E used the separate `researchos_wp4_e2e` database, created and migrated by the new preparation script.
- `researchos.demo.db.v1` was not edited or migrated.
- The `researchos-api` container was not rebuilt; the E2E ran the current source through a local Uvicorn process.
- Docker Desktop was started because it was stopped, and the existing `researchos-db` volume/container was reused. No volume was removed.
- No production authentication, OIDC/Clerk, object storage, or irreversible cutover was added.

---

## 7. Remaining limitations

1. **Development principal only.** The browser E2E authenticates through the development principal. It does not exercise a real identity provider or an `Authorization` header (A-11/A-12 remain).
2. **No credentialed cookie flow.** CORS credentials are advertised and validated, but the current frontend does not send cookies. The E2E therefore proves the allow-list and preflight path, not a cookie-based session.
3. **Local-first reads remain.** Reload persistence is through the app’s local mirror. The E2E separately proves the server row exists; it does not make the read model server-authoritative (WP-5).
4. **Single browser.** The E2E runs installed Chrome only. Firefox/WebKit are not covered, and no Playwright browser binaries are downloaded.
5. **Isolated test database.** The browser test does not run against the live `researchos` database. That is deliberate, to avoid accumulating or deleting user data.
6. **Environment/tooling.** The E2E requires Docker Desktop/PostgreSQL on port `55432`, Python with backend dependencies, and installed Chrome.
7. **Pre-existing formatting drift.** Four unrelated backend files remain unformatted under the current Ruff version; WP-4 did not touch them.
8. **WP-12 overclaims remain.** The previous documentation corrections are still deferred to WP-12.
9. **WP-5 not started.** No read-model hydration or multi-device sync work was performed.

---

## 8. Acceptance mapping

| Criterion | Result |
| --- | --- |
| Real browser loads the actual application | Done: Playwright drives Vite in installed Chrome. |
| Browser interaction creates a backend write | Done: real `batch-mutations` POST, server row read back. |
| Write survives reload | Done: project remains visible after `page.reload()`. |
| Tests import the real transport selector | Done: `@/services/transport` with module resets. |
| Invalid/missing config keeps local | Done: four selector cases. |
| Valid config routes through cutover | Done: complete env selects the `http` facade. |
| CORS comes from explicit environment configuration | Done: `RESEARCHOS_CORS_ALLOWED_ORIGINS` and related settings. |
| Preflight is tested | Done: allowed and disallowed preflight cases. |
| No wildcard with credentials | Done: rejected at settings validation; wildcard-only test proves the exception. |
| No schema/migration rewrite | Done: no revision added; `alembic check` clean. |
| No local DB reset or user-data deletion | Done: E2E uses a separate disposable database. |
