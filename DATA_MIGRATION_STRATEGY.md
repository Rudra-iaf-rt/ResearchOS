# ResearchOS - Data Migration Strategy

Phase 7.0 audit deliverable | Updated December 4, 2026 with the Phase 7.1 v8 implementation
Source: `localStorage["researchos.demo.db.v1"]`, schema **v8** in the local demo
Target: proposed PostgreSQL schema behind `/api/v1`

Status: **The local v8 tenancy/audit backfill is implemented and tested. The relational ETL below remains a strategy; no PostgreSQL migration, backend, or cutover has been executed.**

Finding IDs refer to `TEST_COVERAGE_AND_RISK_REGISTER.md`.

---

## 1. Executive summary

The current database is a single JSON document with one user, one workspace, and the Phase 1–6 collections. It is internally consistent for the seeded demo but has three properties that make a naive migration unsafe:

1. **No tenant key on core entities.** Projects, tasks, notebooks, papers, files, graph nodes, and citations had no `workspaceId` before Phase 7.1.
2. **No audit/version fields.** Most entities cannot answer who created or changed them, or detect concurrent updates.
3. **Embedded structures and missing bytes.** Notebook HTML, parameters, manifests, provider config, and comment anchors are embedded JSON; file content does not exist.

The migration must therefore be a **normalising ETL with an explicit tenancy backfill**, not a JSON dump into PostgreSQL.

Recommended approach:

- Treat the v8 JSON document as the immutable source of truth for the migration.
- Export a **complete** snapshot; Phase 7.1 fixed the incomplete-export gap (B-02) for the 38 workspace collections.
- Validate and transform into staging tables.
- Run a dry run with count/checksum reconciliation.
- Cut over once, with a pre-cutover local export retained.
- Never write back to `localStorage` during migration.

---

## 1A. Phase 7.1 local v8 migration (implemented)

The local schema now includes the tenant/audit fields the relational target needs. This is the bridge step, not the full ETL.

| Property | Implementation |
| --- | --- |
| Version | `CURRENT_VERSION = 8`; `DEMO_DB_VERSION` exports 8 |
| Storage key | `researchos.demo.db.v1` unchanged |
| Fields | `workspaceId`, `createdBy`, `updatedBy` added only when missing |
| Scope | All workspace-owned collections, including projects, tasks, notebooks, library, files, reasoning, collaboration, integrations, jobs, trash, and notifications |
| System templates | Global; deliberately not stamped with `workspaceId` |
| Fallback user | Existing `createdBy`/owner/author/uploader/requester/reviewer, else `db.user.id`, else `user_unknown` |
| Idempotency | Re-running on v8 fills only missing fields and does not rewrite existing provenance |
| Atomicity | The upgraded document is written once; a write failure throws `MigrationError` and leaves the stored v7 value intact |
| Forward/corrupt data | Returned as an in-memory seed without overwriting the stored document |
| Tested paths | v1 → … → v8 and v7 → v8, including ID/user preservation and idempotency |

The relational plan below still applies to Phase 8: the local v8 fields are a convenience for the browser demo and a rehearsal of the backfill, not a substitute for server-side tenancy, constraints, or audit history.

---

## 2. Source inventory

Top-level keys in `ResearchDatabase` (`src/types/index.ts:1149-1200`):

| Category | Collections |
| --- | --- |
| Singleton | `version`, `user`, `workspace`, `preferences`, `analytics` |
| Core work | `projects`, `tasks`, `milestones`, `notebooks`, `papers`, `files`, `folders` |
| Activity | `activity`, `researchLog`, `notifications` |
| Graph | `graphNodes`, `graphEdges`, `citations` |
| Reasoning | `experiments`, `experimentRuns`, `hypotheses`, `evidence`, `decisions`, `snapshots`, `versions` |
| Collaboration | `shares`, `shareLinks`, `shareInvitations`, `reviews`, `comments`, `members`, `memberInvitations` |
| Integration | `integrations`, `apiKeys`, `webhooks`, `importJobs`, `trash` |
| Productivity | `templates` |
| Phase 6 | `integrationSyncJobs`, `integrationExternalRecords`, `exportJobs`, `backupManifests`, `webhookDeliveries` |

