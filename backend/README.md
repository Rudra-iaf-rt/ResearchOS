# ResearchOS Backend

Phase 8 API foundation. WP-1 provides configuration, structured logging,
request correlation, error handling, health/readiness, PostgreSQL plumbing,
Alembic, tests, and CI. WP-2 adds the relational schema, foreign keys, audit and
concurrency columns, legacy ID mapping, and PostgreSQL row-level security. WP-3
adds default-deny authentication, a development-only principal, server-side
workspace selection, and request-scoped RLS context. WP-4 adds workspace-scoped
CRUD and the allow-listed list contract for the core collections. WP-5 adds
optimistic concurrency and idempotent creates. WP-6 adds the append-only audit
ledger, the transactional outbox, and durable retention/purge jobs. Phase 8.1
WP-5 adds a cursor-based sync feed and snapshot resync over the writable cutover
collections.

## Requirements

- Python 3.12 (3.12.x only; the project rejects other minor versions)
- PostgreSQL 16 via Docker Compose
- Node 22 for the existing frontend (unchanged)

## Local setup

```bash
cd backend
python3.12 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\Activate.ps1
pip install --require-hashes -r requirements-dev.txt
cp .env.example .env               # Windows: Copy-Item .env.example .env
```

Start PostgreSQL from the repository root:

```bash
docker compose up -d db
```

### Database logins and development identity

Use a separate database owner for migrations and a restricted login for the
API. Have the database administrator create both logins with distinct
credentials. The owner needs the permissions required by Alembic, including
cross-workspace access for historical data migrations. The API login must
have `LOGIN`, `NOSUPERUSER`, `NOBYPASSRLS`, `NOCREATEDB`, `NOCREATEROLE`,
and `NOREPLICATION`. It must have no role memberships, schema object ownership,
or `CREATE` privileges on the database or the public schema.

Use the owner connection URL for these commands from `backend`:

```bash
python -m alembic upgrade head
python -m app.db.roles researchos_runtime
```

For the host-side development principal, set
`RESEARCHOS_ENVIRONMENT=development`, `RESEARCHOS_DEV_PRINCIPAL_ENABLED=true`,
and the authorized workspace IDs in the owner environment. Add
`--seed-development` to the grants command. This provisions the local user,
workspaces, and memberships with the owner connection. Run the grants command
again after upgrades that introduce new tables.

For the API process, set `RESEARCHOS_DATABASE_URL` to the runtime login URL,
`RESEARCHOS_DATABASE_REQUIRE_RUNTIME_ROLE=true`, and
`RESEARCHOS_DEV_IDENTITY_AUTOPROVISION=false`. Supply the actual values through
your local environment and keep them out of source control. Run local
development identity directly on the host loopback:

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

The resolver requires a loopback peer and Host and rejects a non-loopback
browser Origin. The workspace header selects only configured development
workspaces. The configured principal supplies the role. Production startup
requires an identity provider, which is a Phase 9 dependency.

For the optional container API, set `RESEARCHOS_API_DATABASE_URL` to the
runtime login URL using `db:5432` as the server address. The Compose API keeps
development identity disabled and publishes its port on loopback.

```bash
docker compose --profile api up -d --build
```

### Simulated secrets

The app keeps simulated provider inputs in a workspace-scoped, in-memory vault.
Connection metadata and the display suffix persist in PostgreSQL. Restart clears
the credential; re-enter it using Connect or Update. Use synthetic values for
this workflow. Durable storage for real provider credentials belongs to Phase 9.

API key creation uses 32 random bytes and SHA-256 with a display suffix.
Creation returns the token once with `Cache-Control: no-store`. Later operations
expose metadata only. These keys support the existing simulated lifecycle.

### ETL staging verification

Set the database connection explicitly to a disposable staging database.
The default ETL invocation performs a complete transactional load and rolls
it back. Add `--staging-id <UUID>` to preserve target record IDs between a
dry-run and a subsequent staged `--commit`. A committed checkpoint refuses
duplicate attempts. An interrupted uncommitted attempt starts again from the
beginning. A failed reconciliation rolls back even when `--commit` is supplied.

