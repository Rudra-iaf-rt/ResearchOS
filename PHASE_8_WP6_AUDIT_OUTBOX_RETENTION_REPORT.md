# Phase 8 WP-6 - Audit, Outbox, and Retention Report

Date: **December 8-9, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-7 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-6 adds an append-only provenance trail, reliable side effects, and durable data hygiene:

- One `audit_events` row per successful generated create, update, and delete, written in the same transaction.
- Canonical before/after SHA-256 hashes and sorted `changed_fields`.
- Recursive metadata redaction so secrets are never stored.
- A trigger that rejects `UPDATE` and `DELETE` on `audit_events`.
- A transactional `outbox_messages` table with `(workspace_id, dedupe_key)` uniqueness.
- At-least-once dispatch with exponential retry, dead-lettering, and handler dedupe guidance.
- Retention/purge jobs for trash (30 days), notifications (90 days), exports/backups (90 days), webhook deliveries (30 days), idempotency keys (24 hours), and finished outbox rows (30 days).
- One audit event per destructive retention category.
- Opt-in background loop for dispatch and retention.

Out of scope: collaboration (WP-7), data jobs (WP-8), integrations and real webhook producers (WP-9), ETL/dual-run/shadow/cutover (WP-10), and any audit/outbox HTTP endpoint.

---

## 2. Contract added

No public HTTP route changed. The observable contract is internal and transactional:

| Behaviour | Result |
| --- | --- |
| Successful `POST`/`PATCH`/`DELETE` | Exactly one audit event committed with the domain row. |
| Failed or rejected write | No audit event; the transaction rolls back. |
| Audit insert failure | The domain write also fails and rolls back. |
| `UPDATE`/`DELETE` on `audit_events` | Database trigger raises an error. |
| Duplicate outbox enqueue | Existing row returned; no second row. |
| Handler failure | Retry with backoff; dead-letter after maximum attempts. |
| Expired retention row | Deleted with an audited `retention.purge` event. |
| Fresh or pending row | Never purged. |

| Config | Default | Notes |
| --- | --- | --- |
| `RESEARCHOS_BACKGROUND_JOBS_ENABLED` | `false` | Start the in-process dispatch/retention loop. |
| `RESEARCHOS_BACKGROUND_JOBS_INTERVAL_SECONDS` | `60` | Minimum `5`. |

---

## 3. Implementation

### 3.1 Audit emission

- `record_change` is called by `_audit_write` after each successful generated create, update, and delete, before the single `session.commit()`.
- `snapshot_record` serializes every mapped column to deterministic JSON. `record_hash` hashes canonical JSON with sorted keys and compact separators.
- Create uses `before=None`; delete keeps the pre-delete snapshot as `before` and the soft-deleted snapshot as `after`, so `deleted_at` and `deleted_by` appear in `changed_fields`.
- `metadata` passes through `redact_mapping`, which recursively replaces password/secret/token/API-key/authorization keys with `[REDACTED]`.
- System events use `record_system_change` with `actor_id=00000000-0000-7000-8000-000000000000`, `actor_role="system"`, `created_by=NULL`, and a person snapshot, so no user foreign key is required.
- A `BEFORE UPDATE OR DELETE` trigger calls `audit_events_block_mutation()` and raises, enforcing append-only at the database layer.

### 3.2 Transactional outbox

- `enqueue` inserts with `ON CONFLICT DO NOTHING` on `(workspace_id, dedupe_key)` and returns the existing row when the key is already present.
- `enqueue_notification` and `enqueue_webhook_delivery` wrap the generic function with conventional topics.
- `dispatch_pending` selects due rows with `FOR UPDATE SKIP LOCKED`, runs each handler in a savepoint, and commits each result independently.
- On failure the row's effects roll back, `attempts` increments, `last_error` is recorded, and `available_at` is pushed by `min(2**attempts, 3600)` seconds. At `max_attempts` the row becomes `dead`.
- A missing handler raises `LookupError`, so unregistered topics retry and become visible dead letters.
- Both dispatch and retention also filter by `workspace_id` because the local compose role is a superuser and bypasses RLS.

### 3.3 Retention and purge

| Category | Period | Timestamp |
| --- | --- | --- |
| `trash_items` | 30 days | `expires_at` |
| `notifications` | 90 days | `created_at` |
| `export_jobs` | 90 days | `created_at` |
| `backup_manifests` | 90 days | `created_at` |
| `webhook_deliveries` | 30 days | `requested_at` |
| `idempotency_keys` | 24 hours | `expires_at` |
| `outbox_messages` | 30 days, `delivered`/`dead` only | `updated_at` |