**Phase 7.1 (v8)** adds no top-level collections. It backfills optional `workspaceId`, `createdBy`, and `updatedBy` on every workspace-owned array record. System templates stay global. `analytics` remains derived, and `user`, `workspace`, and `preferences` remain singletons.

### 2.1 Source integrity rules

- `version` must be `8` for the current local schema. Reject future versions (B-06) and quarantine corrupt JSON without overwriting it.
- Every array must be an array; reject non-arrays with a field-level error.
- IDs must match the expected prefix for their type (for example `proj_`, `nb_`, `exp_`). Do not assume uniqueness across types; validate per collection.
- Foreign keys must resolve within the same workspace, except where a nullable relationship is intentional (`projectId`, `folderId`, `hypothesisId`).
- Deleted records: the current database only has `trash`; there is no `deletedAt` on core records. Treat trash as a snapshot collection, not as live rows.
- Ownership is optional for backward compatibility. A record without `workspaceId` is treated as belonging to the active workspace; an explicit foreign `workspaceId` must be rejected at the service boundary.

---

## 3. Target schema overview

Recommended PostgreSQL 15+ schema. Table names are singular snake_case. All tenant tables include the audit block:

```sql
workspace_id uuid not null references workspaces(id),
created_by   uuid references users(id),
updated_by   uuid references users(id),
created_at   timestamptz not null default now(),
updated_at   timestamptz not null default now(),
deleted_at   timestamptz,
version      integer not null default 1
```

### 3.1 Core tables

| Target table | Source | Key columns | Notes |
| --- | --- | --- | --- |
| `users` | `user` + `members` | `id`, `email`, `name`, `initials`, `institution`, `avatar_color` | One row per person who can authenticate |
| `workspaces` | `workspace` | `id`, `name`, `slug`, `created_at` | One row today |
| `workspace_members` | `members`, `memberInvitations` | `workspace_id`, `user_id`, `role`, `status`, `invited_by` | Role is the workspace role |
| `user_preferences` | `preferences` | `user_id`, `workspace_id`, `theme`, `reduce_motion`, `getting_started_dismissed_at`, ... | JSONB for extensibility |
| `projects` | `projects` | `id`, `workspace_id`, `title`, `status`, `progress`, `start_date`, `target_date`, `owner_user_id`, `accent` | `members` becomes `project_members` |
| `project_members` | `project.members[]` | `project_id`, `user_id`, `role` | Normalise embedded people |
| `tasks` | `tasks` | `id`, `workspace_id`, `project_id`, `milestone_id`, `parent_task_id`, `assignee_user_id`, `status`, `priority`, `due_date` | Self-referencing tree |
| `milestones` | `milestones` | `id`, `workspace_id`, `project_id`, `status`, `due_date`, `progress` | - |
| `notebooks` | `notebooks` | `id`, `workspace_id`, `project_id`, `author_user_id`, `title` | Entries in child table |
| `notebook_entries` | `notebook.entries[]` | `id`, `notebook_id`, `position`, `title`, `content_html`, `content_format` | `content_format = 'tiptap-html-v1'` |
| `papers` | `papers` | `id`, `workspace_id`, `project_id`, `doi`, `external_id`, `title`, `year`, `journal`, `read_status` | `authors` and `tags` in child tables |
| `paper_authors` | `paper.authors[]` | `paper_id`, `position`, `name` | Or a normalised `authors` table |
| `paper_tags` | `paper.tags[]` | `paper_id`, `tag` | - |
| `files` | `files` | `id`, `workspace_id`, `project_id`, `folder_id`, `name`, `kind`, `size`, `mime_type`, `sha256`, `object_key`, `uploaded_by` | Object storage required for bytes |
| `folders` | `folders` | `id`, `workspace_id`, `project_id`, `parent_id`, `name` | Self-referencing tree |

### 3.2 Activity and graph

