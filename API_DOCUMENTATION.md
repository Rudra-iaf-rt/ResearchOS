# ResearchOS — API Documentation

Last updated: **December 4, 2026**

Phase 1, Phase 2, Phase 3, Phase 4, Phase 5, and Phase 6 APIs are Promise-based frontend service modules backed by the local demo database. They are intentionally shaped so a FastAPI client can replace the mock transport without changing pages. Phase 4 collaboration, integration, import, and trash behavior is local-only: no email, OAuth, provider call, webhook delivery, or real credential exists. Phase 5 insights are deterministic calculations over local records, and templates/checklist state are local-only. Phase 6 provider adapters are pure and offline; exports, backups, restores, API-key usage, and webhook deliveries are local simulations with no network I/O.

---

## 1. Conventions

| Topic | Behavior |
| --- | --- |
| Module location | `src/features/<feature>/api.ts` |
| Transport | `@/services/transport` (`WorkspaceTransport.read`/`mutate`); domain helpers in `@/services/domain/*` |
| Return type | `Promise<T>` for reads and writes |
| Latency | 90 ms in development, 0 ms in tests |
| Persistence | `localStorage` key `researchos.demo.db.v1`, version 8 |
| Identity | Supplied by `identityProvider`, never by page code |
| Permissions | Asserted inside mutating APIs |
| Errors | `Error` with a user-readable message; pages surface a toast or error state |
| Cache keys | Declared in `src/lib/query-keys.ts` |
| Sorting | Newest first unless noted |

TanStack Query is the expected consumer. Mutations invalidate the query keys they affect.

### Query keys

```ts
queryKeys = {
  projects, project(id), projectSummaries,
  tasks, milestones,
  notebooks, notebook(id),
  papers, files, folders,
  activity,
  notifications,
  dashboard,
  analytics,
  profile,
  workspace,
  preferences,
  identity,
  members,        // ["workspace", "members"]
  artifacts,
  researchLog,    // ["research-log"]
  feed,           // ["feed"]
  graph,          // ["graph"]
  projectGraph,   // ["graph", "project", id]
  knowledgeGraph, // ["graph", "knowledge"]
  citationGraph,  // ["graph", "citations", seedId]
  experiments, experiment(id), runs(experimentId),
  hypotheses, evidence(hypothesisId), evidenceAll,
  decisions, snapshots,
  history(artifactType, artifactId),
  // Phase 4
  sharing(artifactType, artifactId), // ["sharing", type, id]
  reviews,                           // ["reviews"]
  review(id),                        // ["reviews", id]
  comments(artifactType, artifactId),// ["comments", type, id]
  integrations,                      // ["integrations"]
  apiKeys,                           // ["integrations", "api-keys"]
  webhooks,                          // ["integrations", "webhooks"]
  importJobs,                        // ["import-jobs"]
  importJob(id),                     // ["import-jobs", id]
  trash,                             // ["trash"]
  memberInvitations,                 // ["workspace", "member-invitations"]
  // Phase 5
  templates,                         // ["templates"]
  insights,                          // ["insights"]
}
```

### Shared errors

| Condition | Message |
| --- | --- |
| Missing permission | `Missing permission: <permission>` |
| Log entry not found | `Research log entry not found` |
| Editing another actor's entry without `workspace:manage` | `You can only edit your own log entries` |
| Deleting another actor's entry without `workspace:manage` | `You can only delete your own log entries` |
| Duplicate share or pending invitation | `This person already has access` / `An invitation for this email is already pending` |
| Removing or demoting the last artifact owner | `An artifact must keep at least one owner` / `Keep at least one owner on this artifact` |
| Invalid review transition | `Cannot move a review from <status> to <status>` |
| Invalid or stale notebook comment anchor | `The anchored notebook entry no longer exists` / `The selected text range is invalid` |
| Removing or demoting the last workspace owner | `The last workspace owner cannot be removed` / `A workspace must keep at least one owner` |
| Invalid template name | `Give the template a name of at least 3 characters.` |
| Invalid template description | `Describe the template in at least 10 characters.` |
| Editing/deleting a system template | `System templates are read-only. Duplicate it to make changes.` / `System templates cannot be deleted.` |

---

## 2. Research Log API

`src/features/research-log/api.ts`

### `researchLogApi.list(): Promise<ResearchLogView[]>`

Returns all entries sorted by `occurredAt` descending, enriched with:

```ts
interface ResearchLogView extends ResearchLogEntry {
  actor: Person;
  projectTitle: string | null;
  artifactUrl: string | null;
}
```

Unknown actors fall back to an "Unknown researcher" person. Unknown projects yield `projectTitle: null`.

### `researchLogApi.create(input: ResearchLogInput): Promise<ResearchLogView>`

Requires `log:write`.

```ts
interface ResearchLogInput {
  mode: ResearchMode;             // reading | writing | experiment | analysis | review | admin
  title: string;                  // trimmed
  notes?: string;                 // trimmed; empty becomes undefined
  durationMinutes: number;
  occurredAt: string;             // ISO or datetime-local value
  projectId: string | null;
  artifact: ArtifactRef | null;
}
```

Behavior:

- Resolves the actor and workspace from the identity provider.
- Validates the project exists; otherwise stores `null`.
- Validates the artifact against database truth; unknown artifacts become `null`.
- Appends the entry with `createdAt`/`updatedAt` timestamps and sorts by occurrence.
- Writes a `research` activity event with `mode`, `artifact`, `workspaceId`, and `researchLogId`.
- Returns the newly enriched view.

### `researchLogApi.update(id, input): Promise<ResearchLogView>`

Requires `log:write`; requires ownership or `workspace:manage`.

Updates mode, title, notes, duration, occurrence, project, and artifact, then refreshes `updatedAt`, sorts, and writes an `updated a research log entry` activity event. Throws if the entry is missing.

### `researchLogApi.remove(id): Promise<{ id: string }>`

Requires `log:write`; requires ownership or `workspace:manage`.

Removes the entry and writes a `deleted a research log entry` activity event. The event retains the original project/mode context.

### Form validation (client)

`src/features/research-log/schema.ts`:

| Field | Rules |
| --- | --- |
| `mode` | One of the six modes |
| `title` | 3–140 characters after trim |
| `durationMinutes` | Integer, 5–1,440 |
| `occurredAt` | Non-empty valid date/time |
| `notes` | Optional, ≤ 2,000 characters |
| `projectId` | String (`"none"` or project ID) |
| `artifactKey` | String (`"none"` or `type:id`) |

### Pure helpers

`src/features/research-log/lib.ts`

| Function | Purpose |
| --- | --- |
| `toLogViews(db)` | Enrich and sort entries |
| `formatDuration(minutes)` | `25m`, `1h`, `1h 35m` |
| `filterLogViews(views, filters)` | Mode, project (`all`/`none`/ID), date range, search |
| `groupLogViews(views)` | Day groups with Today/Yesterday labels |
| `modeBreakdown(views)` | Minutes/entries/colors per mode |
| `summarizeLog(views)` | Today/week totals, active days, top mode |
| `toDateTimeLocal(value)` | Format for `datetime-local` inputs |
| `rangeStart(range)` | Start of today/7-day/30-day window |

---

## 3. Research Feed API

`src/features/feed/api.ts`

### `feedApi.list(): Promise<ResearchFeedItem[]>`

Merges two sources:

1. `db.activity` events **without** `researchLogId`.
2. All `db.researchLog` entries.

Normalization:

| Field | Activity source | Research log source |
| --- | --- | --- |
| `id` | `activity:<eventId>` | `log:<entryId>` |
| `source` | `"activity"` | `"research-log"` |
| `category` | event category | `"research"` |
| `action` | event action | `logged <duration> of <mode>` |
| `target` | event target | entry title |
| `detail` | event detail | entry notes |
| `actor` | event actor | directory lookup by `actorId` |
| `projectId` | event project | entry project |
| `artifact` | event artifact | entry artifact |
| `mode` | event mode | entry mode |
| `durationMinutes` | absent | entry duration |
| `createdAt` | event time | `occurredAt` |

Result is sorted by `createdAt` descending. Events that reference a log entry are skipped, so logged work appears exactly once.

### Pure helpers

`src/features/feed/lib.ts`

| Function | Purpose |
| --- | --- |
| `effectiveArtifactType(item)` | Explicit artifact type, else category-derived type, else `"none"` |
| `filterFeedItems(items, filters)` | Project, member, artifact type, category, search |
| `groupFeedItems(items)` | Day groups with Today/Yesterday labels |
| `feedMomentumEntries(items)` | `{ createdAt, minutes }` for momentum helpers |

Filter sentinels: `projectId` supports `"all"` and `"none"`; `artifactType` supports `"all"` and `"none"`; `category`/`memberId` support `"all"`.

---

## 4. Notifications API

`src/features/notifications/api.ts`

### `notificationsApi.list(): Promise<AppNotification[]>`

Returns all notifications sorted newest first. Kinds: `deadline`, `assignment`, `mention`, `review`, `system`.

### `notificationsApi.markRead(id): Promise<AppNotification[]>`

Sets `read: true` when found and returns the updated collection. Unknown IDs are ignored.

### `notificationsApi.markAllRead(): Promise<AppNotification[]>`

Marks every notification read.

### `notificationsApi.unreadCount(): Promise<number>`

Counts unread notifications.

The header popover still uses `list` and filters locally; the inbox uses the same list plus tabs.

---

## 5. Artifacts API

`src/features/artifacts/api.ts`

### `artifactsApi.list(): Promise<ArtifactOption[]>`

Scans the database and returns linkable records:

```ts
interface ArtifactOption extends ArtifactRef {
  projectId: string | null;
  href: string;
  meta: string; // project name, artifact label, or type fallback
}
```

Sources: projects, notebooks, papers, files, tasks, milestones.

### Helpers (`src/features/artifacts/lib.ts`)

| Function | Purpose |
| --- | --- |
| `scanArtifacts(db)` | Build artifact options from database truth |
| `resolveArtifact(db, type, id)` | Return a valid `ArtifactRef` or `null` |
| `artifactHref(ref)` | Route for project/notebook/paper/file; tasks and milestones go to `/app/tasks` |
| `parseArtifactKey(key)` | Parse `type:id` from a select value |
| `artifactKey(ref)` | Serialize an artifact to `type:id` or `"none"` |

---

## 6. Graph API

`src/features/graph/api.ts`

All methods are Promise-based reads through `readDb` (90 ms dev, 0 ms tests). They return plain graph payloads; pages never read graph arrays from storage.

### `graphApi.project(projectId): Promise<ProjectGraphPayload>`

```ts
interface ProjectGraphPayload extends GraphView {
  projectId: string;
  projectTitle: string;
}
```

- Throws `Project not found` when the project ID is unknown.
- Includes the project node, every node whose `metadata.projectId` matches, and one hop of linked paper nodes.
- Prunes edges that reference nodes outside the payload.
- Sorted by node type (project → hypothesis → experiment → run → decision → notebook → paper → dataset), then label.

### `graphApi.knowledge(): Promise<KnowledgeGraphPayload>`

```ts
interface KnowledgeGraphPayload extends GraphView { empty: boolean }
```

- Selects nodes touched by at least one `links` edge, restricted to project/notebook/paper/dataset/hypothesis/decision.
- Adds the owning project node for each linked artifact so project filters work.
- Returns `{ nodes: [], edges: [], empty: true }` when no artifact links exist.
- Page empty copy: “Link artifacts from any notebook or paper to start building your knowledge graph.”

### `graphApi.citations(seedId, radius = 1): Promise<CitationGraphPayload>`

```ts
interface CitationGraphPayload extends GraphView {
  seedId: string;          // normalized node id
  seedPaper: GraphNode | null;
}
```

- Builds the paper-only citation universe (seeded `citations` plus seeded citation edges).
- Accepts a raw paper ID or a `paper:<id>` node ID and normalizes it.
- Throws `Seed paper not found` for unknown seeds.
- Applies an undirected BFS (`radius` 1–2) and prunes edges outside the neighbourhood.

### `graphApi.citationUniverse(): Promise<CitationGraphPayload>`

Returns the full paper universe and edge list for local filtering. `seedId` defaults to the first library paper (`metadata.inLibrary !== false`).

### `graphApi.validate(): Promise<GraphValidationResult>`

```ts
interface GraphValidationResult {
  valid: boolean;
  issues: Array<{ edgeId?: string; nodeId?: string; message: string }>;
}
```

Checks duplicate node IDs, edges referencing missing nodes, and self-links.

### Pure helpers

| Function | Purpose |
| --- | --- |
| `validateGraph(nodes, edges)` | Full structural validation |
| `filterValidEdges(nodes, edges)` | Keep only edges whose endpoints exist and differ |
| `relatedNodeIds(focusId, edges)` | Focus node plus direct neighbours (used for dimming) |
| `computeLayout(nodes, edges, layout)` | dagre LR/TB, radial rings, or stored/grid manual positions |
| `filterGraph(graph, filters)` | Node types, statuses, run visibility, search; prunes edges |
| `filterCitationGraph(graph, seedId, filters)` | Library/year/tag/radius filtering while keeping the seed visible |
| `citationNeighborhood(seedId, edges, radius)` | Undirected BFS |
| `citationYearRange(nodes)` / `citationTagSet(nodes)` | Facet ranges |
| `extractOutline(html)` | TipTap HTML → ordered headings |
| `buildOutlineTree(headings)` | Nested outline tree |
| `moveOutlineSection(html, sourceId, targetId, position)` | Move a heading’s full section without touching other formatting |
| `buildProjectTaskTree(project, milestones, tasks)` | Project → milestone → task → subtask |
| `validateTaskReparent(tasks, taskId, parentTaskId, projectId)` | Reject self/descendant/cross-project/second-level parents |
| `buildFileTree(folders, files)` | Tree with rolled-up sizes/counts and visible orphans |
| `canMoveFolder(folders, id, parentId)` | Reject self/descendant targets |
| `folderDescendantIds(folders, id)` | Descendant set for move validation |
| `buildStressGraph(count)` | Deterministic stress fixture (used in tests) |

