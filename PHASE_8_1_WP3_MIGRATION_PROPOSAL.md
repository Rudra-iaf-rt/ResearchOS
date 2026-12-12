# Phase 8.1 WP-3 — Migration Proposal

**Status:** Approved and implemented. The migration was applied after explicit approval; this document remains the pre-implementation proposal and decision record.

**Gate:** WP-3 implementation was blocked until this proposal was explicitly approved. WP-4 remains blocked until WP-3 is verified and accepted.

---

## 1. Authorization and scope

WP-2 is accepted. WP-3 is authorized only through the mandatory migration gate.

WP-3 will:

1. Scope idempotency records to workspace, principal, and operation.
2. Store and validate request hashes.
3. Preserve original responses for legitimate retries.
4. Prevent concurrent duplicate execution.
5. Prevent delete-and-recreate from replaying stale create responses.
6. Define expiration and cleanup behavior.
7. Scope ID mappings by workspace, collection, and legacy ID.
8. Preserve all existing mappings.
9. Prevent cross-workspace mapping collisions.
10. Make cleanup workspace-specific.
11. Handle ambiguous natural-key matches without automatic merging.
12. Add multi-workspace tests using identical legacy IDs.
13. Preserve WP-1 atomic batch behavior and WP-2 retry/recovery behavior.

**Non-goals for WP-3:** no WP-4 work, no authentication redesign, no object-storage work, no schema v8 downgrade, no demo-data reset, no deletion of quarantined graph edges or citations, no automatic merge of ambiguous records, no broad dependency upgrades, no irreversible cutover.

**Non-negotiables confirmed for this proposal:** live data is inspected read-only; no local DB reset; no user-data deletion; no change to `researchos.demo.db.v1`; no migration rewrite; no schema v8 downgrade; no dropping quarantined graph edges/citations; no automatic merging of ambiguous records; no production auth/object storage; no irreversible cutover; no unapproved dependency upgrades.

---

## 2. Inspection evidence

### 2.1 Migration history

The current Alembic head is:

```text
e9b2d7c4a110  add API key hash and webhook delivery idempotency
```

Relevant earlier revisions:

| Revision | What it did |
| --- | --- |
| `2d5f833c0997` | Created `id_map` with `id`, `collection`, `legacy_id`, `new_id`, `created_at`; unique `(collection, legacy_id)`; index on `new_id`; **no `workspace_id`, no RLS**. |
| `8f1c2b7a4d90` | Enabled forced RLS and `tenant_isolation` policies on the then-current tenant tables. `id_map` was not in the list. |
| `5c7d9e1a3b42` | Created `idempotency_keys` with tenant/audit columns, forced RLS, and unique `(workspace_id, key)`. |
| `e9b2d7c4a110` | Current head; added API-key hashes and webhook delivery idempotency. |

A new revision will have `down_revision = "e9b2d7c4a110"`.

### 2.2 Live schema (read-only inspection)

Connection: local PostgreSQL `researchos` database, port `55432`.

| Item | Observed value |
| --- | --- |
| `alembic_version` | `e9b2d7c4a110` |
| Workspaces | 147 (staging leftovers; **not to be deleted**) |
| `id_map` rows | **0** |
| `id_map` distinct `(collection, legacy_id)` | 0 |
| `idempotency_keys` rows | 38 |
| `idempotency_keys` in progress (`status = 0`) | 1 |
| `idempotency_keys` expired | 0 |

`id_map` live columns: `id`, `collection`, `legacy_id`, `new_id`, `created_at`.
`id_map` constraints: `pk_id_map`; `uq_id_map_legacy UNIQUE (collection, legacy_id)`.
`id_map` RLS: **disabled** (`relrowsecurity = false`, `relforcerowsecurity = false`).

`idempotency_keys` live columns include `key`, `actor_id`, `method`, `path`, `request_hash`, `status`, `response_status`, `response_body`, `response_headers`, `expires_at`, `workspace_id`, plus the full tenant/audit columns.
`idempotency_keys` uniqueness: `(workspace_id, key)`.
`idempotency_keys` RLS: enabled and forced.

The single in-progress row is:

```text
key         = c0e89fc1-fresh-key
workspace   = 0192f5c0-0000-7000-8000-0000000000e3
actor       = 0192f5c0-0000-7000-8000-000000000001
method/path = POST /api/v1/workspaces/x/projects
created_at  = 2026-12-11 16:48:06 UTC
expires_at  = 2026-12-12 04:48:06 UTC
```

