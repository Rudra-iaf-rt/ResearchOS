# Phase 8.1 WP-6 verification and corrections

## A. Work package

WP-6, Backend Operational Hardening. Ready for review for the packaged
single-worker topology. The original implementation report follows as
historical evidence.

## B. Findings verified

- The request stack had no general body limit. CORS was inside the rate limiter
  and deadline, so allowed browser origins could not read their problem responses.
- The dispatcher selected and locked a batch, then committed each message.
  Its first commit released locks on unprocessed rows. A two-session regression
  transfers a later row to a second worker at that commit and verifies each
  handler runs once.
- A worker interruption before commit is recoverable. A replacement worker
  claims the message with zero previous attempts and without the aborted writes.
- Retention selected eligible IDs separately from deletion. The new SQL
  statement checks eligibility and counts actual deletions together.

## C. Changes

Added `backend/tests/test_request_size.py`. Updated the HTTP middleware,
settings, Dockerfile, outbox and retention workers, and the rate limit,
deadline, readiness and outbox regression tests. No files were removed.
The existing WP-6 migration and audit policy are preserved.

## D. Technical implementation

- The body gate limits declared and chunked uploads before endpoint parsing.
  The default is 16 MiB, configurable through
  `RESEARCHOS_REQUEST_MAX_BODY_BYTES`. Allowed browser origins can read
  correlated 413, 429, and 504 responses.
- A 504 can be sent before a running handler exits. Active handlers keep their
  request-scoped database resources until they finish. The middleware cancels
  stalled uploads and suppresses late response writes.
- The packaged API explicitly runs one worker. Its existing per-address rate
  limiter tracks up to 4,096 addresses per fixed window. Requests from new
  addresses receive a 429 when that window's store is full.
- The dispatcher locks one message per transaction. Worker tenant settings
  are transaction-local. Retention failures are logged by workspace and
  category, and the next scheduled run can retry eligible rows.

## E. Data safety

Retention deletes and records the actual count in the same database
transaction. The append-only audit trigger continues to reject updates and
deletes. The verified schema restricts hard deletion of workspaces with audit
history. All migration and write tests ran against disposable databases. No
live migration, data reset, production deployment or additional migration was
performed.

## F. Security

Verified configured CORS, trusted hosts, security headers, correlation IDs,
rate rejections and request limits. Database runtime-role verification and
production identity remain later work.

## G. Testing

Backend database tests used the disposable `researchos_wp6_test` database.
The browser regression used the existing disposable `researchos_wp5_e2e`
database on the same PostgreSQL instance.

| Command | Result |
| --- | --- |
| `backend/.venv/Scripts/python.exe backend/scripts/prepare_e2e_database.py` | Passed after correcting a missing configuration import and duplicate error-code declaration caught during implementation. Both existing Phase 8.1 revisions applied. |
| `.venv/Scripts/python.exe -m pytest -q` | 620 passed, 2 skipped. The skipped WP-3 migration tests require a separate test database URL. |
| `.venv/Scripts/python.exe -m ruff check .` | Passed. |
| `.venv/Scripts/python.exe -m mypy app` | Passed after correcting the middleware's awaitable typing. 89 files checked. |
| `.venv/Scripts/python.exe -m alembic check` | Passed. No schema drift. |
| `.venv/Scripts/python.exe -m pytest tests/test_request_size.py tests/test_request_timeout.py tests/test_rate_limit.py tests/test_trusted_host.py tests/test_security_headers.py tests/test_cors.py tests/test_deployment_checks.py -q` | 47 passed against the final middleware. |
| `npx playwright test` | 2 passed on the standalone run. The parallel run passed the write test and timed out awaiting a sync delta while the shared PostgreSQL transaction frontier was held back by concurrent integration work. |
| `docker compose config --quiet` | Passed. |
| `git -c core.whitespace=cr-at-eol diff --check` | Passed. |

Production CI, shared-limiter load testing, and an operating-system worker kill
drill were not run. The interruption test injects a failure and verifies
rollback and takeover against PostgreSQL.

## H. Regression

The backend suite covered existing CRUD, CORS, workspace sync, jobs,
retention and audit behavior. A pool-exhaustion regression verifies that
readiness returns 503, liveness stays up, and readiness recovers after the
connection is returned.

## I. Documentation

Updated the operational sections of `backend/README.md`,
`API_DOCUMENTATION.md`, `ARCHITECTURE.md` and the example backend environment.

## J. Remaining limitations

Shared rate limiting is required before adding API replicas or workers. A 504
leaves the write outcome unknown until idempotency recovery verifies it.
An external retention worker must actually be provisioned when configured.
Consumer receipts protect transaction-local effects within their retention
window. Real external delivery and audit archival remain outside this gate.