### Mutation APIs used by Phase 2 views

These extend existing feature APIs; they follow the same `mutateDb` + activity-event pattern.

| Method | Behavior |
| --- | --- |
| `tasksApi.rename(id, title)` | Trims the title, rejects empty, updates `updatedAt` |
| `tasksApi.reparent(id, { parentTaskId?, milestoneId? })` | Rejects self/descendant/cross-project/second-level parents; inherits the parent’s milestone; writes a `reorganized a task` activity |
| `milestonesApi.rename(id, title)` | Trims the title, rejects empty |
| `milestonesApi.remove(id)` | Deletes the milestone, keeps tasks and sets `milestoneId: null` |
| `filesApi.moveFile(id, folderId)` | Rejects a missing target folder |
| `filesApi.moveFolder(id, parentId)` | Rejects self/descendant targets with `A folder cannot move into itself or one of its descendants.` |
| `filesApi.moveFileToProject(id, projectId)` | Validates the project, updates the file, writes an activity event |
| `filesApi.moveFolderToProject(id, projectId)` | Validates the project, updates the folder and all descendants/files, writes an activity event |

Failed validations throw before any write, so the stored record is preserved.

---

## 7. Scientific Reasoning APIs

All modules use `readDb`/`mutateDb`, stamp `workspaceId` and the current actor, update `updatedAt`, and write activity/notifications for user-visible events.

### Experiments — `src/features/experiments/api.ts`

| Method | Returns | Notes |
| --- | --- | --- |
| `experimentsApi.list()` | `Promise<Experiment[]>` | All experiments |
| `experimentsApi.get(id)` | `Promise<Experiment>` | Throws `Experiment not found` |
| `experimentsApi.create(input)` | `Promise<Experiment>` | Validates project/hypothesis consistency and parameters; starts `draft`; logs + notifies |
| `experimentsApi.update(id, input)` | `Promise<Experiment>` | Partial update with link/parameter validation |
| `experimentsApi.setStatus(id, next)` | `Promise<Experiment>` | Enforces `experimentTransitions`; notifies on succeeded/failed |
| `experimentsApi.saveParameters(id, parameters)` | `Promise<Experiment>` | Validates non-empty/unique keys |
| `experimentsApi.saveNotes(id, html)` | `Promise<Experiment>` | TipTap HTML |
| `experimentsApi.linkArtifact(id, type, artifactId)` | `Promise<Experiment>` | Notebooks and files only; resolves against database truth |
| `experimentsApi.unlinkArtifact(id, type, artifactId)` | `Promise<Experiment>` | Removes the reference |
| `experimentsApi.remove(id)` | `Promise<{ id }>` | Also removes the experiment's versions |

### Runs — `src/features/runs/api.ts`

| Method | Returns | Notes |
| --- | --- | --- |
| `runsApi.list(experimentId)` | `Promise<ExperimentRun[]>` | Sorted by `runNumber` |
| `runsApi.listAll()` | `Promise<ExperimentRun[]>` | All runs |
| `runsApi.get(runId)` | `Promise<ExperimentRun>` | Throws `Run not found` |
| `runsApi.create(experimentId, { label })` | `Promise<ExperimentRun>` | Freezes experiment parameters; starts `queued`; logs activity |
| `runsApi.setStatus(runId, next)` | `Promise<ExperimentRun>` | Enforces `runTransitions`; writes timestamps, duration, logs, activity, and finish notification |

### Hypotheses and evidence

`src/features/hypotheses/api.ts`

| Method | Returns | Notes |
| --- | --- | --- |
| `hypothesesApi.list()` / `get(id)` | `Promise<Hypothesis[]>` / `Promise<Hypothesis>` | — |
| `hypothesesApi.create(input)` | `Promise<Hypothesis>` | Starts `proposed`; validates project |
| `hypothesesApi.update(id, input)` | `Promise<Hypothesis>` | Partial update |
| `hypothesesApi.setStatus(id, status)` | `Promise<Hypothesis>` | Any column move; supported/refuted log + notify |

`src/features/evidence/api.ts`

| Method | Returns | Notes |
| --- | --- | --- |
| `evidenceApi.list(hypothesisId)` | `Promise<HypothesisEvidence[]>` | Sorted oldest first |
| `evidenceApi.listAll()` | `Promise<HypothesisEvidence[]>` | All evidence |
| `evidenceApi.create(hypothesisId, input)` | `Promise<HypothesisEvidence>` | `stance` is supports/contradicts/neutral; resolves optional artifact; logs + notifies |
| `evidenceApi.remove(evidenceId)` | `Promise<{ id }>` | Logs the removal |

### Decisions — `src/features/decisions/api.ts`

| Method | Returns | Notes |
| --- | --- | --- |
| `decisionsApi.list()` / `get(id)` | `Promise<ResearchDecision[]>` / `Promise<ResearchDecision>` | — |
| `decisionsApi.create(input)` | `Promise<ResearchDecision>` | Validates title/context/decision, alternatives, and project-scoped artifacts; logs + notifies |
| `decisionsApi.update(id, input)` | `Promise<ResearchDecision>` | Re-validates the merged record |
| `decisionsApi.setStatus(id, status)` | `Promise<ResearchDecision>` | proposed/accepted/superseded |
| `decisionsApi.remove(id)` | `Promise<{ id }>` | Logs the deletion |

### Snapshots — `src/features/snapshots/api.ts`

| Method | Returns | Notes |
| --- | --- | --- |
| `snapshotsApi.list()` | `Promise<ResearchSnapshot[]>` | Newest first |
| `snapshotsApi.get(id)` | `Promise<ResearchSnapshot>` | Throws `Snapshot not found` |
| `snapshotsApi.candidates(projectId)` | `Promise<SnapshotCandidate[]>` | Notebooks, experiments, datasets, files, decisions |
| `snapshotsApi.create(input)` | `Promise<ResearchSnapshot>` | Requires at least one selected item; writes the immutable manifest; logs + notifies |
| `snapshotsApi.remove(id)` | `Promise<{ id }>` | Deletes the snapshot only; sources are untouched |
| `snapshotsApi.manifestExport(snapshot)` | `Promise<ManifestExport>` | Real JSON payload; metadata only |

### History and diff — `src/features/history/api.ts`

| Method | Returns | Notes |
| --- | --- | --- |
| `historyApi.list(type, id)` | `Promise<ArtifactVersion[]>` | Oldest first |
| `historyApi.get(versionId)` | `Promise<ArtifactVersion>` | Throws `Version not found` |
| `historyApi.create(type, id, options)` | `Promise<ArtifactVersion>` | Manual version |
| `historyApi.restore(versionId)` | `Promise<ArtifactVersion>` | Applies `data`, appends a new version, logs + notifies; never deletes history |

Pure helpers in `src/features/history/lib.ts`:

- `htmlToText`, `notebookVersionContent`, `experimentVersionContent`, `projectVersionContent`
- `recordArtifactVersion`, `nextVersionNumber`, `artifactSnapshot`
- `parseTableText` for the table diff mode

`HistoryDrawer` accepts `artifactType: "notebook" | "experiment" | "project" | "document"`, `artifactId`, `open`, and `onOpenChange`. `DiffViewer` accepts the two versions and a `mode` of `text`, `markdown`, or `table`.

### Status transition tables

| Experiment | Allowed next |
| --- | --- |
| draft | queued |
| queued | running |
| running | succeeded, failed |
| succeeded / failed | final |

| Run | Allowed next |
| --- | --- |
| queued | running |
| running | succeeded, failed |
| succeeded / failed | final |

---

## 8. Workspace API

`src/features/workspace/api.ts`

### `workspaceApi.members(): Promise<Person[]>`

Returns the workspace member directory derived from people referenced by database records, sorted by name. This supplies feed member filters without importing seed arrays.

`src/services/mock/directory.ts` exposes `buildPersonDirectory(db)` and `userToPerson(user)` internally for the same purpose.

---

## 9. Identity API

`src/services/identity/index.ts`

### `identityProvider.getIdentity(): Promise<Identity>`

Current implementation: `DevelopmentIdentityProvider`.

```ts
interface Identity {
  user: {
    id: string; name: string; email: string; initials: string;
    role: string; institution: string; avatarColor: string;
  };
  workspace: { id: string; name: string; slug: string };
  role: "owner" | "admin" | "editor" | "commenter" | "viewer";
  permissions: Permission[];
  provider: "development" | "clerk";
}
```

Development behavior: reads the demo user/workspace, assigns `owner`, and returns the owner permission set.

### `getCurrentActor(): Promise<CurrentActor>`

```ts
{ userId: string; workspaceId: string; name: string; initials: string }
```

Used for stamping records and activity events.

### Permission helpers

| Function | Purpose |
| --- | --- |
| `permissionsForRole(role)` | Copy of the role's permission list |
| `can(identity, permission)` | Boolean check |
| `assertPermission(identity, permission)` | Throws `Missing permission: <permission>` |

Permission values: `artifact:read`, `artifact:write`, `artifact:delete`, `log:write`, `review:submit`, `member:manage`, `workspace:manage`, `integration:manage`, `data:export`.

### React hooks (`use-identity.ts`)

| Hook | Returns |
| --- | --- |
| `useIdentity()` | TanStack Query result for the identity (60 s stale time) |
| `usePermissions()` | `{ identity, role, isLoading, can(permission) }` |

---

## 10. Dashboard API

`src/features/dashboard/api.ts`

### `dashboardApi.get(): Promise<DashboardPayload>`

Reads the database once and returns:

```ts
{
  user, workspace, preferences, analytics, stats,
  projects: ProjectSummary[],
  tasks, milestones, notebooks, papers, files,
  activity: ActivityEvent[],
  researchLog: ResearchLogView[],
  notifications: AppNotification[], // newest first
}
```

`stats` retains the Stage 1 shape (`activeProjects`, `completedProjects`, `pendingTasks`, `documents`, `notebookEntries`, `libraryPapers`, `overdueTasks`, `storageUsed`). Phase 1 sections derive from `researchLog`, `notifications`, `tasks`, `milestones`, and `activity`.

---

## 11. Phase 4 Collaboration APIs

Every Phase 4 service resolves the actor through `getCollaborationContext()` and enforces permissions with `assertPermissionFor()` before mutating. Reads and writes filter by `db.workspace.id`, so records from another workspace are neither visible nor addressable. All behavior is local and demo-only.

### 11.1 Sharing API

`src/features/sharing/api.ts`

| Method | Signature | Notes |
| --- | --- | --- |
| `listShares` | `(artifactType, artifactId) => Promise<Share[]>` | Materializes the artifact owner's share once, then sorts owner first and the rest by name |
| `getShare` | `(id) => Promise<Share>` | Throws `Share not found` |
| `createShare` | `(input: ShareInput) => Promise<Share>` | Requires `artifact:write`; rejects duplicate people and invalid roles; writes activity |
| `updateShare` | `(id, role) => Promise<Share>` | Rejects demoting the only owner; writes activity |
| `removeShare` | `(id) => Promise<{ id }>` | Rejects removing the only owner; writes activity |
| `listInvitations` | `(artifactType, artifactId) => Promise<ShareInvitation[]>` | Newest first |
| `createInvitation` | `(input: ShareInvitationInput) => Promise<ShareInvitation>` | Validates email/role, rejects duplicate pending email, writes activity and a demo notification; no email is sent |
| `cancelInvitation` | `(id) => Promise<ShareInvitation>` | Only `pending` invitations can be cancelled; status becomes `cancelled` |
| `getLink` | `(artifactType, artifactId) => Promise<ShareLink \| null>` | One link per artifact |
| `upsertLink` | `(input: ShareLinkInput) => Promise<ShareLink>` | Creates or updates enablement, `view`/`comment` access, and optional expiry; tokens are `demo_share_*` |

```ts
interface ShareInput {
  artifactType: "project" | "notebook" | "experiment" | "decision";
  artifactId: string;
  personId: string;
  role: "owner" | "editor" | "commenter" | "viewer";
}

interface ShareInvitationInput {
  artifactType: ShareArtifactType;
  artifactId: string;
  email: string;
  role: ShareRole;
}

interface ShareLinkInput {
  artifactType: ShareArtifactType;
  artifactId: string;
  enabled: boolean;
  access: "view" | "comment";
  expiresAt: string | null;   // ISO or null for never
}
```

### 11.2 Reviews API

`src/features/reviews/api.ts`

| Method | Signature | Notes |
| --- | --- | --- |
| `list` | `() => Promise<ReviewRequest[]>` | Workspace-scoped, newest updated first |
| `get` | `(id) => Promise<ReviewRequest>` | Throws `Review not found` |
| `preview` | `(id) => Promise<string>` | Read-only plain-text preview resolved from the artifact |
| `listByArtifact` | `(artifactType, artifactId) => Promise<ReviewRequest[]>` | Used by artifact surfaces |
| `create` | `(input: ReviewInput) => Promise<ReviewRequest>` | Requires `review:submit`; validates message (≥5 chars), artifact, active reviewer; rejects self-review and duplicate active reviews; writes activity + notification |
| `transition` | `(id, next: ReviewStatus) => Promise<ReviewRequest>` | Enforces the lifecycle table; caller must be reviewer, requester, or owner |
| `start` | `(id) => Promise<ReviewRequest>` | `transition(id, "in_review")` |
| `approve` | `(id) => Promise<ReviewRequest>` | `transition(id, "approved")` |
| `requestChanges` | `(id) => Promise<ReviewRequest>` | `transition(id, "changes_requested")` |
| `reopen` | `(id) => Promise<ReviewRequest>` | `transition(id, "in_review")`; clears `completedAt` |
| `remove` | `(id) => Promise<{ id }>` | Requester or workspace owner only; also removes review discussion comments |