It has no matching domain work and is effectively a stale in-progress row. WP-3 must make such rows reclaimable without deleting them.

### 2.3 Current idempotency behavior

- `request_hash(method, path, payload)` is a SHA-256 over canonical JSON of `{method, path, body}`. It already covers the operation and body.
- `begin_idempotent` looks up only `(workspace_id, key)` with `FOR UPDATE`.
- On a new key it inserts a `status = 0` row and flushes. Concurrent duplicates are resolved by unique-constraint `IntegrityError`, rollback, and a second lookup.
- `complete_idempotent` writes the final status, body, and headers before the same transaction commits.
- `_replay_or_conflict` replays the stored response when `request_hash` matches and returns `409 IDEMPOTENCY_KEY_REUSED` when it does not.
- The unique key does **not** include actor, method, or path. Two principals in one workspace, or the same key used on two operations, can collide.
- Replaying a create after its record was deleted still returns the original `201` body. This is the stale-create replay defect WP-3 must close.
- TTL is 24 hours. The retention job already purges `idempotency_keys` by `expires_at` **per workspace**.

### 2.4 Current `id_map` and ETL behavior

- `IdMap` is a standalone ORM model in `backend/app/models/identity.py` with no `workspace_id` and no audit columns.
- `backend/app/etl/service.py::_id_map_rows` inserts rows without a workspace.
- `_precheck_id_map` refuses an import if **any** workspace already has the same `(collection, legacy_id)`.
- `cleanup_staging` deletes `id_map` rows by `new_id` **globally**, and deletes templates by ID without a workspace predicate.
- `run_etl` already sets `app.workspace_id` before writing domain rows and `id_map`, so workspace-scoped RLS will work for committed imports.
- `cleanup_staging` also sets `app.workspace_id`, but its `id_map` delete is not scoped today.

### 2.5 Exact meaning of each `id_map` collection

| Collection | Meaning of `new_id` | Resolvable workspace source |
| --- | --- | --- |
| `projects`, `milestones`, `hypotheses`, `experiments`, `experimentRuns`, `snapshots`, `decisions`, `folders`, `papers`, `notebooks`, `files`, `tasks`, `evidence`, `graphNodes`, `graphEdges`, `citations`, `versions`, `comments`, `reviews`, `shares`, `activity`, `notifications`, `trash`, etc. | Primary key of the mapped tenant table | `workspace_id` on that table |
| `projectMembers` | `project_members.id` | `project_members.workspace_id` |
| `notebookEntries` | `notebook_entries.id` | `notebook_entries.workspace_id` |
| `templates` | `templates.id` | `templates.workspace_id`; **system templates have `workspace_id IS NULL` and are unassignable** |
| `documents` | A stable document ID allocated for a legacy document `artifactId`. There is **no `documents` table**. The ID is referenced by `artifact_versions.artifact_id` when `artifact_type = 'document'`. | `artifact_versions.workspace_id` for a matching document version |
| `users` | Global `users.id` | Membership is workspace-specific, while `users` is global. Resolve through `workspace_members` / project references; if the user is reachable from more than one workspace, the mapping is **ambiguous** |

This is the key finding for the backfill: `documents` rows are **not** unassignable by definition, but they resolve through `artifact_versions`, not through a target table. `users` and system `templates` are the genuinely ambiguous/unassignable cases.

### 2.6 Current test baseline

Before WP-3 changes:

- Frontend: **317 passed, 2 skipped**.
- Backend: **508 passed**.
- `ruff`, `mypy`, and `alembic check` pass.

WP-3 must keep the full WP-1 and WP-2 suites green after updating only the expectations that the new schema intentionally changes.

---

## 3. Affected tables and constraints

### 3.1 `id_map`

Current:

```text
columns:    id, collection, legacy_id, new_id, created_at
primary:    id
unique:     (collection, legacy_id)
index:      new_id
rls:        none
```

Proposed:

```text
columns:    id, workspace_id, collection, legacy_id, new_id,
            created_at, created_by, updated_at, updated_by,
            version, deleted_at, deleted_by
primary:    id
foreign key: workspace_id -> workspaces.id ON DELETE CASCADE
foreign key: created_by / updated_by / deleted_by -> users.id ON DELETE SET NULL
unique:     (workspace_id, collection, legacy_id)   -- replaces (collection, legacy_id)
index:      workspace_id; new_id
rls:        enabled and forced; policy tenant_isolation
```

