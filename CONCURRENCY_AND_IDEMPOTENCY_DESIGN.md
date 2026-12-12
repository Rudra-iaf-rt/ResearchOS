# ResearchOS - Concurrency and Idempotency Design

Phase 7.2 deliverable | December 4, 2026
Scope: how the local demo behaves today and the contract Phase 8 must implement
Status: **design only. No version column, lock, header enforcement, or retry queue was added to the demo.**

Findings addressed or triaged: A-01, E-06, F-05, B-04, B-07, B-09.

---

## 1. Current local behaviour

- `readDb` loads and parses the whole JSON document.
- `mutateDb` loads, runs the updater, validates, serialises, writes the whole document, then reads back.
- There is no tab lock, revision check, or merge.
- Two tabs that mutate the same collection can overwrite each other; the last write wins.
- IDs are client-generated (`uid(prefix)`) with `Math.random()` and `Date.now()`.
- There is no idempotency key; a retried mutation duplicates records.
- The demo does not expose a mutable `version` field. Schema v8 added `workspaceId`, `createdBy`, and `updatedBy`, and most records already have `updatedAt`, but not a monotonic version.

Consequence: the local demo is safe for a single tab with one user, which is its stated scope. It is not safe for concurrent tabs, retries, or multiple users.

---

## 2. Target model

### 2.1 Optimistic concurrency

Every mutable table gets:

```sql
version      integer NOT NULL DEFAULT 1,
updated_at   timestamptz NOT NULL,
updated_by   uuid NOT NULL
```

Read responses include `version` and an `ETag` derived from it. Update/delete requests send `If-Match: "<version>"`.

Server algorithm:

1. Begin transaction.
2. `SELECT ... FOR UPDATE` the row by `(workspace_id, id)`.
3. If `version != If-Match`, return `409 CONFLICT` with the current representation and a `currentVersion` field.
4. Validate payload and permissions.
5. Apply the change, `version = version + 1`, stamp actor/time.
6. Append an audit event in the same transaction.
7. Commit and return the new representation plus `ETag`.

Conflict policy by operation:

| Operation | Policy |
| --- | --- |
| Scalar field update | reject with 409; client shows "changed elsewhere" and offers reload/merge |
| Status transition | reject if the current status is not a legal predecessor; otherwise 409 |
| Additive child create (comment, evidence) | no version check on the parent; create is independent |
| Reorder/reparent | 409 on stale parent or cycle; server validates the tree |
| Delete | 409 if already deleted; idempotent 204 if the same actor retries |

### 2.2 Idempotency keys

All non-idempotent POSTs accept `Idempotency-Key` (a client-supplied opaque value). The server stores:

```sql
idempotency_keys(
  id uuid PRIMARY KEY,
  workspace_id uuid NOT NULL,
  actor_id uuid NOT NULL,
  method text NOT NULL,
  path text NOT NULL,
  key text NOT NULL,
  request_hash text NOT NULL,
  status smallint NOT NULL,          -- 0 in progress, then final HTTP status
  in_progress_until timestamptz,     -- short lease for crash recovery
  result_id uuid,                    -- created record for a single create
  response_status smallint,
  response_body jsonb,
  response_headers jsonb,
  created_at timestamptz NOT NULL,
  expires_at timestamptz NOT NULL,
  UNIQUE (workspace_id, actor_id, method, path, key)
)
```

Rules:

- The scope is `(workspace_id, actor_id, method, path, key)`. Two principals, two operations, or two workspaces cannot collide on the same key text.
- Same scope + same request hash -> return the stored response (success or error).
- Same scope + different request hash -> `409 IDEMPOTENCY_KEY_REUSED`.
- The request hash covers the method, path, and canonical body.
- A first request inserts a `status = 0` row with a five-minute `in_progress_until` lease in the same transaction as the domain write. A concurrent request with a live lease gets `409 CONFLICT`; an expired lease is reclaimed instead of blocking retries for the full TTL.
- A single-resource create stores `result_id`. If that record has since been deleted, replaying the key returns `409 IDEMPOTENCY_REPLAY_STALE` instead of the old `201` body. Batch keys replay the whole stored batch response and have no `result_id`.
- Key TTL is 24 hours; the retention job purges expired rows per workspace.
- The write of the domain change and the idempotency record happen in one transaction.
- Long-running operations (import, export, backup, restore) store the job ID and return `202 Accepted`; polling the job is naturally idempotent.