```ts
interface ReviewInput {
  artifactType: "project" | "notebook" | "experiment" | "decision";
  artifactId: string;
  reviewerId: string;
  message: string;          // trimmed, minimum 5 characters
  dueDate?: string | null;  // stored as ISO or null
}
```

| From | Allowed next |
| --- | --- |
| `open` | `in_review` |
| `in_review` | `approved`, `changes_requested` |
| `approved` | `in_review` (reopen) |
| `changes_requested` | `in_review` (reopen) |

Every transition updates `updatedAt`, sets `completedAt` only for terminal states, writes activity, and pushes a review notification.

### 11.3 Comments API

`src/features/comments/api.ts`

| Method | Signature | Notes |
| --- | --- | --- |
| `listByArtifact` | `(artifactType, artifactId) => Promise<Comment[]>` | Oldest first; includes roots and replies |
| `get` | `(id) => Promise<Comment>` | Throws `Comment not found` |
| `create` | `(input: CommentInput) => Promise<Comment>` | Requires `artifact:read`; validates the artifact and optional anchor; writes activity + notification |
| `reply` | `(parentId, body) => Promise<Comment>` | Attaches to the root thread; replies have no anchor |
| `update` | `(id, body) => Promise<Comment>` | Author or workspace owner only |
| `resolve` | `(id) => Promise<Comment>` | Roots only; records resolver and timestamp |
| `reopen` | `(id) => Promise<Comment>` | Roots only; clears resolution |
| `remove` | `(id) => Promise<{ id }>` | Author or owner; removing a root also removes its replies |

```ts
interface CommentInput {
  artifactType: "project" | "notebook" | "experiment" | "decision" | "graph_node" | "review" | "paper" | "file";
  artifactId: string;
  body: string;
  anchor?: CommentAnchor | null;
}

interface CommentAnchor {
  entryId: string;  // notebook entry
  from: number;     // TipTap position
  to: number;       // TipTap position, must be > from
  quote: string;    // selected text, trimmed and required
}
```

Anchor rules: anchors are accepted only for `artifactType === "notebook"`; the entry must still exist; `from`/`to` must be finite, non-negative, and `to > from`; the quote must be non-empty. The UI re-validates the range against current content and reports a stale anchor instead of silently reattaching it. Graph-node comments pass the node ID as `artifactId`.

### 11.4 Integrations API

`src/features/integrations/api.ts`

| Method | Signature | Notes |
| --- | --- | --- |
| `list` | `() => Promise<IntegrationConnection[]>` | Workspace-scoped connections |
| `get` | `(id) => Promise<IntegrationConnection \| null>` | By integration ID |
| `connectDemo` | `(id) => Promise<IntegrationConnection>` | Requires `integration:manage`; stores a simulated connection with mock scopes and writes activity + notification |
| `updateConfig` | `(id, { scopes }) => Promise<IntegrationConnection>` | At least one scope is required |
| `disconnect` | `(id) => Promise<{ id }>` | Removes the demo connection only |
| `listApiKeys` | `() => Promise<DemoApiKey[]>` | Metadata only; newest first |
| `createDemoApiKey` | `(input) => Promise<{ record, token }>` | Returns the full nonfunctional token once; stores only prefix + last four, scopes, expiry, and usage metadata |
| `revokeApiKey` | `(id) => Promise<DemoApiKey>` | Stamps `revokedAt`; already-revoked keys are rejected |
| `listWebhooks` | `() => Promise<WebhookConfig[]>` | Newest first |
| `createWebhook` | `(input) => Promise<WebhookConfig>` | Requires `https://` and at least one event |
| `updateWebhook` | `(id, partial) => Promise<WebhookConfig>` | Re-validates URL and events |
| `testWebhookDemo` | `(id) => Promise<{ ok, simulated, message, webhook }>` | Deterministic success; appends a simulated delivery; no network request |
| `removeWebhook` | `(id) => Promise<{ id }>` | Local record only; also removes its deliveries |

Phase 6 adds registry, provider, sync, external-record, export, backup, restore, and delivery methods. See section 12.

```ts
interface DemoApiKeyInput {
  name: string;             // trimmed, minimum 3 characters
  scopes: string[];         // must be supported demo scopes
  expiresInDays?: number | null;
}

interface WebhookInput {
  name: string;
  url: string;       // must start with https://
  events: string[];  // at least one
  enabled: boolean;
}
```

Demo token format: `demo_not_a_real_key_<uid>`. The full token is returned once, never logged, and never persisted; only `prefix` and `lastFour` are stored.

### 11.5 Import API

`src/features/import/api.ts`

| Method | Signature | Notes |
| --- | --- | --- |
| `validateImport` | `(input: ValidateImportInput) => Promise<ValidationResult>` | Maps source columns, enforces title, detects duplicates by normalized DOI, external provider ID, then normalized title + year |
| `createImportJob` | `(input: CreateImportJobInput) => Promise<ImportJob>` | Requires `artifact:write`; persists records, mapping, and summary with status `ready` |
| `getImportJob` | `(id) => Promise<ImportJob>` | Throws `Import job not found` |
| `listImportHistory` | `() => Promise<ImportJob[]>` | Workspace-scoped, newest first |
| `executeImport` | `(jobId, options?) => Promise<ImportSummary>` | Writes valid records, skips duplicates unless `overwriteDuplicates`, reports progress, writes activity + notification |
| `cancelImport` | `(jobId) => Promise<ImportJob>` | Sets `cancelled` unless already completed |
| `toImportRecords` | `(records: ValidatedRecord[]) => ImportRecord[]` | Adapter from validation output to job records |
| `emptySummary` | `(total?) => ImportSummary` | Exposed for tests |

```ts
interface ValidateImportInput {
  records: ParsedSourceRecord[];
  mapping: Record<string, string>;  // ResearchOS field -> source column
  projectId: string | null;
}

interface ExecuteImportOptions {
  overwriteDuplicates?: boolean;
  onProgress?: (processed: number, total: number) => void;
}
```

Job statuses: `ready → importing → completed | cancelled | failed`. Record statuses: `valid | invalid | duplicate | imported | skipped | failed`. Imported papers receive `provenance = { source, sourceFile, importedAt, importJobId }`. Overwrite updates the existing paper in place only when the caller explicitly sets `overwriteDuplicates`.

### 11.6 Trash API

`src/features/trash/api.ts`

`softDeleteArtifact(db, artifactType, artifactId, actor)` is the single deletion path used by every existing remove API. It snapshots the original record plus owned relationships (tasks, notebook entries, runs, evidence, versions, links, etc.) into a `TrashItem`, removes the live record, and preserves IDs for restore.

| Method | Signature | Notes |
| --- | --- | --- |
| `list` | `() => Promise<TrashItem[]>` | Workspace-scoped, newest deletion first |
| `get` | `(id) => Promise<TrashItem>` | Throws `Trash item not found` |
| `count` | `() => Promise<number>` | Sidebar badge |
| `restore` | `(id) => Promise<{ item, warnings }>` | Re-inserts the snapshot and owned records with original IDs; reports missing-link warnings |
| `restoreMany` | `(ids) => Promise<{ restored, warnings }>` | Bulk restore |
| `removePermanently` | `(id) => Promise<{ id }>` | Requires `artifact:delete`; removes only the trash snapshot |
| `removeManyPermanently` | `(ids) => Promise<{ removed }>` | Bulk permanent deletion |
| `cleanupExpired` | `() => Promise<{ removed }>` | Deletes entries whose `expiresAt` has passed; runs when Trash loads |

`TRASH_RETENTION_DAYS` is `30`. `expiresAt` is stored on the snapshot at deletion time.

### 11.7 Members API

`src/features/members/api.ts`

| Method | Signature | Notes |
| --- | --- | --- |
| `list` | `() => Promise<WorkspaceMember[]>` | Owner first, then alphabetical; workspace-scoped |
| `get` | `(id) => Promise<WorkspaceMember>` | Throws when not in the workspace |
| `invite` | `(input: MemberInviteInput) => Promise<MemberInvitation>` | Requires `member:manage`; rejects existing active emails and duplicate pending invitations; only owners may invite owners; writes activity + notification; no email is sent |
| `updateRole` | `(id, role) => Promise<WorkspaceMember>` | Owner only; rejects invalid roles and demoting the last owner |
| `remove` | `(id) => Promise<{ id }>` | Owner only; rejects self-removal and removing the last owner; artifacts remain |
| `listPendingInvitations` | `() => Promise<MemberInvitation[]>` | Pending only |
| `resendInvitationDemo` | `(id) => Promise<MemberInvitation>` | Increments `resendCount`, stamps `lastSentAt`; no email is sent |
| `cancelInvitation` | `(id) => Promise<MemberInvitation>` | Pending only; status becomes `cancelled` |

```ts
interface MemberInviteInput {
  email: string;
  role: "owner" | "editor" | "commenter" | "viewer";
}
```

---

## 12. Phase 6 Integration & Data APIs

### 12.1 Provider registry and adapters

`src/features/integrations/registry.ts`, `types.ts`, and `adapters/*`

The registry is the single source of provider metadata, capabilities, config fields, demo records, typed events, and API-key scopes. `lib.ts` re-exports it for older imports.

```ts
type ProviderStatus =
  | "not_connected" | "configuration_required" | "connected_demo"
  | "syncing" | "error" | "disconnected";

interface ProviderAdapter {
  id: IntegrationId;
  capabilities: IntegrationCapability[];
  validateConfig(config: Record<string, string>): { ok: boolean; errors: IntegrationError[] };
  previewSync(config: Record<string, string>, context: AdapterContext): SyncPreview;
  importSelection(...): Promise<...>;
  link?(...): Promise<...>;
}
```

| Export | Purpose |
| --- | --- |
| `integrationDefinitions` | Provider catalogue rendered by the page |
| `integrationById(id)` | Metadata lookup |
| `adapterById(id)` | Adapter lookup |
| `isIntegrationId(value)` | Type guard |
| `integrationEventOptions` | Typed webhook event catalogue |
| `apiKeyScopeOptions` | Demo API-key scopes |

Adapters are pure: `validateConfig` and `previewSync` never call the network and never receive the full stored secret. Duplicate previews are deterministic from the supplied `AdapterContext` (`existingPaperDois`, `existingPaperTitles`, `existingPaperExternalIds`).

### 12.2 Phase 6 `integrationsApi` methods

`src/features/integrations/api.ts` (extends section 11.4)

| Method | Signature | Notes |
| --- | --- | --- |
| `overview` | `() => Promise<IntegrationOverview>` | Registry definitions joined with connections, sync jobs, external records |
| `providerStatus` | `(id) => Promise<ProviderStatusSnapshot>` | Derived status + label + config completeness |
| `connect` | `(id, { config, scopes? }) => Promise<IntegrationConnection>` | Validates config; persists non-secret fields + `secretLastFour`; writes sync job + activity |
| `saveProviderConfig` | `(id, config) => Promise<IntegrationConnection>` | Re-validates and updates config without exposing secrets |
| `previewSync` | `(id, config?) => Promise<SyncPreview>` | Deterministic preview; marks duplicates; no writes |
| `listSyncJobs` | `(providerId?) => Promise<IntegrationSyncJob[]>` | Workspace-scoped, newest first |
| `listExternalRecords` | `(providerId?, projectId?) => Promise<IntegrationExternalRecord[]>` | Linked and imported external metadata |
| `importZotero` | `({ selection, projectId }) => Promise<{ syncJob, summary }>` | Reuses the import engine; provenance includes provider/external ID |
| `importOrcid` | `({ projectId? }) => Promise<IntegrationSyncJob>` | Demo identity metadata |
| `importDriveMetadata` | `({ selection, projectId }) => Promise<{ syncJob, summary }>` | File metadata only; `provenance.metadataOnly` |
| `linkRepository` | `({ projectId, externalId }) => Promise<IntegrationExternalRecord>` | Rejects duplicate project/repository links |
| `unlinkExternalRecord` | `(id) => Promise<{ id }>` | Removes the link record |
| `simulateApiKeyUsage` | `(id) => Promise<DemoApiKey>` | Increments usage; rejects revoked/expired keys |
| `listWebhookDeliveries` | `(webhookId?) => Promise<WebhookDelivery[]>` | Simulated history |
| `retryWebhookDelivery` | `(deliveryId) => Promise<WebhookDelivery>` | Requires an enabled webhook; increments attempt |
| `webhookPayloadPreview` | `(eventType, payload?) => WebhookPayloadEnvelope` | Typed demo envelope |

```ts
interface IntegrationSyncJob {
  id: string; providerId: IntegrationId;
  direction: "import" | "export" | "preview" | "link";
  status: "queued" | "running" | "completed" | "failed";
  simulated: true;
  summary: { scanned: number; created: number; skipped: number; failed: number };
}
```

All mutating methods require `integration:manage`; imports also require `artifact:write` through the import engine.

### 12.3 Import parsers and duplicate rules

`src/features/import/api.ts` and `lib/parsers.ts`, `lib/mapping.ts`

| Export | Purpose |
| --- | --- |
| `parseBibTeX(text)` | BibTeX → records |
| `parseCSV(text)` | CSV → records with detected columns |
| `parseJSON(text)` | JSON arrays or `{ data/payload: { papers/library/items } }` |
| `parseResearchOSExport(text)` | ResearchOS export or backup envelope → records |
| `detectColumns(records)` | Suggested mapping |
| `toImportRecords(validated)` | Validation output → job records |

Duplicate precedence is deterministic: normalized DOI, then external provider ID, then normalized title + year. Imported papers retain `provenance = { source, sourceFile, importedAt, importJobId, externalId?, originalValues, mapping }`.