**Decision requested: full tenant contract for `id_map` (recommended).**

Making `IdMap` inherit `TenantMixin` (and removing its duplicate `id`/`created_at` definitions) keeps the schema invariant enforced by `test_schema.py`: every table with `workspace_id` carries the full audit contract. It also makes RLS and cascade cleanup automatic. The alternative — adding only `workspace_id` and teaching `test_schema.py` an exception — avoids six columns but creates a second class of tenant table. For a table that is about to become workspace-owned, the consistent model is preferable.

### 3.2 `idempotency_keys`

Current uniqueness: `(workspace_id, key)`.

Proposed uniqueness: `(workspace_id, actor_id, method, path, key)`.

Proposed new columns:

| Column | Type | Purpose |
| --- | --- | --- |
| `in_progress_until` | `timestamptz NULL` | Short lease for a `status = 0` row. A row whose lease has expired can be reclaimed instead of blocking retries until the 24-hour TTL. |
| `result_id` | `uuid NULL` | The created record for a single-resource create. Used to detect a stale create replay after delete/recreate. `NULL` for batch operations and legacy rows that cannot be derived. |

Existing columns and RLS are retained. No idempotency row is deleted by the migration.

---

## 4. Proposed schema changes (exact intent)

The migration will be one new revision, applied in a single transaction where PostgreSQL permits it.

### 4.1 `id_map` upgrade

1. **Preflight (read-only):** compute, per collection, how many existing rows resolve to exactly one workspace, zero workspaces, or more than one workspace. Abort before any DDL if any row is unassignable or ambiguous. See §6.
2. Add `workspace_id uuid NULL`.
3. Add audit columns:
   - `created_by uuid NULL REFERENCES users(id) ON DELETE SET NULL`
   - `updated_at timestamptz NOT NULL DEFAULT now()`
   - `updated_by uuid NULL REFERENCES users(id) ON DELETE SET NULL`
   - `version integer NOT NULL DEFAULT 1`
   - `deleted_at timestamptz NULL`
   - `deleted_by uuid NULL REFERENCES users(id) ON DELETE SET NULL`
4. Backfill `workspace_id` per §6.
5. Backfill audit defaults for existing rows: `updated_at = created_at`, `version = 1`, `created_by = NULL`, `updated_by = NULL`, `deleted_at = NULL`, `deleted_by = NULL`.
6. Re-run the resolution check; require `count(*) FILTER (WHERE workspace_id IS NULL) = 0`.
7. `ALTER COLUMN workspace_id SET NOT NULL`.
8. Add `workspace_id -> workspaces.id ON DELETE CASCADE`.
9. Create index `ix_id_map_workspace_id`.
10. Drop `uq_id_map_legacy`.
11. Add `uq_id_map_workspace_collection_legacy UNIQUE (workspace_id, collection, legacy_id)`.
12. Enable and force RLS; create policy `tenant_isolation`:
    ```sql
    USING (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)
    WITH CHECK (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)
    ```
13. Update the ORM model to inherit `TenantMixin`.

The existing `new_id` index is retained.

### 4.2 `id_map` downgrade

1. **Preflight:** detect any `(collection, legacy_id)` that now exists in more than one workspace. If found, **abort** with a report. Do not merge, delete, or rewrite mappings.
2. Drop policy `tenant_isolation`; disable RLS.
3. Drop `uq_id_map_workspace_collection_legacy`.
4. Restore `uq_id_map_legacy UNIQUE (collection, legacy_id)`.
5. Drop index `ix_id_map_workspace_id`.
6. Drop the FK on `workspace_id`.
7. Drop audit columns and `workspace_id`.
8. Restore the ORM model to the standalone `IdMap`.

This downgrade preserves data but can fail safely when cross-workspace duplicates exist. That is intentional: the old global uniqueness cannot represent the new multi-workspace data.

### 4.3 `idempotency_keys` upgrade

