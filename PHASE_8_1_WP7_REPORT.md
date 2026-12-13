# Phase 8.1 WP-7 Security and Secrets Hardening

## A. Work package

WP-7 covers development identity, database role separation, tenant isolation,
secret handling and the read-audit decision. Production identity remains a
Phase 9 dependency.

## B. Findings verified

- The original Compose API connection used the database bootstrap superuser.
  PostgreSQL superusers and roles with `BYPASSRLS` bypass row-level security.
  The new path was exercised with a dedicated direct-login runtime role.
- Development identity originally relied on an environment switch without
  checking whether the HTTP client and origin were local. The network
  regressions cover peer address, Host, Origin and role-header handling.
- Provider credentials belonged to a process-local vault. The old suffix
  calculation could return the entire value for a credential of four or fewer
  characters, and Update could fail to accept a replacement after a restart.
- The approved audit design records mutations and provenance. It does not
  require routine GET requests to generate ledger events.

## C. Changes

- Added `backend/app/db/roles.py` and
  `backend/tests/test_runtime_role_integration.py`.
- Updated startup, identity resolution, database configuration and SQL logging,
  integration validation and API-key creation, Docker and Compose settings,
  Playwright configuration, focused tests, and backend documentation.
- No files removed. No new Alembic revision.

## D. Technical implementation

The development resolver checks the peer, request Host, and any browser Origin
for loopback and resolves permissions from server configuration. The packaged
server disables forwarded-header interpretation. Production startup fails
without an identity provider. Test fixtures use the in-process ASGI client.

The role provisioner grants access to registered tenant tables after checking
that RLS is forced. The application receives SELECT and INSERT on the audit
ledger and SELECT on the workspace registry for existing jobs and metadata
flows. It receives no grants on migration bookkeeping, global user records,
or schema administration. Migration and local identity provisioning use the
separate database owner. The Compose API requires the runtime connection URL
and validates the role at startup.

## E. Data safety

Migrations and tests ran only in dedicated disposable databases. There was no
schema rewrite, user-data reset, destructive cleanup, production migration, or
container restart. The prior local containers continue under their existing
configuration until recreated. Deploying the new Compose settings requires
setting `RESEARCHOS_API_DATABASE_URL` first.

## F. Threat model and secret handling

- **Remote access.** A remote peer, public Host, or public browser Origin
  cannot use the development principal. A local process can use the enabled
  development API and is inside the development trust boundary.
- **Cross-workspace access.** Authentication chooses from an allow-list, API
  handlers apply explicit workspace filters, and PostgreSQL independently
  filters tenant rows for the runtime login. The app sets the database
  workspace context. RLS defends against a forgotten filter and does not
  protect against an attacker who can issue arbitrary SQL as the application
  role and control that context.
- **Database disclosure.** New API keys contain 32 cryptographically random
  bytes. The digest remains SHA-256, which suits these server-generated,
  high-entropy tokens. A slow password KDF would address a different threat
  model. Existing digests are compatible. The full token appears only in the
  creation response, which has `Cache-Control: no-store`. These endpoints
  manage simulated keys and do not authenticate API traffic.
- **Provider credentials.** Current integrations are simulations. Only public
  configuration and a display suffix persist. The app holds the credential in
  the workspace-scoped memory vault and requires re-entry after restart when
  an operation needs it. New values of four or fewer characters are rejected
  before storage. Use synthetic credentials. PostgreSQL bind parameters are
  hidden from SQLAlchemy logs. A durable encrypted vault and real providers
  remain Phase 9 work.
- **Read audit.** Existing structured request logs retain operational
  correlation. Routine reads do not add immutable audit events under the
  current mutation and provenance policy. Reassess sensitive-read categories
  when production identity and an approved read-audit policy are available.

References: [PostgreSQL 16 row security](https://www.postgresql.org/docs/16/ddl-rowsecurity.html),
[Python 3.12 secrets](https://docs.python.org/3.12/library/secrets.html),
and [OWASP Secrets Management](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html).

## G. Testing

Tests used `RESEARCHOS_TEST_DATABASE_URL` for disposable fixtures and
`RESEARCHOS_RUNTIME_TEST_DATABASE_URL` for the direct runtime login. Commands
ran from `backend` except Playwright and Compose.

| Command | Result |
| --- | --- |
| `python -m alembic upgrade head` | Passed as the separate migration owner. |
| `python -m app.db.roles <runtime-role> --seed-development` | Passed. Forced RLS checked and restricted grants installed. |
| `python -m alembic check` | Passed. No drift. |
| `python -m pytest -q tests/test_runtime_role_integration.py tests/test_integrations_integration.py` | 13 passed. Tests cover actual role scope, vault restart, secret non-disclosure, API-key lifecycle and no-store behavior. |
| `python -m pytest -q` | 630 passed, 2 skipped. The opt-in WP-3 migration tests require their own database URL. |
| `npx playwright test` | 2 passed with the API connected as the actual runtime role and startup role validation enabled. Covered browser writes, reload, CORS and two-workspace sync. |
| `python -m ruff check .` | Passed after formatting three long lines. |
| `python -m mypy app` | Passed, 90 source files. |
| `docker compose config --quiet` | Passed. |

## H. Regression

The runtime role created projects through the real API in two workspaces.
An unscoped SQL query returned no tenant rows. Under workspace A's context
an unfiltered query returned only workspace A's project, and workspace B's row
could not be updated or deleted. A cross-workspace write was rejected. The
role lacked permission to alter RLS, delete audit rows, or read migration and
user tables. Returning the connection to the pool cleared workspace scope.

## I. Documentation

Updated the backend setup and example environment with role provisioning,
startup requirements, and the restart behavior of simulated credentials.

## J. Remaining limitations

The RLS evidence covers the documented development topology and representative
projects and HTTP paths. The runtime role still needs global workspace registry
reads for scheduling and metadata. Existing simulated integration suffixes
remain as stored; new short inputs are rejected. Production identity, real
provider secrets, durable secret storage, live deployment, and production
read-audit policy are still open.

## K. Acceptance

Verified loopback-only development identity for network clients, fail-closed
production startup, direct runtime-role RLS and least privilege on the tested
paths, and one-time token and simulated credential handling.

## L. Next approval

WP-8, ETL, Quarantine and Multi-Workspace Reconciliation. Begin only after
approval.
