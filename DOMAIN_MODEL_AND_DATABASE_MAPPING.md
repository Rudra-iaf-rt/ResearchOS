# ResearchOS - Domain Model and Database Mapping

Phase 7.2 deliverable | December 4, 2026
Source of truth: `src/types/index.ts` and the schema v8 local database
Target: proposed relational model behind `/api/v1`
Status: **design and mapping only. No PostgreSQL instance, ORM model, or ETL was created.**

Companion documents: `SERVICE_CONTRACTS.md`, `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md`, `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md`, `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md`, `PHASE_8_MIGRATION_ROADMAP.md`.

---

## 1. Purpose

The local demo persists one JSON document under `localStorage["researchos.demo.db.v1"]` (schema v8). Every collection is a flat array of objects with embedded people, HTML, configuration, and manifests. This document maps that document to a relational model so the Phase 8 backend can be built from a known contract rather than inferred from UI code.

The mapping is **lossless for persisted records** and **explicit about what cannot be recovered** (file bytes, deleted history beyond caps, client-generated IDs).

---

## 2. Storage and identity conventions

| Concern | Local demo | Target relational model |
| --- | --- | --- |
| Aggregate | one `ResearchDatabase` document | normalised tables |
| Primary key | `id` string (`uid(prefix)`) | server-issued UUIDv7 or ULID |
| Tenant key | `workspaceId` on workspace-owned records (v8 backfill) | `workspace_id` NOT NULL + RLS |
| Audit actor | `createdBy` / `updatedBy` where present | `created_by` / `updated_by` FK to users |
| Timestamps | ISO 8601 strings | `timestamptz` (UTC) |
| Date-only | `YYYY-MM-DD` strings | `date` |
| Soft delete | `deletedAt` + Trash snapshot | `deleted_at` + `deleted_by` + trash table |
| Concurrency | none; last write wins | `version` integer + `If-Match` |
| Embedded JSON | arbitrary object arrays | typed `jsonb` with version field |

Every tenant table receives: `id`, `workspace_id`, `created_at`, `created_by`, `updated_at`, `updated_by`, `version`, `deleted_at` (nullable). System templates are the only global exception and carry `workspace_id IS NULL` with `is_system = true`.

---

## 3. Collection to table map

The full backup surface is 38 collections (`src/features/settings/backup-schema.ts`). The mapping below covers every persisted collection plus the non-backup identity records.

