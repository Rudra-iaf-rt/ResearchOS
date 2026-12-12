# Phase 8 WP-5 - Concurrency and Idempotency Report

Date: **December 8, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-6 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-5 makes every generated collection safe under concurrent writers and client retries:

- `version` + `ETag` preconditions on `PATCH` and `DELETE`.
- `If-Match` parsing for quoted, bare, and weak version values.
- Row locking before the version comparison so concurrent writers serialise.
- `409 VERSION_CONFLICT` with the current serialized entity and `ETag`.
- `Idempotency-Key` reservation and request hashing on `POST`.
- Replay of the stored status, body, and headers with `Idempotency-Replayed: true`.
- `409 IDEMPOTENCY_KEY_REUSED` when a key is reused with a different request.
- New `idempotency_keys` tenant table, indexes, and forced RLS via migration `5c7d9e1a3b42`.

Out of scope: audit/outbox and retention purge (WP-6), collaboration (WP-7), data jobs (WP-8), integrations (WP-9), ETL/shadow/cutover (WP-10).

---

## 2. Contract added

| Header | Method | Behaviour |
| --- | --- | --- |
| `If-Match: "<version>"` | `PATCH`, `DELETE` | Required; accepts `"3"`, `3`, `W/"3"`. |
| `Idempotency-Key` | `POST` | Optional; 1-200 characters, workspace-scoped. |

| Status | Code | Condition |
| --- | --- | --- |
| `400` | `BAD_REQUEST` | Malformed `If-Match`, blank/oversized key. |
| `409` | `VERSION_CONFLICT` | `If-Match` differs from the current version. |
| `409` | `IDEMPOTENCY_KEY_REUSED` | Same key used with a different method, path, or body. |
| `428` | `PRECONDITION_REQUIRED` | `If-Match` missing or blank on `PATCH`/`DELETE`. |

Replay responses return the original status (`201` for creates), the original body, the original `ETag`/`Location`, and `Idempotency-Replayed: true`.

---

## 3. Implementation

### 3.1 Optimistic concurrency

- `parse_if_match` strips an optional `W/` prefix and surrounding quotes, rejects `*`, non-integers, zero, and negatives, and returns the integer version.
- `update_resource` and `delete_resource` select the row with `SELECT ... FOR UPDATE` before calling `require_version`.
- `require_version` raises `409 VERSION_CONFLICT` with `extra={"current": <serialized record>}` and `ETag: "<current>"`.
- `_reject_immutable` runs before precondition parsing, so system templates still return `404`.
- Successful writes increment `version` once and return the new `ETag`.

### 3.2 Idempotent create

- `begin_idempotent` computes a stable SHA-256 over `{method, path, body}` with sorted keys and compact separators.
- The key row is inserted and flushed in the same transaction as the domain write; a domain failure rolls the reservation back.
- `complete_idempotent` stores the status, serialized body, `ETag`, and `Location` before commit.
- A replay returns the stored values and adds `Idempotency-Replayed: true`.
- A hash mismatch returns `409 IDEMPOTENCY_KEY_REUSED` with the key in the problem body.
- Concurrent insertion of the same `(workspace_id, key)` is handled by re-reading after the unique-constraint rollback; a still-in-flight key returns `409 CONFLICT`.
- Keys expire after 24 hours. Expired-row purge is a WP-6 retention job.

### 3.3 Schema

`idempotency_keys` inherits the standard tenant/audit/version/soft-delete columns plus:

| Column | Type | Notes |
| --- | --- | --- |
| `key` | `varchar(200)` | Unique with `workspace_id`. |
| `actor_id` | `uuid` | FK to `users`. |
| `method`, `path` | `varchar(10)`, `text` | Request identity. |
| `request_hash` | `varchar(64)` | SHA-256 digest. |
| `status`, `response_status` | `integer` | `0` while in progress. |
| `response_body`, `response_headers` | `jsonb` | Stored replay payload. |
| `expires_at` | `timestamptz` | 24-hour TTL, indexed. |

The migration enables and forces RLS with the `tenant_isolation` policy.

### 3.4 Retry policy

| Response | Client action |
| --- | --- |
| `428 PRECONDITION_REQUIRED` | Re-send with the current `ETag`. |
| `409 VERSION_CONFLICT` | Reapply against `current` and re-send with its `ETag`, or surface the conflict. |
| `409 IDEMPOTENCY_KEY_REUSED` | Use a new key for a new request; retries must reuse the identical body. |
| `409 CONFLICT` (in-flight key) | Wait and retry the same key and body. |
| Timeout/`5xx` after `POST` | Retry with the same key and body. |
| `2xx` | Fetch a fresh `ETag` before any further `PATCH`/`DELETE`. |