| Target table | Source | Notes |
| --- | --- | --- |
| `activity_events` | `activity` | Keep `actor_user_id`, `workspace_id`, `project_id`, `category`, `artifact_type`, `artifact_id`, `created_at`; capped source may be incomplete |
| `research_log_entries` | `researchLog` | `workspace_id`, `user_id`, `project_id`, `mode`, `duration_minutes`, `occurred_at`; keep `activity_event_id` |
| `notifications` | `notifications` | `workspace_id`, `user_id`, `kind`, `read_at`; source cap 80 |
| `graph_nodes` | `graphNodes` | `id`, `workspace_id`, `type`, `label`, `status`, `metadata jsonb`; positions are view state |
| `graph_edges` | `graphEdges` | `id`, `workspace_id`, `from_node_id`, `to_node_id`, `type`; enforce no self-loop/duplicate |
| `citations` | `citations` | `id`, `workspace_id`, `from_paper_id`, `to_paper_id`, `context` |

### 3.3 Reasoning

| Target table | Source | Notes |
| --- | --- | --- |
| `experiments` | `experiments` | `workspace_id`, `project_id`, `hypothesis_id`, `status`, `owner_user_id` |
| `experiment_parameters` | `experiment.parameters[]` | `experiment_id`, `position`, `key`, `value`, `unit`; unique `(experiment_id, lower(key))` |
| `experiment_runs` | `experimentRuns` | `workspace_id`, `experiment_id`, `project_id`, `run_number`, `status`, `started_at`, `completed_at`, `parameters jsonb`, `metrics jsonb`, `logs` |
| `hypotheses` | `hypotheses` | `workspace_id`, `project_id`, `research_question`, `statement`, `status`, `owner_user_id` |
| `evidence` | `evidence` | `workspace_id`, `hypothesis_id`, `stance`, `description`, `artifact_type`, `artifact_id` |
| `decisions` | `decisions` | `workspace_id`, `project_id`, `status`, `owner_user_id`, `context`, `decision` |
| `decision_alternatives` | `decision.alternatives[]` | `decision_id`, `position`, `label`, `rationale`, `selected` |
| `decision_artifacts` | `decision.artifacts[]` | `decision_id`, `artifact_type`, `artifact_id` |
| `snapshots` | `snapshots` | `workspace_id`, `project_id`, `label`, `doi`, `created_by` |
| `snapshot_manifest_entries` | `snapshot.manifest[]` | `snapshot_id`, `artifact_type`, `artifact_id`, `version_ref`, `title` |
| `artifact_versions` | `versions` | `workspace_id`, `artifact_type`, `artifact_id`, `version_number`, `label`, `summary`, `content`, `data jsonb`; unique `(artifact_type, artifact_id, version_number)` |

### 3.4 Collaboration and integration

| Target table | Source | Notes |
| --- | --- | --- |
| `shares` | `shares` | Unique `(artifact_type, artifact_id, user_id)`; one owner |
| `share_links` | `shareLinks` | Token hash, expiry, access |
| `share_invitations` | `shareInvitations` | Email, role, status, expiry |
| `reviews` | `reviews` | `workspace_id`, `project_id`, `artifact_type`, `artifact_id`, `requester_user_id`, `reviewer_user_id`, `status` |
| `comments` | `comments` | `workspace_id`, `artifact_type`, `artifact_id`, `parent_id`, `author_user_id`, `body`, `anchor jsonb` |
| `integrations` | `integrations` | Provider, status, config JSONB (secrets redacted), `connected_by` |
| `api_keys` | `apiKeys` | Prefix, last four, **hash**, scopes, expiry, revoked_at |
| `webhooks` | `webhooks` | URL, events, enabled, signing secret (encrypted) |
| `import_jobs` | `importJobs` | Source, file name, status, mapping, summary, created_by |
| `import_records` | `importJob.records[]` | `job_id`, `status`, `mapped jsonb`, `values jsonb`, `messages` |
| `trash_items` | `trash` | Artifact snapshot JSONB, expires_at; or per-table `deleted_at` |
| `templates` | `templates` | `workspace_id`, `kind`, `name`, `definition jsonb`, `system` |
| `integration_sync_jobs` | `integrationSyncJobs` | Provider, kind, status, counts |
| `integration_external_records` | `integrationExternalRecords` | Provider, external ID, linked artifact |
| `export_jobs` | `exportJobs` | Scope, format, status, manifest, bytes |
| `backup_manifests` | `backupManifests` | Schema version, checksum, collections, bytes |
| `webhook_deliveries` | `webhookDeliveries` | Webhook, event, status, attempts, response |