1. Add `in_progress_until timestamptz NULL`.
2. Add `result_id uuid NULL`.
3. Backfill:
   - `in_progress_until = COALESCE(updated_at, created_at) + interval '5 minutes'` for all rows. For completed rows the value is irrelevant; for `status = 0` it makes the existing stale test row immediately reclaimable.
   - `result_id = (response_body ->> 'id')::uuid` only when:
     - `method = 'POST'`
     - `response_status = 201`
     - `path NOT LIKE '%/batch-mutations'`
     - the value is a valid UUID
   - Otherwise leave `result_id NULL`. This is a best-effort backfill for the 38 existing rows; no row is deleted or rewritten beyond these derived values.
4. Drop `uq_idempotency_keys_workspace_key`.
5. Add `uq_idempotency_keys_scope UNIQUE (workspace_id, actor_id, method, path, key)`.
6. Keep RLS enabled and forced.

No change to `expires_at` or the 24-hour TTL.

### 4.4 `idempotency_keys` downgrade

1. **Preflight:** detect any `(workspace_id, key)` that now exists for more than one `(actor_id, method, path)`. If found, **abort**. Do not silently delete rows.
2. Drop `uq_idempotency_keys_scope`.
3. Restore `uq_idempotency_keys_workspace_key UNIQUE (workspace_id, key)`.
4. Drop `result_id` and `in_progress_until`.

As with `id_map`, the downgrade is data-preserving and fail-closed.

---

## 5. Operation-specific idempotency design

### 5.1 Scope

A logical idempotency record is identified by:

```text
(workspace_id, actor_id, method, path, Idempotency-Key)
```

- `workspace_id` is the authenticated workspace.
- `actor_id` is the authenticated principal, so two users in one workspace cannot collide.
- `method` + `path` make the record operation-specific. A create on `/projects` and a batch on `/batch-mutations` are independent even with the same key text.
- `path` contains the workspace route segment, but `workspace_id` remains an explicit column for RLS and indexes.

`_select_existing` will filter all five fields and keep `FOR UPDATE`.

`request_hash` remains SHA-256 over `{method, path, body}` and is revalidated on every replay. Same scope + different hash → `409 IDEMPOTENCY_KEY_REUSED`. Different scope + same key → independent request; no false reuse.

### 5.2 Concurrency and in-progress lease

A first request inserts `status = 0`, `in_progress_until = now() + 5 minutes`, and the domain write in the same transaction.

If a concurrent request finds an existing row:

- **Hash mismatch:** `409 IDEMPOTENCY_KEY_REUSED`.
- **Completed:** replay the stored response.
- **In progress and lease is live:** `409 CONFLICT` with the existing "still in progress" problem.
- **In progress and lease has expired:** lock the row, take over the lease (`in_progress_until = now() + 5 minutes`), and proceed as the executing request. This prevents a crashed request or the existing stale `c0e89fc1-fresh-key` row from blocking retries for 24 hours. It does not delete the row.

The 5-minute lease is intentionally longer than the WP-2 bounded client timeout. If a legitimate request ever exceeds the lease, the next retry can take over; WP-2's same-key retry then converges on the stored response once the first request commits. The lease is a recovery mechanism, not a substitute for transaction atomicity.

The unique constraint remains the final arbiter for simultaneous inserts. The existing `IntegrityError` → rollback → re-read loop is retained.

### 5.3 Response preservation

`complete_idempotent` continues to store `response_status`, `response_body`, and `response_headers` in the same transaction as the domain write. A completed legitimate retry returns the exact original status, body, and headers, including the original `ETag` and `Location`.

For a single-resource create, `complete_idempotent` will also receive `result_id = record.id`. For batches, `result_id` stays `NULL`.

### 5.4 Stale create replay protection

Before replaying a completed single-create response, `begin_idempotent` (or the create route) will check `result_id`:

- If `result_id` is `NULL` (batch or legacy row), replay as today. Batch replay is the faithful replay of a whole atomic batch; delete/recreate through the batch transport uses a new journal key.
- If the record exists in the same workspace and is not soft-deleted, replay the original response.
- If the record is missing or soft-deleted, **do not replay**. Return a typed `409` problem:
  - new code: `IDEMPOTENCY_REPLAY_STALE`
  - message: the keyed response refers to a record that no longer exists; retry with a new `Idempotency-Key`
  - extra: `{ "key": ..., "resultId": ... }`

This closes the delete-and-recreate hole. The client must use a new key to create a new record, which prevents a stale `201` body from being mistaken for the new record. The frontend already generates `${workspaceId}:${randomUUID()}` per mutation, so normal delete+recreate flows get a new key; the server-side guard protects any client that reuses one.