| # | Collection | TypeScript type | Target table | Tenant | Relationships |
| --- | --- | --- | --- | --- | --- |
| 1 | `projects` | `Project` | `projects` | yes | owner -> users, members -> project_members |
| 2 | `tasks` | `Task` | `tasks` | yes | project, assignee, milestone, parent_task |
| 3 | `milestones` | `Milestone` | `milestones` | yes | project, tasks |
| 4 | `notebooks` | `Notebook` | `notebooks` + `notebook_entries` | yes | project, author, entries (JSONB now) |
| 5 | `papers` | `Paper` | `papers` | yes | project, tags, provenance |
| 6 | `files` | `ResearchFile` | `files` | yes | project, folder, uploader |
| 7 | `folders` | `Folder` | `folders` | yes | parent_folder, project |
| 8 | `experiments` | `Experiment` | `experiments` | yes | project, owner, parameters (JSONB) |
| 9 | `experimentRuns` | `ExperimentRun` | `experiment_runs` | yes | experiment, actor, parameters (JSONB) |
| 10 | `hypotheses` | `Hypothesis` | `hypotheses` | yes | project, evidence |
| 11 | `evidence` | `HypothesisEvidence` | `hypothesis_evidence` | yes | hypothesis, project, artifact refs |
| 12 | `decisions` | `ResearchDecision` | `decisions` | yes | project, alternatives (JSONB), artifacts |
| 13 | `snapshots` | `ResearchSnapshot` | `snapshots` | yes | project, manifest (JSONB) |
| 14 | `versions` | `ArtifactVersion` | `artifact_versions` | yes | artifact_type + artifact_id, author |
| 15 | `graphNodes` | `GraphNode` | `graph_nodes` | yes | project, artifact ref |
| 16 | `graphEdges` | `GraphEdge` | `graph_edges` | yes | from_node, to_node |
| 17 | `citations` | `CitationLink` | `citations` | yes | from_paper, to_paper |
| 18 | `comments` | `Comment` | `comments` | yes | artifact_type + artifact_id, author, parent_comment, anchor (JSONB) |
| 19 | `reviews` | `ReviewRequest` | `reviews` | yes | artifact, reviewer, requester |
| 20 | `shares` | `Share` | `shares` | yes | artifact, grantee |
| 21 | `shareLinks` | `ShareLink` | `share_links` | yes | artifact, token hash |
| 22 | `shareInvitations` | `ShareInvitation` | `share_invitations` | yes | artifact, invitee email |
| 23 | `activity` | `ActivityEvent` | `activity_events` | yes | actor, project, artifact |
| 24 | `researchLog` | `ResearchLogEntry` | `research_log_entries` | yes | actor, project, artifact |
| 25 | `notifications` | `AppNotification` | `notifications` | yes | user, actor |
| 26 | `trash` | `TrashItem` | `trash_items` | yes | artifact, deleted_by |
| 27 | `members` | `WorkspaceMember` | `workspace_members` | yes | user, workspace, role |
| 28 | `memberInvitations` | `MemberInvitation` | `member_invitations` | yes | workspace, inviter |
| 29 | `templates` | `ResearchTemplate` | `templates` | optional | system templates global |
| 30 | `integrations` | `IntegrationConnection` | `integrations` | yes | provider, owner, config (JSONB, redacted) |
| 31 | `integrationSyncJobs` | `IntegrationSyncJob` | `integration_sync_jobs` | yes | integration |
| 32 | `integrationExternalRecords` | `IntegrationExternalRecord` | `integration_external_records` | yes | integration, sync_job |
| 33 | `apiKeys` | `DemoApiKey` | `api_keys` | yes | owner, hash only |
| 34 | `webhooks` | `WebhookConfig` | `webhooks` | yes | owner, events (JSONB) |
| 35 | `webhookDeliveries` | `WebhookDelivery` | `webhook_deliveries` | yes | webhook, status |
| 36 | `importJobs` | `ImportJob` | `import_jobs` | yes | source, mapping (JSONB) |
| 37 | `exportJobs` | `ExportJob` | `export_jobs` | yes | requester, scope |
| 38 | `backupManifests` | `BackupManifest` | `backup_manifests` | yes | requester, checksums (JSONB) |
| - | `user` | `UserProfile` | `users` | global | account |
| - | `workspace` | `Workspace` | `workspaces` | - | root |
| - | `preferences` | `AppPreferences` | `user_preferences` | per user | per-browser today |
| - | `analytics` | `AnalyticsPoint` | not persisted | - | derived series |

---

## 4. Embedded structures

These fields stay `jsonb` in Phase 8, with a `schema_version` beside them and a typed validator at read/write time.

| Field | Shape | Risk | Phase 8 treatment |
| --- | --- | --- | --- |
| `notebook.entries[].content` | TipTap HTML | stored XSS if rendered unsanitised | sanitise at render; optional `notebook_entries` table with `content_html` |
| `experiment.parameters[]` | `{key,value,unit}[]` | untyped values | JSONB + JSON Schema per experiment type |
| `experimentRun.parameters` | frozen key/value map | reproducibility | JSONB snapshot; immutable after run |
| `decision.alternatives[]` | structured options | loss on merge | JSONB with stable IDs |
| `snapshot.manifest[]` | collection counts/checksums | restore integrity | JSONB, verified on restore |
| `comment.anchor` | selector/range | broken anchors after edits | JSONB with target version |
| `integration.config` | provider config | secrets | redact on export; store secrets in a vault/KMS |
| `webhook.events[]` | subscribed event names | injection | enum allow-list |
| `paper.provenance` | import source/values | overwrite trace | JSONB, append-only on import |

