# Phase 8 WP-12 - Cutover Runbook

Status: **implemented and rehearsed against a real v8 staging workspace on
December 10, 2026. Backend readiness: NOT READY.** This runbook has been
rehearsed in a controlled staging environment; it has not yet been exercised
with real user traffic. See `PHASE_8_WP12_CUTOVER_REPORT.md` for the A-L
verification record.

Companion documents: `PHASE_8_MIGRATION_ROADMAP.md` (S12), 
`PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md` (WP-12), 
`DATA_MIGRATION_STRATEGY.md`, and `PHASE_8_WP11_DUAL_RUN_SHADOW_REPORT.md`.

---

## 1. Purpose and scope

WP-12 makes the server authoritative for writes **behind a feature flag**, while
keeping the local database as the durable read mirror. The server is never
reached unless the flag and its configuration are complete. Rolling back is a
single flag flip; local reads and writes then behave exactly as before.

What cutover covers:

- The 20 writable generic v1 collections: `projects`, `folders`, `milestones`,
  `tasks`, `notebooks`, `notebookEntries` (synthetic, flattened from notebook
  entries), `papers`, `files`, `experiments`, `experimentRuns`, `hypotheses`,
  `evidence`, `decisions`, `snapshots`, `graphNodes`, `graphEdges`, `activity`,
  `researchLog`, `notifications`, and `templates`.
- Read-only `trash` (the server creates its own trash row on soft delete; the
  client never writes it).

What cutover does **not** cover (these stay local-only and are documented as not
cut over):

- Collaboration: `shares`, `shareLinks`, `shareInvitations`, `reviews`,
  `comments`, `members`, `memberInvitations`.
- History: `versions`, `citations`.
- Data jobs: `importJobs`, `exportJobs`, `backupManifests`.
- Integrations: `integrations`, `apiKeys`, `webhooks`, `webhookDeliveries`,
  `integrationSyncJobs`, `integrationExternalRecords`.

These local-only collections never block a local write and are not sent to the
server by this work package. They are a later cutover step, not S13 decommission.

---

## 2. Feature flags and configuration

Cutover is **off by default**. It turns on only when the flag is truthy **and**
both a base URL and a workspace id are present. A half-configured deploy stays
local.

| Variable | Required | Purpose |
| --- | --- | --- |
| `VITE_SERVER_AUTHORITATIVE` (alias `VITE_CUTOVER_WRITE`) | Yes | Truthy (`1`, `true`, `yes`, `on`) enables write-through. |
| `VITE_CUTOVER_BASE_URL` (or `VITE_API_BASE_URL`) | Yes | API origin, e.g. `https://api.example.com`. Trailing slashes trimmed. |
| `VITE_CUTOVER_WORKSPACE_ID` (or `VITE_WORKSPACE_ID`) | Yes | Server workspace UUID the client writes into. |

Behavior of `readCutoverConfig()`:

| Input | Result |
| --- | --- |
| Flag absent / falsey | `enabled: false`, reason "cutover flag is off". |
| Flag on, no base URL | `enabled: false`, reason "no base URL is configured". |
| Flag on, no workspace | `enabled: false`, reason "no workspace id is configured". |
| Flag on, both present | `enabled: true`, trimmed `baseUrl` and `workspaceId`. |

The cutover module is imported lazily from `src/services/transport/index.ts`,
only when the flag is fully configured. A default install keeps the pre-cutover
import graph and issues no network request.

`cutoverStatus()` reports `{ mode: "local" | "server", config }` without creating
a transport or performing I/O; use it to confirm the active mode.

---

## 3. Pre-flight checklist

Run these before enabling the flag for a workspace.

1. **Server health.** `GET /api/v1/health` returns `status: ok`;
   `GET /api/v1/readiness` returns `status: ready` with database up.
2. **Migrations.** `alembic check` reports "No new upgrade operations detected."
   at the expected head (`e9b2d7c4a110` in this build).
3. **Workspace exists and is migrated.** The target workspace must already
   contain the rows the client will update/delete. WP-10 ETL produces this
   staging workspace for a rehearsal; production uses the real migrated
   workspace.
4. **Backup.** Capture a full v8 backup of the local database and record its
   checksum before enabling cutover. Store it outside the app data directory.
5. **Identity mapped.** The client pairs each local row to a server row by
   natural key (with canonical-content fallback) into
   `researchos.cutover.idmap.v1:<workspaceId>`. Rows with no server identity are
   reported as ambiguous and are **not** written; an update/delete with no
   identity aborts before any request.
6. **Rehearse first.** Use a throwaway staging workspace, not a production
   workspace, for the first enablement. The rehearsal in section 12 documents the
   expected shape.