No automatic "re-execute on stale" behavior is proposed. Re-executing under the same key would make that key have two different successful responses, which violates idempotency. A typed conflict is the safe contract.

### 5.5 Expiration and cleanup

- TTL remains 24 hours (`expires_at = created_at + 24h`).
- `in_progress_until` is a 5-minute execution lease, not the retention period.
- The retention job already purges expired `idempotency_keys` rows per workspace. WP-3 will keep that behavior and add a test proving one workspace's purge does not delete another workspace's rows.
- Expired in-progress rows are reclaimable at the next use and are eventually purged by the same retention job.

### 5.6 WP-1 / WP-2 compatibility

- The batch endpoint keeps one `Idempotency-Key` for the whole ordered batch.
- `_apply_batch` remains a single transaction with the same create/update/delete validation and atomic rollback.
- WP-2 journal recovery, same-key retry, circuit breaker, timeout, and cancellation behavior are unchanged.
- The only frontend-visible change is the new typed `IDEMPOTENCY_REPLAY_STALE` conflict and the stronger server-side scope. Existing success and conflict paths remain compatible.

---

## 6. Tenant-scoped `id_map` design and backfill

### 6.1 Resolution matrix used by preflight and backfill

| Collection(s) | Resolution query | Unassignable when | Ambiguous when |
| --- | --- | --- | --- |
| All mapped tenant collections | `SELECT workspace_id FROM <target_table> WHERE id = new_id` | no row | more than one workspace (should not happen with UUID PKs, but checked) |
| `projectMembers` | `project_members.workspace_id` by `id = new_id` | no row | more than one workspace |
| `notebookEntries` | `notebook_entries.workspace_id` by `id = new_id` | no row | more than one workspace |
| `documents` | `artifact_versions.workspace_id` where `artifact_type = 'document'` and `artifact_id = new_id` | no document version | more than one workspace |
| `templates` | `templates.workspace_id` by `id = new_id` | `workspace_id IS NULL` (system template) | more than one workspace (not possible by PK) |
| `users` | the workspace(s) that can reach the user through `workspace_members` and/or project references | no reachable workspace | more than one reachable workspace |

The target-table list comes from `backend/app/etl/spec.py::MAPPINGS`, plus the explicit special cases above. The migration will not assume every `collection` name is a table name; unknown collections are reported as unassignable rather than guessed.

### 6.2 Preflight and fail-closed behavior

Before any DDL, the migration computes a report:

```text
collection | total | assigned | unassignable | ambiguous
```

If `unassignable > 0` or `ambiguous > 0` for any collection:

- raise a migration error containing the per-collection counts and example `(collection, legacy_id, new_id)` values;
- perform **no** DDL and **no** data changes.

This is the "no automatic merging" rule: an ambiguous user or global template is never assigned to a guessed workspace. An operator must resolve it explicitly outside WP-3. Because the current live `id_map` has **0 rows**, the production-like database currently passes this preflight trivially.

### 6.3 Backfill procedure

In the migration transaction:

1. Run the preflight report.
2. Add `workspace_id` and audit columns.
3. Set `workspace_id` from the resolution matrix.
4. Assert every row has exactly one workspace.
5. Set `NOT NULL`, add FK, swap uniqueness, add RLS.

Representative SQL shape (the implemented migration will use explicit per-collection statements or a `VALUES`-joined resolution table):

```sql
UPDATE id_map AS m
SET workspace_id = t.workspace_id
FROM projects AS t
WHERE m.collection = 'projects'
  AND m.new_id = t.id
  AND m.workspace_id IS NULL;
-- ...one block per mapped tenant table...

UPDATE id_map AS m
SET workspace_id = a.workspace_id
FROM artifact_versions AS a
WHERE m.collection = 'documents'
  AND a.artifact_type = 'document'
  AND a.artifact_id = m.new_id
  AND m.workspace_id IS NULL;
```

For `users`, the resolver first collects the distinct reachable workspaces per `new_id`. A single reachable workspace is assigned; zero or multiple workspaces fail the preflight.

### 6.4 Multi-workspace uniqueness and collisions

- Old rule: one legacy ID per collection globally.
- New rule: one legacy ID per `(workspace, collection)`.
- Two workspaces may now both contain `("projects", "proj_cortical")` with different `new_id` values. That is the intended fix, not a collision.
- Within one workspace, duplicate `(collection, legacy_id)` remains an integrity error.
- Cleanup for one workspace cannot remove another workspace's rows because all deletes are filtered by `workspace_id`.