- Backups are purged before exports because they reference them.
- Each category runs in its own `begin_nested()` savepoint, so one failing table does not roll back the others.
- A category with `deleted > 0` writes one `retention.purge` event in the same savepoint, with `category`, `deleted`, and `cutoff` metadata.
- `run_retention_for_all_workspaces` sets `app.workspace_id` per tenant and commits each workspace separately.
- Eligibility is derived from durable timestamps, so a failed or repeated run is safe.

### 3.4 Schema

`audit_events` adds:

| Column | Type | Notes |
| --- | --- | --- |
| `actor_id`, `actor_role` | `uuid`, `varchar(40)` | No actor FK so the trail survives deletion. |
| `action`, `target_type`, `target_id` | `varchar(80)`, `uuid` | Write verb and target. |
| `project_id` | `uuid` | Optional project scope. |
| `occurred_at`, `request_id`, `source` | `timestamptz`, `varchar`, `varchar` | Provenance. |
| `before_hash`, `after_hash` | `varchar(64)` | SHA-256 digests. |
| `changed_fields` | `text[]` | Sorted changed columns. |
| `metadata` | `jsonb` | Redacted extra context. |
| `person_snapshot`, `ip`, `user_agent` | `jsonb`, `varchar` | Actor context. |

`outbox_messages` adds `topic`, `dedupe_key`, `payload` (`jsonb`), `aggregate_type`, `aggregate_id`, `status`, `attempts`, `available_at`, `delivered_at`, and `last_error`, with unique `(workspace_id, dedupe_key)` and a pending index.

Both tables inherit the standard tenant/audit/version/soft-delete columns. Migration `7f3a1c9e2b60` enables and forces RLS with the `tenant_isolation` policy and creates indexes `ix_audit_events_workspace_occurred`, `ix_audit_events_target`, `ix_audit_events_actor`, `ix_outbox_messages_pending`, and `ix_outbox_messages_workspace_created`.

### 3.5 Scheduling

- `run_jobs_once` runs one outbox dispatch per workspace and one retention pass in a single session, with each dispatch commit and each workspace retention commit independent.
- `run_periodic` runs `run_jobs_once` in `asyncio.to_thread`, logs a failed tick without stopping, and waits on a stop event for the interval.
- The FastAPI lifespan starts the task only when `background_jobs_enabled` is true and sets the stop event on shutdown.

---

## 4. Files