---

## 4. Transformation rules

### 4.1 Tenancy backfill

Today there is exactly one workspace. Every core record is assigned:

```text
workspace_id = <current db.workspace.id>
```

Do not invent additional workspaces. Do not use a client-supplied workspace. Record the source workspace ID in an `import_aliases` table so a future multi-workspace migration can remap.

If a record already has a `workspaceId` (experiments, comments, shares, etc.), verify it equals the current workspace. If not, **reject the row** and report it; do not silently rewrite (B-03).

### 4.2 User and people mapping

- `db.user` → `users` + `workspace_members(role='owner')`.
- `db.workspace` → `workspaces`.
- `members[].userId` → `users`; `members[].role` → `workspace_members.role`.
- Embedded `Person` objects in projects/tasks/activity → resolve by `person.id` to `users`; if no account exists, create a `people` record (non-authenticating) or keep a denormalised display row. Recommended: `users` only for authenticating people; `people` for historical authors.
- `project.owner` → `projects.owner_user_id`; `project.members[]` → `project_members`.

### 4.3 IDs

- Preserve source IDs as `legacy_id` text on each row for traceability.
- Generate new UUIDv7 primary keys, or preserve source IDs if the format is acceptable. Recommendation: preserve source IDs in v1 to keep URLs stable, and add `legacy_id` for cross-system mapping.
- Never preserve a client-generated ID as an authorization token.

### 4.4 Dates

- ISO timestamps → `timestamptz` (UTC).
- Date-only fields (`dueDate`, `startDate`, `targetDate`) → `date`.
- `createdAt`/`updatedAt` missing on core records: use the earliest plausible source (seed date, related activity, migration timestamp) and mark `inferred = true` in the audit table.
- Do not shift dates by timezone during migration.

### 4.5 HTML and JSON

- Notebook `entries[].content` → `text` with `content_format='tiptap-html-v1'`.
- Parse via the same TipTap schema or a sanitizer at render time; do not strip formatting during migration.
- Store `anchor`, `metadata`, `parameters`, `metrics`, `config`, `definition`, `mapping`, `originalValues` as JSONB.
- Add JSON Schema or Zod validation per JSONB column.
- Index searchable fields (notebook title/plain text, paper title/abstract, project title/description).

### 4.6 Secrets

- `apiKeys`: source has no full token. Create `key_hash = NULL` and `legacy_prefix/last_four`; keys remain nonfunctional until reissued.
- `integrations.config`: copy public fields; copy `secretLastFour` only; do not invent secrets.
- `webhooks`: source has no signing secret; generate one at migration and store encrypted.
- `backupManifests.checksum`: preserve as `legacy_checksum`; recompute a new checksum at export time.

### 4.7 Trash and deletion

Choose one policy before migration:

- **Snapshot policy (current):** keep `trash_items` with the serialized artifact and `expires_at`.
- **Row policy (recommended):** add `deleted_at` to each table and move trash snapshots into an audit table. Restoring clears `deleted_at`.

Do not lose the current trash contents. A project deletion may have left dangling children (B-01); the migration must report them rather than fabricate a parent.

### 4.8 Files

- Metadata migrates as rows.
- `object_key`, `sha256`, `mime_type`, and `size` are null/zero until bytes are uploaded.
- Mark `content_status = 'metadata_only'` and show that in the UI.
- A future backfill can attach bytes by matching name/size/hash, but do not claim recovery that cannot be verified.

---

## 5. Migration phases

### Phase M0 - Freeze and prepare

1. Fix the completeness gap (B-02): export every collection and every singleton.
2. Add a `schemaVersion` + per-collection checksum to the export.
3. Freeze writes during the final export; display a maintenance notice.
4. Back up the raw localStorage value to a file and a quarantine key.
5. Record counts, byte size, and checksums.