The signed JSON report lists each quarantined record, its classification, and
any proposed endpoint repair. The ETL leaves those proposals for operator
review and keeps the source envelope intact. Reference-only citation targets
need a supported external-reference representation before import.

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Liveness. No dependency calls. Public. |
| `GET` | `/api/v1/readiness` | `SELECT 1` against PostgreSQL; 200 ready / 503 problem+json. Public. |
| `GET` | `/api/v1/openapi.json` | Generated OpenAPI document. Public. |
| `GET` | `/api/v1/me` | Resolved principal and active workspace. Protected. |
| `GET/POST` | `/api/v1/workspaces/{workspaceId}/{collection}` | List or create a workspace-scoped record. Protected. |
| `GET/PATCH/DELETE` | `/api/v1/workspaces/{workspaceId}/{collection}/{id}` | Read, update, or soft-delete one record. Protected. |
| `GET/POST` | `/api/v1/workspaces/{workspaceId}/shares` | List or grant artifact shares. Protected. |
| `GET/PATCH/DELETE` | `/api/v1/workspaces/{workspaceId}/shares/{id}` | Read, change, or remove a share. Protected. |
| `GET/POST` | `/api/v1/workspaces/{workspaceId}/share-invitations` | List or create demo invitations. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/share-invitations/{id}/cancel` | Cancel a pending invitation. Protected. |
| `GET/PUT` | `/api/v1/workspaces/{workspaceId}/share-links` | List or upsert a demo share link. Protected. |
| `GET/POST` | `/api/v1/workspaces/{workspaceId}/comments` | List or create comments. Protected. |
| `GET/PATCH/DELETE` | `/api/v1/workspaces/{workspaceId}/comments/{id}` | Read, edit, or delete a comment. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/comments/{id}/reply` | Reply in a thread. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/comments/{id}/resolve` | Resolve a thread. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/comments/{id}/reopen` | Reopen a thread. Protected. |
| `GET/POST` | `/api/v1/workspaces/{workspaceId}/reviews` | List or request reviews. Protected. |
| `GET/DELETE` | `/api/v1/workspaces/{workspaceId}/reviews/{id}` | Read or delete a review. Protected. |
| `GET` | `/api/v1/workspaces/{workspaceId}/reviews/{id}/preview` | Preview the reviewed artifact. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/reviews/{id}/transitions` | Move the review lifecycle. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/imports/validate` | Validate parsed import rows without persisting a job. Protected. |
| `GET/POST` | `/api/v1/workspaces/{workspaceId}/imports` | List or create durable import jobs. Protected. |
| `GET` | `/api/v1/workspaces/{workspaceId}/imports/{id}` | Read one import job. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/imports/{id}/execute` | Revalidate and import source rows. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/imports/{id}/cancel` | Persist cancellation. Protected. |
| `GET/POST` | `/api/v1/workspaces/{workspaceId}/exports` | List or create export artifacts. Protected. |
| `GET/POST` | `/api/v1/workspaces/{workspaceId}/backups` | List or create signed backups. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/backups/preview` | Verify and preview a backup. Protected. |
| `POST` | `/api/v1/workspaces/{workspaceId}/backups/{id}/restore` | Atomically restore a backup (`data:restore`). Protected. |
| `GET` | `/api/v1/workspaces/{workspaceId}/sync` | Changes after an optional opaque cursor, with `hasMore`. Protected. |
| `GET` | `/api/v1/workspaces/{workspaceId}/sync/snapshot` | Full resync snapshot plus a continuation cursor. Protected. |
| `GET` | `/docs`, `/redoc` | Interactive docs (disable with `RESEARCHOS_DOCS_ENABLED=false`). |

Every response carries `X-Request-Id`. Errors use RFC 7807-style
`application/problem+json` documents with a stable `code`.

## Authentication and tenancy (WP-3)

Authentication is default-deny beneath the configured API prefix. Only health,
readiness, and the OpenAPI document are public. Every other `/api/v1` path is
authenticated before routing, so an unknown protected path returns 401 rather
than revealing whether it exists.

- Missing or unavailable credentials return 401 `UNAUTHENTICATED` with
  `WWW-Authenticate: Bearer`.
- The server resolves `userId` and `workspaceId`; clients never supply them in a
  request body.
- `X-Workspace-Id` selects among the workspaces available to the principal. A
  workspace outside that set returns 404 `NOT_FOUND`, not 403, to avoid
  confirming existence.
- A malformed workspace header returns 400 `BAD_REQUEST`.
- `GET /api/v1/me` exposes the resolved identity for clients and diagnostics.

WP-3 does not include a real identity provider. In production, protected
requests remain rejected until Phase 9 adds OIDC/Clerk. For local development,
`RESEARCHOS_DEV_PRINCIPAL_ENABLED=true` authenticates every protected request as
the configured development user. This flag is rejected in production and must
never be enabled on a public host.

## Cross-origin access (Phase 8.1 WP-4)

CORS is opt-in and driven only by `RESEARCHOS_CORS_ALLOWED_ORIGINS`. The
middleware is installed only when that list is non-empty, so a default install
still emits no cross-origin headers. Each entry must be an exact
`http://`/`https://` origin with no path, query, fragment, or credentials.

- A preflight `OPTIONS` request is answered before `AuthMiddleware`, so a
  browser can discover the policy without first presenting a principal.
- Allowed origins are reflected; actual requests also advertise
  `Access-Control-Allow-Credentials` and the exposed version/request headers.
- A wildcard is accepted only when `RESEARCHOS_CORS_ALLOW_CREDENTIALS=false`.
  Combining `*` with credentials is rejected at settings validation.
- A disallowed origin receives no `Access-Control-Allow-Origin` header, and its
  preflight is rejected with 400.

Request-scoped sessions set the connection-local `app.workspace_id` value before
the route runs and clear it before returning the connection to the pool. RLS
policies use that value. WP-4 write DTOs inherit `StrictRequestModel`, which
rejects client-supplied `workspaceId`, audit fields, `version`, and soft-delete
fields. `require_workspace` returns 404 when a path workspace does not match the
principal.

## Core CRUD and list contract (WP-4)

Every collection is mounted at `/api/v1/workspaces/{workspaceId}/{collection}`:
`projects`, `tasks`, `milestones`, `notebooks`, `notebook-entries`, `papers`,
`files`, `folders`, `experiments`, `experiment-runs`, `hypotheses`, `evidence`,
`decisions`, `snapshots`, `graph-nodes`, `graph-edges`, `activity`,
`research-log`, `notifications`, `templates`, and `trash`.

- List queries accept `page`, `pageSize` (max 200), `sortBy`, `sortOrder`,
  `search`, JSON `filters`, and `filter.<field>`/`filter[<field>]`. Unknown
  fields or operators return 422 `VALIDATION_ERROR`.
- Responses use camelCase DTOs matching `src/types/index.ts`.
- Single-resource responses carry `ETag: "<version>"`; creates carry `Location`.
- `DELETE` soft-deletes and writes a `TrashItem` with a serialized snapshot and a
  30-day expiry. Trash supports list/get only.