### 12.4 Export, backup, and restore

`src/features/settings/data-api.ts`, `src/features/settings/backup-schema.ts`

| Method | Signature | Notes |
| --- | --- | --- |
| `createExport` | `({ scope, format, projectId? }) => Promise<ExportResult>` | Requires `data:export`; validates scope/format, records an export job; returns content + filename |
| `createBackup` | `() => Promise<ExportResult>` | Requires `data:export`; full workspace backup with 38 collections, redaction notes, per-collection checksums |
| `listExportJobs` | `() => Promise<ExportJob[]>` | Active workspace only; newest first |
| `listBackupManifests` | `() => Promise<BackupManifest[]>` | Active workspace only; newest first |
| `previewRestore` | `(text, { remapWorkspace? }) => Promise<RestorePreview>` | Validates envelope/schema/checksums/records/IDs/relationships; reports collections, counts, warnings, and workspace match before writing |
| `restoreBackup` | `(text, "merge" \| "clean", { remapWorkspace? }) => Promise<RestoreResult>` | Requires `data:restore`; merge assigns new IDs and remaps nested references, clean replaces complete-backup collections only |

```ts
type ExportScope = "workspace" | "library" | "notebook" | "project" | "experiments";
type ExportFormat = "json" | "csv" | "bibtex" | "markdown";

interface BackupManifest {
  schemaVersion: 8;
  checksum: string;                 // SHA-256 over the serialized payload
  checksumAlgorithm: "SHA-256";
  recordCounts: Record<string, number>;
  includedCollections: string[];
  excludedCollections: string[];
  excludedFields: Record<string, string[]>;
  collectionChecksums: Record<string, string>;
  workspaceId: string;
  workspace: { id: string; name: string; slug: string };
  complete: boolean;
  format: "researchos.backup.v1";
  createdAt: string;
}

interface RestoreOptions {
  remapWorkspace?: boolean;         // explicit opt-in for a foreign backup
}

interface RestoreResult {
  strategy: "merge" | "clean";
  imported: number;
  skipped: number;
  collections: string[];
  warnings: string[];
  remappedWorkspace: boolean;
}
```

A workspace JSON export is a `researchos.backup` envelope with `complete: true`; project/library/notebook exports use `researchos.export` and never claim completeness. `FULL_BACKUP_COLLECTIONS` covers projects, tasks, milestones, notebooks, papers, files, folders, experiments, runs, hypotheses, evidence, decisions, snapshots, versions, graph nodes/edges, citations, comments, reviews, shares/links/invitations, activity, research log, notifications, trash, members/invitations, templates, integrations, sync/external records, API keys, webhooks, deliveries, import/export jobs, and backup manifests. `analytics`, `user`, `workspace`, and `preferences` are declared exclusions. Credential-shaped fields are removed and listed in `manifest.excludedFields`.

Restore parses and validates before any write. A checksum, schema, record, duplicate-ID, relationship, or workspace error throws `RestoreValidationError` before persistence. Merge keeps existing records, gives colliding incoming records new IDs, and remaps references. Clean restore requires a complete backup, replaces only backed-up collections, keeps the active workspace/profile/preferences/integrations/keys, and is atomic. Foreign-workspace payloads are rejected unless `remapWorkspace: true`.

---

## 13. Phase 5 Insights & Templates APIs

### 13.1 Insights - `src/features/insights/api.ts`

```ts
insightsApi.get(filters: InsightsFilters): Promise<InsightsResult>
```

`InsightsFilters` is `{ range: "7d" | "30d" | "90d" | "custom"; projectId: string | "all"; startDate: string; endDate: string }`. The API reads the database once and delegates to pure functions in `features/insights/lib.ts`.

Pure helpers:

| Helper | Purpose |
| --- | --- |
| `resolveInsightsWindow(filters, now?)` | Preset/custom inclusive window; invalid custom dates fall back to 30 days with `fellBack: true` |
| `buildInsights(db, filters, now?)` | Metrics with previous-period trends, sparkline buckets, mode balance, current-state milestones, demo funnel, run success, `hasData` |
| `buildStalledProjects(db, projectId, now?)` | Open projects with no research activity for ≥14 days, using logs, runs, notebooks, snapshots, and decisions |

`InsightsResult` includes `filters`, `window`, `hasData`, `metrics` (`researchMinutes`, `completedTasks`, `experimentRuns`, `notebookEntries`), `modeBalance`, `milestones` (`historical: false`), `publicationFunnel` (`demo: true`), `runSuccess`, and `stalledProjects`.

### 13.2 Templates - `src/features/templates/api.ts`

```ts
templatesApi.list(): Promise<ResearchTemplate[]>
templatesApi.get(id): Promise<ResearchTemplate>
templatesApi.create(input: TemplateInput): Promise<ResearchTemplate>
templatesApi.update(id, input): Promise<ResearchTemplate>
templatesApi.remove(id): Promise<{ id: string }>
templatesApi.createFromProject(projectId, overrides?): Promise<ResearchTemplate>
templatesApi.createFromNotebook(notebookId, overrides?): Promise<ResearchTemplate>
templatesApi.createFromExperiment(experimentId, overrides?): Promise<ResearchTemplate>
```

`TemplateInput` is `{ kind, name, description, accent?, definition }`. Mutations require `artifact:write`; system templates reject update/delete. `createFromNotebook` copies entry titles only, never note bodies. `createFromProject` omits collaborators and owner data.

Pure helpers (`features/templates/lib.ts`):

| Helper | Purpose |
| --- | --- |
| `createKindForTemplate(kind)` | Maps protocol → `notebook`, others to their own create kind |
| `groupTemplatesByKind(templates)` | Four groups with system templates first |
| `templateToProjectDefaults/NotebookDefaults/ExperimentDefaults` | Editable prefill values for the existing dialogs |
| `projectTemplateDefinition/notebookTemplateDefinition/experimentTemplateDefinition` | Derivation used by Save as Template |

### 13.3 Getting started - `src/features/getting-started/lib.ts`

| Helper | Purpose |
| --- | --- |
| `computeGettingStarted(counts, dismissedAt?)` | Five steps, completed count, percent, `allDone`, dismissal |
| `countsFromDatabase(db)` | Real project/log-entry/notebook-entry/paper/snapshot counts |
| `buildGettingStarted(db)` | Convenience wrapper used by `dashboardApi.get()` |

`dashboardApi.get()` now returns `gettingStarted` alongside the existing payload. Dismiss/restore uses `settingsApi.updatePreferences({ gettingStartedDismissedAt })`.

### 13.4 Shortcuts and commands

| Module | Exports |
| --- | --- |
| `components/navigation/shortcuts.ts` | `shortcutGroups`, `isEditableTarget`, `isShortcutHelpKey`, `goToRoutes` |
| `components/navigation/shortcuts-sheet.tsx` | `ShortcutsSheet` (labelled dialog, Escape close, focus restore) |
| `components/navigation/command-palette-commands.ts` | `commandDescriptors`, `canRunCommand`, `availableCommands`, `duplicateCommandIds` |

`CommandDescriptor.action` is one of `{ type: "navigate", href }`, `{ type: "create", kind }`, `{ type: "shortcuts" }`, or `{ type: "theme" }`. `permission` hides create actions from viewers.

---

## 14. Database schema (v8)

`src/services/mock/storage.ts`, `src/services/mock/seed.ts`, `src/types/index.ts`

```ts
interface ResearchDatabase {
  version: 8;
  user: UserProfile;
  workspace: Workspace;
  preferences: AppPreferences;
  projects: Project[];               // records gain optional workspaceId/createdBy/updatedBy in v8
  tasks: Task[];                     // + milestoneId?, parentTaskId?
  milestones: Milestone[];
  notebooks: Notebook[];
  papers: Paper[];
  files: ResearchFile[];
  folders: Folder[];                 // + projectId?
  activity: ActivityEvent[];
  researchLog: ResearchLogEntry[];   // added in v2
  graphNodes: GraphNode[];           // added in v3
  graphEdges: GraphEdge[];           // added in v3
  citations: CitationLink[];         // added in v3
  experiments: Experiment[];         // added in v4
  experimentRuns: ExperimentRun[];   // added in v4
  hypotheses: Hypothesis[];          // added in v4
  evidence: HypothesisEvidence[];    // added in v4
  decisions: ResearchDecision[];     // added in v4
  snapshots: ResearchSnapshot[];     // added in v4
  versions: ArtifactVersion[];       // added in v4
  shares: Share[];                   // added in v5
  shareLinks: ShareLink[];           // added in v5
  shareInvitations: ShareInvitation[]; // added in v5
  reviews: ReviewRequest[];          // added in v5
  comments: Comment[];               // added in v5
  integrations: IntegrationConnection[]; // added in v5
  apiKeys: DemoApiKey[];             // added in v5; metadata extended in v7
  webhooks: WebhookConfig[];         // added in v5
  importJobs: ImportJob[];           // added in v5
  trash: TrashItem[];                // added in v5
  members: WorkspaceMember[];        // added in v5
  memberInvitations: MemberInvitation[]; // added in v5
  templates: ResearchTemplate[];     // added in v6; user templates gain v8 ownership
  integrationSyncJobs: IntegrationSyncJob[];        // added in v7
  integrationExternalRecords: IntegrationExternalRecord[]; // added in v7
  exportJobs: ExportJob[];                            // added in v7
  backupManifests: BackupManifest[];                  // added in v7
  webhookDeliveries: WebhookDelivery[];               // added in v7
  notifications: AppNotification[];
  analytics: AnalyticsPoint[];
}
```

v8 does not add top-level collections. It backfills optional `workspaceId`, `createdBy`, and `updatedBy` on workspace-owned records, preserving every ID and existing field. System templates remain global; legacy records without a stamp are treated as belonging to the active workspace. `WorkspaceTransport` (`src/services/contracts`) is the read/write seam, and `src/services/validation` provides Zod input schemas.

### GraphNode / GraphEdge / CitationLink

| Type | Fields |
| --- | --- |
| `GraphNode` | `id`, `type` (project/experiment/run/hypothesis/paper/notebook/dataset/decision), `label`, optional `status`, `parentId`, `metadata` |
| `GraphEdge` | `id`, `from`, `to`, `type` (depends/derived_from/cites/tests/links/branches) |
| `CitationLink` | `id`, `from`, `to` — undirected mock citation edge |

Artifact node IDs are `project:<id>`, `paper:<id>`, `notebook:<id>`, and `dataset:<fileId>`. Seeded graph-only nodes use plain IDs. `metadata.inLibrary === false` marks external citation nodes that are not part of the local library.

### Phase 3 reasoning types

| Type | Key fields |
| --- | --- |
| `Experiment` | `id`, `workspaceId`, `projectId`, `hypothesisId`, `title`, `description`, `status`, `parameters`, `notes`, `artifactRefs`, `owner`, `createdBy`, timestamps |
| `ExperimentRun` | `id`, `experimentId`, `projectId`, `runNumber`, `label`, `status`, `parameters` (frozen), `logs`, `artifactRefs`, `startedAt`, `endedAt`, `durationSeconds`, timestamps |
| `Hypothesis` | `id`, `projectId`, `researchQuestion`, `statement`, `status`, `owner`, timestamps |
| `HypothesisEvidence` | `id`, `hypothesisId`, `stance`, `description`, `artifact`, timestamps |
| `ResearchDecision` | `id`, `projectId`, `title`, `context`, `decision`, `alternatives`, `artifacts`, `status`, `owner`, timestamps |
| `ResearchSnapshot` | `id`, `projectId`, `label`, `description`, `manifest`, `doi`, `createdBy`, `createdAt` |
| `ArtifactVersion` | `id`, `artifactType`, `artifactId`, `versionNumber`, `label`, `summary`, `content`, `data`, `author`, `createdAt` |

Status unions:

```ts
type ExperimentStatus = "draft" | "queued" | "running" | "succeeded" | "failed";
type RunStatus = "queued" | "running" | "succeeded" | "failed";
type HypothesisStatus = "proposed" | "testing" | "supported" | "refuted";
type EvidenceStance = "supports" | "contradicts" | "neutral";
type DecisionStatus = "proposed" | "accepted" | "superseded";
type SnapshotArtifactType = "notebook" | "experiment" | "dataset" | "file" | "decision";
type VersionArtifactType = "notebook" | "experiment" | "project" | "document";
```

`SnapshotManifestEntry` stores `artifactId`, `artifactType`, `title`, `projectId`, `versionRef`, and `selectedAt` once at creation. `ArtifactVersion.data` is one of `notebook`, `experiment`, `project`, or `document` snapshot shapes; `content` is the plain-text rendering used by diffs.

### Phase 4 collaboration types

| Type | Key fields |
| --- | --- |
| `Share` | `id`, `workspaceId`, `artifactType`, `artifactId`, `personId`, `person`, `email`, `role`, `invitedBy`, timestamps |
| `ShareLink` | `id`, `workspaceId`, `artifactType`, `artifactId`, `token`, `enabled`, `access`, `expiresAt`, timestamps |
| `ShareInvitation` | `id`, `workspaceId`, `artifactType`, `artifactId`, `email`, `role`, `status` (`pending`/`cancelled`/`accepted`), `invitedBy`, timestamps |
| `ReviewRequest` | `id`, `workspaceId`, `artifactType`, `artifactId`, `artifactLabel`, `projectId`, `requester`, `reviewer`, `message`, `status`, `dueDate`, `requestedAt`, `updatedAt`, `completedAt` |
| `Comment` | `id`, `workspaceId`, `artifactType`, `artifactId`, `parentId`, `author`, `body`, `anchor`, `resolved`, `resolvedBy`, `resolvedAt`, timestamps |
| `IntegrationConnection` | `id`, `workspaceId`, `integrationId`, `status`, `accountLabel`, `scopes`, `connectedAt`, `connectedBy` |
| `DemoApiKey` | `id`, `workspaceId`, `name`, `prefix`, `lastFour`, `scopes`, `createdBy`, `createdAt`, `revokedAt`, `expiresAt`, `lastUsedAt`, `usageCount` |
| `WebhookConfig` | `id`, `workspaceId`, `name`, `url`, `events`, `enabled`, `lastTestedAt`, `lastTestResult`, timestamps |
| `ImportJob` | `id`, `workspaceId`, `source`, `fileName`, `status`, `mapping`, `records`, `summary`, `overwriteDuplicates`, `createdBy`, timestamps |
| `TrashItem` | `id`, `workspaceId`, `artifactType`, `artifactId`, `label`, `projectId`, `deletedBy`, `deletedAt`, `expiresAt`, `artifact`, `related` |
| `WorkspaceMember` | `id`, `workspaceId`, `userId`, `name`, `email`, `initials`, `avatarColor`, `role`, `status`, `joinedAt`, timestamps |
| `MemberInvitation` | `id`, `workspaceId`, `email`, `role`, `status`, `invitedBy`, `resendCount`, `lastSentAt`, timestamps |

