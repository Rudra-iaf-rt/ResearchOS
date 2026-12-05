# ResearchOS - Backend API Contract Proposal

Phase 7.0 audit deliverable | December 3, 2026
Status: **Proposal only. No backend was implemented, no endpoint is live, and no Phase 1-6 behaviour was changed.**

This document proposes the contract that should replace the localStorage transport. It is written against the current feature APIs and domain types so the migration can preserve behaviour. Finding IDs refer to `TEST_COVERAGE_AND_RISK_REGISTER.md`.

---

## 1. Goals and non-goals

### Goals

1. A single versioned boundary: **`/api/v1`**.
2. Workspace-scoped by construction: the server derives `workspaceId` from the authenticated principal, never from the request body.
3. Runtime validation and stable error codes.
4. Cursor pagination, filtering, and sorting for every collection that can grow.
5. Optimistic concurrency and idempotent writes.
6. Durable async jobs for import, export, backup, and provider sync.
7. A mapping from each current `features/*/api.ts` method to an endpoint, so the UI can move without a redesign.
8. Security and accessibility findings are addressed at the contract level, not deferred to CSS.

### Non-goals (for this proposal)

- Choosing the final framework, ORM, or hosting provider.
- Designing the graph layout or UI.
- Implementing OAuth, webhook delivery, or binary storage.
- Defining billing or analytics.

---

## 2. Conventions

### 2.1 Base URL and versioning

```text
https://api.researchos.example/api/v1
```

- The version is in the path. Breaking changes require `/api/v2`; additive fields are allowed within v1.
- Every response includes `X-Request-Id`.
- Every timestamp is ISO 8601 UTC (`2026-12-03T14:05:00.000Z`).
- Date-only fields (`dueDate`, `startDate`, `targetDate`) use `YYYY-MM-DD`.
- IDs are server-issued UUIDv7 (or ULID). Client IDs are accepted only as import aliases, never as primary keys.

### 2.2 Authentication

```http
Authorization: Bearer <access-token>
```

- The token identifies a user and their workspace membership. The client cannot choose a workspace in the body; `X-Workspace-Id` may select among workspaces the user belongs to, and the server verifies membership.
- API keys (future) use `Authorization: Bearer ros_<prefix>_<secret>` and are scoped to a workspace and permission set.

### 2.3 Content type

- JSON requests: `Content-Type: application/json`.
- File uploads: `multipart/form-data` for import; presigned object-storage URLs for binary files.
- Responses: `application/json; charset=utf-8`.

### 2.4 Error format (RFC 7807 style)

```json
{
  "type": "https://api.researchos.example/problems/validation-error",
  "title": "Validation failed",
  "status": 422,
  "code": "VALIDATION_ERROR",
  "detail": "One or more fields are invalid.",
  "instance": "/api/v1/workspaces/ws_01/projects",
  "requestId": "req_01J...",
  "errors": [
    { "field": "title", "code": "REQUIRED", "message": "Title is required." },
    { "field": "targetDate", "code": "BEFORE_START", "message": "Target date must be after the start date." }
  ]
}
```

Stable codes (initial set):

| HTTP | Code | Meaning |
| ---: | --- | --- |
| 400 | `BAD_REQUEST` | Malformed JSON or query |
| 401 | `UNAUTHENTICATED` | Missing/invalid token |
| 403 | `FORBIDDEN` | Authenticated but not permitted |
| 404 | `NOT_FOUND` | Resource absent or not in this workspace |
| 409 | `CONFLICT` | Version mismatch, duplicate, or invalid transition |
| 410 | `GONE` | Deleted beyond retention |
| 413 | `PAYLOAD_TOO_LARGE` | Upload/body limit |
| 422 | `VALIDATION_ERROR` | Field-level validation |
| 429 | `RATE_LIMITED` | Quota exceeded; includes `Retry-After` |
| 500 | `INTERNAL` | Unexpected; never leaks internals |
| 503 | `UNAVAILABLE` | Dependency down |

### 2.5 Response envelope for collections

```json
{
  "data": [ ... ],
  "page": {
    "nextCursor": "eyJpZCI6InByb2pfMDEifQ",
    "hasMore": true,
    "limit": 50
  },
  "meta": { "requestId": "req_01J..." }
}
```