---

## 4. Files

| Area | Path |
| --- | --- |
| Concurrency helpers | `backend/app/api/concurrency.py` |
| CRUD integration | `backend/app/api/resources.py` |
| Idempotency model | `backend/app/models/idempotency.py` |
| Model registration | `backend/app/models/__init__.py` |
| Migration | `backend/alembic/versions/5c7d9e1a3b42_add_idempotency_keys.py` |
| Errors | `backend/app/core/errors.py` |
| Unit tests | `backend/tests/test_concurrency.py` |
| Integration tests | `backend/tests/test_concurrency_integration.py` |
| Updated tests | `backend/tests/test_resources_integration.py`, `backend/tests/test_schema.py` |
| Docs/config | `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, `IMPLEMENTATION_STATUS.md`, `DEVELOPMENT_LOG.md`, `backend/README.md` |

---

## 5. Tests

| Gate | Result |
| --- | --- |
| Backend unit (no DB) | **141 passed / 64 skipped** |
| Backend full (PostgreSQL 16) | **205 passed** |
| Integration-marked | **65 passed** (64 require PostgreSQL) |
| Concurrency unit tests | 19 passed |
| Concurrency integration tests | 8 passed |
| Schema tenant tables | 40, including `idempotency_keys` |
| Ruff format/lint | Pass, 70 files formatted |
| mypy strict | Pass, 68 source files |
| `alembic upgrade head` | `8f1c2b7a4d90 -> 5c7d9e1a3b42` |
| `alembic current` | `5c7d9e1a3b42 (head)` |
| `alembic check` | No drift |
| Frontend tests | **214 passed / 214** |
| Frontend lint/build | Pass; pre-existing chunk-size warning only |

### WP-5 test inventory

- `test_concurrency.py`: quoted/bare/weak/padded `If-Match`; missing/blank 428; malformed 400; conflict payload and `ETag`; stable canonical hash; hash sensitivity; 24-hour TTL; immutable replay record.
- `test_concurrency_integration.py`: two-writer conflict with current entity; missing/malformed preconditions; stale delete then current delete; duplicate POST replay with one row; same key/different body; independent POSTs without keys; blank key; replay after soft delete.
- `test_schema.py`: tenant-table count 40; `idempotency_keys` includes required tenant columns, FKs, and forced RLS.
- `test_resources_integration.py`: WP-4 writes send `If-Match`; system templates remain `404`.

---

## 6. Preservation

- Frontend source and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the v1 -> ... -> v8 migration history unchanged.
- IDs, relationships, local adapter, and user data unchanged.
- No test was weakened or skipped, and no dependency gate was removed.
- The only schema change is the additive `idempotency_keys` table; schema head moves from `8f1c2b7a4d90` to `5c7d9e1a3b42`.

---

## 7. Limitations

- No real identity provider; production protected requests remain rejected until Phase 9.
- Expired idempotency rows are not purged until WP-6.
- No audit/outbox emission, retention purge, collaboration, data jobs, integrations, ETL, dual-run, shadow mode, or cutover.
- No frontend HTTP adapter; the local adapter remains authoritative.
- The compose database user is a superuser; production must use a non-superuser role.
- E2E, Playwright, axe, device, and viewport tests remain uninstalled and unclaimed.
- GitHub Actions has not executed.

---

## 8. Traceability

| WP-5 requirement | Evidence |
| --- | --- |
| `version` + `ETag` | Existing version column; `ETag` on GET/POST/PATCH; ETag/version test. |
| `If-Match` on PATCH/DELETE | Header declared on both handlers; missing/malformed tests. |
| Two-writer conflict | `SELECT ... FOR UPDATE` + `require_version`; two-writer test. |
| 409 with current entity | `AppError.extra["current"]`; assert `current.version` and title. |
| Idempotency table + request hash | `IdempotencyKey` model, `request_hash`, migration `5c7d9e1a3b42`. |
| Duplicate POST replay | Stored response + `Idempotency-Replayed`; duplicate POST test. |
| Same key + different body 409 | `_replay_or_conflict`; key-reuse test. |
| Workspace isolation | `(workspace_id, key)` uniqueness and forced RLS. |
| Retry policy | Documented per response code in `API_DOCUMENTATION.md` §22.4 and this report §3.4. |
| Migration quality | Upgrade applied; `alembic check` clean. |

---

## 9. Approval

WP-5 is complete. Work stops here.

**Requested decision:** approve WP-5 and authorize WP-6 (audit/outbox and retention jobs). WP-6 must not begin without explicit approval.