| Area | Path |
| --- | --- |
| Audit model | `backend/app/models/audit.py` |
| Outbox model | `backend/app/models/outbox.py` |
| Model registration | `backend/app/models/__init__.py` |
| Audit helpers | `backend/app/audit/events.py`, `backend/app/audit/__init__.py` |
| Outbox jobs | `backend/app/jobs/outbox.py` |
| Retention jobs | `backend/app/jobs/retention.py` |
| Scheduler | `backend/app/jobs/scheduler.py`, `backend/app/jobs/__init__.py` |
| Write integration | `backend/app/api/resources.py` |
| Config | `backend/app/core/config.py` |
| Lifespan wiring | `backend/app/main.py` |
| Migration | `backend/alembic/versions/7f3a1c9e2b60_add_audit_events_and_outbox.py` |
| Unit tests | `backend/tests/test_audit_units.py` |
| Integration tests | `backend/tests/test_audit_integration.py`, `backend/tests/test_outbox_integration.py`, `backend/tests/test_retention_integration.py` |
| Updated tests | `backend/tests/test_schema.py` |
| Docs/config | `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, `IMPLEMENTATION_STATUS.md`, `DEVELOPMENT_LOG.md`, `backend/README.md`, `backend/.env.example` |

---

## 5. Tests

| Gate | Result |
| --- | --- |
| Backend unit (no DB) | **148 passed / 90 skipped** |
| Backend full (PostgreSQL 16) | **238 passed** |
| Integration-marked | **91 passed** (147 deselected) |
| Audit unit tests | 7 passed |
| Audit integration tests | 5 passed |
| Outbox integration tests | 9 passed |
| Retention integration tests | 10 passed |
| Schema tenant tables | 42, including `audit_events` and `outbox_messages` |
| Ruff format/lint | Pass, 80 files formatted |
| mypy strict | Pass, 78 source files |
| `alembic upgrade head` | `5c7d9e1a3b42 -> 7f3a1c9e2b60` |
| `alembic current` | `7f3a1c9e2b60 (head)` |
| `alembic check` | No drift |
| Frontend tests | **214 passed / 214** |
| Frontend lint/build | Pass; pre-existing chunk-size warning only |

### WP-6 test inventory

- `test_audit_units.py`: canonical JSON, stable and sensitive hashes, create/update/delete diffs, sensitive-key detection, recursive redaction, reserved system actor.
- `test_audit_integration.py`: one event per write with chained hashes and changed fields; rejected write emits nothing; trigger blocks `UPDATE`/`DELETE`; secret metadata redaction; audit failure rolls back the domain write.
- `test_outbox_integration.py`: per-key dedupe; cross-workspace independence; payload redaction; delivery marked once; replay no-op; retry/backoff and not-yet-due skip; dead-letter; missing-handler dead-letter; database-error savepoint recovery; workspace-scoped dispatch.
- `test_retention_integration.py`: expired vs fresh trash/notifications; exports/backups; webhook deliveries; idempotency and finished outbox; audited purge with system actor and cutoff; workspace isolation; idempotent second run; savepoint failure containment and recovery; all-workspace run; combined `run_jobs_once`.
- `test_schema.py`: tenant-table count 42; both new tables participate in required-column, FK, and forced-RLS parametrisation.

---

## 6. Preservation

- Frontend source and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the v1 -> ... -> v8 migration history unchanged.
- IDs, relationships, local adapter, and user data unchanged.
- No test was weakened or skipped, and no dependency gate was removed.
- The only schema change is additive: `audit_events` and `outbox_messages`; schema head moves from `5c7d9e1a3b42` to `7f3a1c9e2b60`.

---

## 7. Limitations

- No real identity provider; production protected requests remain rejected until Phase 9.
- No audit or outbox HTTP endpoint; neither is queryable from the API yet.
- No real notification or webhook producer; topics are delivered by later work packages and tested with stub handlers.
- Delivery is at-least-once, so consumers must dedupe by `dedupe_key`.
- The in-process scheduler is opt-in and single-process; production may need an external scheduler for multiple replicas.
- The compose database user is a superuser; production must use a non-superuser role.
- E2E, Playwright, axe, device, and viewport tests remain uninstalled and unclaimed.
- GitHub Actions has not executed.

---

## 8. Traceability

| WP-6 requirement | Evidence |
| --- | --- |
| Audit in the same transaction | `_audit_write` runs before the single commit; rollback test. |
| `before_hash`/`after_hash`/`changed_fields` | `record_hash`, `diff_fields`; lifecycle test asserts hash chaining and field sets. |
| One event per write | Create/update/delete lifecycle asserts exactly three events; rejected write asserts none. |
| Events immutable | Migration trigger; direct `UPDATE`/`DELETE` test raises. |
| No secrets in payloads | `redact_mapping`; audit and outbox redaction tests. |
| Outbox at-least-once + dedupe | `enqueue` uniqueness and `dispatch_pending`; dedupe, retry, replay, dead-letter tests. |
| Trash 30-day purge | `trash_items` policy on `expires_at`; expired vs fresh test. |
| Notifications 90-day purge | `notifications` policy on `created_at`; expired vs fresh test. |
| Exports/backups 90-day purge | Ordered backup/export policies; expired vs fresh test. |
| Webhook deliveries 30-day purge | Policy on `requested_at`; expired vs fresh test. |
| Each purge audited | `retention.purge` system event with category/deleted/cutoff; audited purge test. |
| Eligibility/scheduling | Timestamp cutoffs; `run_retention_for_all_workspaces` and `run_jobs_once` tests. |
| Retry + failure recovery | Backoff/dead-letter tests; savepoint containment and rerun test. |
| Workspace isolation | Per-workspace filters and RLS; cross-workspace tests for outbox, retention, dispatch. |
| Migration quality | Upgrade applied; `alembic current` at head; `alembic check` clean. |

---

## 9. Approval

WP-6 is complete. Work stops here.

**Requested decision:** approve WP-6 and authorize WP-7 (collaboration: shares, links, invitations, comments, reviews with effective permission). WP-7 must not begin without explicit approval.

## 10. A-L verification summary

| Letter | Area | Result |
| --- | --- | --- |
| A | Scope delivered | Audit, outbox, retention, scheduler, migration, tests, docs. |
| B | Functional correctness | **PASS** locally; 238 backend tests pass. |
| C | Transactional integrity | **PASS**; audit and purge events share the write transaction and roll back together. |
| D | Immutability | **PASS**; trigger rejects `UPDATE`/`DELETE`. |
| E | Secret safety | **PASS**; recursive redaction verified for audit and outbox. |
| F | Delivery semantics | **PASS** locally with stub handlers; at-least-once, dedupe, retry, dead-letter verified. |
| G | Retention correctness | **PASS**; eligibility, auditing, isolation, idempotence, and recovery verified. |
| H | Scheduling | **PASS**; `run_jobs_once` verified; periodic loop is opt-in and not run in tests. |
| I | Preservation | **PASS**; frontend 214/214, schema v8, storage key, IDs, relationships, and user data unchanged. |
| J | Quality gates | **PASS**; Ruff, mypy, `alembic check`, frontend lint/build pass. |
| K | Not run / not claimed | GitHub Actions, E2E/Playwright/axe/device/viewport, frontend HTTP adapter, later work packages. |
| L | Readiness | **NOT READY**; WP-7 through WP-10 and Phase 9 remain. |