Single resources return the object directly (`{ "id": ..., ... }`) or `{ "data": ... }` consistently per resource. This proposal uses `{ "data": ... }` for all endpoints to keep generated clients simple.

---

## 3. Tenancy and authorization

### 3.1 Workspace scoping

- Every tenant-owned row has `workspace_id` and a composite index `(workspace_id, id)`.
- Paths may include `/workspaces/{workspaceId}` for clarity, but the server must verify the principal's membership and must not trust the path alone.
- Cross-workspace access returns **404**, not 403, to avoid confirming existence.
- Database row-level security is the second line of defence.

### 3.2 Permission model

The existing permission names are retained as the contract vocabulary:

`artifact:read`, `artifact:write`, `artifact:delete`, `log:write`, `review:submit`, `member:manage`, `workspace:manage`, `integration:manage`, `data:export`.

Add:

`comment:write`, `comment:moderate`, `data:restore`, `graph:write`, `file:upload`.

Role defaults (proposal):

| Permission | Owner | Admin | Editor | Commenter | Viewer |
| --- | :-: | :-: | :-: | :-: | :-: |
| artifact:read | yes | yes | yes | yes | yes |
| artifact:write | yes | yes | yes | no | no |
| artifact:delete | yes | yes | yes | no | no |
| log:write | yes | yes | yes | yes | no |
| comment:write | yes | yes | yes | yes | no |
| comment:moderate | yes | yes | yes | own only | no |
| review:submit | yes | yes | yes | yes | no |
| member:manage | yes | yes | no | no | no |
| workspace:manage | yes | yes | no | no | no |
| integration:manage | yes | yes | no | no | no |
| data:export | yes | yes | yes | no | no |
| data:restore | yes | yes | no | no | no |
| graph:write | yes | yes | yes | no | no |
| file:upload | yes | yes | yes | no | no |

Artifact-level `ShareRole` is an additional **intersection**, not an override: effective permission = workspace permission ∩ share permission. A share can only reduce access.

### 3.3 Permission checks

Every mutating endpoint documents the required permission. Example:

```text
POST /api/v1/projects        requires artifact:write
PATCH /api/v1/projects/:id   requires artifact:write + project membership
DELETE /api/v1/projects/:id  requires artifact:delete
POST /api/v1/comments        requires comment:write
POST /api/v1/comments/:id/resolve requires comment:moderate or author
POST /api/v1/backups/restore requires data:restore
```

---

## 4. Core resource endpoints

The tables below map each current feature API to a proposed endpoint. All paths are prefixed with `/api/v1`.

### 4.1 Identity, workspace, members

| Current method | Proposed endpoint | Notes |
| --- | --- | --- |
| `identityProvider.getIdentity()` | `GET /me` | User, active workspace, role, permissions |
| `workspaceApi.members()` | `GET /workspaces/:workspaceId/members` | Include inactive with `?status=` |
| `membersApi.list` | `GET /workspaces/:workspaceId/members` | Same resource |
| `membersApi.invite` | `POST /workspaces/:workspaceId/invitations` | `member:manage` |
| `membersApi.updateRole` | `PATCH /workspaces/:workspaceId/members/:memberId` | `member:manage`; last-owner guard |
| `membersApi.remove` | `DELETE /workspaces/:workspaceId/members/:memberId` | `member:manage` |
| `membersApi.revokeInvitation` | `DELETE /workspaces/:workspaceId/invitations/:id` | `member:manage` |

Identity response:

```json
{
  "data": {
    "user": { "id": "usr_...", "name": "Maya Chen", "email": "maya.chen@northlight.edu", "initials": "MC", "avatarColor": "#0D9488" },
    "workspace": { "id": "ws_...", "name": "Northlight Lab", "slug": "northlight" },
    "role": "owner",
    "permissions": ["artifact:read", "artifact:write", "..."],
    "provider": "clerk"
  }
}
```

### 4.2 Projects, tasks, milestones