## K. Acceptance

Passed for the single-worker operational scope, including HTTP hardening,
pool failure and recovery, worker retry and overlap, retention, and the
append-only ledger. Multi-instance enforcement remains unverified.

## L. Next approval

WP-7, Security and Secrets Hardening. Begin only after approval.

---

## Original WP-6 implementation report

**Status:** Implemented and verified. Awaiting acceptance.
**Phase:** 8.1 (reliability remediation)
**WP:** WP-6 — middleware, rate limit, pool, jobs, audit cleanup
**Findings addressed:** E-1, E-2 (confirmation), E-3, E-4, E-5, E-6, E-7, E-8, E-9, E-10
**Migration:** `d4e6a9c1f205` (consumer receipts and append-only audit foreign keys)
**WP-7:** Not started. No WP-7 artifacts were created.

---

## 1. Scope delivered

WP-6 turns the backend's "documented but unenforced" operational guarantees into
tested behaviour:

1. **E-1 — rate limiting.** A fixed-window limiter keyed by client address
   returns a consistent `429 RATE_LIMITED` problem response with `Retry-After`
   and rate headers. Liveness, readiness, the OpenAPI document, the docs UI, and
   CORS preflight are exempt. The store is a protocol; the default in-memory
   implementation matches the approved single-process topology.
2. **E-2 — CORS.** Already delivered in WP-4. The full `tests/test_cors.py`
   suite passed unchanged in this run; no CORS code was modified.
3. **E-3 — trusted hosts.** `TrustedHostMiddleware` activates whenever
   `RESEARCHOS_TRUSTED_HOSTS` is non-empty. Unknown hosts receive `400 Invalid
   host header`. Production startup refuses an empty allow-list.
4. **E-4 — security headers.** HSTS, `X-Content-Type-Options`,
   `X-Frame-Options`, CSP, `Referrer-Policy`, `Permissions-Policy`, and
   `Cross-Origin-Opener-Policy` are attached to every response, including 401,
   404, 429, and 504 problems. The strict API CSP is skipped for the docs UI.
5. **E-5 — request timeout.** An application-level timeout returns
   `504 GATEWAY_TIMEOUT` when a handler has not started a response.
6. **E-6 — pool sizing.** `database_pool_overflow` and
   `database_pool_recycle_seconds` are configurable and wired into the engine.
   Exhaustion and recovery are proven against PostgreSQL.
7. **E-7/E-8 — duplicate-safe consumers.** `consumer_receipts` and
   `process_once` / `idempotent_handler` make an outbox replay a no-op. The
   receipt commits in the same savepoint as the handler's side effect.
8. **E-9 — retention ownership.** Production startup fails loudly when neither
   `BACKGROUND_JOBS_ENABLED` (worker) nor `BACKGROUND_JOBS_EXTERNAL` (web
   process with a separate worker) assigns retention to a process.
9. **E-10 — audit cleanup.** The append-only trigger is never disabled by
   application or retention code. User foreign keys were removed from the
   ledger and its workspace foreign key is `RESTRICT`.

Preservation constraints were honoured: no local DB reset, no user-data
deletion, no change to `researchos.demo.db.v1`, no schema v8 downgrade, no
migration rewrite, no dropped quarantined graph edges or citations, no automatic
merge, no production authentication or object storage, and no irreversible
cutover.

---

## 2. Backend changes

### 2.1 Middleware pipeline

`backend/app/main.py` builds this ASGI stack (outermost first):

1. `SecurityHeadersMiddleware`
2. `RequestContextMiddleware` (`X-Request-Id`)
3. `RequestTimeoutMiddleware`
4. `RateLimitMiddleware`
5. `TrustedHostMiddleware`
6. `CORSMiddleware` (existing, only when an allow-list is configured)
7. `AuthMiddleware` (existing)

The order means a rejected request still gets a request id and security headers,
and a CORS preflight is still answered before default-deny authentication.

### 2.2 Rate limiting (E-1)

`backend/app/core/rate_limit.py`:

- Fixed window, keyed by `scope["client"][0]`. State is a
  `dict[str, (window, count)]` guarded by a lock.
- On exhaustion: `429` problem+json with code `RATE_LIMITED`, `Retry-After`
  (whole seconds), `X-RateLimit-Limit`, and `X-RateLimit-Remaining: 0`.
- Exempt: `/health`, `/readiness`, the OpenAPI URL, `/docs`, `/redoc`,
  `/docs/oauth2-redirect`, configured `rate_limit_exempt_paths`, and every
  `OPTIONS` request.