If pre-flight fails, do not enable the flag. With the flag off the app remains
fully usable on local storage.

---

## 4. Enable cutover (rehearsal or production)

1. Confirm all pre-flight checks in section 3.
2. Set the three variables from section 2 in the frontend environment
   (`.env` for a local run, or the deployment's environment configuration).
3. Rebuild/redeploy the frontend so Vite exposes the new `VITE_*` values.
4. Load the app and confirm `cutoverStatus().mode === "server"` (or observe the
   first write in the server access log).
5. Perform one low-risk write (for example, edit a project description) and
   confirm:
   - the server access log shows `PATCH .../projects/<id>` with `200`;
   - the local mirror still contains the updated row after reload.
6. Watch monitoring (section 6) for the write window.

Expected write sizes are small: a create is one `POST`, an update is one `PATCH`
with only the changed fields, a soft/hard delete is one `DELETE`. The client
lazily reconciles the id map on the first mutation (one `GET` per writable
collection).

---

## 5. Write path behavior

A mutation runs against a **clone** of the local database. The clone is diffed,
the server is written first, and only on success is the clone committed to the
local mirror. A server failure throws and leaves the previous mirror untouched.

| Operation | Local trigger | Server call | Notes |
| --- | --- | --- | --- |
| Create | New row in a writable collection | `POST /api/v1/workspaces/{ws}/{path}` with `Idempotency-Key: {ws}:{collection}:{localId}` | Parent rows are created before children (ordering by spec). New server id/version stored in the id map. |
| Update | Content fields changed | `PATCH .../{path}/{serverId}` with `If-Match: "<version>"`, payload = changed fields only | Version from the id map; bumped from the response. Audit-only changes (e.g. `updatedAt`) are ignored. |
| Delete | Row removed **or** `deletedAt` set | `DELETE .../{path}/{serverId}` with `If-Match: "<version>"` | Maps to server soft delete. The local row keeps `deletedAt`; the mapping is dropped. |
| No-op update | Nothing content-relevant changed | none | Counted as `skipped`. |
| Restore soft-deleted | `deletedAt` cleared | none | **Unsupported**: the server has no undelete. The mutation throws `CutoverUnsupportedError`. |

Field handling:

- Only spec-declared content fields are sent; identity/audit fields
  (`id`, `workspaceId`, `createdBy`, `updatedBy`, `version`, `deletedAt`, …) are
  server-owned.
- **Date fields** are truncated to `YYYY-MM-DD` (the API accepts day granularity;
  local values are often ISO timestamps).
- **Foreign keys** are remapped from local ids to the server ids in the id map;
  a referenced identity that is missing (or not part of the same plan) aborts the
  whole mutation before any request.

---

## 6. Monitoring during the write window

Watch these signals for the duration of the window (roadmap S12).

| Signal | Where | Healthy | Investigate when |
| --- | --- | --- | --- |
| HTTP errors | Server access log / error log | Only expected 2xx | Any 5xx, repeated 4xx other than 409/428 |
| Concurrency conflicts | `409 VERSION_CONFLICT` count | 0 or occasional, resolved by reload | Rising 409s for the same rows |
| Missing preconditions | `428 PRECONDITION_REQUIRED` | 0 | Any (client bug) |
| Cutover errors | Client console / `CutoverHttpError` | 0 | Any |
| Id-map ambiguity | `cutover_idmap_ambiguous` warning | None, or known rows | New ambiguity (a local row silently cannot sync) |
| Write plan | `cutover_write_plan` info log | Creates/updates/deletes match user intent | Unexpected deletes or bulk creates |
| Audit volume | `audit_events` count per workspace | Roughly one event per successful write | Spikes, missing events, or writes with no audit |
| Divergence | Re-run the WP-11 shadow and/or `transport.reconcile()` | 0 differences on compared content | Any new difference |

Audit-volume sanity query (read-only):

```sql
select count(*) from audit_events
where workspace_id = '<workspace-uuid>';
```

Compare the delta against the number of writes you expect from the access log.
The local mirror is the durable fallback: if the server becomes unavailable,
roll back (section 7) and keep working locally.

---

## 7. Rollback (one flag flip)

Rollback returns the app to local-authoritative mode. It requires no migration
and no data repair for the **local** database, which already holds every row.

1. Set `VITE_SERVER_AUTHORITATIVE` (and `VITE_CUTOVER_WRITE`) to `false` (or
   unset them). Optionally clear the base URL / workspace as well.
2. Rebuild/redeploy the frontend.
3. Confirm `cutoverStatus().mode === "local"` and that a write no longer produces
   a server request.
4. Verify the local mirror still shows all previously cut-over rows, including
   the latest updates and any soft-deleted rows.

Properties of rollback:

- The local mirror is written **before** returning from a successful mutation, so
  after a rollback the local database contains every write the server accepted.
- Rollback itself issues no server request. The rehearsal confirmed server counts
  and request count were unchanged across the rollback step.
- Writes made **while cutover is off** are local-only and will not exist on the
  server. If you later re-enable cutover, reconcile (section 8) so those local
  rows can be paired before further writes.

---

## 8. Reconcile after re-enabling

`transport.reconcile()` re-reads the writable collections and rebuilds the id
map from natural keys. Re-run it after any of:

- a rollback window that produced local-only writes;
- a bulk import or restore;
- an id-map ambiguity warning.

Reconciliation pairs local rows to server rows by natural key, storing server
id + version into `researchos.cutover.idmap.v1:<workspaceId>`. Ambiguous natural
keys are reported and left unpaired rather than guessed; unpair future
update/delete by running `reconcile()` after resolving the duplicate.

---

## 9. Removing a rehearsal staging workspace

A committed WP-10 staging workspace is disposable. To remove it (local
development only), delete the workspace, its ETL-created templates, and the
`id_map` rows in one transaction. `audit_events` is append-only, so disable its
guard trigger for the transaction and re-enable it before committing:

```sql
begin;
alter table audit_events disable trigger audit_events_append_only;
delete from workspaces where id = '<staging-workspace-uuid>';
delete from templates where id in
  (select new_id from id_map where collection = 'templates');
delete from id_map;
alter table audit_events enable trigger audit_events_append_only;
commit;
```

Verify afterwards: staging workspace `0`, `id_map` `0`, global templates `0`.
Never run this against a workspace that holds real user data.

---

## 10. Unsupported and out-of-scope operations

- **Restoring a soft-deleted record** during cutover is unsupported. The server
  has no undelete; clearing `deletedAt` locally raises `CutoverUnsupportedError`.
  Roll back, restore through a supported server flow when one exists, or use the
  local mirror. Record this as a known limitation, not a silent failure.
- **Hard-deleting a server row** is not exposed; deletes are soft.
- **Collaboration, versions/history, data jobs, and integrations** stay local and
  are not written to the server by cutover.
- **Server-authoritative reads** are not implemented; reads always come from the
  local mirror. The WP-11 shadow remains the read-parity check.

---

## 11. Troubleshooting

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Flag set but mode stays `local` | Missing base URL or workspace | Set both; check `readCutoverConfig()` reason. |
| `CutoverMappingError` before any request | A referenced local id has no server identity | Run `reconcile()`; ensure the parent row exists on the server. |
| Repeated `409 VERSION_CONFLICT` | Another writer advanced the row | Reload the row, reconcile, retry. |
| `428 PRECONDITION_REQUIRED` | Client sent update/delete without `If-Match` | Client bug; do not enable until fixed. |
| `CutoverUnsupportedError` on restore | Cleared `deletedAt` | Restoring soft-deleted rows is unsupported (section 10). |
| Server down mid-window | Network/API outage | Flip the flag to local (section 7); local keeps working. |
| Ambiguous natural keys | Duplicate titles/names on one side | Resolve duplicates, then `reconcile()`. |
| Local row updated but not on server | Cutover was off for that write | Expected after rollback; reconcile before re-enabling. |

---

## 12. Rehearsal record (December 10, 2026)

Controlled real-server rehearsal against a fresh WP-10 staging workspace.

| Item | Value |
| --- | --- |
| Server | local uvicorn `127.0.0.1:8011`, development principal |
| Database | PostgreSQL 16 at `localhost:55432`, head `e9b2d7c4a110` |
| Staging workspace | `01a25e76-a0a7-76a2-8dfa-97f8e042f256` |
| Fixture | `backend/tests/fixtures/v8_workspace_backup.json` (12/12 checks, 42 known warnings) |
| Steps | create, update, soft-delete, rollback, mirror, cleanup — all `ok` |
| Requests / writes | 50 / 11 |
| Creates / updates / deletes | 4 / 3 / 4 |
| Conflicts / errors | **0 / 0** |
| Rollback | server counts unchanged; request count unchanged; local mirror retained all writes |
| Cleanup | 3 active rows removed, 0 errors (the soft-deleted task was already off the id map) |
| Report | `wp12_cutover_report.json` |
| Staging cleanup | workspace `0`, `id_map` `0`, global templates `0` |

The rehearsal wrote only rows it created itself, verified them through the v1
API, demonstrated rollback with no server traffic, and removed what it could. It
never touched ETL-imported rows. This is a controlled rehearsal, **not** a
real-user window.