- `templates` also returns global system templates; system rows are read-only.
- WP-4 remains best-effort development scaffolding: `RESEARCHOS_DEV_IDENTITY_AUTOPROVISION=true`
  creates the configured dev user, workspace(s), and membership at startup when
  the dev principal is enabled. Unit tests set it to `false`.

## Concurrency and idempotency (WP-5)

- `PATCH` and `DELETE` require `If-Match: "<version>"`. Single-resource
  responses already return `ETag`; the header accepts `"3"`, `3`, or `W/"3"`.
- Missing or blank preconditions return `428 PRECONDITION_REQUIRED`; malformed
  values return `400 BAD_REQUEST`.
- A stale version returns `409 VERSION_CONFLICT` with the current serialized
  entity in `current` and the current `ETag`.
- `POST` accepts `Idempotency-Key`. Repeating the same key and body returns the
  stored response with `Idempotency-Replayed: true`; a different body with the
  same key returns `409 IDEMPOTENCY_KEY_REUSED`.
- Keys are scoped to the active workspace and expire after 24 hours. Expired-row
  purge belongs to WP-6.
- The `idempotency_keys` table is created by migration `5c7d9e1a3b42` with
  forced row-level security.

## Sync feed (Phase 8.1 WP-5)

- `GET /workspaces/{workspaceId}/sync` reads the append-only `audit_events`
  ledger after an optional opaque `cursor`. `limit` defaults to 200 and is
  capped at 500; the response carries `changes`, the next `cursor`, and
  `hasMore`.
- The feed covers exactly the 20 writable cutover collections. `trash` is
  excluded because it is derived from a soft delete; a removal arrives as a
  `delete` change on the owning collection. Collaboration, versions, citations,
  data jobs, integrations, analytics, and settings remain local-only.
- Each page emits the newest event per row and returns the current authoritative
  row for an upsert. Upserts are ordered parent-first and deletes child-first so
  a client can apply a page without a second pass.
- The cursor is opaque base64url JSON containing a version, `occurred_at`, and
  the ledger event id. A client persists it only after applying the page. An
  unreadable or stale cursor returns `400 BAD_REQUEST` with
  `INVALID_CURSOR`; the client must call the snapshot route instead of guessing
  a new position.
- `GET /workspaces/{workspaceId}/sync/snapshot` returns every live row for the
  same 20 collections plus a cursor captured before the row read. Apply the
  snapshot atomically, store its cursor, and continue with the normal feed.
- Every query is filtered by the resolved workspace; a path outside the
  principal's workspace returns `404 NOT_FOUND`.

The frontend counterpart is `src/services/cutover/sync.ts` (explicit
`pull()`/`resync()` with a workspace-scoped checkpoint) and
`src/services/cutover/coverage.ts` (the exhaustive coverage matrix). See
`PHASE_8_1_WP5_REPORT.md`.

## Operational hardening (Phase 8.1 WP-6)

The middleware order is security headers, request context, trusted host, CORS,
request deadline, rate limiting, authentication, and the body size gate.

- **Rate limiting (E-1).** A fixed-window limiter keyed by client address returns
  `429 RATE_LIMITED` with `Retry-After`, `X-RateLimit-Limit`, and
  `X-RateLimit-Remaining`. Health, readiness, the OpenAPI document, the docs UI,
  and CORS preflight are exempt. The default is 600 requests per 60 seconds. The
  store is process-local, which is the approved Phase 8 topology; a
  multi-process deployment needs a shared store before it can claim the same
  enforcement.
- **Trusted hosts (E-3).** Set `RESEARCHOS_TRUSTED_HOSTS` to a comma-separated
  list of hostnames (wildcards such as `*.example.test` are supported). Unknown
  hosts get Starlette's `400 Invalid host header`.
- **Security headers (E-4).** Every response carries `X-Content-Type-Options`,
  `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`,
  `Cross-Origin-Opener-Policy`, `Content-Security-Policy`, and HSTS (unless the
  max-age is zero). The strict API CSP is skipped for `/docs` and `/redoc`.
- **Body size.** `RESEARCHOS_REQUEST_MAX_BODY_BYTES` defaults to 16 MiB.
  Declared and chunked bodies that exceed the limit return a correlated
  `413 PAYLOAD_TOO_LARGE` before endpoint parsing.
- **Request deadline (E-5).** `RESEARCHOS_REQUEST_TIMEOUT_SECONDS` defaults
  to 30 seconds. An unfinished response receives `504 GATEWAY_TIMEOUT`.
  Uploads that exceed the deadline are cancelled. An active handler can
  complete after a 504 so its synchronous database session can be cleaned up
  safely. Treat a timed-out write as an unknown outcome and use its existing
  idempotency and recovery flow. A response already in progress may truncate.
- **Production checks (E-3, E-9).** Startup refuses to serve in production when
  the backup signing key is still the development default, trusted hosts are
  empty, or neither `RESEARCHOS_BACKGROUND_JOBS_ENABLED` nor
  `RESEARCHOS_BACKGROUND_JOBS_EXTERNAL` assigns retention to a process.

## Operations dashboard and monitoring (Phase 8.1 WP-9)

Set `RESEARCHOS_OPERATIONS_ENABLED=true` for a controlled local environment.
Under the API prefix, an authenticated owner can open
`/operations/dashboard`, `/operations/status` for JSON, or
`/operations/metrics` for Prometheus text. These routes are excluded from
the observed HTTP traffic. An unreachable database leaves process counters
visible and marks workspace-level job signals unavailable.

