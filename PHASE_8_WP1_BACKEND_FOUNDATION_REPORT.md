# Phase 8 WP-1 - Backend Foundation Report

Date: **December 7, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-2 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-1 delivers the backend foundation only:

- Python 3.12 project, hash-locked runtime and development dependencies.
- FastAPI application factory and lifespan.
- Environment-driven configuration with secure defaults.
- Structured logging with request correlation and secret redaction.
- Request-ID middleware.
- Standard RFC 7807-style problem+json errors with stable codes.
- Health and readiness endpoints and versioned OpenAPI.
- Sync SQLAlchemy 2 plus psycopg 3 engine/session plumbing.
- Alembic scaffold with no revisions.
- PostgreSQL Docker Compose service and API image.
- Backend pytest foundation, Ruff, mypy strict, and CI.
- Documentation updates.

Out of scope and not implemented: domain tables or CRUD, real authentication, tenancy/RLS, permissions, audit/outbox, durable jobs, ETL, shadow mode, and cutover.

---

## 2. Files added or changed

| Area | Path |
| --- | --- |
| App factory | `backend/app/main.py` |
| Config | `backend/app/core/config.py` |
| Logging | `backend/app/core/logging.py` |
| Middleware | `backend/app/core/middleware.py` |
| Errors | `backend/app/core/errors.py` |
| Operations API | `backend/app/api/v1/health.py`, `backend/app/api/router.py` |
| Schemas | `backend/app/schemas/health.py` |
| Database | `backend/app/db/base.py`, `backend/app/db/session.py` |
| Package markers | `backend/app/**/__init__.py` |
| Migrations | `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/script.py.mako`, `backend/alembic/versions/.gitkeep` |
| Tests | `backend/tests/conftest.py`, `test_config.py`, `test_health.py`, `test_request_id.py`, `test_errors.py`, `test_logging.py`, `test_db_integration.py` |
| Packaging | `backend/pyproject.toml`, `requirements.in`, `requirements.txt`, `requirements-dev.in`, `requirements-dev.txt` |
| Containers | `backend/Dockerfile`, `backend/.dockerignore`, `docker-compose.yml` |
| CI and audits | `.github/workflows/ci.yml`, `scripts/audit-gate.mjs`, `scripts/audit-baseline.json`, `AUDIT_BASELINE.md` |
| Docs | `backend/README.md`, `backend/.env.example`, plus `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, `IMPLEMENTATION_STATUS.md`, `DEVELOPMENT_LOG.md` |

No frontend source, frontend test, schema, storage key, local adapter, or user data file was changed.

---

## 3. Architecture

```
browser localStorage adapter (unchanged)
  -> future HttpTransport
       -> FastAPI app factory
            -> RequestContextMiddleware
            -> error boundary
            -> /api/v1 operations router
            -> per-app SQLAlchemy engine -> psycopg 3 -> PostgreSQL 16
```

- `create_app(settings, db_probe)` is injectable for tests.
- The engine and session factory live on `app.state` and are disposed by the lifespan.
- No module-level global engine or pool exists.
- Configuration is `RESEARCHOS_`-prefixed and defaults to `production`.

---

## 4. Configuration and security

| Setting | Default | Safeguard |
| --- | --- | --- |
| `environment` | `production` | Development must be explicit. |
| `debug` | `false` | Rejected in production. |
| `dev_principal_enabled` | `false` | Rejected in production; reserved for WP-3. |
| `database_url` | `postgresql+psycopg://...localhost:55432/researchos` | Only PostgreSQL schemes accepted. |
| `docs_enabled` | `true` | Can be disabled for hardened deployments. |
| `log_format` | `json` | Console is available for local work. |

Secrets are redacted recursively by key and by text pattern (database URL credentials, bearer tokens). The Docker image runs as a non-root user. There is no authentication, authorization, tenancy, RLS, CORS, or rate limiting in WP-1.

---

## 5. API contract

| Method | Path | Result |
| --- | --- | --- |
| `GET` | `/api/v1/health` | 200 liveness JSON; no dependency calls |
| `GET` | `/api/v1/readiness` | 200 ready JSON or 503 problem+json |
| `GET` | `/api/v1/openapi.json` | 200 OpenAPI document |
| `GET` | `/docs`, `/redoc` | Interactive docs when enabled |