- Settings: `rate_limit_enabled` (default true), `rate_limit_requests` (600),
  `rate_limit_window_seconds` (60), `rate_limit_exempt_paths`.
- The `RateLimitStore` protocol allows a shared store later. The in-memory
  implementation prunes stale windows when the map grows.

### 2.3 Trusted hosts (E-3)

`RESEARCHOS_TRUSTED_HOSTS` is parsed as a comma-separated list or JSON array,
lowercased, deduplicated, and validated as bare hostnames or `*.domain`
patterns. Schemes, paths, ports, embedded wildcards, and whitespace are
rejected. The middleware is only added when the list is non-empty; production
startup requires it.

### 2.4 Security headers (E-4)

`backend/app/core/security.py` adds, without overwriting route-provided values:

| Header | Value |
| --- | --- |
| `Strict-Transport-Security` | `max-age=31536000; includeSubDomains` (omitted when the configured max-age is 0) |
| `X-Content-Type-Options` | `nosniff` |
| `X-Frame-Options` | `DENY` |
| `Content-Security-Policy` | `default-src 'none'; frame-ancestors 'none'; base-uri 'none'` |
| `Referrer-Policy` | `no-referrer` |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=()` |
| `Cross-Origin-Opener-Policy` | `same-origin` |

The CSP is omitted for `/docs`, `/redoc`, and `/docs/oauth2-redirect` because
the bundled UI loads CDN assets; all other headers still apply.

### 2.5 Request timeout (E-5)

`RequestTimeoutMiddleware` wraps the downstream app in `asyncio.wait_for`. On
timeout before a response starts it sends a `504 GATEWAY_TIMEOUT` problem
document. If a response already started, it logs `request_timeout` with the path
and returns without writing a second response. The default is 30 seconds;
`request_timeout_seconds` must be positive.

### 2.6 Database pool (E-6)

`backend/app/db/session.py` now passes:

- `pool_size` (`database_pool_size`, default 5),
- `max_overflow` (`database_pool_overflow`, default 10),
- `pool_recycle` (`database_pool_recycle_seconds`, default 1800),
- the existing `pool_timeout`, `connect_timeout`, and `pool_pre_ping`.

Validation rejects a non-positive size and negative overflow/recycle values.

### 2.7 Duplicate-safe consumers (E-7, E-8)

New table `consumer_receipts`:

- `workspace_id`, `consumer`, `dedupe_key`, `source_message_id`,
  `processed_at`, plus the standard tenant/audit/soft-delete columns;
- unique `(workspace_id, consumer, dedupe_key)`;
- forced RLS with the standard `tenant_isolation` policy.

`backend/app/jobs/consumers.py`:

- `process_once(session, workspace_id=..., consumer=..., dedupe_key=...,
  handler=...)` inserts the receipt with `ON CONFLICT DO NOTHING` inside a
  savepoint and runs the handler only when the insert won. It returns `True` or
  `False`.
- `idempotent_handler(consumer, handler)` adapts a normal outbox `Handler` to
  this contract using the message's workspace, dedupe key, and id.
- A handler exception rolls back the savepoint, removing the receipt, so the
  dispatcher's retry is clean.

Retention purges receipts older than 30 days (matching the outbox retention
window). `app/models/__init__.py` registers the table.

### 2.8 Production startup checks (E-3, E-9)

`backend/app/core/startup.py` runs at lifespan start. In production it raises
`RuntimeError` when:

- the backup signing key is still the development default (moved from `main.py`
  so all deployment checks live together);
- `trusted_hosts` is empty;
- background jobs are disabled and `background_jobs_external` is false.

The message names the exact environment variable to set, and a web/worker split
is an explicit, auditable deployment declaration.

### 2.9 Append-only ledger deletion model (E-10)

Migration `d4e6a9c1f205` (down revision `b3f7c1d9e2a4`):

- drops `fk_audit_events_created_by_users`,
  `fk_audit_events_updated_by_users`, and
  `fk_audit_events_deleted_by_users`;
- recreates `fk_audit_events_workspace_id_workspaces` with `ON DELETE
  RESTRICT`;
- creates `consumer_receipts` with its indexes and forced RLS.

`backend/app/models/audit.py` overrides those columns so `alembic check`
reports no drift. Consequences:

- deleting a user no longer issues `SET NULL` updates that the trigger would
  reject; the actor UUID and `person_snapshot` remain;
- deleting a workspace with audit history fails explicitly at the foreign key
  instead of relying on a trigger exception;
- no application, retention, or test path runs `ALTER TABLE ... DISABLE
  TRIGGER` (grep finds none);
- workspaces remain soft-deleted. A privileged archival purge that decides how
  to retain or archive the ledger is later work, not a routine delete.

---

## 3. Backend tests added

| File | Tests | Focus |
| --- | ---: | --- |
| `tests/test_rate_limit.py` | 11 | 429 contract and headers, exemptions, disabled switch, unauthenticated abuse, store isolation/window/reset, invalid store config |
| `tests/test_trusted_host.py` | 5 | allowed host, unknown host 400, wildcard, empty list, headers on rejection |
| `tests/test_security_headers.py` | 6 | headers on 200/401/404, disable switches, HSTS off, docs CSP exception |
| `tests/test_request_timeout.py` | 3 | slow handler 504 problem, fast handler unaffected, default timeout |
| `tests/test_pool.py` | 2 | configured size/overflow/recycle/pre-ping, validation |
| `tests/test_pool_integration.py` | 2 | exhaustion timeout and recovery, overflow usability |
| `tests/test_consumers_integration.py` | 5 | replay skipped, independent consumers, workspace scope, rollback on failure, outbox replay with a wrapped handler |
| `tests/test_deployment_checks.py` | 7 | trusted hosts and retention owner required, worker mode, development permissiveness, startup failure |
| `tests/test_audit_append_only_integration.py` | 5 | trigger enabled, update/delete rejected, actor delete succeeds, workspace delete restricted, no user FKs |
| `tests/test_retention_integration.py` | +1 | expired receipts purged, fresh receipts retained |

Existing tests updated: `tests/conftest.py` disables the limiter and provides a
trusted host plus a declared retention owner; `tests/test_config.py` covers the
new settings; `tests/test_schema.py` moves from 43 to 44 tenant tables.

---

## 4. Verification

| Gate | Result |
| --- | --- |
| Backend full suite (`RESEARCHOS_TEST_DATABASE_URL`) | **611 passed, 2 skipped** |
| Sync suite | **5 passed** |
| Migration suite (`researchos_wp3_migration`) | **2 passed** |
| CORS suite (E-2 evidence) | **9 passed** unchanged |
| `ruff check .` | Pass |
| `mypy app` | **89 files**, no issues |
| `alembic check` | No new upgrade operations |
| `alembic current` | `d4e6a9c1f205 (head)` |
| Frontend | Unchanged; WP-5 result **341 passed, 2 skipped** stands |

The frontend was not modified in WP-6. The migration was applied to the local
test database and the disposable migration database only; the demo database and
user data were not reset or deleted.

---

## 5. Decisions and trade-offs

- **In-memory rate limiting.** The approved Phase 8 topology is one API
  process. A shared store (for example Redis) is required before a
  multi-process deployment can claim the same enforcement; this is documented
  in the README, API documentation, and architecture rather than hidden.
- **Fixed window rather than token bucket.** A burst can straddle a window
  boundary. The goal is bounding sustained abuse; exact smoothing is deferred.
- **Timeout truncation.** A response that already started cannot be replaced by
  a 504. The request is logged and the partial response ends. Handlers that
  buffer before sending (the normal case) receive the clean 504.
- **Receipts, not exactly-once delivery.** The outbox remains at-least-once;
  the side effect becomes at-most-once per receipt. Receipts are purged after
  30 days, so dedupe protection matches the outbox replay window.
- **RESTRICT on the ledger.** A hard workspace delete is intentionally not an
  application operation. Failing at the foreign key is safer than silently
  deleting or mutating the compliance trail, and it removes the trigger-disable
  workaround entirely.
- **Per-client limiting only.** Tenant-aware quotas would need a trusted
  identity before the limiter runs; this is deferred until Phase 9 auth.

---

## 6. Known limitations

1. Rate limiting is process-local and keyed by client address, not by
   authenticated tenant. Multi-process deployments need a shared store.
2. Audit-ledger archival and a privileged hard-purge procedure are not
   implemented; workspaces remain soft-deleted.
3. A response that starts streaming before the timeout cannot be rewritten; it
   is logged and truncated.
4. No new outbox consumers were registered in `DEFAULT_HANDLERS`; WP-6 delivers
   the contract and tests for consumers that land later.
5. The security headers are fixed defaults except HSTS and CSP; per-route
   relaxation is not configurable.

---

## 7. Follow-ups (not started)

- WP-7 (least privilege, RLS proof, secret handling) and later work packages
  are not started. This package stops here and awaits explicit approval.
- A shared rate-limit store, audit-ledger archival, and a representative
  multi-process deployment test remain later work.