### 6.5 ETL write, precheck, and cleanup changes

`backend/app/etl/service.py`:

- `_id_map_rows`: add `workspace_id` to every row.
- `_precheck_id_map`: filter by `IdMap.workspace_id == plan/ctx workspace`, so a prior import in workspace A no longer blocks workspace B.
- `cleanup_staging`:
  - delete `IdMap` rows by `workspace_id` (and optionally by `new_id` within that workspace);
  - delete workspace-owned templates by `workspace_id`;
  - keep explicit deletion of this run's system-template IDs, because system templates have `workspace_id IS NULL` and do not cascade. This remains scoped by the IDs allocated by the run, not a global predicate.
  - the workspace delete then cascades any remaining tenant mappings.

`IdMap` reads in ETL and tests must respect RLS or set `app.workspace_id`; the committed ETL path already does.

### 6.6 Ambiguous natural-key matches

The frontend `reconcileIdMap` already reports ambiguous natural-key matches and leaves them unmapped rather than guessing. WP-3 does not change that behavior. On the server, the analogous rule is applied to backfill: an `id_map` row whose `new_id` cannot be assigned to exactly one workspace is reported and blocks the migration instead of being merged or guessed. No natural-key merge is introduced anywhere in WP-3.

---

## 7. Migration test plan

### 7.1 Schema and invariant tests (extend `backend/tests/test_schema.py`)

- `id_map` is now in `TENANT_TABLES`; the count changes from 42 to **43**.
- `id_map` has `workspace_id` and the full audit columns.
- `id_map` has FK to `workspaces`, `ON DELETE CASCADE`.
- `id_map` has unique `(workspace_id, collection, legacy_id)` and no longer has global `(collection, legacy_id)`.
- `id_map` is RLS-enabled, forced, and has exactly one `tenant_isolation` policy.
- `idempotency_keys` has unique `(workspace_id, actor_id, method, path, key)`, `in_progress_until`, and `result_id`.
- Existing RLS tests cover `id_map` through the shared `RLS_TABLES` tuple.

### 7.2 Multi-workspace mapping tests (new/extended integration tests)

- Insert the same `(collection, legacy_id)` in workspace A and workspace B with different `new_id` values; both succeed.
- Insert the same `(workspace, collection, legacy_id)` twice; the second fails with an integrity error.
- Set `app.workspace_id` to A; `id_map` reads see only A. Set to B; see only B. Unset; see none under the RLS test role.
- Delete workspace A; its mappings cascade; workspace B's identical legacy IDs remain.
- ETL committed import in A and a second committed import in B with the same fixture both succeed (precheck is workspace-scoped).
- `cleanup_staging(A)` leaves B's mappings intact.
- Repeated committed import into the **same** workspace is still refused until cleanup (legitimate expectation update in `test_etl_integration.py`).

### 7.3 Idempotency scope tests (extend `backend/tests/test_concurrency_integration.py` and batch tests)

- Same key, same workspace, same actor, same method/path, same body → replay; `idempotency-replayed: true`.
- Same key, same workspace, same actor, same method/path, different body → `409 IDEMPOTENCY_KEY_REUSED`.
- Same key, different actor → independent records.
- Same key, same actor, different path or method → independent records.
- Same key, different workspace → independent records.
- Concurrent duplicate requests: exactly one executes; the other replays or receives the in-progress conflict.
- Expired lease: manually set `in_progress_until` into the past; a retry reclaims and succeeds without deleting the row.
- Live lease: a retry receives the in-progress conflict.

### 7.4 Stale create replay tests

- Create project with key K; delete it; recreate with the same key K and same body → `409 IDEMPOTENCY_REPLAY_STALE`; no duplicate record is created.
- Create project with key K; create a **different** project with a new key; replay K → still returns the original 201 body.
- Soft-delete and hard-delete variants, where the test schema supports both.
- Batch replay remains unchanged and still returns the original stored batch response.
- Frontend transport test proving a normal delete+recreate uses a new key, and a synthetic same-key replay surfaces the typed conflict without corrupting the id map.

### 7.5 Cleanup tests