### Phase M1 - Build the ETL

1. Define TypeScript/Zod source schemas and target DTOs.
2. Build readers for each collection.
3. Build transformers with per-record error collection.
4. Build loaders into staging tables.
5. Do not write production tables yet.

### Phase M2 - Dry run

1. Run ETL against the real export into staging.
2. Reconcile:
   - source count vs staged count per collection;
   - source checksum vs canonicalized staged checksum (order-independent);
   - foreign-key orphan count (must be zero or explicitly allowlisted);
   - tenancy: every row has the expected workspace;
   - duplicates: IDs, emails, share uniqueness, version numbers.
3. Produce a report of skipped/rejected rows with reasons.
4. Fix transformers and repeat until reconciliation is clean.

### Phase M3 - Application integration

1. Implement `/api/v1` reads against staging/production tables.
2. Dual-read (local vs API) behind a feature flag for one workspace.
3. Compare payloads field by field; record differences.
4. Switch writes to the API only after reads match.
5. Keep the local client for tests and demos.

### Phase M4 - Cutover

1. Maintenance window; stop local writes.
2. Final complete export + checksum.
3. Run ETL into production with a transaction per collection group.
4. Run reconciliation and a smoke suite (auth, projects, notebooks, graph, import, export, restore).
5. Point the app at `/api/v1`.
6. Keep the local export available read-only for 30 days.

### Phase M5 - Verification and cleanup

1. Verify every route renders from the API.
2. Verify counts and sample records for each collection.
3. Verify permissions with the role matrix.
4. Verify backup/restore round-trip on the new store.
5. Remove localStorage writes only after sign-off.
6. Archive the migration report and source export.

---

## 6. Reconciliation queries

### 6.1 Count reconciliation

```sql
select 'projects' as collection, count(*) from projects
union all select 'tasks', count(*) from tasks
union all select 'notebooks', count(*) from notebooks
-- ... one row per collection
order by collection;
```

Compare with the source manifest. A mismatch is a hard failure unless the row is documented as rejected.

### 6.2 Orphan checks

```sql
-- tasks pointing at a missing project (project_id is nullable by design)
select count(*) from tasks t
left join projects p on p.id = t.project_id
where t.project_id is not null and p.id is null;

-- experiments pointing at a missing project
select count(*) from experiments e
left join projects p on p.id = e.project_id
where p.id is null;

-- comments/reviews pointing at missing artifacts
select count(*) from comments c
left join projects p on c.artifact_type = 'project' and p.id = c.artifact_id
left join notebooks n on c.artifact_type = 'notebook' and n.id = c.artifact_id
left join experiments e on c.artifact_type = 'experiment' and e.id = c.artifact_id
left join decisions d on c.artifact_type = 'decision' and d.id = c.artifact_id
where coalesce(p.id, n.id, e.id, d.id) is null;
```

Run the equivalent for shares, share links/invitations, reviews, evidence, snapshot manifest entries, decision artifacts, and versions.

### 6.3 Tenancy checks

```sql
select 'projects' as table_name, count(*) from projects where workspace_id is null
union all select 'tasks', count(*) from tasks where workspace_id is null
-- ...
```

Every count must be zero for tenant tables.

### 6.4 Duplicate checks

```sql
select artifact_type, artifact_id, version_number, count(*)
from artifact_versions
group by 1,2,3 having count(*) > 1;

select artifact_type, artifact_id, user_id, count(*)
from shares group by 1,2,3 having count(*) > 1;
```

---

## 7. Rollback plan

| Failure point | Action |
| --- | --- |
| ETL validation fails | Abort before writing; source is untouched |
| Staging reconciliation fails | Truncate staging; fix transformers; rerun |
| Production load partially fails | Roll back the transaction; keep source export; no app switch |
| App integration regressions | Feature flag back to the local client; source export remains |
| Post-cutover data issue | Restore the pre-cutover export into a scratch schema, compare, and replay |

The source JSON is read-only during migration. Never delete it until the new store has passed verification and a retention period.

---