HTTP counters, latency, pool usage, and job-attempt counters are local to
the process and reset when it restarts. The current workspace's persistent
job counts and due outbox backlog use explicit tenant filters and database
RLS. Select a single workspace per scrape target. No tenant IDs, request
paths, IDs, or secrets appear as metric labels.

The service propagates valid version 00 `traceparent` context and issues its
own span ID. Use `traceId` or `requestId` to correlate structured logs.
Unknown baggage and trace state are discarded. The interface provides
correlation without deploying a trace collector.

The dashboard evaluates these starter thresholds over up to five current
one-minute buckets. Adjust thresholds only after collecting representative
operational evidence.

| Alert | Local threshold |
| --- | --- |
| High server error rate | At least 5% 5xx across at least 20 observed requests |
| Elevated conflicts | At least 10% HTTP 409 across at least 20 observed requests |
| Pool exhausted | At least one checkout timeout |
| Outbox backlog | At least 25 pending and an item at least five minutes overdue |
| Failed jobs | At least one failed attempt or a persisted failed or dead job |
| Retention failure | At least one failed retention category |
| Audit write failure | At least one rejected audit insert |
| ETL discrepancy | A verified selected report has reconciliation failures or critical quarantine entries |

Set `RESEARCHOS_OPERATIONS_ETL_REPORT_PATH` to a restricted, signed ETL report.
Only aggregate discrepancy count and the report age are exposed. A missing,
malformed, or signature-invalid report is shown as unavailable. Sync lag is an
observed estimate of the age of the next unseen audit event at a pull.
No recent pull means no lag sample.

`backend/monitoring/alert-rules.yml` gives Prometheus an example rule for the
locally evaluated alerts and an outbox growth rule. No monitoring server,
notification receiver, or distributed tracing exporter is bundled. See
[Backend incident runbook](../BACKEND_INCIDENT_RUNBOOK.md) and
[Database recovery runbook](../DATABASE_RECOVERY_RUNBOOK.md).

## Audit, outbox, and retention (WP-6)

- Every successful create, update, and delete writes one `audit_events` row in
  the same transaction, with canonical before/after SHA-256 hashes, sorted
  `changed_fields`, a redacted metadata blob, and the actor snapshot.
- `audit_events` is append-only: a trigger rejects `UPDATE` and `DELETE`.
  Phase 8.1 WP-6 removed the ledger's foreign keys to `users` and changed the
  workspace foreign key to `RESTRICT`. Actor deletion no longer needs an
  `UPDATE`, and a workspace hard delete fails explicitly instead of forcing a
  routine `ALTER TABLE ... DISABLE TRIGGER`. Workspaces are soft-deleted; a
  privileged archival purge remains out of scope.
- The `outbox_messages` table provides at-least-once delivery with
  `(workspace_id, dedupe_key)` uniqueness, exponential retry, and dead-lettering.
  Consumers must be duplicate-safe: wrap handlers with
  `app.jobs.consumers.idempotent_handler` (or call `process_once`) so a receipt
  in `consumer_receipts` commits in the same transaction as the side effect.
- Retention purges trash (30 days), notifications (90 days), exports/backups
  (90 days), webhook deliveries (30 days), idempotency keys (24 hours),
  finished outbox rows (30 days), and consumer receipts (30 days). Each
  destructive category is audited.
- Background jobs are opt-in. Set `RESEARCHOS_BACKGROUND_JOBS_ENABLED=true` to
  start the in-process dispatch/retention loop; the interval defaults to 60
  seconds and must be at least 5. A web process that depends on a separate
  worker sets `RESEARCHOS_BACKGROUND_JOBS_EXTERNAL=true` instead.
- `audit_events` and `outbox_messages` are created by migration
  `7f3a1c9e2b60`; `consumer_receipts` and the audit foreign-key changes come
  from `d4e6a9c1f205`. All three have forced row-level security.
- The database pool is configurable with `RESEARCHOS_DATABASE_POOL_SIZE`,
  `RESEARCHOS_DATABASE_POOL_OVERFLOW`, and
  `RESEARCHOS_DATABASE_POOL_RECYCLE_SECONDS`; pre-ping stays enabled.

## Collaboration (WP-7)

- Effective permission is the workspace role intersected with the artifact share
  role, so neither role can widen the other. No share grant means `403`.
- Owner shares are created automatically with each project, notebook, experiment,
  and decision. `GET .../shares` is read-only and lists the owner first.
- Share roles are `owner`, `editor`, `commenter`, and `viewer`. The last owner
  share cannot be downgraded or deleted.
- `PATCH`/`DELETE` on shares, comments, and reviews require `If-Match`; review
  transitions and comment resolve/reopen are state-validated actions.
- Share links are one per artifact, rotated on every upsert, and stored as
  SHA-256 hashes. The raw `demo_share_<hex>` token is returned only by the upsert
  response; reads return `token: null`. There is no redemption endpoint.
- Comments support threading, notebook-entry anchors with `0 <= from < to`,
  author/owner/moderator edits, and resolve/reopen.
- Reviews follow `open -> in_review -> approved | changes_requested`, reject
  approve-from-open, and restrict transitions to the reviewer, requester, or
  workspace owner with workspace `review:submit`.
- Every collaboration write emits one audit event. Owner-share materialization is
  derived and intentionally emits none.
- Migration `9b1e4c7d2a63` backfills owner shares for existing artifacts. It is
  data-only, never overwrites an explicit grant, and has a no-op downgrade.