| Current method | Proposed endpoint |
| --- | --- |
| `projectsApi.list` | `GET /workspaces/:ws/projects` |
| `projectsApi.summaries` | `GET /workspaces/:ws/projects?view=summary` |
| `projectsApi.get` | `GET /workspaces/:ws/projects/:id?include=milestones,tasks` |
| `projectsApi.create` | `POST /workspaces/:ws/projects` |
| `projectsApi.update` | `PATCH /projects/:id` |
| `projectsApi.remove` | `DELETE /projects/:id` |
| `tasksApi.list` | `GET /workspaces/:ws/tasks` |
| `tasksApi.create` | `POST /workspaces/:ws/tasks` |
| `tasksApi.update` | `PATCH /tasks/:id` |
| `tasksApi.remove` | `DELETE /tasks/:id` |
| `tasksApi.reparent` | `POST /tasks/:id/reparent` |
| `milestonesApi.list` | `GET /workspaces/:ws/milestones` |
| `milestonesApi.create` | `POST /workspaces/:ws/milestones` |
| `milestonesApi.update` | `PATCH /milestones/:id` |
| `milestonesApi.remove` | `DELETE /milestones/:id` |

Project create request:

```json
{
  "title": "Cortical dynamics during sleep",
  "description": "",
  "objectives": ["..."],
  "status": "active",
  "startDate": "2026-01-15",
  "targetDate": "2026-09-30",
  "tags": ["eeg"],
  "accent": "teal"
}
```

Response headers for single resources:

```http
ETag: "7"
Location: /api/v1/projects/prj_...
```

Updates require `If-Match: "7"` and return `409 CONFLICT` with the current representation on mismatch.

### 4.3 Notebooks and history

| Current method | Proposed endpoint |
| --- | --- |
| `notebooksApi.list` | `GET /workspaces/:ws/notebooks` |
| `notebooksApi.get` | `GET /notebooks/:id` |
| `notebooksApi.create` | `POST /workspaces/:ws/notebooks` |
| `notebooksApi.update` | `PATCH /notebooks/:id` |
| `notebooksApi.remove` | `DELETE /notebooks/:id` |
| `historyApi.list` | `GET /:artifactType/:id/versions` |
| `historyApi.get` | `GET /versions/:versionId` |
| `historyApi.create` | `POST /:artifactType/:id/versions` |
| `historyApi.restore` | `POST /versions/:versionId/restore` |

Notebook entries are stored as an ordered child resource:

```json
{
  "entries": [
    { "id": "ent_...", "title": "Methods", "content": "<p>...</p>", "order": 0, "updatedAt": "..." }
  ]
}
```

The server treats `content` as untrusted HTML: it stores it, but any non-TipTap renderer must sanitise it. A `contentFormat` field (`tiptap-html-v1`) is recommended for future migration.

### 4.4 Library, files, folders

| Current method | Proposed endpoint |
| --- | --- |
| `libraryApi.list` | `GET /workspaces/:ws/papers` |
| `libraryApi.create` | `POST /workspaces/:ws/papers` |
| `libraryApi.update` | `PATCH /papers/:id` |
| `libraryApi.remove` | `DELETE /papers/:id` |
| `libraryApi.setReadStatus` | `PATCH /papers/:id` with `{ readStatus }` |
| `filesApi.list` | `GET /workspaces/:ws/files` |
| `filesApi.folders` | `GET /workspaces/:ws/folders` |
| `filesApi.upload` | `POST /workspaces/:ws/files` (metadata) + `POST /files/:id/content` (presigned) |
| `filesApi.move` | `PATCH /files/:id` with `{ folderId }` |
| `filesApi.rename` | `PATCH /files/:id` |
| `filesApi.remove` | `DELETE /files/:id` |

Binary content proposal:

1. `POST /workspaces/:ws/uploads` returns a presigned PUT URL and a `fileId`.
2. Client uploads bytes directly to object storage.
3. `POST /files/:id/complete` records size, SHA-256, MIME type, and object key.
4. Downloads use short-lived signed URLs.

This removes the current metadata-only limitation (A-04) without putting large bodies through the API.

### 4.5 Experiments, runs, hypotheses, evidence, decisions, snapshots