Every response includes `X-Request-Id`. Errors use `application/problem+json` with `type`, `title`, `status`, `code`, `detail`, `instance`, `requestId`, and optional `errors[]`.

---

## 6. Database and migrations

- PostgreSQL 16 via Docker Compose.
- Host port 55432 because an unrelated host PostgreSQL owns 5432; compose-internal port remains 5432.
- Sync SQLAlchemy 2 with psycopg 3, `pool_pre_ping`, bounded pool, and connect timeout.
- Alembic reads `RESEARCHOS_DATABASE_URL`; `upgrade head` and `current` exit 0 with no revisions.
- No tables, RLS policies, or domain models exist yet.

---

## 7. Testing evidence

| Gate | Result |
| --- | --- |
| Backend unit tests | **38 passed / 1 skipped** |
| Backend integration | **1 passed** against live PostgreSQL 16 |
| Ruff lint | Pass |
| Ruff format check | Pass |
| mypy strict | Pass, 23 source files |
| Frontend tests | **214 passed / 214**, 23 files |
| Frontend lint | Pass |
| Frontend build | Pass; chunk-size warning only |
| npm audit gate | Pass; 12 baseline advisories, none new |
| pip-audit | No known vulnerabilities |
| Live uvicorn | Health, readiness, OpenAPI, docs 200; request ID present |
| Docker API | Container healthy; host `:8000` health/readiness 200 |
| Compose config | Pass |
| CI YAML parse | Pass |

The single skipped backend test is `test_readiness_against_live_postgres`, skipped because `RESEARCHOS_TEST_DATABASE_URL` was unset during the unit run. It passed separately as the integration run.

---

## 8. CI

`.github/workflows/ci.yml` defines four jobs:

1. `frontend`: `npm ci`, lint, tests, build.
2. `dependency-audit`: `npm ci` and `node scripts/audit-gate.mjs`.
3. `backend`: hash-locked install, Ruff, format check, mypy, pytest with coverage, pip-audit.
4. `backend-database`: PostgreSQL service, `alembic upgrade head`, `alembic current`, integration tests.

The workflow was parsed locally but has **not** run on GitHub. E2E and axe are explicitly waived in a comment and are not claimed.

---

## 9. Known limitations

- No authentication, authorization, tenancy, RLS, or permissions. Do not expose publicly.
- No domain endpoints, tables, or migrations.
- No audit/outbox, jobs, ETL, shadow mode, or cutover.
- GitHub Actions has not executed.
- E2E, Playwright, axe, and the 390/768/1280 px viewport matrix remain uninstalled and unclaimed.
- The service returns 503 if PostgreSQL is unavailable; liveness remains 200.
- Docker development database is on host port 55432 by design.

---

## 10. Preservation

- Frontend behavior and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the v1 -> ... -> v8 migration history unchanged.
- IDs, relationships, local adapter, and user data unchanged.
- No test was weakened or skipped, and no dependency gate was removed.

---

## 11. Traceability

| Requirement | Evidence |
| --- | --- |
| Python config and pinned dependencies | `backend/pyproject.toml`, `requirements*.in/txt` |
| FastAPI factory and lifespan | `backend/app/main.py` |
| Env configuration and safeguards | `backend/app/core/config.py`, `tests/test_config.py` |
| Structured logging and redaction | `backend/app/core/logging.py`, `tests/test_logging.py` |
| Request IDs | `backend/app/core/middleware.py`, `tests/test_request_id.py` |
| Standard errors | `backend/app/core/errors.py`, `tests/test_errors.py` |
| Health and readiness | `backend/app/api/v1/health.py`, `tests/test_health.py` |
| OpenAPI | `/api/v1/openapi.json`, `tests/test_health.py` |
| Docker Compose PostgreSQL | `docker-compose.yml` |
| Backend test foundation | `backend/tests/` |
| Ruff and mypy | `backend/pyproject.toml`, verification runs |
| CI | `.github/workflows/ci.yml` |
| Dependency gate | `scripts/audit-gate.mjs`, `scripts/audit-baseline.json`, `AUDIT_BASELINE.md` |

---

## 12. Approval

WP-1 is complete. Work stops here.

**Requested decision:** approve WP-1 and authorize WP-2 (database schema, migrations, and RLS). WP-2 must not begin without explicit approval.