## Data jobs: import, export, backup, and restore (WP-8)

- Imports are durable jobs. `validate` returns server-derived status, mapped
  values, and duplicate flags; `POST /imports` stores only the source rows and
  mapping. `execute` rederives everything again, so a client-supplied `status`
  or `mapped` value is accepted on the wire and then ignored. Re-executing a
  completed job is idempotent (no duplicate papers). Cancellation is persisted
  in the row and survives a reload; a cancelled job never imports.
- Duplicate detection mirrors `src/features/import/lib/mapping.ts` using DOI,
  external id, and normalized title/year keys.
- Exports return a `{kind, schemaVersion, appVersion, manifest, payload}`
  envelope for JSON, and CSV/BibTeX/Markdown for the other formats. CSV keeps the
  spreadsheet-formula apostrophe guard from `src/lib/csv.ts`.
- Backups are complete or partial JSON envelopes. The manifest carries a SHA-256
  payload checksum, an HMAC-SHA256 signature, per-collection checksums, counts,
  workspace identity, and the explicit exclusion list. The server stores the
  payload and signature on the manifest row.
- Restore verifies the checksum and signature before writing, requires
  `confirm=true`, validates every referenced id, and only permits a clean
  strategy for a complete backup. All writes run in one savepoint: a failed
  restore rolls back and leaves the workspace unchanged. Cross-workspace
  restores require `remapWorkspace=true`; share-link token hashes are regenerated
  on remap and on merge collisions.
- Every successful import/export/backup/restore writes one audit event, and a
  successful restore emits `data.restore`.
- Backups store server-native snake_case rows from an explicit core collection
  registry. Identity, secrets/integrations, jobs, audit, outbox, and idempotency
  rows are intentionally excluded.
- Expired export and backup artifacts (90 days) are purged by the WP-6 retention
  job.
- Migration `c4e8a1f6b920` adds `backup_manifests.payload`/`signature` and
  `import_jobs.project_id`, revising `9b1e4c7d2a63`.

## Integrations, API keys, and webhooks (WP-9)

- Providers are deterministic simulations. Every provider snapshot, preview,
  sync job, and delivery carries explicit `simulated: true` and
  `environment: "demo"` metadata; demo-account literals are not stored in
  production DTOs or the provider catalogue. Provider status is `connected` or
  `syncing`, with simulation signalled separately.
- Connection secrets are handed to an app-level `SecretVault` and never written
  to PostgreSQL or logs. The `integrations` table keeps only non-secret
  configuration plus the secret's last four characters. The default
  `InMemorySecretVault` is process-local; a KMS-backed implementation can replace
  it through the same protocol.
- Syncs are deterministic. They derive provenance from bundled fixtures, create
  `integration_sync_jobs` and `integration_external_records`, and are idempotent
  per `(workspace_id, provider_id, external_id)`. Zotero creates paper rows and
  Google Drive creates metadata-only file rows; ORCID, GitHub, and Slack link
  external provenance only. Project ids are validated against the workspace
  before a sync runs.
- API keys use `ros_key_<token>`, store only a SHA-256 `key_hash`, a public
  `prefix`, and `last_four`, and return the full token exactly once at creation.
  Listing, revoking, and simulated usage never expose the token or hash.
- Webhooks validate an `https://` public URL and reject credentials, localhost,
  private IPs, `.local`, and `.internal` hosts. Deliveries are simulated; a retry
  is idempotent on `Idempotency-Key` (default `retry:{original_delivery_id}`) and
  replays the original delivery without a second audit event.
- Reads require `artifact:read`; connect, update, disconnect, sync, key, and
  webhook writes require `integration:manage`. Editors and viewers cannot write.
- Migration `e9b2d7c4a110` adds `api_keys.key_hash` and
  `webhook_deliveries.idempotency_key` with a per-workspace unique constraint.

## v8 ETL dry-run (WP-10)

WP-10 loads a real complete v8 workspace backup into PostgreSQL staging. It is
an internal service (`app/etl/service.py`) plus an operator CLI
(`python -m app.etl.cli`); there is no public HTTP route.

- **Accepted source.** Only a complete `researchos.backup` envelope at
  `schemaVersion` 8. The loader verifies the payload checksum with
  JavaScript-compatible serialization (`sha256(JSON.stringify(...))`, not
  Python `json.dumps`), every per-collection checksum, the manifest record
  counts, and the relationship graph before writing anything.
- **Collection accounting.** All 38 backup collections are accounted for. 37
  map to target tables through the declarative `app/etl/spec.py` registry;
  `backupManifests` is explicitly excluded because it refers to the export job
  that produced the file. `analytics`, `user`, `workspace`, and `preferences`
  are documented exclusions but are not part of the backup payload.
- **Tenancy and IDs.** Every row is written under a newly allocated staging
  workspace. Source IDs are never reused as tenant identifiers or primary keys;
  each accepted record receives a new UUIDv7 and is recorded in
  `id_map(workspace_id, collection, legacy_id, new_id)`. The source workspace id appears only
  as provenance in the report. System templates load with `workspace_id = NULL`;
  workspace templates belong to staging.
- **Quarantine instead of invention.** Records with a missing or duplicate id, a
  missing required reference, or an unknown artifact type are quarantined as
  `error` and block a committed run. Graph edges and citations whose endpoints
  were never persisted produce `warning` quarantines so every dropped row is
  still listed with its legacy id and reason.