---

## 5. People and membership

The demo embeds `Person` objects (`id,name,initials,role,color`) in projects, tasks, activity, and versions. Two normalisation options exist:

1. **Phase 8 minimum:** keep the embedded person as a denormalised display snapshot (`owner_name`, `owner_initials`) and add `owner_id` FK to `users`/`workspace_members`. This preserves historical display names.
2. **Long term:** resolve display names at read time from `users`, keeping a `person_snapshot` JSONB only where history matters (versions, activity, audit).

`workspace_members` is the authority for role and membership. Artifact-level `ShareRole` (`owner/editor/commenter/viewer`) is stored in `shares` but is not yet consulted by the local services (finding C-04). Phase 8 must compute effective permission as `workspace role ∩ share role`.

---

## 6. Derived data and exclusions

| Data | Status | Rationale |
| --- | --- | --- |
| `analytics` | derived, not backed up | recomputed from tasks/notebooks/activity |
| `user` | not in workspace backup | account data, migrated from identity provider |
| `workspace` | represented in backup manifest | root record |
| `preferences` | not in workspace backup | per-browser today; per-user in Phase 8 |
| file bytes | absent | metadata only (finding A-04/F-04) |

---

## 7. ETL order

The migration must respect foreign keys:

1. `users`, `workspaces`, `workspace_members`.
2. `projects`, `folders`.
3. `milestones`, `tasks` (parent tasks before children).
4. `notebooks` + entries, `papers`, `files`.
5. `experiments`, `experiment_runs`, `hypotheses`, `hypothesis_evidence`, `decisions`, `snapshots`.
6. `graph_nodes`, `graph_edges`, `citations`, `artifact_versions`.
7. `comments`, `reviews`, `shares`, `share_links`, `share_invitations`.
8. `activity_events`, `research_log_entries`, `notifications`, `trash_items`.
9. `templates`, integrations, jobs, manifests.

IDs are preserved as `legacy_id` aliases so links and imports remain resolvable during dual-run. New server IDs are generated in a second pass and recorded in an `id_map(collection, legacy_id, new_id)` table.

---

## 8. Backfill rules

| Field | Rule |
| --- | --- |
| `workspace_id` | use record value; else active workspace; foreign values require explicit remap |
| `created_by` / `updated_by` | use record value; else activity actor; else workspace owner |
| `created_at` | use record timestamp; else seed epoch; never null |
| `updated_at` | use record timestamp; else `created_at` |
| `deleted_at` | from Trash item or record field |
| `version` | start at 1; increment on every server write |
| `person` snapshots | keep the embedded name/initials for historical rows |

---

## 9. Index recommendations

- `projects(workspace_id, updated_at desc)`, `projects(workspace_id, status)`.
- `tasks(workspace_id, project_id, status)`, `tasks(workspace_id, assignee_id, due_date)`.
- `papers(workspace_id, added_at desc)`, GIN on `tags`, trigram on `title`.
- `activity_events(workspace_id, created_at desc)`, `research_log_entries(workspace_id, occurred_at desc)`.
- `graph_edges(workspace_id, from_node)`, `graph_edges(workspace_id, to_node)`.
- `comments(workspace_id, artifact_type, artifact_id, created_at)`.
- `trash_items(workspace_id, expires_at)`.
- Unique: `workspace_members(workspace_id, user_id)`, `citations(from_paper,to_paper)`, `share_links(token_hash)`.

---

## 10. Known mapping gaps

- File content, hashes, MIME types, and object keys do not exist (A-04, F-04).
- Activity is capped at 120 and notifications at 80 locally (A-05); the server must be append-only with retention policy.
- `versions` store a plain-text rendering and a structured snapshot; the structured form is authoritative.
- `analytics` is never persisted, so it is not a migration input.
- Query keys are still global (E-04); the HTTP adapter must key by workspace and normalised query.
- Per-artifact share roles are stored but not enforced (C-04).