| Current method | Proposed endpoint |
| --- | --- |
| `experimentsApi.list` | `GET /workspaces/:ws/experiments` |
| `experimentsApi.get` | `GET /experiments/:id?include=runs` |
| `experimentsApi.create` | `POST /workspaces/:ws/experiments` |
| `experimentsApi.update` | `PATCH /experiments/:id` |
| `experimentsApi.transition` | `POST /experiments/:id/transitions` |
| `experimentsApi.remove` | `DELETE /experiments/:id` |
| `runsApi.list` | `GET /experiments/:id/runs` |
| `runsApi.create` | `POST /experiments/:id/runs` |
| `runsApi.update` | `PATCH /runs/:id` |
| `runsApi.remove` | `DELETE /runs/:id` |
| `hypothesesApi.list` | `GET /workspaces/:ws/hypotheses` |
| `hypothesesApi.create` | `POST /workspaces/:ws/hypotheses` |
| `hypothesesApi.update` | `PATCH /hypotheses/:id` |
| `hypothesesApi.remove` | `DELETE /hypotheses/:id` |
| `evidenceApi.list` | `GET /hypotheses/:id/evidence` |
| `evidenceApi.create` | `POST /hypotheses/:id/evidence` |
| `evidenceApi.remove` | `DELETE /evidence/:id` |
| `decisionsApi.list` | `GET /workspaces/:ws/decisions` |
| `decisionsApi.create` | `POST /workspaces/:ws/decisions` |
| `decisionsApi.update` | `PATCH /decisions/:id` |
| `decisionsApi.remove` | `DELETE /decisions/:id` |
| `snapshotsApi.list` | `GET /workspaces/:ws/snapshots` |
| `snapshotsApi.get` | `GET /snapshots/:id` |
| `snapshotsApi.create` | `POST /workspaces/:ws/snapshots` |
| `snapshotsApi.remove` | `DELETE /snapshots/:id` |
| `snapshotsApi.manifestExport` | `GET /snapshots/:id/manifest` |

Status transitions are validated server-side against the same transition tables used today. Invalid transitions return `409 INVALID_TRANSITION`.

### 4.6 Graph

| Current method | Proposed endpoint |
| --- | --- |
| `graphApi.project` | `GET /projects/:id/graph` |
| `graphApi.knowledge` | `GET /workspaces/:ws/graph/knowledge` |
| `graphApi.citations` | `GET /workspaces/:ws/graph/citations?seedId=&radius=` |
| `graphApi.citationUniverse` | `GET /workspaces/:ws/graph/citations` |
| `graphApi.validate` | `GET /workspaces/:ws/graph/validation` |

Graph mutation is not implemented today. If added, use:

- `POST /workspaces/:ws/graph/nodes`
- `PATCH /graph/nodes/:id`
- `DELETE /graph/nodes/:id`
- `POST /workspaces/:ws/graph/edges`
- `DELETE /graph/edges/:id`

The server must validate: unique node IDs, existing endpoints, no self-loops, no duplicate edges (same `from`/`to`/`type`), no cross-project edges, and allowed enum values. Today only uniqueness, missing endpoints, and self-loops are checked (finding B-12/E-02; graph test gap).

### 4.7 Collaboration: comments, reviews, shares, notifications, activity, feed

| Current method | Proposed endpoint |
| --- | --- |
| `commentsApi.listByArtifact` | `GET /:artifactType/:id/comments` |
| `commentsApi.create` | `POST /comments` (`comment:write`) |
| `commentsApi.reply` | `POST /comments/:id/replies` (`comment:write`) |
| `commentsApi.resolve` | `POST /comments/:id/resolve` (`comment:moderate` or author) |
| `commentsApi.reopen` | `POST /comments/:id/reopen` (`comment:moderate` or author) |
| `reviewsApi.list` | `GET /workspaces/:ws/reviews` |
| `reviewsApi.create` | `POST /reviews` (`review:submit`) |
| `reviewsApi.transition` | `POST /reviews/:id/transitions` (`review:submit` + reviewer/owner) |
| `reviewsApi.remove` | `DELETE /reviews/:id` |
| `sharingApi.listShares` | `GET /:artifactType/:id/shares` (read-only) |
| `sharingApi.createShare` | `POST /:artifactType/:id/shares` |
| `sharingApi.updateShare` | `PATCH /shares/:id` |
| `sharingApi.removeShare` | `DELETE /shares/:id` |
| `sharingApi.upsertLink` | `PUT /:artifactType/:id/share-link` |
| `notificationsApi.list` | `GET /workspaces/:ws/notifications` |
| `notificationsApi.markRead` | `POST /notifications/:id/read` |
| `notificationsApi.markAllRead` | `POST /workspaces/:ws/notifications/read-all` |
| `activityApi.list` | `GET /workspaces/:ws/activity` |
| `feedApi.list` | `GET /workspaces/:ws/feed` |