- **Preserved snapshots.** Embedded person snapshots are copied byte-for-byte
  while their live foreign keys resolve through the workspace person directory.
  Missing share-link tokens are regenerated as new hashes rather than stored as
  empty tokens.
- **Dry-run versus commit.** A dry-run performs the complete load and
  reconciliation inside one transaction and then rolls it back. `--commit`
  leaves the staging workspace in place for inspection; a repeated committed
  import is refused until `cleanup_staging` removes the workspace, its
  ETL-created system templates, and its `id_map` rows.
- **Reconciliation.** The run fails unless every check passes: source checksum,
  IDs accounted for, per-collection source/accepted/id_map/target counts, field
  fidelity, target checksums, no dangling foreign keys, nested references
  resolved, no cross-tenant rows, no duplicate IDs, person snapshots preserved,
  no unknown fields, and reconciled checksums.
- **Signed report.** The report is canonical JSON signed with HMAC-SHA256 using
  `RESEARCHOS_BACKUP_SIGNING_KEY`, with a digest for tamper detection and the
  source manifest, quarantine list, per-collection accounting, and staging
  identity. `verify_report` recomputes the signature.

```bash
cd backend
# Default dry-run: full load, reconciliation, rollback.
python -m app.etl.cli \
  --backup tests/fixtures/v8_workspace_backup.json \
  --report etl_report.json

# Commit a staging workspace for inspection, then clean it explicitly.
python -m app.etl.cli --backup tests/fixtures/v8_workspace_backup.json --commit --report etl_commit.json
```

The CLI exits `0` when the run passes, `1` when reconciliation fails, `2` when
the source is rejected, and `3` when the state/database load refuses the run.

## Dual-run shadow (WP-11)

WP-11 is a frontend-side, feature-flagged comparison. It does not add a backend
route; it uses the existing workspace-scoped list endpoints.

- **Read-only by construction.** The shadow client exposes only `list` (GET) and
  `stats`. There is no write method, so `writeRequests` is always zero.
- **Local remains authoritative.** The app reads and writes the local database
  as before; the shadow result is only a report/log entry.
- **Enabled only explicitly.** `VITE_SHADOW_READ=true` plus
  `VITE_SHADOW_BASE_URL` (or `VITE_API_BASE_URL`) and
  `VITE_SHADOW_WORKSPACE_ID` (or `VITE_WORKSPACE_ID`). Without all three, no
  request is made. Rollback is removing the flag.
- **Twenty collections.** The generic v1 list matrix: projects, tasks,
  milestones, notebooks, papers, files, folders, experiments, experiment runs,
  hypotheses, evidence, decisions, snapshots, graph nodes, graph edges,
  activity, research log, notifications, templates, and trash. Notebook entries
  are compared inside notebooks.
- **Normalization.** Identity/remapped/audit fields are removed (`id`,
  `workspaceId`, `legacyId`, `createdBy`, `updatedBy`, `version`, `deletedAt`,
  `deletedBy`, `*Id`/`*Ids`); a server `DATE` equals a same-day timestamp;
  object arrays compare order-insensitively; scalar arrays keep order.
- **Window.** `VITE_SHADOW_BUDGET_MS` defaults to `5000`;
  `VITE_SHADOW_ITERATIONS` defaults to `1`. A window fails on any difference,
  error, budget overrun, or server write.

Controlled evidence against the real v8 fixture and a committed staging
workspace: 20/20 collections, **0 differences, 0 errors, 40 GET requests, 0
writes**, 1,074 ms inside a 15,000 ms budget. The run exposed and fixed an
embedded-read bug: `ProjectResponse.members` and `NotebookResponse.entries` are
now hydrated from `project_members` and `notebook_entries` on list and get.

## Cutover write-through (WP-12)

WP-12 is a frontend-side, feature-flagged write path. It adds no backend route;
it writes through the existing workspace-scoped CRUD endpoints so the server's
tenancy, permission, concurrency, idempotency, and audit rules still apply.

- **Off by default; local is the mirror.** `VITE_SERVER_AUTHORITATIVE` (alias
  `VITE_CUTOVER_WRITE`) plus a base URL and workspace enable it. Without all
  three, the unchanged local adapter is used and no request is made. Reads always
  come from the local database.
- **Clone-then-commit.** A mutation runs on a clone; the diff is sent to the
  server first; the clone is saved locally only on success. A server failure
  throws and leaves the local mirror untouched.
- **Identity bridge.** Local rows pair to server rows by natural key into
  `researchos.cutover.idmap.v1:<workspaceId>`. Missing identities abort before
  any request.
- **Optimistic writes.** Creates send `Idempotency-Key`; updates/deletes send
  `If-Match` with the mapped version. `409 VERSION_CONFLICT` and
  `428 PRECONDITION_REQUIRED` are surfaced and counted.
- **Scope.** Twenty writable generic collections plus read-only trash;
  notebook entries are a synthetic stream. Collaboration, versions, data jobs,
  and integrations stay local-only.
- **Rollback.** Flip the flag off. No migration or data repair; the local mirror
  already holds every accepted write.

Controlled rehearsal against a fresh committed staging workspace: create,
update, soft-delete, rollback, mirror, and cleanup all passed with
**0 conflicts and 0 errors** over 11 writes. See
`PHASE_8_WP12_CUTOVER_RUNBOOK.md` and `PHASE_8_WP12_CUTOVER_REPORT.md`. The
backend remains **NOT READY** for production; local mode is retained.

## Configuration

All settings use the `RESEARCHOS_` prefix. The default environment is
`production`, so local development must opt in through `.env` or an environment
variable.