### 2.2.1 Workspace-scoped ID aliases

`id_map` is tenant-owned and follows the normal audit/RLS contract. Aliases are unique on `(workspace_id, collection, legacy_id)`, so the same source id may exist in two workspaces without colliding. ETL prechecks and cleanup are workspace-scoped, and an alias is never merged or guessed when its target cannot be assigned to exactly one workspace.

### 2.3 Retry semantics

- Safe methods (`GET`, `HEAD`) retry freely with backoff.
- `PUT`/`PATCH`/`DELETE` retry only with `If-Match` and the same body.
- `POST` retries only with the same `Idempotency-Key`.
- The client retries on network error, 429, and 5xx, never on 4xx except 408/409 with user intent.
- Exponential backoff with jitter; cap at 3 attempts for user-initiated writes.

### 2.4 Transactions

- One aggregate write per transaction.
- Cross-aggregate operations (project cascade delete, restore) run in a single transaction with savepoints.
- Audit event insertion is part of the same transaction.
- Outbox pattern for notifications and webhooks: write to `outbox` in the transaction, deliver asynchronously.

---

## 3. Multi-tab behaviour (local interim)

Until Phase 8, the demo can reduce (not eliminate) lost updates:

1. Listen to the `storage` event for `researchos.demo.db.v1` and invalidate TanStack Query caches.
2. Before a mutation, re-read the document and compare a cheap fingerprint (count + latest `updatedAt` per touched collection). If it changed since the page loaded, warn the user.
3. Optionally use `BroadcastChannel` to announce writes.
4. Never auto-merge; show a reload prompt.

These are recommended follow-ups, not implemented in Phase 7.2, because the demo is explicitly single-user and adding write coordination changes product behaviour. They are recorded here so Phase 8 does not inherit the gap silently.

---

## 4. Job idempotency

Import, export, backup, and restore are asynchronous resources:

| Job | Idempotency | Resume |
| --- | --- | --- |
| Import | `Idempotency-Key` on create; job ID for execution | cursor + processed count persisted |
| Export | key on create; content-addressed result | restart is safe |
| Backup | key on create; checksum | restart is safe |
| Restore | key + explicit confirmation token | must not partially apply; transaction or staged tables |
| Webhook delivery | delivery ID + attempt number | retry with backoff; dedupe by event ID |

Restore is the highest-risk operation: it must validate first, then apply atomically, then record an audit event with the manifest checksum and actor.

---

## 5. Conflict resolution UX

- Show which fields changed and by whom (audit actor + time).
- Offer "reload latest", "overwrite with my change" (requires permission and records an audit event), or "merge manually".
- Never silently overwrite on 409.
- For status transitions, show the current status and the legal next states.

---

## 6. Acceptance criteria for Phase 8

- Every mutable table has `version`, `updated_at`, `updated_by`.
- Every update/delete honours `If-Match` and returns 409 with the current entity.
- Every POST honours `Idempotency-Key` and replays the original response.
- Concurrent update tests: two writers, one wins, the loser gets 409 and the data is not corrupted.
- Retry tests: duplicate POST with the same key creates one row.
- Restore tests: a failed restore leaves the workspace unchanged.
- Multi-tab test: a stale tab cannot overwrite a newer write.
- Audit test: every successful write appends exactly one audit event in the same transaction.

---

## 7. Current gaps and disposition

| Gap | ID | Disposition |
| --- | --- | --- |
| Whole-document last-write-wins | A-01, F-05 | Phase 8 optimistic concurrency |
| No version column | E-06 | Phase 8 schema |
| No idempotency keys | E-06 | Phase 8 middleware + table |
| Client-generated IDs | F-06 | Phase 8 server-issued IDs with legacy alias map |
| Merge restore remaps only top-level refs | B-04 | Phase 8 typed reference map |
| Clean restore mixes generations | B-07 | Phase 8 full-replacement transaction |
| Import trusts client status | B-09 | Phase 8 server revalidation |
| Restore preview can crash on bad types | B-10 | Phase 8 schema validation before preview |
| No multi-tab notice | A-01 | Recommended local follow-up |