Comments must use `comment:write`, not `artifact:read` (C-03). `listShares` must not create an owner share during a GET; owner shares are created at artifact creation or by migration (C-05).

### 4.8 Import, export, backup, restore

| Current method | Proposed endpoint |
| --- | --- |
| `importApi.validateImport` | `POST /workspaces/:ws/imports/validate` |
| `importApi.createImportJob` | `POST /workspaces/:ws/imports` |
| `importApi.executeImport` | `POST /imports/:id/execute` |
| `importApi.getImportJob` | `GET /imports/:id` |
| `importApi.listImportHistory` | `GET /workspaces/:ws/imports` |
| `importApi.cancelImport` | `POST /imports/:id/cancel` |
| `createExport` | `POST /workspaces/:ws/exports` |
| `listExportJobs` | `GET /workspaces/:ws/exports` |
| `createBackup` | `POST /workspaces/:ws/backups` |
| `listBackupManifests` | `GET /workspaces/:ws/backups` |
| `previewRestore` | `POST /workspaces/:ws/backups/preview` |
| `restoreBackup` | `POST /workspaces/:ws/backups/:id/restore` (`data:restore`) |

Async job shape:

```json
{
  "data": {
    "id": "job_...",
    "type": "import",
    "status": "queued",
    "progress": { "processed": 0, "total": 120 },
    "createdAt": "2026-12-03T14:05:00.000Z",
    "completedAt": null,
    "error": null
  }
}
```

`status`: `queued | running | completed | failed | cancelled`.

Rules:

1. The client uploads the source file; the server parses and validates it. The server never trusts client-supplied `status` or mapped records (B-09).
2. Execution is idempotent per job; re-execution returns the existing result unless `force=true` for a failed job.
3. Cancellation is persisted with the job (B-13).
4. Export/backup writes a manifest with a per-collection count and checksum; the download is a short-lived signed URL.
5. Restore is a transaction. Validation happens before any write; a pre-restore snapshot is mandatory.

### 4.9 Integrations, API keys, webhooks, templates, insights, search, dashboard

| Current method | Proposed endpoint |
| --- | --- |
| `integrationsApi.overview` | `GET /workspaces/:ws/integrations` |
| `integrationsApi.connect` | `POST /workspaces/:ws/integrations/:provider/connect` |
| `integrationsApi.saveProviderConfig` | `PATCH /workspaces/:ws/integrations/:provider` |
| `integrationsApi.previewSync` | `POST /workspaces/:ws/integrations/:provider/sync-preview` |
| `integrationsApi.listSyncJobs` | `GET /workspaces/:ws/integrations/:provider/jobs` |
| `integrationsApi.listExternalRecords` | `GET /workspaces/:ws/integration-records` |
| `integrationsApi.listApiKeys` | `GET /workspaces/:ws/api-keys` |
| `integrationsApi.createDemoApiKey` | `POST /workspaces/:ws/api-keys` |
| `integrationsApi.revokeApiKey` | `DELETE /api-keys/:id` |
| `integrationsApi.listWebhooks` | `GET /workspaces/:ws/webhooks` |
| `integrationsApi.createWebhook` | `POST /workspaces/:ws/webhooks` |
| `integrationsApi.testWebhook` | `POST /webhooks/:id/test` |
| `templatesApi.list` | `GET /workspaces/:ws/templates` |
| `insightsApi.get` | `GET /workspaces/:ws/insights?range=&start=&end=&projectId=` |
| `searchApi.search` | `GET /workspaces/:ws/search?q=&type=&limit=` |
| `dashboardApi.get` | `GET /workspaces/:ws/dashboard` |

API-key creation response includes the full token **once**:

```json
{
  "data": {
    "id": "key_...",
    "name": "CI export",
    "prefix": "ros_live_ab12",
    "lastFour": "9f3c",
    "scopes": ["data:export"],
    "expiresAt": "2027-01-01T00:00:00.000Z"
  },
  "token": "ros_live_ab12_<one-time-secret>"
}
```

