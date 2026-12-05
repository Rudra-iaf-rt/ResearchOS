# ResearchOS - Audit Logging and Provenance Design

Phase 7.2 deliverable | December 4, 2026
Scope: what the demo records today and the append-only audit model Phase 8 must implement
Status: **design only. No server audit table or immutable log was added.**

Findings addressed or triaged: A-05, B-11, E-07, F-02, F-03, G-02.

---

## 1. Current records

| Record | Purpose | Location | Retention |
| --- | --- | --- | --- |
| `activity` | human-readable workspace timeline | `ResearchDatabase.activity` | capped at 120 |
| `researchLog` | research time and mode entries | `ResearchDatabase.researchLog` | uncapped in the document |
| `notifications` | user notifications | `ResearchDatabase.notifications` | capped at 80 |
| `versions` | artifact snapshots and plain-text diffs | `ResearchDatabase.versions` | per artifact |
| `trash` | soft-deleted records with `expiresAt` | `ResearchDatabase.trash` | 30 days, no scheduled purge |
| `exportJobs`, `backupManifests`, `webhookDeliveries` | operation history | collections | uncapped |

Schema v8 adds `workspaceId`, `createdBy`, and `updatedBy` to workspace-owned records and backfills them deterministically. `Paper` already carries import provenance.

The activity log is a **product feed**, not an audit log: it is capped, mutable in memory, and omits before/after values.

---

## 2. Event taxonomy

Phase 8 should emit one append-only event per state change:

| Field | Example |
| --- | --- |
| `event_id` | UUIDv7 |
| `workspace_id` | `ws_northlight` |
| `actor_id` | user UUID |
| `actor_role` | `editor` |
| `action` | `task.update` |
| `target_type` | `task` |
| `target_id` | task UUID |
| `project_id` | nullable |
| `occurred_at` | UTC timestamp |
| `request_id` | correlation ID |
| `source` | `api`, `import`, `restore`, `system` |
| `before_hash` | SHA-256 of canonical before JSON |
| `after_hash` | SHA-256 of canonical after JSON |
| `changed_fields` | string array |
| `metadata` | small JSONB (no secrets, no full content) |
| `ip` / `user_agent` | optional, privacy-reviewed |

Actions follow `<domain>.<verb>`: `project.create`, `task.status`, `notebook.update`, `paper.import`, `comment.resolve`, `review.transition`, `share.revoke`, `member.invite`, `data.export`, `data.restore`, `integration.connect`, `webhook.deliver`.

---

## 3. Provenance fields

Every tenant record carries:

- `created_at`, `created_by`
- `updated_at`, `updated_by`
- `version`
- `deleted_at`, `deleted_by`
- optional `source` (`manual`, `import`, `seed`, `restore`) and `source_ref`

Historical display names must survive account renames. Store a `person_snapshot` JSONB (`id,name,initials`) on activity, versions, and audit events rather than joining to the current user name.

Import provenance (`Paper.provenance`) should be extended to:

```json
{
  "source": "zotero",
  "externalId": "...",
  "importedAt": "...",
  "importJobId": "...",
  "originalValues": { "title": "...", "doi": "..." },
  "overwritten": false
}
```

Overwrites must create a new version before mutating (finding B-08).

---

## 4. Server model

```sql
audit_events(
  id uuid PRIMARY KEY,
  workspace_id uuid NOT NULL,
  actor_id uuid NOT NULL,
  actor_role text NOT NULL,
  action text NOT NULL,
  target_type text NOT NULL,
  target_id uuid NOT NULL,
  project_id uuid NULL,
  occurred_at timestamptz NOT NULL,
  request_id text NOT NULL,
  source text NOT NULL,
  before_hash text NULL,
  after_hash text NULL,
  changed_fields text[] NOT NULL DEFAULT '{}',
  metadata jsonb NOT NULL DEFAULT '{}'
);
```

- Append-only: revoke `UPDATE`/`DELETE` from the application role; allow only inserts.
- Partition by month for retention and query cost.
- Index `(workspace_id, occurred_at desc)`, `(target_type, target_id, occurred_at desc)`, `(actor_id, occurred_at desc)`.
- Write in the same transaction as the domain change; use an outbox for asynchronous consumers.

Retention:

| Data | Retention |
| --- | --- |
| audit events | 2 years minimum (configurable per plan) |
| activity feed | derived from audit or capped projection |
| notifications | 90 days |
| trash | 30 days, scheduled purge |
| exports/backups | 90 days |
| webhook deliveries | 30 days |

---

## 5. Privacy and redaction

- Never log secrets, tokens, passwords, full file content, or full notebook HTML.
- Redact sensitive field names on export: `apiKey`, `apiSecret`, `clientSecret`, `secret`, `password`, `accessToken`, `refreshToken` (already listed in `backup-schema.ts`).
- Store only a hash or suffix of API keys.
- IP and user-agent are optional and must be covered by the privacy policy.
- Support workspace-level export and deletion of audit data where legally required.

---

## 6. Relationship to versions and Trash

- `artifact_versions` is the content history used by the diff viewer and restore; it is user-facing.
- `audit_events` is the compliance history; it is append-only and not user-editable.
- Trash is a recovery buffer, not an audit record. Deleting from Trash must still leave the audit event.
- Restore must record `data.restore` with the manifest checksum, source workspace, and strategy (`merge`/`clean`).

---

## 7. Local demo limitations

- Activity is capped at 120; older events are dropped (`A-05`).
- Notifications are capped at 80.
- Trash expiry is computed but no scheduler purges it.
- There is no before/after value capture.
- `createdBy`/`updatedBy` were backfilled in v8 but some records still rely on nested `owner`/`author`.
- No request ID, IP, or user agent exists locally.

These are acceptable for a single-user demo and are documented so they are not mistaken for production audit coverage.

---

## 8. Acceptance criteria for Phase 8

- Every mutation emits exactly one audit event in the same transaction.
- Events are immutable and append-only at the database permission level.
- `before_hash`/`after_hash` and `changed_fields` are populated.
- Activity and notifications are projections, not the source of truth.
- Retention and purge jobs are tested.
- Export/backup include audit events where policy allows, with secrets redacted.
- Restore writes a `data.restore` event with the manifest checksum.
- No secret appears in any audit payload (tested).