- Retention purge for workspace A deletes only A's expired idempotency rows; B's rows remain.
- `cleanup_staging` deletes only the staging workspace's `id_map` rows and workspace-owned templates.
- No test deletes live/staging data outside its own fixtures.

### 7.6 Migration/backfill tests

Because the upgrade is data-dependent, the proposal adds a dedicated integration test module, gated by a disposable database URL (for example `RESEARCHOS_MIGRATION_TEST_DATABASE_URL`) so it never touches the live database:

1. Create an empty disposable database.
2. `alembic upgrade e9b2d7c4a110` (pre-WP-3 shape).
3. Seed representative rows for each resolution case:
   - a project mapping resolvable to workspace A;
   - identical legacy IDs in A and B;
   - a `documents` mapping resolvable through `artifact_versions`;
   - a `templates` mapping with a workspace;
   - a `users` mapping reachable from exactly one workspace;
   - a deliberately unassignable row (system template or unreachable user).
4. `alembic upgrade head`; assert every retained row has the correct `workspace_id`, the old unique constraint is gone, the new one exists, and RLS is forced.
5. Seed an unassignable row in a second disposable database; assert the upgrade aborts and the `id_map` shape is unchanged (no `workspace_id` column).
6. Run `alembic downgrade e9b2d7c4a110`; assert the old shape is restored and all rows are preserved. Then seed a cross-workspace duplicate and assert the downgrade aborts without deleting data.
7. Repeat the downgrade/upgrade check for `idempotency_keys` scope collisions.

If a disposable database cannot be provisioned in CI, the same assertions will run against a dedicated temporary schema using a test-only Alembic environment; the test will skip rather than touch `RESEARCHOS_TEST_DATABASE_URL` if it is the shared database.

### 7.7 Regression suites

- Backend: full suite **508 passed** baseline, expected to grow with WP-3 tests.
- Frontend: full suite **317 passed, 2 skipped** baseline, with transport/journal tests still green.
- `ruff`, `mypy`, `alembic check`.
- A final `alembic upgrade head` + `alembic check` against a disposable database, not the live one.

---

## 8. Data-loss, collision, and operational risks

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Unassignable global `id_map` rows | Migration aborts | Preflight fails before DDL; current live table has 0 rows; no row is deleted or guessed. |
| Ambiguous `users` mappings | Migration aborts | Resolve only when exactly one workspace is reachable; otherwise report and stop. |
| System `templates` mappings (`workspace_id IS NULL`) | Migration aborts | Explicitly reported as unassignable; no automatic workspace guess. |
| Cross-workspace duplicate legacy IDs make downgrade impossible under the old unique | Downgrade aborts | Fail-closed preflight; data preserved; operator decides how to proceed. |
| Cross-actor duplicate keys make idempotency downgrade impossible | Downgrade aborts | Same fail-closed preflight; no silent deletion. |
| `ALTER TABLE` locks | Brief write unavailability | `id_map` is 0 rows and `idempotency_keys` is 38 rows; DDL is short. Schedule a maintenance window anyway. |
| Rolling deploy old/new code mismatch | A key might be scoped differently for a short window | Deploy API instances together or drain; the new unique constraint only adds isolation, never widens access. Document the window. |
| RLS hides `id_map` from ETL/tests | ETL writes fail or appear empty | `run_etl` and `cleanup_staging` already set `app.workspace_id`; test helpers will set it; migration runs as owner/superuser. |
| Stale replay guard false positive | A legitimate retry after the record was deleted gets `409` | Typed, actionable conflict; client retries with a new key. The frontend already does this per mutation. |
| Lease takeover allows duplicate execution if a request exceeds 5 minutes | Two executions | Lease is longer than the WP-2 bounded timeout; same-key retry converges; the transaction and unique constraint still prevent duplicate key rows. |
| `result_id` backfill cast failure | Migration aborts | Cast is guarded by UUID validation; invalid values remain `NULL`; no row is deleted. |
| `documents` mappings misread as unassignable | Valid rows block migration | Resolution explicitly uses `artifact_versions(artifact_type='document', artifact_id)`; covered by backfill tests. |
| Retention or cleanup deletes another workspace's rows | Data loss | All deletes gain `workspace_id` predicates; tests cover two workspaces with identical legacy IDs. |
| Local 147 staging workspaces | Accidental cleanup | No migration or test targets them; the live DB is inspect-only for this gate. |