Phase 4 status unions:

```ts
type ShareRole = "owner" | "editor" | "commenter" | "viewer";
type ShareLinkAccess = "view" | "comment";
type ReviewStatus = "open" | "in_review" | "approved" | "changes_requested";
type IntegrationId = "zotero" | "orcid" | "google-drive" | "github" | "slack";
type ImportJobStatus = "ready" | "importing" | "completed" | "cancelled" | "failed";
type ImportRecordStatus = "valid" | "invalid" | "duplicate" | "imported" | "skipped" | "failed";
```

### Phase 5 productivity types

| Type | Key fields |
| --- | --- |
| `ResearchTemplate` | `id`, `workspaceId`, `kind`, `name`, `description`, `system`, `accent`, `definition`, `createdBy`, timestamps |
| `TemplateDefinition` | `title`, `description`, `tags`, optional `objectives`, `status`, `durationDays`, `entries`, `parameters` |
| `TemplateEntrySeed` | `title`, optional `content` (omitted for derived private notebooks) |

```ts
type TemplateKind = "project" | "notebook" | "protocol" | "experiment";
```

`AppPreferences` gains `gettingStartedDismissedAt?: string | null`. Insights results and checklist state are computed at read time and are not persisted.

### Phase 6 integration and data types

| Type | Key fields |
| --- | --- |
| `IntegrationData` | `config` (non-secret), `secretLastFour?`, `syncState`, `lastSyncAt` |
| `IntegrationSyncJob` | `id`, `workspaceId`, `providerId`, `direction`, `status`, `simulated`, `summary`, `startedAt`, `completedAt` |
| `IntegrationExternalRecord` | `id`, `workspaceId`, `providerId`, `externalId`, `projectId`, `kind`, `title`, `sourceUrl`, `metadata`, `linkedAt` |
| `ExportJob` | `id`, `workspaceId`, `scope`, `format`, `fileName`, `recordCounts`, `bytes`, `checksum`, `createdBy`, `createdAt`, `simulated` |
| `BackupManifest` | `id`, `workspaceId`, `schemaVersion`, `checksum`, `checksumAlgorithm`, `recordCounts`, `includedCollections`, `excludedCollections`, `excludedFields`, `collectionChecksums`, `workspace`, `complete`, `format`, `createdBy`, `createdAt` |
| `WebhookDelivery` | `id`, `workspaceId`, `webhookId`, `eventType`, `status`, `attempt`, `responseStatus`, `payloadPreview`, `requestedAt` |

```ts
type ProviderStatus =
  | "not_connected" | "configuration_required" | "connected_demo"
  | "syncing" | "error" | "disconnected";
type IntegrationCapability =
  | "import" | "export" | "sync_preview" | "sync"
  | "identity" | "repository_link" | "file_metadata";
type ExportScope = "workspace" | "library" | "notebook" | "project" | "experiments";
type ExportFormat = "json" | "csv" | "bibtex" | "markdown";
type WebhookDeliveryStatus = "simulated_success" | "simulated_failure";
```

### ResearchLogEntry

| Field | Type | Notes |
| --- | --- | --- |
| `id` | string | `log_*` |
| `workspaceId` | string | From identity |
| `actorId` | string | From identity |
| `projectId` | string \| null | Validated against projects |
| `mode` | ResearchMode | Six modes |
| `title` | string | Trimmed |
| `notes` | string? | Optional |
| `durationMinutes` | number | 5–1,440 via form; API trusts input shape |
| `artifact` | ArtifactRef \| null | Resolved from database truth |
| `occurredAt` | ISO string | When work happened |
| `createdAt` | ISO string | Record creation |
| `updatedAt` | ISO string | Last mutation |

### ActivityEvent additions

| Field | Type | Notes |
| --- | --- | --- |
| `workspaceId` | string? | Stamped on new events |
| `mode` | ResearchMode? | Present for research events |
| `artifact` | ArtifactRef \| null? | Linked artifact |
| `researchLogId` | string? | Back-reference used to de-duplicate the feed |

Events are capped at 120 entries (`logActivity`).

### Migration

| From | To | Behavior |
| --- | --- | --- |
| none | 8 | Full seed, then v8 ownership backfill |
| 1 | 8 | Add seeded `researchLog` + review notifications, graph, reasoning, collaboration, Phase 5 templates/preference, Phase 6 collections, then v8 ownership backfill; preserve all existing collections |
| 2 | 8 | Add seeded graph, reasoning, collaboration, Phase 5, Phase 6 additions, then v8 backfill; preserve all existing collections |
| 3 | 8 | Add seeded reasoning, collaboration, Phase 5, Phase 6 additions, then v8 backfill; preserve all existing collections |
| 4 | 8 | Add collaboration, `templates`/preference, Phase 6 collections, then v8 backfill; preserve every v4 record |
| 5 | 8 | Add `templates`/preference, Phase 6 collections, then v8 backfill; preserve every v5 record |
| 6 | 8 | Add `integrationSyncJobs`, `integrationExternalRecords`, `exportJobs`, `backupManifests`, and `webhookDeliveries`; backfill API-key `expiresAt`/`lastUsedAt`/`usageCount`; add v8 ownership; preserve every v6 record |
| 7 | 8 | Deterministically backfill `workspaceId`/`createdBy`/`updatedBy` on workspace-owned records; system templates stay global; preserve every v7 record and ID |
| 8 | 8 | Re-run the ownership backfill; idempotent, existing stamps untouched |
| > 8 | 8 | Return an in-memory seed without overwriting the newer stored value |
| invalid JSON | 8 | Return an in-memory seed without overwriting the unreadable stored value |

Storage key intentionally remains `researchos.demo.db.v1` so upgrades find Stage 1 data. Graph, reasoning, collaboration, template, and integration collections are additive; no earlier records are replaced. Phase 4 seed data is built by `services/mock/collaboration-seed.ts`, Phase 5 system templates by `services/mock/template-seed.ts`, and Phase 6 collections initialize to empty arrays; the migration invokes the same builders so an upgraded database receives the same fixtures without touching earlier records. v8 adds only per-record ownership/audit fields. A migration write failure throws `MigrationError` and leaves the previous stored database intact. Deleting a notebook, experiment, or project removes that artifact's versions; snapshot manifests remain frozen. Phase 4 soft deletion snapshots the artifact and owned relationships instead of destroying them; Phase 7.1 extends project deletion to project-owned reasoning records.

---

## 15. Client-side state APIs

### UI store (`src/store/ui-store.ts`)

| Member | Purpose |
| --- | --- |
| `theme`, `sidebarCollapsed`, `mobileNavOpen`, `commandOpen`, `createMenuOpen`, `shortcutsOpen` | Existing shell state plus the shortcut sheet |
| `recentArtifacts` | Up to 10 `{ type, id, label, href, projectId, viewedAt }` |
| `recordArtifactView(artifact)` | Upsert and move to front, trim to 10 |
| `clearRecentArtifacts()` | Reset history |

### Sync store (`src/store/sync-store.ts`)

| Member | Purpose |
| --- | --- |
| `status` | `synced` \| `syncing` \| `offline` \| `conflict` |
| `lastSyncedAt` | Timestamp for the indicator |
| `setStatus(status)` | Simulator control |
| `beginSync()` | Set syncing |
| `markSynced()` | Set synced and refresh timestamp |

No network request is made.

---

## 16. Future REST mapping

When FastAPI is introduced, each service method maps to a conventional endpoint. The frontend contract should remain stable:

| Service method | Suggested endpoint |
| --- | --- |
| `researchLogApi.list` | `GET /api/workspaces/:workspaceId/research-log` |
| `researchLogApi.create` | `POST /api/workspaces/:workspaceId/research-log` |
| `researchLogApi.update` | `PATCH /api/research-log/:id` |
| `researchLogApi.remove` | `DELETE /api/research-log/:id` |
| `feedApi.list` | `GET /api/workspaces/:workspaceId/feed` |
| `notificationsApi.list` | `GET /api/workspaces/:workspaceId/notifications` |
| `notificationsApi.markRead` | `PATCH /api/notifications/:id` |
| `notificationsApi.markAllRead` | `POST /api/workspaces/:workspaceId/notifications/read-all` |
| `artifactsApi.list` | `GET /api/workspaces/:workspaceId/artifacts` |
| `graphApi.project` | `GET /api/projects/:projectId/graph` |
| `graphApi.knowledge` | `GET /api/workspaces/:workspaceId/knowledge-graph` |
| `graphApi.citations` | `GET /api/papers/:paperId/citations?radius=1` |
| `graphApi.citationUniverse` | `GET /api/workspaces/:workspaceId/citations` |
| `workspaceApi.members` | `GET /api/workspaces/:workspaceId/members` |
| `dashboardApi.get` | `GET /api/workspaces/:workspaceId/dashboard` |
| `sharingApi.listShares` | `GET /api/:artifactType/:artifactId/shares` |
| `sharingApi.createShare` | `POST /api/:artifactType/:artifactId/shares` |
| `sharingApi.updateShare` / `removeShare` | `PATCH` / `DELETE /api/shares/:id` |
| `sharingApi.upsertLink` | `PUT /api/:artifactType/:artifactId/share-link` |
| `reviewsApi.list` | `GET /api/workspaces/:workspaceId/reviews` |
| `reviewsApi.create` | `POST /api/reviews` |
| `reviewsApi.transition` | `POST /api/reviews/:id/transitions` |
| `commentsApi.listByArtifact` | `GET /api/:artifactType/:artifactId/comments` |
| `commentsApi.create` / `reply` | `POST /api/comments` |
| `commentsApi.resolve` / `reopen` | `POST /api/comments/:id/resolve` / `reopen` |
| `integrationsApi.list` | `GET /api/workspaces/:workspaceId/integrations` |
| `integrationsApi.connectDemo` | `POST /api/workspaces/:workspaceId/integrations/:id/connect` |
| `integrationsApi.createDemoApiKey` | `POST /api/workspaces/:workspaceId/api-keys` |
| `integrationsApi.listWebhooks` / `createWebhook` | `GET` / `POST /api/workspaces/:workspaceId/webhooks` |
| `integrationsApi.testWebhookDemo` | `POST /api/webhooks/:id/test` |
| `importApi.validateImport` | `POST /api/workspaces/:workspaceId/imports/validate` |
| `importApi.createImportJob` | `POST /api/workspaces/:workspaceId/imports` |
| `importApi.executeImport` | `POST /api/imports/:id/execute` |
| `trashApi.list` | `GET /api/workspaces/:workspaceId/trash` |
| `trashApi.restore` | `POST /api/trash/:id/restore` |
| `trashApi.removePermanently` | `DELETE /api/trash/:id` |
| `membersApi.list` | `GET /api/workspaces/:workspaceId/members` |
| `membersApi.invite` | `POST /api/workspaces/:workspaceId/invitations` |
| `membersApi.updateRole` | `PATCH /api/workspaces/:workspaceId/members/:id` |
| `insightsApi.get` | `GET /api/workspaces/:workspaceId/insights?range=&projectId=&start=&end=` |
| `templatesApi.list` | `GET /api/workspaces/:workspaceId/templates` |
| `templatesApi.create` | `POST /api/workspaces/:workspaceId/templates` |
| `templatesApi.update` / `remove` | `PATCH` / `DELETE /api/templates/:id` |
| `integrationsApi.overview` | `GET /api/workspaces/:workspaceId/integrations/overview` |
| `integrationsApi.connect` / `saveProviderConfig` | `POST` / `PATCH /api/workspaces/:workspaceId/integrations/:id` |
| `integrationsApi.previewSync` | `POST /api/workspaces/:workspaceId/integrations/:id/sync-preview` |
| `integrationsApi.importZotero` / `importOrcid` / `importDriveMetadata` | `POST /api/workspaces/:workspaceId/integrations/:id/imports` |
| `integrationsApi.linkRepository` / `unlinkExternalRecord` | `POST` / `DELETE /api/workspaces/:workspaceId/integration-records` |
| `integrationsApi.simulateApiKeyUsage` | `POST /api/workspaces/:workspaceId/api-keys/:id/simulate-use` |
| `integrationsApi.listWebhookDeliveries` / `retryWebhookDelivery` | `GET` / `POST /api/webhooks/:id/deliveries` |
| `createExport` | `POST /api/workspaces/:workspaceId/exports` |
| `createBackup` | `POST /api/workspaces/:workspaceId/backups` |
| `previewRestore` / `restoreBackup` | `POST /api/workspaces/:workspaceId/backups/preview` / `restore` |

Server responsibilities for that phase: workspace scoping, authorization, validation, pagination, conflict handling, real email delivery, OAuth/credential storage, signed webhook delivery, encrypted/signed backups, and scheduled import/retention workers.