Never store or log `token`; store only a slow hash and the prefix/last four.

---

## 5. Pagination, filtering, sorting

### 5.1 Cursor pagination

```http
GET /api/v1/workspaces/ws_01/projects?limit=50&cursor=eyJpZCI6...
```

- Default limit 50, max 200.
- Cursor is opaque, signed, and includes the sort key + id to avoid duplicates/skips.
- Response `page.nextCursor` is `null` on the last page.

### 5.2 Filtering

Use explicit whitelisted parameters, not a generic query language:

```text
GET /projects?status=active&tag=eeg&ownerId=usr_01&q=cortical
GET /papers?readStatus=unread&projectId=prj_01&yearFrom=2020
GET /activity?category=experiment&from=2026-11-01&to=2026-12-01
GET /feed?source=research-log&memberId=usr_02
```

Unknown parameters return `422 VALIDATION_ERROR` (or are ignored only if documented). Never interpolate raw SQL.

### 5.3 Sorting

```text
?sort=updatedAt:desc
?sort=title:asc
```

Whitelist per resource. Default: `updatedAt:desc` or `createdAt:desc`.

### 5.4 Sparse fieldsets

Optional and only if needed:

```text
?fields=id,title,status,updatedAt
```

Do not expose sensitive fields by default.

---

## 6. Concurrency and idempotency

### 6.1 Optimistic concurrency

- Every mutable resource has an integer `version` and an `ETag`.
- `PATCH`/`DELETE` require `If-Match`.
- Mismatch returns `409 CONFLICT`:

```json
{
  "type": "https://api.researchos.example/problems/conflict",
  "title": "Version conflict",
  "status": 409,
  "code": "VERSION_CONFLICT",
  "detail": "The record changed since you loaded it.",
  "current": { "id": "prj_01", "version": 8, "...": "..." }
}
```

This replaces the current last-write-wins behaviour (A-01, F-05).

### 6.2 Idempotency

- `POST` endpoints that create resources accept `Idempotency-Key`.
- The server stores the key + response for 24 hours per principal.
- Replays return the original response with `Idempotency-Replayed: true`.
- Import execution is idempotent by `jobId`.

---

## 7. Validation

Use one schema per DTO, shared by request validation and generated types. The frontend already depends on Zod; the proposal is to move the same schemas to the server or generate them from OpenAPI.

Rules:

1. Reject unknown fields by default (`strict`) for writes.
2. Trim strings; enforce min/max lengths.
3. Validate enums against the domain union.
4. Validate references exist **in the same workspace**.
5. Validate date order (`targetDate >= startDate`).
6. Validate arrays (unique tags, unique parameter keys, non-empty alternatives).
7. Never accept `workspaceId`, `createdBy`, `createdAt`, `version`, or `deletedAt` from the client.
8. Return all field errors in one response.

Import-specific:

- Re-validate at execution, not only at preview.
- Enforce max records, max file size, and per-row length limits.
- Store provenance server-side.

Restore-specific:

- Validate record shapes before writing.
- Remap or reject foreign `workspaceId`.
- Remap nested references.
- Run in a transaction with a pre-restore snapshot.
- Limit total records/bytes.

---

## 8. Files and object storage

Proposed flow:

```text
POST /api/v1/workspaces/:ws/uploads
  -> { uploadUrl, fileId, expiresAt }
PUT <uploadUrl>                      (direct to object storage)
POST /api/v1/files/:fileId/complete  (size, sha256, mimeType)
GET  /api/v1/files/:fileId/download  -> short-lived signed URL
```

Rules:

- Max size per file and per workspace.
- Verify the declared SHA-256 and MIME type server-side.
- Store object keys, not public URLs.
- Virus scan asynchronously; mark `scanStatus`.
- Never trust the client filename for storage paths.

---

## 9. Webhooks and provider integrations

- Provider OAuth runs server-side with state + PKCE; tokens are encrypted at rest.
- Provider secrets are never returned; responses expose `secretLastFour` only.
- Webhook delivery is an outbox worker with HMAC signatures, retries with exponential backoff, and a delivery record.
- Validate webhook URLs: `https` only, DNS resolution, block private/link-local/loopback ranges, cap redirects, and use an egress proxy.
- API keys are hashed with Argon2id/bcrypt; scope + expiry + revocation are enforced on every request.
- Rate-limit provider and webhook endpoints.