No destructive operation is proposed. The migration adds columns, backfills derived values, swaps uniqueness, and adds RLS/FKs. It does not delete `id_map` rows, idempotency rows, graph edges, citations, or quarantined records.

---

## 9. Post-approval implementation work (not started)

After approval, WP-3 will change:

| File | Change |
| --- | --- |
| `backend/alembic/versions/<new_revision>_wp3_scoped_idempotency_and_id_map.py` | New migration: preflight, backfill, `id_map` tenancy/RLS, idempotency scope/lease/result columns, downgrade guards. |
| `backend/app/models/identity.py` | `IdMap` inherits `TenantMixin`; new unique constraint. |
| `backend/app/models/idempotency.py` | New unique constraint and `in_progress_until` / `result_id` columns. |
| `backend/app/api/concurrency.py` | Five-field lookup, lease takeover, stale `result_id` check, typed stale-replay error. |
| `backend/app/api/resources.py` | Pass the operation scope, pass `result_id` on create completion, wire the stale check. |
| `backend/app/core/errors.py` | Add `IDEMPOTENCY_REPLAY_STALE` (409) mapping/message. |
| `backend/app/etl/service.py` | Workspace-scoped id_map rows, precheck, and cleanup. |
| `backend/tests/test_schema.py` | Tenant count 43; new column/constraint/RLS assertions. |
| `backend/tests/test_concurrency_integration.py` | Scope, lease, and stale replay tests. |
| `backend/tests/test_batch_integration.py` | Batch scope regression tests. |
| `backend/tests/test_etl_integration.py` | Workspace-scoped helpers and repeated-import expectation. |
| `backend/tests/test_retention_integration.py` | Workspace-isolated idempotency purge. |
| `backend/tests/test_migration_wp3.py` (new) | Disposable-DB backfill/downgrade tests. |
| `src/services/cutover/transport.test.ts` (and journal tests if needed) | Prove delete+recreate uses a new key and stale replay surfaces the typed conflict. |
| `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md` | Replace the current global key sketch with the approved five-field scope, lease, stale replay, and workspace-scoped `id_map`. |
| `PHASE_8_1_WP3_REPORT.md` | Final verification report. |

No WP-4 work starts automatically.

---

## 10. Exact verification plan after approval

1. `cd backend && .\.venv\Scripts\python.exe -m alembic upgrade head` against a **disposable** database.
2. `cd backend && .\.venv\Scripts\python.exe -m alembic check`.
3. `cd backend && .\.venv\Scripts\python.exe -m pytest` (full suite; record exact pass/skip counts).
4. `cd backend && .\.venv\Scripts\python.exe -m ruff check .`
5. `cd backend && .\.venv\Scripts\python.exe -m mypy app tests`
6. Frontend: `npm test -- --run` (or the repository's existing test command); record exact pass/skip counts.
7. Migration-specific suite with the disposable database URL.
8. Manual read-only SQL verification against the disposable DB: `id_map` columns, constraints, RLS flags/policy, and two-workspace duplicate legacy IDs.
9. Confirm the live `researchos` database was not migrated or modified during this gate.

The final report will list exact commands, exact results, changed files, migration evidence, and remaining limitations. Browser-to-API E2E cutover remains unverified until the API container is rebuilt in a later authorized step.

---

## 11. Explicit approval request

Please approve or reject the following decisions:

1. **`id_map` becomes a full tenant table** via `TenantMixin` (workspace FK, audit columns, forced RLS, unique `(workspace_id, collection, legacy_id)`), rather than a minimal `workspace_id`-only table.
2. **Idempotency scope** becomes `(workspace_id, actor_id, method, path, key)` with the existing request hash and a 5-minute `in_progress_until` lease.
3. **Stale create replay** returns a typed `409 IDEMPOTENCY_REPLAY_STALE` when `result_id` is missing or soft-deleted; no automatic re-execution.
4. **Backfill is fail-closed**: unassignable or ambiguous `id_map` rows abort the migration before any DDL, with no merge and no deletion. The current live `id_map` has 0 rows, so this gate is expected to pass without manual mapping work.
5. **Downgrades are fail-closed** when the old global uniqueness can no longer represent the data.
6. **Migration tests use a disposable database/schema** and never target the live `researchos` database.

No migration file will be created and no database change will be applied until you explicitly approve this proposal.

**Approval status: APPROVED** (explicit approval received before migration creation).