---

## 17. Phase 7.0 audit - contract gaps and `/api/v1` proposal

The Phase 1-6 methods documented above are **local service APIs**, not a wire contract. The audit confirmed the following gaps; the full target contract is in `BACKEND_API_CONTRACT_PROPOSAL.md`. Phase 7.1 closed the local-side subset below; server enforcement still belongs to Phase 8.

| Gap | Audit behaviour | Proposed contract | Phase 7.1 status |
| --- | --- | --- | --- |
| No transport boundary | Feature methods call `readDb`/`mutateDb` directly (`src/services/mock/client.ts`) | Introduce a `ResearchClient` interface with `/api/v1` and local implementations | Local `WorkspaceTransport` contract + adapter added; feature services use it |
| No runtime validation | TypeScript types only; errors are `throw new Error("message")` | Zod schemas at the boundary; RFC 7807 errors with stable codes | Zod input schemas + `AppError`/`ErrorCode` taxonomy added |
| No tenancy | One workspace; core models lack `workspaceId`; list methods return all rows | Every endpoint scoped by authenticated workspace; 404 for foreign IDs | v8 backfills `workspaceId`; mutations/derived reads scoped; server still needed |
| No pagination | List methods return whole arrays | Cursor pagination (`limit`, `cursor`) with `page.nextCursor` | Not started (P2) |
| No concurrency | Last write wins | `version` + `ETag` + `If-Match`; `409 VERSION_CONFLICT` | Not started (P2) |
| No idempotency | Retries can duplicate records | `Idempotency-Key` on POST; import execution idempotent by job ID | Not started (P2) |
| Incomplete backup | Workspace export covered 16 collections | Complete manifest or explicit "partial export" label | Resolved: 38-collection complete backup with declared exclusions |
| Unsafe restore | No schema validation/workspace remap/nested reference remap | Validate, remap, transaction, pre-restore snapshot; `data:restore` permission | Resolved locally: validation, remap, atomic merge/clean, dedicated permission |
| Weak authorization | Core CRUD had no service-layer checks; comments used `artifact:read` | Permission on every mutation; `comment:write`/`comment:moderate` | Resolved locally: core services authorized; comment permissions added |
| Demo fields | `simulated: true`, `demo_not_a_real_key_` | Strip demo markers from production DTOs | Still present and labelled demo-only |

### 17.1 Phase 7.1 boundary APIs

`src/services/contracts`, `src/services/transport`, `src/lib/errors.ts`, `src/services/validation`

```ts
interface WorkspaceTransport {
  readonly kind: "local" | "http";
  readonly apiVersion: "v1";
  read<T>(selector: (db: ResearchDatabase) => T): Promise<T>;
  mutate<T>(updater: (db: ResearchDatabase) => T): Promise<T>;
}

parseInput<T>(schema: z.ZodType<T>, value: unknown, label: string): T
```

`AppError` subclasses map to stable codes: `VALIDATION_ERROR`, `PERMISSION_DENIED`, `WORKSPACE_SCOPE_ERROR`, `PERSISTENCE_ERROR`, `STORAGE_QUOTA_EXCEEDED`, `STORAGE_UNAVAILABLE`, `SERIALIZATION_ERROR`, `DATABASE_VALIDATION_ERROR`, `MIGRATION_ERROR`, `RESTORE_VALIDATION_ERROR`, `INTEGRATION_ERROR`, and `UNKNOWN_ERROR`. Authorization helpers are `assertPermissionFor`, `assertActiveWorkspaceRecord`, `mutateAuthorized`, and `mutateRestore`.

### Endpoint naming used in the proposal

- `/api/v1/workspaces/{workspaceId}/...` for collection roots.
- `/api/v1/{resource}/{id}` for single resources.
- `/api/v1/{artifactType}/{id}/comments`, `/shares`, `/versions` for artifact-scoped children.
- `/api/v1/imports/{id}/execute|cancel`, `/api/v1/backups/{id}/restore` for async/destructive actions.

### Compatibility rule

Keep v1 field names identical to the current TypeScript models. Add fields; do not rename or remove within v1. The UI should not need to change when the transport changes.

---

## 15. Phase 7.2 service boundary and list queries

Phase 7.2 made the frontend portable and added the first typed list contract. No endpoint is live; these are the shapes a Phase 8 HTTP adapter must implement.

### 15.1 Transport boundary

```ts
import { transport } from "@/services/transport";
import { logActivity, pushNotification, currentPerson } from "@/services/domain/events";
import { buildPersonDirectory } from "@/services/domain/directory";
```

- Feature services call `transport.read`/`transport.mutate` (aliased as `readDb`/`mutateDb` at the boundary) and never import `@/services/mock/client`.
- The only non-test importer of `@/services/mock/client` is `src/services/transport/index.ts`.
- `API_V1_PREFIX` is `/api/v1`; `IDEMPOTENCY_KEY_HEADER` is `Idempotency-Key`; `IF_MATCH_HEADER` is `If-Match`.

### 15.2 List query contract

`src/services/contracts/list-query.ts`:

```ts
interface ListQuery {
  page?: number;            // 1-based, default 1
  pageSize?: number;        // default 25, max 200
  sortBy?: string;          // allow-listed
  sortOrder?: "asc" | "desc";
  search?: string;          // allow-listed fields
  filters?: Record<string, ListFilterValue>;
}

interface PaginatedResponse<T> {
  items: T[];
  page: number;
  pageSize: number;
  totalItems: number;
  totalPages: number;
  hasNextPage: boolean;
  hasPreviousPage: boolean;
}
```

Behaviour:

- Unknown sort/filter fields throw `ValidationError`; they never become an arbitrary query.
- Supported filter operators: `eq`, `neq`, `in`, `contains`. Anything else throws.
- `pageSize > MAX_PAGE_SIZE` throws; sorting is stable on `id`; empty results report `totalPages: 0`.

### 15.3 Adopted list endpoints

| Service | Method | Allow-listed sort | Allow-listed filters | Search fields |
| --- | --- | --- | --- | --- |
| `libraryApi` | `listPage(query)` | title, year, addedAt, citations, readStatus | readStatus, projectId, favorite, year | title, journal, doi, abstract, authors, tags |
| `projectsApi` | `listPage(query)` | title, status, progress, startDate, targetDate, updatedAt | status, accent | title, description, tags |

`list()` remains for full-collection callers. Pagination is added only where it is meaningful; the remaining services adopt the contract in Phase 8 (see `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md`).

### 15.4 CSV export safety

`src/lib/csv.ts` guards spreadsheet formula injection. Cells beginning with `=`, `+`, `-`, `@`, tab, or carriage return are prefixed with `'`; `parseCSV` strips only that guard on import. `papersToCsv` uses `toCsv`.

### 15.5 Tasks assignee directory

`tasksApi.assignees()` returns workspace people derived from records (via `buildPersonDirectory`) instead of importing the seed `people` array. The task form reads it through `queryKeys.taskAssignees`.

### 15.6 Full contract references

- `SERVICE_CONTRACTS.md` — layering, errors, authorization, HTTP obligations
- `DOMAIN_MODEL_AND_DATABASE_MAPPING.md` — collection-to-table map
- `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md` — version/ETag/idempotency
- `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md` — audit model

## 18. Phase 8 WP-1 backend operations API (December 2026)

The backend now exposes a versioned operations surface. It does **not** serve domain resources yet: papers, projects, tasks, notebooks, files, integrations, imports, backups, and all other Phase 1-6 features still run through the local transport and `localStorage["researchos.demo.db.v1"]` schema v8. No frontend method below section 17 has changed.

### 18.1 Base URL and versioning

- Prefix: `/api/v1` (configurable with `RESEARCHOS_API_V1_PREFIX`).
- OpenAPI: `/api/v1/openapi.json`.
- Interactive docs: `/docs` and `/redoc`, disable with `RESEARCHOS_DOCS_ENABLED=false`.
- No endpoint accepts a `workspaceId` in WP-1 because there is no authenticated principal or tenancy yet.

### 18.2 Endpoints

| Method | Path | Success | Purpose |
| --- | --- | --- | --- |
| `GET` | `/api/v1/health` | `200` | Liveness. Performs no database or network calls. |
| `GET` | `/api/v1/readiness` | `200` | Runs `SELECT 1` against PostgreSQL and reports latency. |
| `GET` | `/api/v1/readiness` | `503` | Database unavailable; returns a problem document. |
| `GET` | `/api/v1/openapi.json` | `200` | Generated OpenAPI 3 document. |

### 18.3 Response examples

Health:

```json
{
  "status": "ok",
  "service": "ResearchOS API",
  "version": "0.1.0",
  "environment": "development"
}
```

Readiness:

```json
{
  "status": "ready",
  "checks": {
    "database": {
      "status": "up",
      "latencyMs": 35.444
    }
  }
}
```

Problem document (`application/problem+json`):

```json
{
  "type": "https://api.researchos.example/problems/not-found",
  "title": "Not found",
  "status": 404,
  "code": "NOT_FOUND",
  "detail": "Not Found",
  "instance": "/api/v1/unknown",
  "requestId": "req_0096f0e38f3648c1ae17d7f04fbccc2a"
}
```

### 18.4 Headers

| Header | Direction | Behavior |
| --- | --- | --- |
| `X-Request-Id` | both | Echoed when it matches `^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$`; otherwise replaced with `req_<uuid>`. Present on success and error responses. |

### 18.5 Stable error codes

`BAD_REQUEST`, `UNAUTHENTICATED`, `FORBIDDEN`, `NOT_FOUND`, `METHOD_NOT_ALLOWED`, `CONFLICT`, `GONE`, `PAYLOAD_TOO_LARGE`, `UNSUPPORTED_MEDIA_TYPE`, `VALIDATION_ERROR`, `RATE_LIMITED`, `INTERNAL`, `UNAVAILABLE`, `GATEWAY_TIMEOUT`.

Validation failures use `VALIDATION_ERROR` (422) and include a field list in `errors[]`. Unexpected errors return `INTERNAL` (500) with a generic detail; exception text and secrets are not exposed.

### 18.6 Compatibility

- The operations paths are additive and do not change any frontend service method.
- Domain endpoints will be added under the same `/api/v1` prefix in later work packages.
- Field names in future domain DTOs are expected to match the current TypeScript models, adding fields rather than renaming them within v1.

### 18.7 Configuration

All backend settings use the `RESEARCHOS_` prefix. The default environment is `production`, so local development must opt in with `.env` or `RESEARCHOS_ENVIRONMENT=development`. The development principal remains disabled and is rejected in production.

## 19. Phase 8 WP-2 database and RLS (no new endpoints)

WP-2 adds no HTTP routes. The operations contract in section 18 is unchanged: `/api/v1/health`, `/api/v1/readiness`, `/api/v1/openapi.json`, and the same problem+json error envelope.

### 19.1 What changed

- PostgreSQL now has the 44-table Phase 8 schema from `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`.
- Every tenant table carries `workspace_id`, audit actor/timestamp columns, `version`, and soft-delete columns.
- Foreign keys enforce typed relationships; `id_map(workspace_id, collection, legacy_id, new_id)` preserves local IDs for later ETL, unique per workspace.
- RLS is enabled and forced on every table that carries `workspace_id` (43 tables) and on `templates`.
- `templates` permits global system-template reads and workspace-owned writes.

### 19.2 How tenancy will be supplied

RLS policies read the connection-local setting `app.workspace_id`:

```sql
SELECT set_config('app.workspace_id', :workspace_id, false);
```

WP-3 will set this from the authenticated principal on every request. Until then there are no domain endpoints, so clients cannot read or write tenant data through the API. A missing setting yields no tenant rows; a superuser connection bypasses RLS by design.

### 19.3 Migration contract

| Revision | Purpose |
| --- | --- |
| `2d5f833c0997` | Initial schema, indexes, foreign keys, checks. |
| `8f1c2b7a4d90` | RLS enablement and `tenant_isolation` policies. |

Commands:

```bash
cd backend
alembic upgrade head
alembic check
alembic downgrade base
alembic upgrade head
```

No field names in the existing frontend service methods changed. Future domain DTOs must keep the v1 compatibility rule: add fields, do not rename or remove within v1.

## 20. Phase 8 WP-3 identity and tenancy API (December 2026)

WP-3 adds authentication and server-side workspace selection. It adds one protected endpoint, `GET /api/v1/me`; all domain resources still run through the local transport and schema v8 storage.

### 20.1 Authentication