| Variable | Default | Notes |
| --- | --- | --- |
| `RESEARCHOS_ENVIRONMENT` | `production` | `development`, `test`, `production`. |
| `RESEARCHOS_DEBUG` | `false` | Rejected in production. |
| `RESEARCHOS_API_V1_PREFIX` | `/api/v1` | Must start with `/` and have no trailing slash. |
| `RESEARCHOS_DATABASE_URL` | `postgresql+psycopg://researchos:researchos@localhost:55432/researchos` | `postgresql+psycopg://` or `postgresql://` only. |
| `RESEARCHOS_DATABASE_POOL_SIZE` | `5` | Per-process pool. |
| `RESEARCHOS_DATABASE_POOL_OVERFLOW` | `10` | Extra connections above the pool size. |
| `RESEARCHOS_DATABASE_POOL_RECYCLE_SECONDS` | `1800` | Recycle connections after this age; `0` disables. |
| `RESEARCHOS_DATABASE_POOL_TIMEOUT_SECONDS` | `5` | Pool acquisition timeout. |
| `RESEARCHOS_DATABASE_CONNECT_TIMEOUT_SECONDS` | `5` | libpq connect timeout. |
| `RESEARCHOS_DATABASE_ECHO` | `false` | Never enable in production. |
| `RESEARCHOS_LOG_LEVEL` | `INFO` | Uppercased and validated. |
| `RESEARCHOS_LOG_FORMAT` | `json` | `json` or `console`. |
| `RESEARCHOS_REQUEST_ID_HEADER` | `X-Request-Id` | Response/request correlation header. |
| `RESEARCHOS_DOCS_ENABLED` | `true` | Set `false` for hardened deployments. |
| `RESEARCHOS_DEV_PRINCIPAL_ENABLED` | `false` | Development identity switch. Rejected in production. |
| `RESEARCHOS_DEV_IDENTITY_AUTOPROVISION` | `true` | Create the dev user/workspace/membership at startup when the dev principal is enabled. Unit tests disable it. |
| `RESEARCHOS_DEV_USER_ID` | `0192f5c0-0000-7000-8000-000000000001` | Development principal user ID. |
| `RESEARCHOS_DEV_USER_NAME` | `Development User` | Development principal display name. |
| `RESEARCHOS_DEV_USER_ROLE` | `owner` | `owner`, `admin`, `editor`, `commenter`, or `viewer`. |
| `RESEARCHOS_DEV_WORKSPACE_ID` | `0192f5c0-0000-7000-8000-000000000002` | Default development workspace. |
| `RESEARCHOS_DEV_WORKSPACE_IDS` | `[]` | JSON array of selectable workspaces; defaults to the single dev workspace. |
| `RESEARCHOS_WORKSPACE_HEADER` | `X-Workspace-Id` | Workspace selector header. |
| `RESEARCHOS_CORS_ALLOWED_ORIGINS` | `[]` | Comma-separated exact `scheme://host[:port]` origins. Empty disables CORS. |
| `RESEARCHOS_CORS_ALLOW_CREDENTIALS` | `true` | `*` is rejected while credentials are enabled. |
| `RESEARCHOS_CORS_ALLOWED_METHODS` | `GET,POST,PATCH,DELETE,OPTIONS` | Methods advertised by preflight. |
| `RESEARCHOS_CORS_ALLOWED_HEADERS` | `Authorization,Content-Type,X-Workspace-Id,Idempotency-Key,If-Match,X-Request-Id` | Request headers advertised by preflight. |
| `RESEARCHOS_CORS_EXPOSE_HEADERS` | `ETag,X-Request-Id,Retry-After,Location` | Response headers readable by browser clients. |
| `RESEARCHOS_CORS_MAX_AGE_SECONDS` | `600` | Preflight cache lifetime. |
| `RESEARCHOS_TRUSTED_HOSTS` | `[]` | Comma-separated hostnames or `*.domain` patterns; empty disables the check, production startup requires it. |
| `RESEARCHOS_RATE_LIMIT_ENABLED` | `true` | Per-client fixed-window limiter. |
| `RESEARCHOS_RATE_LIMIT_REQUESTS` | `600` | Requests allowed per window. |
| `RESEARCHOS_RATE_LIMIT_WINDOW_SECONDS` | `60` | Window length. |
| `RESEARCHOS_RATE_LIMIT_EXEMPT_PATHS` | `[]` | Extra exact paths excluded from the limiter. |
| `RESEARCHOS_REQUEST_TIMEOUT_SECONDS` | `30` | Application-level request bound; `504 GATEWAY_TIMEOUT`. |
| `RESEARCHOS_REQUEST_MAX_BODY_BYTES` | `16777216` | Maximum encoded request body size; `413 PAYLOAD_TOO_LARGE`. |
| `RESEARCHOS_SECURITY_HEADERS_ENABLED` | `true` | Emit browser-hardening headers. |
| `RESEARCHOS_SECURITY_HEADERS_HSTS_SECONDS` | `31536000` | HSTS max-age; `0` omits the header. |
| `RESEARCHOS_SECURITY_HEADERS_CSP` | `default-src 'none'; frame-ancestors 'none'; base-uri 'none'` | API content security policy. |
| `RESEARCHOS_BACKGROUND_JOBS_ENABLED` | `false` | Start the in-process outbox/retention loop. |
| `RESEARCHOS_BACKGROUND_JOBS_EXTERNAL` | `false` | Declare that a separate worker runs retention/outbox jobs. |
| `RESEARCHOS_BACKGROUND_JOBS_INTERVAL_SECONDS` | `60` | Loop interval; minimum `5`. |
| `RESEARCHOS_BACKUP_SIGNING_KEY` | development default | HMAC-SHA256 key for backup manifests. Must be replaced in production; startup fails while the built-in value is in use. |