These replace the simulated behaviour (A-03) without changing the UI contract.

---

## 10. Caching and conditional requests

- `GET` single resources return `ETag` and `Cache-Control: private, no-cache`.
- Collection responses are not cached by shared caches.
- `If-None-Match` returns `304`.
- Server-Sent Events or WebSocket for collaboration are out of scope for v1; polling with `updatedSince` is the fallback.

---

## 11. Mapping from current feature APIs

The current code is already organised by feature. The migration should be mechanical:

1. Define a `ResearchClient` interface in `src/services/api/` with one method per current feature API method.
2. Implement `HttpResearchClient` against `/api/v1`.
3. Implement `LocalResearchClient` that wraps `readDb`/`mutateDb` for demos/tests.
4. Keep the existing `features/*/api.ts` modules as thin adapters over the client, so pages and React Query hooks do not change.
5. Move permission checks into the server and keep a client-side `can()` only for hiding controls.

Suggested interface shape:

```ts
export interface ResearchClient {
  projects: {
    list(params: ProjectListParams): Promise<Page<Project>>;
    get(id: string): Promise<ProjectDetail>;
    create(input: ProjectInput): Promise<Project>;
    update(id: string, input: Partial<ProjectInput>, etag?: string): Promise<Project>;
    remove(id: string): Promise<void>;
  };
  // ...
}
```

This directly addresses E-01 and E-02.

---

## 12. Backward compatibility and rollout

| Stage | Behaviour |
| --- | --- |
| 0 (today) | UI → feature API → `readDb`/`mutateDb` |
| 1 | Introduce `ResearchClient`; local implementation delegates to today's code; no behaviour change |
| 2 | Implement `/api/v1` read endpoints; dual-read behind a flag; compare payloads |
| 3 | Switch writes to the API workspace-by-workspace; keep local export as fallback |
| 4 | Remove localStorage writes; migrate data with `DATA_MIGRATION_STRATEGY.md` |
| 5 | Delete the demo transport after the migration is verified |

Compatibility rules:

- Keep response field names identical to the current TypeScript models for v1.
- Add fields; do not rename or remove within v1.
- Preserve deterministic demo behaviour behind a `demo` flag for tests.
- Keep the existing `simulated` metadata out of production DTOs (E-10).

---

## 13. Open questions

1. **Workspace path style:** `/workspaces/:ws/projects` (explicit) versus `/projects` with `X-Workspace-Id`. Recommendation: explicit for readability, still verify membership.
2. **Graph persistence:** are node positions per user or shared? The current graph is derived, not stored. This affects the node/edge schema.
3. **Notebook content:** store HTML as-is, or migrate to a structured document model? Recommendation: `contentFormat` + sanitised HTML first, structured model later.
4. **Snapshot semantics:** manifests only, or immutable deep copies? Current behaviour is a manifest; a true snapshot needs version pinning per artifact.
5. **File binaries:** which object store and retention policy?
6. **Search:** database full-text search or an external index? Recommendation: PostgreSQL FTS first.
7. **Real-time:** SSE vs WebSocket; out of scope for v1.
8. **Backup encryption:** server-managed keys or customer-managed keys?
9. **Deletion:** hard delete vs 30-day soft delete vs legal hold; needs a product decision (B-01).
10. **Restore:** full workspace only, or per-collection? The proposal recommends explicit per-collection selection with a preview.

---

## 14. Acceptance criteria for the contract

The backend contract is ready for implementation when:

- [ ] Every current feature API method maps to an endpoint in this document.
- [ ] Every endpoint declares required permission(s), validation schema, pagination, and error codes.
- [ ] Every tenant-owned resource has `workspace_id` and a scoping test.
- [ ] Every mutable resource has `version` + `ETag`.
- [ ] Import and restore validate server-side.
- [ ] Job status/progress/cancel are durable.
- [ ] OpenAPI is generated and checked in CI.
- [ ] A contract test suite runs against the local client and the HTTP client with the same fixtures.
- [ ] No endpoint returns a secret, full API key, or another workspace's record.
- [ ] Error responses use the documented codes and never leak stack traces.