Requests beneath `/api/v1` are authenticated by default. Only these paths are public:

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/health` | Liveness. |
| `GET` | `/api/v1/readiness` | Database readiness. |
| `GET` | `/api/v1/openapi.json` | Generated OpenAPI document. |

Unauthenticated protected requests return 401 with `code: "UNAUTHENTICATED"`, `WWW-Authenticate: Bearer`, and the standard problem document. Unknown protected paths also return 401 because authentication runs before routing.

In production there is no real identity provider yet, so protected requests remain rejected until Phase 9. Local development may set `RESEARCHOS_DEV_PRINCIPAL_ENABLED=true`; the application refuses to start if that flag is combined with `RESEARCHOS_ENVIRONMENT=production`.

### 20.2 `GET /api/v1/me`

Returns the server-resolved principal and active workspace. This is an identity introspection endpoint, not domain CRUD.

```json
{
  "userId": "0192f5c0-0000-7000-8000-000000000001",
  "workspaceId": "0192f5c0-0000-7000-8000-000000000002",
  "displayName": "Development User",
  "role": "owner",
  "authMode": "dev"
}
```

| Status | Condition |
| --- | --- |
| `200` | Authenticated principal resolved. |
| `400` | `X-Workspace-Id` is present but not a UUID. |
| `401` | No credentials / development principal disabled. |
| `404` | `X-Workspace-Id` names a workspace outside the principal's membership. |

### 20.3 Workspace selection

| Header | Behavior |
| --- | --- |
| `X-Workspace-Id` | Optional. Selects an allowed workspace; defaults to the configured development workspace when absent or blank. Name is configurable with `RESEARCHOS_WORKSPACE_HEADER`. |

The client never supplies `workspaceId` in a request body. Paths may include `/workspaces/{workspaceId}` for clarity, but the server compares the path value with the principal and returns 404 on mismatch. Future write DTOs inherit `StrictRequestModel`, which rejects `workspaceId`, audit fields, `version`, and soft-delete fields.

### 20.4 Headers and errors

Every response, including 401/404 problem responses, carries `X-Request-Id`. Stable error codes are unchanged from section 18.5. Authentication failures never include credential details.

### 20.5 Compatibility

- `GET /api/v1/me` is additive; no existing frontend service method changed.
- Domain endpoints will be added under `/api/v1/workspaces/{workspaceId}/...` in WP-4.
- v1 field naming remains camelCase and additive: add fields, never rename or remove within v1.
## 21. Phase 8 WP-4 workspace CRUD API (December 2026)

WP-4 adds the first domain routes. Every collection is mounted under `/api/v1/workspaces/{workspaceId}/` and is scoped to the authenticated principal. The local app still uses the Phase 7.2 transport; these endpoints are not yet consumed by the frontend.

### 21.1 Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/v1/workspaces/{workspaceId}/{collection}` | Paginated, filtered, sorted list. |
| `POST` | `/api/v1/workspaces/{workspaceId}/{collection}` | Create a record. |
| `GET` | `/api/v1/workspaces/{workspaceId}/{collection}/{id}` | Read one record. |
| `PATCH` | `/api/v1/workspaces/{workspaceId}/{collection}/{id}` | Partial update. |
| `DELETE` | `/api/v1/workspaces/{workspaceId}/{collection}/{id}` | Soft delete and add to Trash. |

Collections: `projects`, `tasks`, `milestones`, `notebooks`, `notebook-entries`, `papers`, `files`, `folders`, `experiments`, `experiment-runs`, `hypotheses`, `evidence`, `decisions`, `snapshots`, `graph-nodes`, `graph-edges`, `activity`, `research-log`, `notifications`, `templates`, `trash`.

`trash` is read-only (list/get). `templates` returns workspace templates plus global system templates; system templates cannot be updated or deleted.

### 21.2 List query

```
GET /api/v1/workspaces/{ws}/projects?page=1&pageSize=25&sortBy=updatedAt&sortOrder=desc&search=sleep&filter[status]=active
```

| Parameter | Rules |
| --- | --- |
| `page` | 1-based positive integer, default 1. |
| `pageSize` | Positive integer, default 25, maximum 200. |
| `sortBy` | Per-collection allow-list. Unknown values return 422. |
| `sortOrder` | `asc` or `desc`; defaults per collection. |
| `search` | Case-insensitive substring on allow-listed columns. |
| `filters` | JSON object, or repeated `filter.<field>` / `filter[<field>]`. Scalars compare for equality; objects accept `eq`, `neq`, `in`, and `contains`. |

Unknown fields, unsupported operators, and out-of-range pagination return `422 VALIDATION_ERROR` with `errors[].field` naming the offending parameter.

```json
{
  "items": [],
  "page": 1,
  "pageSize": 25,
  "totalItems": 0,
  "totalPages": 0,
  "hasNextPage": false,
  "hasPreviousPage": false
}
```

### 21.3 Create and update bodies

Bodies use camelCase field names matching `src/types/index.ts`; for example:

```json
{
  "title": "Cortical dynamics during sleep",
  "description": "",
  "objectives": ["..."],
  "status": "active",
  "progress": 10,
  "tags": ["eeg"],
  "startDate": "2026-01-15",
  "targetDate": "2026-09-30",
  "accent": "teal"
}
```

Server-owned fields are rejected with 422: `workspaceId`, `createdBy`, `createdAt`, `updatedBy`, `updatedAt`, `version`, `deletedAt`, and `deletedBy`. Unknown fields are also rejected. `PATCH` accepts a subset of the create fields.

Validation errors keep the standard problem document:

```json
{
  "type": "https://api.researchos.example/problems/validation-error",
  "title": "Validation failed",
  "status": 422,
  "code": "VALIDATION_ERROR",
  "detail": "One or more fields are invalid.",
  "requestId": "req_...",
  "instance": "/api/v1/workspaces/.../projects",
  "errors": [
    { "field": "targetDate", "code": "VALUE_ERROR", "message": "..." }
  ]
}
```

### 21.4 Response headers and status

| Header | When |
| --- | --- |
| `ETag: "<version>"` | Single-resource GET/PATCH/POST. |
| `Location: .../{id}` | Create (201). |
| `X-Request-Id` | Every response. |

| Status | Condition |
| --- | --- |
| `200` | Successful list/get/update/delete. |
| `201` | Created. |
| `401` | No authenticated principal. |
| `404` | Foreign workspace, missing record, or immutable system template. |
| `422` | Invalid body or list query. |

### 21.5 Trash

`DELETE` writes a `TrashItem` with `artifactType`, `artifactId`, `label`, `projectId`, `deletedBy`, `deletedAt`, `expiresAt` (30 days), and a serialized `artifact` snapshot. Trash supports `GET` list and `GET` one only; creation, update, and delete are not exposed.

### 21.6 Compatibility and deferrals

- Additive within `/api/v1`; camelCase naming and the error envelope are unchanged.
- No frontend service or transport changed in WP-4.
- `If-Match` enforcement, idempotency replay, audit/outbox, collaboration, data jobs, integrations, ETL, shadow mode, and cutover are later work packages.

## 22. Phase 8 WP-5 concurrency and idempotency API (December 2026)

WP-5 adds required preconditions to `PATCH`/`DELETE` and retry-safe creates to every collection. The paths and DTOs are unchanged from WP-4.

### 22.1 Required headers

| Header | Method | Rules |
| --- | --- | --- |
| `If-Match: "<version>"` | `PATCH`, `DELETE` | Required. Accepts `"3"`, `3`, or `W/"3"`. |
| `Idempotency-Key` | `POST` | Optional. 1-200 characters; scoped to the active workspace. |

Single-resource responses continue to return `ETag: "<version>"`; create responses also return `Location`.

### 22.2 Update and delete preconditions

```http
PATCH /api/v1/workspaces/{ws}/projects/{id}
If-Match: "3"
Content-Type: application/json

{"title": "Revised title"}
```

- No header or an empty header returns `428 PRECONDITION_REQUIRED`.
- A non-integer, `*`, `0`, or negative value returns `400 BAD_REQUEST`.
- A stale version returns `409 VERSION_CONFLICT`:

```json
{
  "type": "https://api.researchos.example/problems/version-conflict",
  "title": "Version conflict",
  "status": 409,
  "code": "VERSION_CONFLICT",
  "detail": "The record changed since you loaded it.",
  "requestId": "req_...",
  "instance": "/api/v1/workspaces/.../projects/...",
  "current": { "id": "...", "version": 4, "...": "..." }
}
```

The response also carries the current `ETag` header. A successful `PATCH` or `DELETE` increments `version`.

### 22.3 Idempotent create and replay

```http
POST /api/v1/workspaces/{ws}/projects
Idempotency-Key: 8f56a2c1-create-project
Content-Type: application/json

{"title": "Cortical dynamics during sleep", "...": "..."}
```

- The first request returns `201` with the created entity, `ETag`, and `Location`.
- Repeating the same key with the same method, path, and body returns the original status, body, and headers plus `Idempotency-Replayed: true`.
- Reusing the key with a different body returns `409 IDEMPOTENCY_KEY_REUSED` with `key` in the problem body.
- Keys are retained for 24 hours. Expired-row purge is deferred to WP-6.
- Omitting `Idempotency-Key` keeps the normal non-idempotent create behaviour.

### 22.4 Retry policy

| Response | Client action |
| --- | --- |
| `428 PRECONDITION_REQUIRED` | Re-send with the current `ETag` as `If-Match`. |
| `409 VERSION_CONFLICT` | Do not blind-retry. Use `current`, reapply the change, and re-send with its `ETag`; or surface the conflict. |
| `409 IDEMPOTENCY_KEY_REUSED` | Treat as a client bug: a new request needs a new key; a retry must reuse the identical body. |
| `409 CONFLICT` (key in flight) | Wait briefly and retry with the same key and body. |
| Timeout or `5xx` after `POST` | Retry with the same `Idempotency-Key` and identical body. |
| `2xx` | Do not replay `PATCH`/`DELETE`; fetch a fresh `ETag` first. |

### 22.5 New error codes

| Status | Code | Condition |
| --- | --- | --- |
| `409` | `VERSION_CONFLICT` | `If-Match` does not equal the current version. |
| `409` | `IDEMPOTENCY_KEY_REUSED` | Same key used with a different request. |
| `428` | `PRECONDITION_REQUIRED` | `If-Match` missing on `PATCH`/`DELETE`. |

### 22.6 Compatibility and deferrals

- Additive within `/api/v1`; WP-4 paths, DTOs, and list behaviour are unchanged.
- `ETag` remains the integer version; no new entity fields were exposed.
- Audit/outbox, retention purge, collaboration, data jobs, integrations, ETL, shadow mode, and cutover remain later work packages.

## 23. Phase 8 WP-6 audit, outbox, and retention (December 2026)

WP-6 adds no new HTTP routes. It changes what happens inside existing write requests and adds background job behaviour. WP-4 paths, DTOs, `ETag`, and list responses are unchanged.

### 23.1 Audit trail side effect

- Every successful `POST`, `PATCH`, and `DELETE` on `/api/v1/workspaces/{ws}/{collection}` inserts one audit event in the same transaction.
- The event is internal to the server. It is not returned in the response, and no audit collection endpoint exists yet.
- Create events have `before_hash: null`; delete events mark `deleted_at` and `deleted_by` as changed. `changed_fields` contains the sorted column names that differ.
- Audit metadata is redacted. Full values and secrets are never stored.
- If the audit insert fails, the whole write fails and rolls back; the client sees an error and no orphan domain row.

### 23.2 Outbox topics

The outbox is internal infrastructure. Producers enqueue in the same transaction as their write, and a dispatcher delivers at least once.

| Topic | Typical producer | Purpose |
| --- | --- | --- |
| `notification.create` | Later notification producers | Persist an in-app notification. |
| `webhook.deliver` | Later integration producers | Attempt a webhook delivery. |

- Dedupe is per `(workspace_id, dedupe_key)`. Repeating the same key is a no-op.
- Delivery is at-least-once; consumers must dedupe by `dedupe_key`.
- Failed deliveries retry with backoff and become `dead` after the maximum attempts, retaining `last_error`.
- No public endpoint lists or replays outbox messages in WP-6.

### 23.3 Retention windows

| Collection | Retained |
| --- | --- |
| Trash items | 30 days (`expiresAt`) |
| Notifications | 90 days |
| Exports and backups | 90 days |
| Webhook deliveries | 30 days |
| Idempotency keys | 24 hours |
| Delivered/dead outbox messages | 30 days |

Purges are durable, workspace-scoped, audited per category, and safe to re-run. The API does not expose a manual purge endpoint.

### 23.4 Background job configuration

| Variable | Default | Notes |
| --- | --- | --- |
| `RESEARCHOS_BACKGROUND_JOBS_ENABLED` | `false` | Starts the in-process dispatch/retention loop at application startup. |
| `RESEARCHOS_BACKGROUND_JOBS_INTERVAL_SECONDS` | `60` | Minimum `5`. Applies when the loop is enabled. |

### 23.5 Compatibility and deferrals

- Existing responses and status codes are unchanged except that a failed audit insert now fails the request.
- Clients do not call, configure, or observe audit/outbox resources yet.
- Collaboration (WP-7), data jobs (WP-8), integrations and real webhook producers (WP-9), and ETL/shadow/cutover (WP-10) remain later work packages.

## 24. Phase 8 WP-7 collaboration API (December 2026)

WP-7 adds workspace-scoped collaboration routes. Every path below is prefixed with `/api/v1/workspaces/{workspaceId}` and requires authentication. Unknown or foreign workspaces return `404 NOT_FOUND`, and every collection query is filtered by the resolved workspace as well as by RLS.

### 24.1 Authorization model

The server computes an **effective permission** for each artifact as the intersection of the principal's workspace role and the person's share role on that artifact. Neither role can widen the other.

| Share role | Effective artifact capabilities |
| --- | --- |
| `owner` | read, write, delete, log, review, comment write/moderate, graph, file, share, data export |
| `editor` | owner capabilities without artifact delete |
| `commenter` | read, log, review, comment write |
| `viewer` | read |

- The owner share is created automatically with each project, notebook, experiment, and decision. `GET /shares` is read-only and lists it first.
- A missing share grant yields `403 FORBIDDEN` for reads and writes.
- `ETag` carries the record `version`. `PATCH`/`DELETE` on shares, comments, and reviews require `If-Match`; missing is `428 PRECONDITION_REQUIRED` and stale is `409 VERSION_CONFLICT`.
- Review transitions and comment resolve/reopen are state-validated actions without `If-Match`.
- Every successful write emits one audit event. Invalid lifecycle transitions return `409 CONFLICT`; malformed fields return `422 VALIDATION_ERROR`.