Secrets are never logged. The JSON formatter redacts values under keys such as
`password`, `secret`, `token`, `authorization`, `api_key`, and also strips
credentials from database URLs and bearer tokens in messages.

## Database

WP-2 creates the 44-table schema from `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`:

- Every tenant table has `id`, `workspace_id`, `created_at`, `created_by`,
  `updated_at`, `updated_by`, `version`, `deleted_at`, and `deleted_by`.
- `id_map(workspace_id, collection, legacy_id, new_id)` preserves local IDs during ETL and
  dual-run, unique per workspace and collection.
- Foreign keys reject dangling references. Soft-delete columns use `SET NULL`
  or `CASCADE` according to ownership.
- System templates are the only global records (`workspace_id IS NULL`,
  `is_system = true`).
- PostgreSQL row-level security is enabled and forced on every tenant table.
  Policies compare `workspace_id` with the connection-local
  `app.workspace_id` setting. A missing setting yields no tenant rows.
- `templates` allows global system-template reads but only workspace-owned
  writes.

The compose `researchos` user is a PostgreSQL superuser, so it bypasses RLS.
The integration test creates a non-superuser `researchos_rls_test` role to prove
cross-workspace denial. WP-3 sets `app.workspace_id` on every request-scoped
session from the resolved principal and clears it before the connection returns
to the pool. WP-4 routes are the first domain routes; they rely on that setting
and on workspace filters in every query.

Alembic revisions:

```bash
cd backend
alembic upgrade head
alembic check          # model/migration drift
alembic downgrade base # reversibility check
alembic upgrade head
```

`8f1c2b7a4d90` enables the RLS policies after the `2d5f833c0997` initial schema.
`9b1e4c7d2a63` is a data-only backfill of owner shares for existing artifacts.
`c4e8a1f6b920` adds the WP-8 backup payload/signature columns and import
`project_id`. `e9b2d7c4a110` adds the WP-9 API-key hash and webhook-delivery
idempotency key. WP-10 is data-only and adds no migration; WP-11 is also
data-only and adds no migration. The head remains `e9b2d7c4a110`.

## Testing

```bash
cd backend
ruff check .
ruff format --check .
mypy app tests
pytest -q --cov=app --cov-report=term-missing
```

Unit tests do not require PostgreSQL. Integration tests are marked
`integration` and skip unless `RESEARCHOS_TEST_DATABASE_URL` points at a live,
migrated database. They cover readiness, schema columns, foreign keys, RLS
enabled/forced state, cross-workspace read/write denial, system-template
visibility, audit defaults, the request-scoped workspace setting, audit
immutability and redaction, outbox dedupe/retry/dead-letter, retention
eligibility, auditing, isolation, and recovery, the collaboration deny
matrix, share lifecycle, comment threading/anchors, review lifecycle, the
WP-8 import/export/backup/restore lifecycle including atomic rollback, signature
rejection, server-side import revalidation, cancellation persistence, and
artifact retention, and the WP-9 integration lifecycle including vault-only
secrets, API-key hashing and non-disclosure, idempotent syncs, explicit
simulation metadata, webhook URL safety, and idempotent delivery retries. The
WP-10 suite verifies the real 38-collection fixture end to end: JavaScript
checksum compatibility, collection accounting and mapping coverage, coercion,
two-pass validation severity, row transforms, signed-report tamper detection,
source rejection of tampered/incomplete files, dry-run rollback, committed
persistence and reconciliation, cleanup, repeated-import refusal, duplicate-id
quarantine, and the CLI operator path. Unit
tests cover 401/404/400 authentication paths, workspace
selection, path-workspace matching, server-owned field rejection, audit
hashing/diff/redaction, permission matrices and DTO aliases, backup envelope
integrity, CSV formula guarding, import mapping/deduplication, registry order,
provider validation and deterministic previews, secret-vault isolation, demo
literal absence, and configuration validation:

```bash
docker compose up -d db
export RESEARCHOS_TEST_DATABASE_URL=postgresql+psycopg://researchos:researchos@localhost:55432/researchos
alembic upgrade head
pytest -m integration
```

## Dependency policy

- `requirements.txt` and `requirements-dev.txt` are hash-pinned (`pip-compile`).
- Runtime and development inputs live in `requirements.in` and
  `requirements-dev.in`.
- Regenerate after a reviewed change:
  ```bash
  pip-compile requirements.in --output-file requirements.txt --generate-hashes
  pip-compile requirements-dev.in --output-file requirements-dev.txt --generate-hashes
  ```
- CI runs `pip-audit`. The npm advisory gate is described in
  `scripts/audit-gate.mjs` and `AUDIT_BASELINE.md`.

## Security notes

- Authentication is default-deny, but there is still no real identity provider.
  Production protected requests are rejected until Phase 9. The development
  principal is a local-only bypass; never enable it on a public host. The app
  refuses to start if the flag is combined with production.
- RLS is enabled and forced on every tenant table. Request-scoped sessions set
  `app.workspace_id` from the resolved principal and clear it afterward. Direct
  superuser queries still bypass RLS by design.
- The compose `researchos` user is a superuser for local development only. A
  production deployment must use a non-superuser application role.
- The service binds locally by default; Docker publishes port 8000 only for
  local development.
- CORS, rate limiting, permissions, and domain authorization arrive in later
  work packages.