## 8. Risks and mitigations

| Risk | Severity | Mitigation |
| --- | --- | --- |
| Incomplete source export (B-02) | P1 | Fix export completeness before M1; compare key sets |
| Missing tenant keys (C-02) | P1 | Explicit backfill + check constraints + RLS |
| Silent local save failure (B-05) | P1 | Make writes fail loudly before freezing |
| Dangling project children (B-01) | P1 | Report and decide: cascade, reparent, or block |
| Embedded HTML/JSON loss | P2 | Preserve bytes, add `content_format`, validate JSONB |
| Duplicate/ambiguous people | P2 | Resolve by email/ID; keep a manual review list |
| Missing file bytes | P2 | Mark metadata-only; do not claim recovery |
| Timezone drift | P2 | Store UTC; migrate date-only values unchanged |
| Version history gaps | P2 | Preserve `versions`; do not regenerate numbers |
| Secrets invented or leaked | P2 | Copy public fields only; reissue keys after cutover |
| Restore of old backups after cutover | P2 | Version the import format; reject pre-v8 payloads or run a converter |

---

## 9. Data ownership and retention

| Data | Owner | Retention recommendation |
| --- | --- | --- |
| Projects/tasks/notebooks/papers/files | Workspace | Until deletion + 30-day trash |
| Activity/notifications | Workspace | 12 months (configurable), not the current 120/80 cap |
| Versions | Workspace | Lifetime of the artifact |
| Backups | Workspace | 30/90 days, encrypted |
| Import jobs/records | Workspace | 90 days |
| Webhook deliveries | Workspace | 30 days |
| API keys | Workspace | Until revoked; audit retained |
| Deleted workspaces | Vendor | 30-day recovery, then erasure |

---

## 10. Cutover checklist

- [ ] Complete source export verified against the `ResearchDatabase` key list. (Phase 7.1 full backup covers 38 workspace collections.)
- [ ] Corrupt/forward-version handling fixed (B-06). (Phase 7.1 avoids overwriting unreadable/forward data; explicit quarantine UX still pending.)
- [x] Persistence failures surfaced (B-05). (Typed errors, validation, read-back, atomic migration.)
- [ ] Tenant key added to every target table; backfill verified.
- [ ] Audit columns populated or explicitly `inferred`.
- [ ] `project` deletion policy decided and dangling rows reported (B-01). (Local cascade is implemented; target policy still to confirm.)
- [ ] Trash policy decided; current trash contents preserved.
- [ ] File metadata migrated; bytes marked unavailable.
- [ ] Secrets not invented; API keys reissued after cutover.
- [ ] Orphan/duplicate/tenancy queries return zero (or an approved allowlist).
- [ ] Backup/restore round-trip passes on the new store.
- [ ] Permission matrix passes with non-owner roles. (Local service matrix now tested; server matrix still required.)
- [ ] Rollback export stored and tested.
- [ ] Migration report reviewed and signed off.

---

## 11. Phase 7.1 implementation record (December 2026)

- Implemented the local v8 ownership/audit backfill described in section 1A.
- Fixed the incomplete workspace backup (B-02), the unsafe restore path (B-03), and silent persistence failure (B-05).
- Fixed project-deletion orphan captures (B-01) with a single Trash snapshot and re-link behavior for shared library artifacts.
- Added service-layer authorization and workspace guards for core records.
- Added a local transport contract, Zod validation, and typed errors as the seam for the Phase 8 ETL/backend.
- No PostgreSQL, object store, backend, or network migration was executed.
- No user data was reset, reseeded, or destroyed. Existing v1–v7 records keep their IDs.

---

## 12. Explicit non-actions in Phase 7.0

These statements describe the audit phase and remain historically true:

- No schema change, no `saveDatabase` change, no reset/reseed, no migration executed.
- No data was deleted or rewritten.
- No backend, PostgreSQL instance, object store, or OAuth flow was created.
- No claim is made that the audit-era export was a complete backup; it was not (B-02).

Phase 7.1 supersedes the first and last statements with the local v8 bridge and complete backup described above. The relational ETL remains unexecuted.