### 24.2 Shares

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/shares?artifactType=<type>&artifactId=<uuid>` | Owner first, then name. Both query parameters are required. |
| `GET` | `/shares/{shareId}` | Returns `ETag`. |
| `POST` | `/shares` | `201`, `Location`, `ETag`. Duplicate grant or inactive member is rejected. |
| `PATCH` | `/shares/{shareId}` | Body `{ "role": "viewer" }`; requires `If-Match`. |
| `DELETE` | `/shares/{shareId}` | Requires `If-Match`. Physical delete returns `{ "id": "..." }`. |

Create body:

```json
{
  "artifactType": "project",
  "artifactId": "0192f5c0-0000-7000-8000-0000000000aa",
  "personId": "0192f5c0-0000-7000-8000-0000000000bb",
  "role": "editor"
}
```

- `artifactType` is `project`, `notebook`, `experiment`, or `decision`.
- A duplicate person grant returns `409 CONFLICT`. An unknown or inactive member returns `422 VALIDATION_ERROR`.
- Changing or deleting the last `owner` share returns `409 CONFLICT`.
- Share responses include `person` (the member snapshot) and `email`.

### 24.3 Share invitations

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/share-invitations?artifactType=<type>&artifactId=<uuid>` | Newest first. |
| `POST` | `/share-invitations` | `201`; stores a pending invitation. No email is sent. |
| `POST` | `/share-invitations/{invitationId}/cancel` | Pending-only transition to `cancelled`. |

```json
{
  "artifactType": "project",
  "artifactId": "0192f5c0-0000-7000-8000-0000000000aa",
  "email": "reviewer@example.edu",
  "role": "commenter"
}
```

- The email is trimmed and lower-cased before storage.
- A duplicate pending invitation for the same artifact and email returns `409 CONFLICT`.
- Inviting an active member who already holds a share returns `409 CONFLICT`.
- Cancelling a non-pending invitation returns `409 CONFLICT`. Statuses are `pending`, `cancelled`, `accepted`.

### 24.4 Share links

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/share-links?artifactType=<type>&artifactId=<uuid>` | Tokens are always `null`. |
| `PUT` | `/share-links` | Creates or rotates the one link per artifact; returns the raw token. |

```json
{
  "artifactType": "project",
  "artifactId": "0192f5c0-0000-7000-8000-0000000000aa",
  "enabled": true,
  "access": "view",
  "expiresAt": "2026-12-31T00:00:00Z"
}
```

- `access` is `view` or `comment`.
- The response contains `token` (`demo_share_<hex>`) only for the upsert call. Every later read returns `token: null`.
- Only a SHA-256 hash is stored. Each upsert rotates the token.
- WP-7 has no public link redemption endpoint; this is stored demo data.

### 24.5 Comments

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/comments?artifactType=<type>&artifactId=<uuid>` | Oldest first. |
| `GET` | `/comments/{commentId}` | Returns `ETag`. |
| `POST` | `/comments` | `201`; optional `anchor`. |
| `POST` | `/comments/{commentId}/reply` | `201`; body `{ "body": "..." }`. |
| `PATCH` | `/comments/{commentId}` | Body `{ "body": "..." }`; requires `If-Match`. |
| `POST` | `/comments/{commentId}/resolve` | Resolves a root thread. |
| `POST` | `/comments/{commentId}/reopen` | Reopens a resolved root thread. |
| `DELETE` | `/comments/{commentId}` | Soft-deletes the thread; requires `If-Match`. |

Comment create body:

```json
{
  "artifactType": "notebook",
  "artifactId": "0192f5c0-0000-7000-8000-0000000000cc",
  "body": "This passage needs the cohort split called out.",
  "anchor": {
    "entryId": "0192f5c0-0000-7000-8000-0000000000dd",
    "from": 0,
    "to": 12,
    "quote": "Theta-gamma"
  }
}
```

- `artifactType` additionally accepts `review` and `graph_node`.
- Anchors are only valid for `notebook` comments and must reference a live entry of that notebook with `0 <= from < to`.
- Replies flatten to the root (`parentId` is the root comment ID) and never carry an anchor.
- Editing and deleting require the author, the workspace owner, or effective `comment:moderate`.
- Resolve/reopen require effective `comment:moderate` and apply only to root comments.
- Deleting a root soft-deletes every reply in the same transaction.
- A non-notebook anchor, a missing entry, or an invalid range returns `422 VALIDATION_ERROR`.

### 24.6 Reviews

| Method | Path | Notes |
| --- | --- | --- |
| `GET` | `/reviews` | Lists visible reviews, newest first. |
| `GET` | `/reviews?artifactType=<type>&artifactId=<uuid>` | Both filters together; requires artifact read. |
| `GET` | `/reviews/{reviewId}` | Returns `ETag`. |
| `GET` | `/reviews/{reviewId}/preview` | `{ "id": "...", "preview": "..." }` plain text. |
| `POST` | `/reviews` | `201`; requests a review. |
| `POST` | `/reviews/{reviewId}/transitions` | Body `{ "status": "in_review" }`. |
| `DELETE` | `/reviews/{reviewId}` | Soft-deletes the review and its discussion; requires `If-Match`. |

Review create body:

```json
{
  "artifactType": "project",
  "artifactId": "0192f5c0-0000-7000-8000-0000000000aa",
  "reviewerId": "0192f5c0-0000-7000-8000-0000000000bb",
  "message": "Please check the analysis thresholds.",
  "dueDate": "2026-12-20T00:00:00Z"
}
```

- Creation requires effective `review:submit`. The reviewer must be an active workspace member and must not be the requester. A second active review by the same reviewer on the artifact returns `409 CONFLICT`.
- Lifecycle: `open -> in_review -> approved | changes_requested`; both terminal states reopen to `in_review`. Approving from `open` returns `409 CONFLICT`.
- Transitions require workspace `review:submit` and the actor must be the reviewer, requester, or workspace owner. An unrelated editor receives `403 FORBIDDEN`.
- `completedAt` is set for `approved` and `changes_requested` and cleared when a review reopens.
- List, read, and preview are allowed for effective artifact readers and for the reviewer, requester, or workspace owner.
- Delete requires workspace `artifact:delete` and the requester or workspace owner, and cascades to the review's comments.

### 24.7 Compatibility and deferrals

- The collaboration routes are new and additive; WP-4 resource paths and responses are unchanged except that creating a shareable artifact now also materializes its owner share.
- No public share-link redemption, email delivery, data job (WP-8), integration (WP-9), or ETL/shadow/cutover (WP-10) endpoint is added.
- The local frontend adapter remains authoritative; there is no frontend HTTP adapter yet.

---

## 25. Phase 8.1 WP-5 sync feed and coverage matrix (December 2026)

WP-5 adds an explicit, cursor-based path for a client to apply server changes to
its local mirror. It is a rehearsal contract, not continuous replication: reads
stay local and nothing is pulled unless the caller asks.

### 25.1 Endpoints

Both routes are prefixed with `/api/v1/workspaces/{workspaceId}` and require the
same workspace binding as every other domain route. A path outside the
principal's workspace returns `404 NOT_FOUND`.

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/sync?cursor=<opaque>&limit=<n>` | Changes after the cursor. `limit` defaults to 200 and is capped at 500. |
| `GET` | `/sync/snapshot` | Every live row for the syncable collections plus a continuation cursor. |

```json
{
  "changes": [
    {
      "collection": "projects",
      "id": "01a26ddb-8ced-76a5-b5be-cc87e9014df7",
      "operation": "upsert",
      "version": 2,
      "record": { "id": "01a26ddb-8ced-76a5-b5be-cc87e9014df7", "title": "Alpha", "...": "..." }
    },
    {
      "collection": "tasks",
      "id": "01a26ddb-8ced-76a5-b5be-cc87e9014e01",
      "operation": "delete",
      "version": 3,
      "record": null
    }
  ],
  "cursor": "eyJ2IjoxLCJ0IjoiMjAyNi0xMi0xM1QxMjowMDowMCswMDowMCIsImlkIjoiLi4uIn0",
  "hasMore": false
}
```

The snapshot response is:

```json
{
  "collections": {
    "projects": [ { "id": "...", "title": "Alpha", "...": "..." } ],
    "tasks": [],
    "...": []
  },
  "cursor": "eyJ2IjoxLCJ0IjoiLi4uIiwiaWQiOiIuLi4ifQ"
}
```

### 25.2 Cursor and checkpoint rules

- Cursors are opaque and workspace-bound. The version 2 position uses the
  PostgreSQL transaction ID and audit event ID. Clients store the cursor as-is.
- A page includes only events below the oldest transaction ID that could still
  commit. The feed can lag while an older transaction is open. Within each
  page the API emits the visible state of each touched row from one snapshot.
- Persist a returned cursor after saving the page. Replaying a page is safe.
- An unreadable cursor, a version 1 cursor, or a cursor from another workspace
  returns `400 BAD_REQUEST` with `errors[0].code = "INVALID_CURSOR"`.
  Recover using `GET /sync/snapshot`.
- The snapshot uses the same transaction view for rows and the continuation
  cursor. Transactions above the safe frontier can appear in the snapshot and
  replay through the feed after the frontier advances.

### 25.3 Scope

Exactly the 20 writable cutover collections are exposed: `projects`, `folders`,
`milestones`, `tasks`, `notebooks`, `notebook-entries`, `papers`, `files`,
`hypotheses`, `experiments`, `experiment-runs`, `evidence`, `decisions`,
`snapshots`, `graph-nodes`, `graph-edges`, `research-log`, `activity`,
`notifications`, and `templates`. `trash` is read-only and excluded; a deletion
arrives on the owning collection.

Everything else is explicitly local-only in
`src/services/cutover/coverage.ts`: collaboration (shares, links, invitations,
reviews, comments, members), versions, citations, integrations, API keys,
webhooks, import/export/backup/sync/delivery jobs, the derived `analytics`
projection, and the `version`/`user`/`workspace`/`preferences` documents.
`cutoverStatus().authority` is therefore always `"partial"`.

### 25.4 Frontend contract

`src/services/cutover/sync.ts` exposes `checkpoint()`, `pull()`, and `resync()`.
The application scopes the mirror, ID map, journal, and checkpoint to the
configured API URL and workspace ID. A new browser mirror starts from a
snapshot, and a reload pulls changes from its own checkpoint. Workspace
configuration still changes through a deployment and full page navigation.

### 25.5 Compatibility and deferrals

Migration `e6f2c8a4d901` adds transaction IDs to new audit events. Pre-migration
state comes from the full snapshot. The demo database and earlier cutover
entries are preserved in browser storage. An unresolved journal from the
previous mirror requires reconciliation before startup.

Continuous sync, field-level conflict resolution, production identity, object
storage, and irreversible cutover remain outside this path.

## 26. Phase 8.1 WP-6 operational hardening (no new domain endpoints)

WP-6 adds no domain routes. It hardens the request pipeline, the database pool,
the outbox consumer contract, and production startup checks.

### 26.1 Request pipeline

The request pipeline starts with security headers and request correlation,
followed by TrustedHost, CORS, the request deadline, rate limiting,
authentication, and body-size enforcement. An allowed preflight completes
before authentication. Browser clients can read application-level 413, 429,
and 504 responses for an allowed origin.

### 26.2 429 rate limiting

When a client exceeds the configured fixed window (default 600 requests per 60
seconds), the API returns:

- status `429`, content type `application/problem+json`, code `RATE_LIMITED`;
- `Retry-After` in whole seconds;
- `X-RateLimit-Limit` and `X-RateLimit-Remaining: 0`;
- the usual `requestId`.

Health, readiness, the OpenAPI document, the docs UI, and CORS preflight are
exempt. The limiter keys on the client address. The default store is
process-local, which matches the single-process Phase 8 topology; a
multi-process deployment needs a shared store before claiming the same
enforcement.

### 26.3 Trusted hosts and security headers

`RESEARCHOS_TRUSTED_HOSTS` is a comma-separated allow-list of bare hostnames or
`*.domain` patterns. An unknown `Host` header returns `400 Invalid host header`.
Production startup refuses an empty list.

Every response carries `Strict-Transport-Security` (when the max-age is
positive), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`,
`Referrer-Policy: no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`,
and a strict API `Content-Security-Policy`. The CSP is omitted for `/docs`,
`/redoc`, and `/docs/oauth2-redirect` because the bundled UI needs its CDN
assets.

### 26.4 Request size and deadline

`RESEARCHOS_REQUEST_MAX_BODY_BYTES` defaults to 16 MiB. Oversized declared
and streamed bodies receive a correlated `413 PAYLOAD_TOO_LARGE` before
endpoint parsing. An unfinished response receives `504 GATEWAY_TIMEOUT` after
`RESEARCHOS_REQUEST_TIMEOUT_SECONDS`, which defaults to 30 seconds. An active
handler can complete work after a 504, so clients recover timed-out writes
using their original mutation identity. An allowed browser origin receives
CORS headers on 413, 429, and 504 responses. Host validation precedes CORS.

### 26.5 Outbox consumer contract

Outbox delivery remains at-least-once. A consumer registers
`app.jobs.consumers.idempotent_handler(consumer, handler)` instead of a raw
handler and provides a stable `dedupe_key`. The receipt
`(workspace_id, consumer, dedupe_key)` is inserted in the same savepoint as the
side effect; a replay returns `False` from `process_once` and performs no work.
A failing handler rolls back both the side effect and the receipt so the retry
is clean.

### 26.6 Production startup checks

A production process refuses to boot when:

- `RESEARCHOS_BACKUP_SIGNING_KEY` is still the development default;
- `RESEARCHOS_TRUSTED_HOSTS` is empty;
- neither `RESEARCHOS_BACKGROUND_JOBS_ENABLED=true` (worker) nor
  `RESEARCHOS_BACKGROUND_JOBS_EXTERNAL=true` (web process with a separate
  worker) assigns retention and outbox dispatch to a process.

### 26.7 Audit ledger deletion model

The append-only trigger is never disabled by application or retention code.
The ledger stores actor UUIDs without user foreign keys, so deleting a user
does not attempt an `UPDATE`. Its workspace foreign key is `RESTRICT`, so a
hard workspace delete fails explicitly; workspaces are soft-deleted. Consumer
receipts are purged by retention after 30 days.
