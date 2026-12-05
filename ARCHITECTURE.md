# ResearchOS — Architecture

Last updated: **December 4, 2026**

Phase 1 adds a daily research layer on top of the Stage 1 workspace. Phase 2 adds a shared knowledge-graph layer. Phase 3 adds a scientific reasoning layer — experiments, runs, hypotheses/evidence, decisions, snapshots, and version history — without changing the existing architecture or design language. Phase 4 adds local collaboration and trust surfaces. Phase 5 adds computed insights, reusable templates, a derived getting-started checklist, and keyboard/command productivity. Phase 6 adds integration adapters, data import/export, verified backups, and simulated credential/webhook lifecycle without a backend, real provider calls, or new storage keys. This document describes how the frontend is organized, how data flows, and where future backend/authentication work plugs in.

---

## 1. Stack

| Area | Choice |
| --- | --- |
| UI | React 18, TypeScript, Vite 5 |
| Routing | React Router 6, lazy feature routes inside a protected app shell |
| Server state | TanStack Query 5 |
| Client/UI state | Zustand (persisted UI store, non-persisted sync store) |
| Forms | React Hook Form + Zod |
| Styling | Tailwind CSS with semantic tokens, Radix UI primitives, Lucide icons |
| Charts | Recharts |
| Graph canvas | React Flow (`@xyflow/react`) + dagre layout |
| Graph export | `html-to-image` (`toSvg`) + canvas |
| Text diff | `diff` (`diffLines`, `diffWords`) |
| Tree view | `react-arborist` |
| Feedback | Sonner toasts, skeleton/empty/error states |
| Tests | Vitest + Testing Library (jsdom) |
| Persistence (current) | Versioned localStorage demo database behind a mock provider |

There is no backend and no authentication in Phase 3. The app must not be deployed publicly in this state.

---

## 2. Directory map

```text
src/
├─ app/                     Router, providers, app-level composition
├─ components/
│  ├─ layout/               App shell, header, sidebar, sync indicator
│  ├─ navigation/           Command palette, create dialogs, menus, breadcrumbs
│  ├─ shared/               Cross-feature presentation components
│  └─ ui/                   Low-level Radix/Tailwind primitives
├─ features/
│  ├─ activity/             Workspace activity feed (Stage 1)
│  ├─ artifacts/            Artifact scanning, resolution, links (Phase 1)
│  ├─ auth/                 Local demo auth screens (Stage 1)
│  ├─ collaboration/        Shared access, permission, and Zod schema helpers
│  ├─ comments/             Comment API, thread/layer components
│  ├─ dashboard/            Today dashboard API + page
│  ├─ decisions/            ADR-style decision cards, detail, modal, grouping
│  ├─ evidence/             Hypothesis evidence API
│  ├─ experiments/          Experiment list/detail, parameters, notes, schema, modal
│  ├─ feed/                 Research Feed API, helpers, item, day sheet, page
│  ├─ files/                File library
│  ├─ graph/                Knowledge graph: canvas, layouts, DAG/tree/citation pages, outline, file tree
│  ├─ getting-started/      Derived onboarding checklist and progress card
│  ├─ history/              Artifact versions, HistoryDrawer, DiffViewer, restore
│  ├─ hypotheses/           Four-column Kanban, side panel, evidence form, modal
│  ├─ import/               Import wizard, BibTeX/CSV/JSON/ResearchOS parsers, mapping, validation
│  ├─ insights/             Insights engine, filters, charts, stalled projects, page
│  ├─ integrations/         Adapter registry, provider adapters, connections, API keys, webhooks
│  ├─ library/              Research papers
│  ├─ members/              Workspace roster, invitations, role management
│  ├─ milestones/           Project milestones
│  ├─ notebooks/            Notebooks and editor
│  ├─ notifications/        Notification API + inbox
│  ├─ onboarding/           First-run onboarding
│  ├─ projects/             Projects and project detail
│  ├─ research-log/         Log API, schema, helpers, form, item, page
│  ├─ reviews/              Review API, tabs, row, side panel, request modal
│  ├─ runs/                 Run lifecycle API, rows/list/status strip, Reproduce dialog
│  ├─ search/               Cross-entity search
│  ├─ settings/             Preferences, workspace settings, data export/backup/restore API + page
│  ├─ sharing/              Share dialog, share button, sharing API
│  ├─ snapshots/            Snapshot API, manifest, modal, project grouping, export
│  ├─ tasks/                Tasks
│  ├─ templates/            Template CRUD, derivations, cards, prefill, page
│  ├─ trash/                Soft delete, restore, permanent delete, cleanup
│  └─ workspace/            Workspace member directory API
├─ lib/                     Formatting, constants, query keys, momentum math
├─ services/
│  ├─ identity/             Identity contract + development provider + hooks
│  └─ mock/                 Seed data, storage/migration, directory, transport
├─ store/                   Zustand stores (UI and sync)
├─ styles/                  Global CSS and tokens
├─ test/                    Test setup
└─ types/                   Domain types and API shapes
```

### Feature module convention

Each feature keeps its data access and presentation separate:

```text
features/<name>/
├─ api.ts        Promise-based service used by hooks
├─ lib.ts        Pure derivation/filtering helpers
├─ schema.ts     Zod form schema (when the feature has forms)
├─ components/   Feature-specific UI
└─ pages/        Route-level screens
```

Pages never import seed arrays. They call feature APIs through TanStack Query and render derived data.

The `graph` feature additionally keeps pure, testable logic under `lib/`:

| Module | Responsibility |
| --- | --- |
| `validation.ts` | Duplicate/dangling/self-link detection, visible-edge pruning, related-node sets |
| `layouts.ts` | dagre LR/TB, radial rings, manual coordinates/grid |
| `filters.ts` | Node-type/status/run filters and citation filters |
| `citation.ts` | Undirected radius BFS, year/tag facets |
| `outline.ts` | TipTap heading extraction, nesting, section moves, scroll |
| `task-tree.ts` | Project → milestone → task → subtask tree and re-parent validation |
| `file-tree.ts` | Folder/file tree, roll-ups, move validation, breadcrumbs |
| `stress.ts` | Deterministic 200-node layout fixture |

The `integrations` feature keeps provider logic under `adapters/`: `base-adapter.ts` hosts shared helpers, and `zotero-adapter.ts`, `orcid-adapter.ts`, `github-adapter.ts`, and `google-drive-adapter.ts` are pure modules registered in `registry.ts`. `settings/data-api.ts` holds export, backup, and restore logic so the data page stays a thin view.

---

## 3. Layering and dependency rules

```text
Page / Component
      │  TanStack Query
      ▼
Feature API  ──────────────┐
      │                    │
      ▼                    ▼
Mock transport        Identity provider
(readDb/mutateDb)     (actor + permissions)
      │
      ▼
Storage + migration (localStorage)
```

Rules:

1. **Pages do not read storage.** All persistence goes through a feature `api.ts`.
2. **Feature APIs do not render.** They return plain data or throw typed/meaningful errors.
3. **Mock transport is the only storage boundary.** Replacing it with HTTP clients is a per-feature change, not a page rewrite.
4. **Identity is injected.** No feature hardcodes `user_maya` or `ws_northlight`; the provider supplies actor and workspace IDs.
5. **Derived values live in `lib.ts`.** Filtering, grouping, durations, and summaries are pure functions and unit-tested.
6. **Shared visual language wins.** New screens compose `PageHeader`, `SectionCard`, `StatCard`, `EmptyState`, `SearchInput`, and existing primitives.

---

## 4. Routing

Public routes stay eager; app routes are lazy chunks inside `ProtectedRoute` → `AppShell`.

| Path | Screen |
| --- | --- |
| `/` | Landing |
| `/login`, `/register` | Local demo auth |
| `/onboarding` | First-run flow |
| `/app` | Today dashboard |
| `/app/log` | Research Log |
| `/app/feed` | Research Feed |
| `/app/notifications` | Notifications inbox (`?tab=`) |
| `/app/projects`, `/app/projects/:projectId` | Projects |
| `/app/projects/:projectId/graph` | Project hypothesis → experiment → run DAG |
| `/app/projects/:projectId/tree` | Project milestone/task tree |
| `/app/insights` | Insights: filters, metrics, charts, stalled projects |
| `/app/templates` | Reusable project/notebook/protocol/experiment templates |
| `/app/knowledge` | Workspace knowledge graph (`?focus=`) |
| `/app/experiments`, `/app/experiments/:experimentId` | Experiments and detail tabs (`?tab=`) |
| `/app/hypotheses` | Hypothesis Kanban and evidence side panel |
| `/app/decisions` | Decision records (`?focus=`) |
| `/app/snapshots` | Frozen project manifests |
| `/app/tasks` | Tasks and milestones |
| `/app/notebooks`, `/app/notebooks/:notebookId` | Notebooks (editor includes the outline rail) |
| `/app/library` | Research Library (`?paper=`, `?tab=graph`) |
| `/app/files` | Files |
| `/app/activity` | Workspace activity |
| `/app/reviews` | Review requests (`?review=`) |
| `/app/import` | Import wizard and history |
| `/app/trash` | Trash, restore, permanent delete |
| `/app/settings/members` | Workspace members and invitations |
| `/app/settings/integrations` | Demo integrations, API keys, webhooks |
| `/app/settings` | Settings |

`ProtectedRoute` currently checks the local demo session. Phase 9 will replace its source with the identity provider while keeping the same route tree.

---

## 5. Identity and permissions

### Contract

```ts
interface IdentityProvider {
  readonly kind: "development" | "clerk";
  getIdentity(): Promise<Identity>;
}

interface Identity {
  user: IdentityUser;
  workspace: IdentityWorkspace;
  role: WorkspaceRole;
  permissions: Permission[];
  provider: "development" | "clerk";
}
```

`src/services/identity/index.ts` selects the implementation:

```ts
export const identityProvider: IdentityProvider = new DevelopmentIdentityProvider();
```

The development provider reads the demo profile and workspace from the mock database, assigns the `owner` role, and derives permissions. Phase 9 replaces this single line with a Clerk-backed provider.

### Roles

| Role | Capabilities (summary) |
| --- | --- |
| `owner` | Full access, including member/workspace/integration management and export |
| `admin` | Same operational access as owner |
| `editor` | Artifact read/write/delete, log write, review submit, export |
| `commenter` | Artifact read, log write, review submit |
| `viewer` | Artifact read only |

Permissions are checked in APIs with `can`/`assertPermission`, not only in the UI. Research log mutations require `log:write`; edits/deletes additionally require ownership or `workspace:manage`.

### Actor stamping

`getCurrentActor()` returns `{ userId, workspaceId, name, initials }`. New records store both IDs. Activity events written by log mutations also use the identity's actor, so multi-user records remain distinguishable.

---

## 6. Domain model additions

Phase 1 adds:

```ts
type ResearchMode = "reading" | "writing" | "experiment" | "analysis" | "review" | "admin";
type ArtifactType = "project" | "task" | "notebook" | "paper" | "file" | "milestone";

interface ArtifactRef { type: ArtifactType; id: string; label: string }

interface ResearchLogEntry {
  id: string;
  workspaceId: string;
  actorId: string;
  projectId: string | null;
  mode: ResearchMode;
  title: string;
  notes?: string;
  durationMinutes: number;
  artifact: ArtifactRef | null;
  occurredAt: string;   // when the work happened
  createdAt: string;
  updatedAt: string;
}

interface ResearchFeedItem {
  id: string;
  source: "activity" | "research-log";
  category: ActivityCategory;
  action: string;
  target: string;
  detail?: string;
  actor: Person;
  projectId: string | null;
  artifact: ArtifactRef | null;
  mode?: ResearchMode;
  durationMinutes?: number;
  createdAt: string;
}
```

`ActivityCategory` gains `research`. `NotificationKind` gains `review`. `ActivityEvent` gains optional `workspaceId`, `mode`, `artifact`, and `researchLogId`.

Phase 2 adds:

```ts
type GraphNodeType =
  | "project" | "experiment" | "run" | "hypothesis"
  | "paper" | "notebook" | "dataset" | "decision";

type GraphEdgeType =
  | "depends" | "derived_from" | "cites"
  | "tests" | "links" | "branches";

interface GraphNode {
  id: string;
  type: GraphNodeType;
  label: string;
  status?: string;
  parentId?: string;
  metadata?: {
    kind?: string;              // e.g. "conclusion"
    description?: string;
    artifactType?: ArtifactType;
    artifactId?: string;
    href?: string;
    projectId?: string | null;
    tags?: string[];
    metrics?: Array<{ label: string; value: string }>;
    position?: { x: number; y: number };
    inLibrary?: boolean;        // false for external mock citations
    year?: number;
    action?: "open-experiment" | "open-run-logs" | "open-artifact";
    [key: string]: unknown;
  };
}

interface GraphEdge { id: string; from: string; to: string; type: GraphEdgeType }

interface CitationLink { id: string; from: string; to: string }
```

`Task` gains optional `milestoneId` and `parentTaskId` (one subtask level). `Folder` gains optional `projectId`, so folders and their descendants can be moved to a project.

Phase 3 adds:

```ts
type ExperimentStatus = "draft" | "queued" | "running" | "succeeded" | "failed";
type RunStatus = "queued" | "running" | "succeeded" | "failed";
type HypothesisStatus = "proposed" | "testing" | "supported" | "refuted";
type EvidenceStance = "supports" | "contradicts" | "neutral";
type DecisionStatus = "proposed" | "accepted" | "superseded";
type SnapshotArtifactType = "notebook" | "experiment" | "dataset" | "file" | "decision";
type VersionArtifactType = "notebook" | "experiment" | "project" | "document";

interface Experiment {
  id: string; workspaceId: string; projectId: string;
  hypothesisId: string | null; title: string; description: string;
  status: ExperimentStatus; parameters: ParameterEntry[];
  notes: string; artifactRefs: ArtifactRef[]; owner: Person;
  createdBy: string; createdAt: string; updatedAt: string;
}

interface ExperimentRun {
  id: string; workspaceId: string; experimentId: string; projectId: string;
  runNumber: number; label: string; status: RunStatus;
  parameters: ParameterEntry[];        // frozen at creation
  logs: string; artifactRefs: ArtifactRef[];
  startedAt: string | null; endedAt: string | null; durationSeconds: number | null;
  createdBy: string; createdAt: string; updatedAt: string;
}

interface Hypothesis {
  id: string; workspaceId: string; projectId: string;
  researchQuestion: string; statement: string; status: HypothesisStatus;
  owner: Person; createdBy: string; createdAt: string; updatedAt: string;
}

interface HypothesisEvidence {
  id: string; workspaceId: string; hypothesisId: string; stance: EvidenceStance;
  description: string; artifact: ArtifactRef | null;
  createdBy: string; createdAt: string; updatedAt: string;
}

interface ResearchDecision {
  id: string; workspaceId: string; projectId: string;
  title: string; context: string; decision: string;
  alternatives: DecisionAlternative[]; artifacts: ResearchArtifactRef[];
  status: DecisionStatus; owner: Person;
  createdBy: string; createdAt: string; updatedAt: string;
}

interface ResearchSnapshot {
  id: string; workspaceId: string; projectId: string;
  label: string; description: string;
  manifest: SnapshotManifestEntry[];    // immutable after creation
  doi: string | null; createdBy: string; createdAt: string;
}

interface ArtifactVersion {
  id: string; workspaceId: string;
  artifactType: VersionArtifactType; artifactId: string;
  versionNumber: number; label: string; summary: string;
  content: string;                      // plain text for diffs
  data: VersionSnapshotData;            // structured, lossless restore
  author: Person; createdAt: string;
}
```

`ParameterEntry` is `{ id, key, value }`. `ResearchArtifactType` extends `ArtifactType` with `experiment`, `hypothesis`, and `decision`, so decisions can link reasoning records without inventing a second link model.

### Phase 4 collaboration types

```ts
type ShareRole = "owner" | "editor" | "commenter" | "viewer";
type ShareArtifactType = "project" | "notebook" | "experiment" | "decision";
type ReviewStatus = "open" | "in_review" | "approved" | "changes_requested";
type CommentArtifactType = ShareArtifactType | "graph_node" | "review" | "paper" | "file";

interface Share {
  id: string; workspaceId: string;
  artifactType: ShareArtifactType; artifactId: string;
  personId: string; person: Person; email: string;
  role: ShareRole; invitedBy: string;
  createdAt: string; updatedAt: string;
}

interface ShareLink {
  id: string; workspaceId: string;
  artifactType: ShareArtifactType; artifactId: string;
  token: string;                       // demo_share_…
  enabled: boolean; access: "view" | "comment";
  expiresAt: string | null;
  createdAt: string; updatedAt: string;
}

interface ShareInvitation {
  id: string; workspaceId: string;
  artifactType: ShareArtifactType; artifactId: string;
  email: string; role: ShareRole;
  status: "pending" | "cancelled" | "accepted";
  invitedBy: string; createdAt: string; updatedAt: string;
}

interface ReviewRequest {
  id: string; workspaceId: string;
  artifactType: ShareArtifactType; artifactId: string; artifactLabel: string;
  projectId: string | null;
  requester: Person; reviewer: Person;
  message: string; status: ReviewStatus;
  dueDate: string | null;
  requestedAt: string; updatedAt: string; completedAt: string | null;
}

interface CommentAnchor {
  entryId: string; from: number; to: number; quote: string;
}

interface Comment {
  id: string; workspaceId: string;
  artifactType: CommentArtifactType; artifactId: string;
  parentId: string | null; author: Person; body: string;
  anchor: CommentAnchor | null;
  resolved: boolean; resolvedBy: Person | null; resolvedAt: string | null;
  createdAt: string; updatedAt: string;
}

interface IntegrationConnection {
  id: string; workspaceId: string;
  integrationId: "zotero" | "orcid" | "google-drive" | "github" | "slack";
  status: "connected"; account: string; scopes: string[];
  connectedAt: string; updatedAt: string;
}

interface DemoApiKey {
  id: string; workspaceId: string; name: string;
  prefix: string; lastFour: string; scopes: string[];
  createdAt: string; lastUsedAt: string | null; revokedAt: string | null;
}

interface WebhookConfig {
  id: string; workspaceId: string; name: string; url: string;
  events: string[]; enabled: boolean;
  lastTestResult: "success" | "failure" | null; lastTestedAt: string | null;
  createdAt: string; updatedAt: string;
}

interface ImportJob {
  id: string; workspaceId: string;
  source: "bibtex" | "csv" | "zotero" | "folder";
  fileName: string; status: "mapping" | "review" | "importing" | "completed" | "cancelled" | "failed";
  mapping: Record<string, string>; records: ImportRecord[];
  summary: ImportSummary; createdAt: string; completedAt: string | null;
}

interface TrashItem {
  id: string; workspaceId: string;
  artifactType: TrashArtifactType; artifactId: string; label: string;
  projectId: string | null; deletedBy: Person;
  deletedAt: string; expiresAt: string;     // deletedAt + 30 days
  artifact: unknown; related: TrashRelatedRecords;
}

interface WorkspaceMember {
  id: string; workspaceId: string; userId: string;
  name: string; email: string; initials: string; avatarColor: string;
  role: ShareRole; status: "active" | "suspended";
  joinedAt: string; createdAt: string; updatedAt: string;
}
```

The Phase 4 services live behind `features/*/api.ts` and share one permission boundary: `getCollaborationContext()` resolves the current identity and `assertPermissionFor()` enforces the required permission before any mutation. Workspace isolation is applied in every query (`item.workspaceId === db.workspace.id`).

### Phase 5 productivity types

```ts
type TemplateKind = "project" | "notebook" | "protocol" | "experiment";

interface TemplateEntrySeed {
  title: string;
  content?: string;          // omitted when deriving from a private notebook
}

interface TemplateDefinition {
  title: string;
  description: string;
  tags: string[];
  objectives?: string[];     // project
  status?: ProjectStatus;    // project
  durationDays?: number;     // project
  entries?: TemplateEntrySeed[]; // notebook / protocol
  parameters?: ParameterEntry[]; // experiment
}

interface ResearchTemplate {
  id: string; workspaceId: string;
  kind: TemplateKind;
  name: string; description: string;
  system: boolean;           // system templates are read-only
  accent: "teal" | "indigo" | "amber" | "rose" | "sky";
  definition: TemplateDefinition;
  createdBy: string;
  createdAt: string; updatedAt: string;
}
```

`AppPreferences` gains `gettingStartedDismissedAt?: string | null`, and `ResearchDatabase` gains `templates: ResearchTemplate[]`. Insights are computed, not stored: `buildInsights` and `buildStalledProjects` read the existing collections and return metrics, trends, chart series, and the demo funnel; no derived analytics collection is persisted.

Phase 6 adds provider-agnostic records rather than duplicating integration state:

```ts
interface IntegrationSyncJob {
  id: string; workspaceId: string;
  providerId: IntegrationId;
  direction: "import" | "export" | "preview" | "link";
  status: "queued" | "running" | "completed" | "failed";
  simulated: true;
  summary: { scanned: number; created: number; skipped: number; failed: number };
  startedAt: string; completedAt: string | null;
}

interface IntegrationExternalRecord {
  id: string; workspaceId: string;
  providerId: IntegrationId;
  externalId: string;
  projectId: string | null;
  kind: "paper" | "repository" | "file" | "identity";
  title: string; sourceUrl: string | null;
  metadata: Record<string, unknown>;
  createdAt: string;
}

interface ExportJob { /* scope, format, fileName, recordCount, createdAt */ }
interface BackupManifest { /* schemaVersion, checksum, checksumAlgorithm, recordCounts, createdAt */ }
interface WebhookDelivery { /* webhookId, eventType, status, attempt, responseStatus, payloadPreview, requestedAt */ }
```

`IntegrationData` keeps non-secret config plus `secretLastFour`; `DemoApiKey` gains `expiresAt`, `lastUsedAt`, and `usageCount`. `ResearchDatabase` gains `integrationSyncJobs`, `integrationExternalRecords`, `exportJobs`, `backupManifests`, and `webhookDeliveries`.

### Artifact node ID convention

| Source | Node ID |
| --- | --- |
| Project | `project:<projectId>` |
| Paper | `paper:<paperId>` |
| Notebook | `notebook:<notebookId>` |
| Dataset (file) | `dataset:<fileId>` |

Graph-only seeded records use plain IDs. The convention lets materialized artifact nodes and seeded relationships share one ID space.

---

## 7. Data flow

### Reading a page

```text
Route mounts
  → useQuery(queryKeys.<collection>, api.method)
      → readDb(selector)
          → loadDatabase() (seed, parse, migrate if needed)
          → selector returns a view model
  → page renders loading / empty / error / content
```

Mock latency is 90 ms in development and 0 ms in tests, so loading states are exercised without slowing the suite.

### Creating a research log entry

```text
Quick Capture / Log form
  → Zod validation
  → researchLogApi.create(input)
      → identityProvider.getIdentity()
      → assertPermission("log:write")
      → mutateDb:
          - resolve project + artifact against database truth
          - append ResearchLogEntry (actor/workspace stamped)
          - logActivity(category: "research", researchLogId, mode, artifact)
          - persist database
  → invalidate researchLog, feed, dashboard, activity
  → toast + refreshed views
```

### Feed aggregation

```text
db.activity (skip events with researchLogId)
        +
db.researchLog
        ↓
normalize to ResearchFeedItem
        ↓
sort by createdAt descending
```

The feed therefore shows each logged work item once, while still including Stage 1 activity such as tasks, notebooks, papers, milestones, and files.

### Momentum and streaks

`src/lib/momentum.ts`:

- `buildMomentumDays(entries, { weeks, now })` buckets entries by local day and returns a continuous grid ending today.
- `computeStreak(days, now)` counts consecutive active days, tolerating an empty current day.
- `buildCalendarWeeks(days)` shapes the grid for the heatmap.
- `momentumIntensity(count)` maps activity to four intensity levels.
- `totalMinutes` / `activeDays` support summary cards.

Dashboard and Research Feed use the same helpers, so streak values agree.

### Graph materialization and views

```text
db.projects/papers/notebooks/files → artifact nodes
db.graphNodes/graphEdges           → seeded relationships
                    ↓
             materialize(db)
                    ↓
   validate + prune invalid edges
                    ↓
  project / knowledge / citation view
                    ↓
        GraphCanvas → computeLayout → React Flow
```

- **Project DAG** includes the project, its nodes, and one hop of linked paper artifacts.
- **Knowledge graph** includes only nodes touched by `links` edges plus their owning project nodes; node types outside project/notebook/paper/dataset/hypothesis/decision are excluded.
- **Citation graph** builds a paper-only universe from `citations` edges and seeded citation edges, then applies an undirected radius-1/2 BFS and local filters.

`GraphCanvas` memoizes layout and flow data. Positions change only when `nodes`, `edges`, or `layout` change; focus changes only alter card/edge props.

### Focus URL state

```text
?focus=<nodeId>
  → useGraphFocus(nodeIds)
      → valid id   → selected node + related-node dimming
      → invalid id → replace history without the parameter
  → user selects a different node → push history
  → user closes details / clears focus → remove parameter
  → browser back/forward → selection restored from history
```

All three graph views use the same hook, so focus is shareable and survives reloads.

### Project tree mutations

`buildProjectTaskTree` composes project → unassigned/milestone groups → tasks → subtasks and tolerates cycles. Inline rename calls `tasksApi.rename`; drag re-parent calls `tasksApi.reparent`, which validates self, descendants, cross-project targets, and a second subtask level before writing. A rejected move leaves the stored task unchanged.

### File tree mutations

`buildFileTree` rolls file sizes/counts up through descendants and keeps orphans visible. Drag/drop calls `filesApi.moveFile` or `moveFolder`; `canMoveFolder` rejects self/descendant targets both in the UI and in the API. Context-menu actions rename, move-to-project (folder descendants included), or delete a folder while lifting its contents into the parent.

### Notebook outline

The editor exposes its live TipTap instance through `onEditorReady`. `NotebookOutline` re-extracts headings from the serialized document on change, renders a nested collapsible tree, scrolls to headings in the live editor, and reorders sections by rewriting only the moved section’s HTML span. Autosave then persists the document, so formatting and non-heading content are preserved.

### Reasoning mutations

```text
ExperimentModal / Run controls / Kanban / EvidenceForm / DecisionModal / SnapshotModal
  → Zod validation (where a form exists)
  → feature API mutation
      → mutateDb:
          - validate links against database truth
          - write the reasoning record (actor/workspace/timestamps)
          - logActivity(category: experiment | hypothesis | decision | snapshot)
          - pushNotification(...) where the event is user-visible
          - persist database
  → invalidate the affected query keys
  → toast + refreshed list/detail
```

Status transitions are guarded in the API, not only in the UI:

- Experiments: `draft → queued → running → succeeded/failed`.
- Runs: `queued → running → succeeded/failed`.
- Hypotheses: any column move, with Supported/Refuted requiring an explicit confirmation dialog.
- Decisions: proposed/accepted/superseded.
- Snapshots: create/delete only; manifest entries are never updated.

### Version history and restore

```text
Artifact edit (notebook autosave, experiment save, project edit)
  → recordArtifactVersion(db, type, id)
      → artifactSnapshot() builds { content, data }
      → skip if content + data are unchanged
      → append ArtifactVersion (next version number)
  → persist
```

`HistoryDrawer` lists versions oldest first, marks the highest version Current, caps selection at two, enables Compare only at two, and enables Restore only at one historical version. Restore applies the stored `data` to the live record, then appends a **new** version labelled `Restored <source>`; it never deletes or rewrites prior versions. `DiffViewer` compares `content` as text, Markdown-as-text, or parsed pipe-delimited table rows. `document` is accepted by the contract but has no editor, so restore is implemented only for notebooks, experiments, and projects.

### Snapshot creation and export

```text
SnapshotModal
  → snapshotsApi.candidates(projectId)
      → notebooks, experiments, datasets, files, decisions for the project
  → user selects candidates + label/description/optional DOI
  → snapshotsApi.create
      → writes SnapshotManifestEntry[] once (title, type, revision ref, selectedAt)
      → logActivity + pushNotification
  → snapshotsApi.manifestExport(snapshot)
      → real application/json download
```

Snapshot detail views read the stored manifest; they do not re-query source artifacts. DOI is never generated or registered.

### Reasoning graph materialization

`graphApi.project` and `graphApi.knowledge` add nodes for stored experiments, runs, hypotheses, and decisions, then connect them using existing edge types and the existing ID space. The DAG therefore reflects the same records the reasoning pages edit, while `GraphCanvas`, layouts, filters, and `?focus=` remain unchanged. Node detail actions navigate to the real experiment/run/hypothesis/decision destination instead of placeholder toasts.

---

## 8. Persistence and migration

| Item | Value |
| --- | --- |
| Storage key | `researchos.demo.db.v1` (kept for compatibility) |
| Current version | `8` |
| Session key | `researchos.session.v1` |
| UI state key | `researchos.ui.v1` |

`loadDatabase()`:

1. If storage is unavailable, return an in-memory seed.
2. If no record exists, seed and persist version 8.
3. If the stored version is not a number or is newer than the app, reseed in memory without overwriting the newer stored value.
4. If version 1, add `researchLog` (seed entries) and review notifications if absent, then set version 2.
5. If version 2, add `graphNodes`, `graphEdges`, and `citations` if absent, then set version 3.
6. If version 3, add `experiments`, `experimentRuns`, `hypotheses`, `evidence`, `decisions`, `snapshots`, and `versions` if absent, then set version 4.
7. If version 4, add `shares`, `shareLinks`, `shareInvitations`, `reviews`, `comments`, `integrations`, `apiKeys`, `webhooks`, `importJobs`, `trash`, `members`, and `memberInvitations` if absent, then set version 5.
8. If version 5, add `templates` (seeded system templates) and `preferences.gettingStartedDismissedAt` if absent, then set version 6.
9. If version 6, add `integrationSyncJobs`, `integrationExternalRecords`, `exportJobs`, `backupManifests`, and `webhookDeliveries` if absent, and backfill `expiresAt`, `lastUsedAt`, and `usageCount` on existing API keys, then set version 7.
10. If version 7, deterministically backfill `workspaceId`, `createdBy`, and `updatedBy` on workspace-owned collections, then set version 8.
11. If the database is already version 8, re-run the ownership backfill; it only fills missing fields, so it is idempotent.
12. Otherwise return parsed data.

`upgradeDatabase` is shared by the seed path and the stored-data path. Migration writes are attempted once and, on failure, throw `MigrationError` while leaving the previous stored value intact. Unreadable JSON and forward-version documents are never overwritten; the app returns an in-memory seed and the user can explicitly reset from Settings.

Phase 5 seed templates are produced by `services/mock/template-seed.ts`; the migration calls the same builder so an upgraded database receives the same system templates without touching earlier records. System templates are deliberately left global (no `workspaceId`) while user templates receive the active workspace stamp. Phase 6 initializes new collections as empty arrays and never rewrites existing records. Phase 7.1 does not add top-level collections; it stamps per-record ownership on existing collections. `researchos.demo.db.v1` remains the only storage key.

`mutateDb()` loads, applies the updater, and saves. A quota, serialization, validation, or write-verification failure now throws a typed `AppError`; the caller sees the failure and the previous stored value remains intact. `writeDatabase` serializes before writing, validates the database shape, writes atomically, and reads back to catch silent drops.

`resetDatabase()` reseeds and saves, used by settings and tests.

### Phase 4 collaboration flows

- **Share access.** `sharingApi.listShares` materializes a missing owner share once, then returns role-sorted access. `createShare` rejects duplicate people and validates the artifact/role; `updateShare`/`removeShare` reject removing the last owner. Invitations are pending local records; link tokens are `demo_share_*` strings with optional expiry.
- **Reviews.** `reviewsApi.create` resolves the artifact and reviewer, rejects self-review and duplicate active requests, and writes activity plus a notification. `start`, `approve`, `requestChanges`, and `reopen` enforce `reviewTransitions`; every transition stamps `updatedAt`/`completedAt` and notifies.
- **Comments.** `commentsApi.create` validates the artifact, resolves the author, and validates notebook anchors (`entryId` must exist; `from < to`). Replies inherit the root thread; resolve/reopen apply to roots; delete removes the thread and its replies. Graph-node comments use the node ID as the artifact ID.
- **Soft deletion.** `softDeleteArtifact` is the single deletion path. It snapshots the original record plus owned relationships (tasks, entries, runs, evidence, versions, links) into `TrashItem`, removes the live record, and preserves IDs for restore. `trashApi.restore` re-inserts the snapshot and reports warnings for relationships that changed; `removePermanently` deletes only the trash entry; `cleanupExpired` removes entries past 30 days.
- **Import.** Parsers return `{ records, columns, errors }`; validation maps fields, enforces a title, and detects duplicates by normalized DOI, then external provider ID, then normalized title + year. `executeImport` writes papers record-by-record, skips duplicates unless overwrite is explicitly confirmed, and persists a summary and provenance on each paper.
- **Integrations.** `connectDemo` stores a simulated connection with mock scopes; `updateConfig` requires at least one scope; `disconnect` removes it. API keys are generated with an obviously fake prefix, returned once, and stored only as prefix/last four. Webhook tests are deterministic simulations with no network request.

### Phase 6 integration and data flows

- **Adapter registry.** `registry.ts` defines each provider’s metadata, capabilities, config fields, demo records, and adapter. `types.ts` owns the `ProviderAdapter` contract (`validateConfig`, `previewSync`, `importSelection`, `link`, `status`) plus status/error normalization. Adapters are pure: they receive a snapshot context (`existingPaperDois`, titles, external IDs) and return deterministic previews with duplicate flags; they never call `fetch` or hold secrets.
- **Connections.** `integrationsApi.connect` validates config through the adapter, strips the secret to `secretLastFour`, persists non-secret config, creates a sync job, and writes activity. `saveProviderConfig` and `disconnect` preserve Phase 4 `connectDemo`/`disconnect` behavior. `overview` joins registry definitions with stored connections to derive `not_connected`, `configuration_required`, `connected_demo`, `syncing`, `error`, or `disconnected`.
- **Provider imports.** Zotero preview selection feeds the existing import engine (`createImportJob` + `executeImport`) and records an `integrationSyncJob` plus `integrationExternalRecords`. ORCID imports identity metadata. Drive imports file metadata only, marking `provenance.metadataOnly`. GitHub links persist external repository records and surface on project detail.
- **Export.** `settings/data-api.ts` builds scope-specific payloads (workspace JSON, library CSV/BibTeX, notebook Markdown, project JSON), validates scope/format compatibility, records an `exportJob`, and returns a filename and content string. No server or download worker is involved.
- **Backup.** `createBackup` serializes the database payload, counts collections, and stores a manifest with schema version, timestamp, counts, and a pure SHA-256 checksum in `backupManifests`. `previewRestore` recomputes the checksum and reports what would change before any write.
- **Restore.** `restoreBackup(content, strategy)` verifies integrity, then computes the replacement database inside `mutateDb`. `merge` assigns new IDs to incoming records and keeps existing data; `clean` replaces only the exported collections after explicit confirmation. If the updater throws, `mutateDb` never saves, so the persisted database is unchanged.
- **API-key lifecycle.** Creation accepts scopes and `expiresInDays`, generates an obvious demo token, returns it once, and stores prefix/last-four plus expiry and usage metadata. Simulated usage increments `usageCount`/`lastUsedAt` and rejects revoked or expired keys.
- **Webhooks.** CRUD validates HTTPS and at least one typed event. `testWebhookDemo` and `retryWebhookDelivery` append simulated `webhookDeliveries` with typed envelopes, attempt numbers, and HTTP codes; payload previews are rendered locally. Nothing is sent over the network.
- **Activity and navigation.** Provider connections, imports, exports, backups, restores, key changes, and webhook changes write activity/notifications. `/app/settings/data` is deep-linkable via `?tab=export|backup|restore|history`; integration cards scroll to `#api-keys`/`#webhooks`; the command palette exposes all Phase 6 actions with permission gating.

### Phase 5 insights and template flows

- **Insights.** `insightsApi.get(filters)` reads the database once and calls `buildInsights`. Preset windows are 7/30/90 days; custom windows are inclusive and fall back to 30 days with a visible message when dates are invalid. Metrics count current and previous periods so trends are honest. Sparklines and the mode chart use the same bucketed records. `buildStalledProjects` takes the latest research activity from logs, runs, notebooks, snapshots, and decisions (never project/task `updatedAt`) and includes open projects at ≥14 days. The milestone chart and publication funnel are explicitly labelled current-state and demo respectively.
- **Templates.** `templatesApi.list/create/update/remove` validates name and description, trims tags, and rejects mutation of `system` records. `createFromProject` and `createFromNotebook` derive definitions without collaborators or private note bodies. `groupTemplatesByKind` sorts system templates first. `createKindForTemplate` maps protocol templates onto the existing notebook dialog. `templateToProjectDefaults`, `templateToNotebookDefaults`, and `templateToExperimentDefaults` prefill the existing forms, which remain fully editable.
- **Getting started.** `computeGettingStarted` maps five counts to five steps, recalculates the percentage every load, and carries the dismissal timestamp. `settingsApi.updatePreferences` persists dismissal/restore.
- **Shortcuts.** `shortcutGroups` and `goToRoutes` are pure data/helpers. `AppShell` owns the global `?`, `g`-prefix, and `C` handlers; `ShortcutsSheet` restores focus on close. `GraphCanvas` handles `+`, `-`, and `0` only while the graph is mounted.
- **Command palette.** `command-palette-commands.ts` is a pure descriptor catalogue with permission metadata and a duplicate-id detector. `CommandPalette` maps descriptors to icons/actions, merges workspace search results, and reuses `useCreateDialogs` for creation.

### Phase 7.1 safety, authorization, and tenancy flows

- **Transport contract.** `src/services/contracts` defines `WorkspaceTransport` (`kind`, `apiVersion`, `read`, `mutate`) and `API_V1_PREFIX`. `src/services/transport` supplies the local adapter over the mock client. Feature services depend on the contract, so a future `HttpTransport` can replace it without touching pages.
- **Structured errors.** `src/lib/errors.ts` defines `AppError`/`ErrorCode` for validation, permission, not-found, conflict, persistence, quota, storage-unavailable, serialization, database, migration, restore, workspace-scope, integration, and unknown failures. Messages stay human-readable and contain no secrets.
- **Runtime validation.** `src/services/validation` provides Zod schemas and `parseInput`; project, task, paper, comment, and workspace-scoped record inputs are validated before persistence. Backup schemas are separate and stricter about integrity.
- **Authorization.** `access.ts` exposes `getCollaborationContext`, `assertPermissionFor`, `mutateAuthorized`, and `mutateRestore`. Mutations run the permission check before the transport write, so a denied caller cannot change persisted state. The role matrix is explicit: owner/admin, editor, commenter, viewer.
- **Workspace scoping.** `isActiveWorkspaceRecord` treats legacy records without a stamp as active; `assertActiveWorkspaceRecord` rejects foreign IDs; `scopeDatabaseToWorkspace` filters array collections for derived reads. Dashboard, search, feed, insights, and graph APIs apply that scope before building a response. Trash list/get/count/restore/remove use the same guards.
- **Project cascade.** Project deletion captures project-owned tasks, milestones, experiments, runs, hypotheses, evidence, decisions, snapshots, versions, graph nodes/edges, reviews, and comments into one Trash snapshot, then unlinks notebooks/papers/files/folders instead of deleting shared library records. Restore re-inserts owned records and re-links shared artifacts; missing projects downgrade restored children to project-less records with a warning.
- **Complete backup.** `backup-schema.ts` lists 38 full-backup collections, intentional exclusions, sensitive field names, per-record schemas, relationship rules, and manifest validation. `createBackup` writes a `researchos.backup` envelope with `complete: true`, workspace metadata, record counts, checksums, and redaction notes.
- **Validated restore.** `previewRestore` verifies JSON, envelope, schema version, manifest agreement, payload checksum, collection checksums, record shapes, duplicate IDs, relationships, and workspace ownership before reporting. `restoreBackup` repeats validation inside one mutation, optionally remaps foreign workspaces, remaps colliding IDs and nested references on merge, replaces only complete-backup collections on clean, and asserts unique IDs before saving. Any error aborts before persistence.
- **UI gating.** Data & exports shows export and restore affordances only when the active role grants `data:export`/`data:restore`; restore copy states that workspace, profile, preferences, integrations, and keys are kept. The command palette requires `data:restore` for restore.
- **Accessibility shell.** `AppShell` starts with a skip link to `#main`; the content landmark is focusable so keyboard users can bypass navigation.

---

## 9. State management

| Store | Persisted | Contents |
| --- | --- | --- |
| `auth-store` | Yes | Demo session and onboarding flag |
| `ui-store` | Yes | Theme, sidebar, mobile nav, command palette, shortcut sheet, recent artifacts (max 10) |
| `sync-store` | No | Sync status and last-synced timestamp (simulation only) |
| TanStack Query | Memory | Server/demo data, invalidation, loading/error states |

Recent artifacts are recorded when a project detail, notebook editor, or library paper is opened. They power Today's "Continue working" with a fallback to recent notebooks/papers.

Graph focus is **URL state**, not a Zustand store: `useGraphFocus` reads/writes `?focus=` so selections are shareable and survive reloads. Graph filters and layout are component state scoped to each view. Decision focus uses the same `?focus=` convention. History selection, diff mode, and open/closed drawer state are local component state so they reset when the drawer closes.

---

## 10. UI composition

- **App shell:** fixed sidebar (desktop), sheet navigation (mobile), sticky header, route transition.
- **Header:** breadcrumbs, workspace search trigger, sync indicator, Create menu, notifications, help, account.
- **Navigation:** sidebar groups workspace/manage items; command palette includes navigation and quick actions; Create menu includes "Log research activity · C".
- **Quick Capture:** the `C` key opens the shared `"log"` create dialog unless the user is typing, using a modifier, or a dialog is already open.
- **Notifications:** header popover and inbox share `notificationKindMeta`; review items use a rose tone.
- **Charts:** Recharts, sized inside fixed-height containers, using token-derived colors.
- **Graph canvas:** shared `GraphCanvas` with custom node cards, arrow markers per edge type, dashed `cites`/`derived_from`/`links`, hover-only edge labels, legend, filter slot, minimap, zoom/fit, and a layout selector. Unrelated nodes dim to roughly 40% when a focus node is active.
- **Graph details:** `NodeDetailPanel` is shared by every graph view and closes on Escape.
- **Project tree:** `react-arborist` rows with expand/collapse, inline rename, drag re-parent, status pills, and a details panel.
- **Notebook outline:** right-rail, collapsible, nested heading tree with drag reorder; hidden below `lg`.
- **File tree:** left-rail folder/file tree with drag/drop, context menus, size roll-ups, and project linking.
- **Citation graph:** a Library tab with seed selector, radius, year range, library-only and topic filters, and the existing paper sheet as the detail destination.
- **Experiments:** table/grid toggle, combined filters, status badges, parameter editor, detail tabs, and history/snapshot actions.
- **Runs:** expandable rows with frozen parameters, logs, artifacts, timestamps, allowed transitions, and an explicitly mock Reproduce dialog.
- **Hypotheses:** four-column Kanban with drag/menu movement, counts, evidence side panel, and a final-promotion confirmation dialog.
- **Decisions:** project-grouped ADR cards, detail drawer, dynamic alternatives, and project-scoped artifact suggestions.
- **Snapshots:** project-grouped manifest tables, create modal with live selection, JSON export, and delete confirmation.
- **History/diff:** shared `HistoryDrawer` and `DiffViewer` reused by notebook, experiment, and project pages.
- **Sharing:** one `ShareDialog` (People/Link tabs) reused by project, notebook, experiment, and decision surfaces through `ShareButton`.
- **Reviews:** three-tab inbox, row, URL-focused side panel with read-only preview and discussion, and a shared request modal.
- **Comments:** sheet-based thread UI with a floating TipTap selection action; graph nodes open the same sheet scoped by node ID.
- **Integrations:** registry-driven provider cards with status badges, connect/manage dialogs, sync previews, provider imports, link management, one-time API tokens with expiry/usage, and local webhook configuration/testing with delivery history.
- **Data & exports:** `/app/settings/data` tabs for scope/format export, backup history, verified restore (merge or clean), and job history; all destructive restore actions use explicit confirmation.
- **Import:** five-step wizard with parsed preview, editable mapping, validation summary, progress, completion summary, and history.
- **Trash:** filterable table with bulk restore and a destructive-action confirmation that names the item.
- **Members:** roster table, role selects, invitation modal, and pending-invitation resend/cancel.
- **Insights:** filter bar (7/30/90/custom, project, reset), four stat cards with sparklines, stacked mode chart, current-state milestone chart, demo funnel, run success chart, and a stalled-projects table.
- **Templates:** four-tab gallery, SVG preview cards, System/Yours badges, Use Template, Save as Template, and delete confirmation.
- **Getting started:** dashboard card with an accessible progress ring, five record-derived steps, dismiss, and restore.
- **Shortcut guide:** right-side sheet grouped Navigation/Create/Editing/Graphs with `kbd` keycaps and focus restoration.
- **Empty/loading/error:** skeleton placeholders and contextual `EmptyState` actions; no dead-end screens.

Design tokens and existing shared components are reused; Phase 3 introduces no parallel design system. Table wrappers that contain `sr-only` labels use `relative` so absolutely positioned screen-reader text cannot escape a horizontal scroll container and create page-level overflow.

### Accessibility

- Graph nodes are keyboard-reachable `role="button"` elements with labels combining node label, type, status, and owner.
- Enter/Space selects a node; Tab reaches nodes and canvas controls.
- Focus rings are visible and do not rely on color alone; type is communicated with an icon and text label.
- Escape closes the node details, snapshot dialog, rename dialog, and filter popover; each restores focus to its trigger.
- Legends label edge direction and dashed meaning in text, not just color.
- Reasoning dialogs use labelled inputs, focus trapping, Escape close, and `aria-live` status text for Kanban movement and history selection.
- History rows are checkboxes with explicit labels; Compare/Restore are disabled until their selection rules are met.
- Diff tables have captions and screen-reader labels; changes are communicated with text markers as well as colour.
- Phase 4 dialogs trap focus, close on Escape, and use labelled fields; destructive actions use named confirmations. The trash permanent-delete icon has an explicit accessible name, and role selects are labelled per member.
- Phase 5 charts expose `role="img"` labels that summarize the data, sparklines name their metric, and the getting-started ring exposes `role="progressbar"` with values. The shortcut sheet is a labelled dialog, closes on Escape, and restores focus to its opener. `?` is ignored in inputs, textareas, selects, and contenteditable regions.

---

## 11. Security and boundaries (current)

- The demo session is client-side and is not authentication.
- Identity permissions are enforced in service APIs, but a malicious client could edit localStorage directly; this is acceptable only for the local prototype.
- Phase 7.1 adds service-layer authorization and workspace guards to core mutations and derived reads. These checks are real defense-in-depth in the browser but are not a substitute for server enforcement.
- No secrets, credentials, or network calls exist in Phase 3.
- Phase 4 collaboration, invitations, API keys, and webhooks are local simulations. No email is sent, no OAuth exchange occurs, no provider is contacted, and no webhook request leaves the browser.
- Demo API tokens use the `demo_not_a_real_key_` prefix, are shown once, and are stored only as a prefix and last four characters. They cannot authenticate anywhere.
- Phase 6 provider adapters are pure and never call the network. Provider secrets are reduced to `secretLastFour` before persistence; full demo tokens, webhook payloads, and exports stay in memory unless the user explicitly downloads them.
- Backups and exports are unencrypted and unsigned. A SHA-256 checksum detects accidental modification but is not an authentication boundary; restore is local and aborts before saving on checksum or validation failure.
- Phase 7.1 workspace backups include 38 collections and strip credential-shaped fields. Excluded collections and fields are declared in the manifest.
- Webhook test/retry and API-key usage are simulated. Delivery history and usage counters are local metadata, not proof of a network request.
- Soft deletion and restore operate on local snapshots; the 30-day cleanup runs in the browser when Trash loads, not on a server schedule.
- The sync indicator is a visual simulator and must not be presented as real durability.
- Citation edges and external paper nodes are mock fixtures. The UI states they are not externally verified, and they must not be cited as real bibliographic data.

---

## 12. Extension plan

### Phase 9 authentication

1. Implement `ClerkIdentityProvider` against the existing `IdentityProvider` interface.
2. Swap the singleton in `src/services/identity/index.ts`.
3. Source `ProtectedRoute` from the provider instead of the demo auth store.
4. Enforce the same permissions server-side.

### FastAPI backend

1. Implement `HttpTransport` against the existing `WorkspaceTransport` contract and swap it in `src/services/transport/index.ts`.
2. Keep return shapes identical so pages and feature tests do not change.
3. Move workspace filtering, permission checks, validation, and atomic restore to the server.
4. Add pagination to feed and activity queries.
5. Replace the sync store with real mutation/queue state.

### Feature growth

- Add graph authoring: create/edit nodes and edges, link artifacts from notebooks/papers, and persist positions.
- Add real run execution/reproduction behind the backend boundary; the current Reproduce dialog intentionally does not execute.
- Add binary snapshot archives and document-version restore when storage/document editors exist.
- Add verified citation import (DOI/Crossref/OpenAlex) and real provenance.
- Notification generation is already wired for Phase 3 and Phase 4 domain mutations; extend it to remaining task/project events.
- Replace demo sharing/invitation records with server-enforced access checks and real email delivery.
- Replace simulated integration connections and webhook tests with OAuth, encrypted credential storage, and signed delivery; keep the existing adapter contract so pages do not change.
- Add server-side export workers, signed/encrypted backup manifests, object storage, and scheduled retention instead of browser-only downloads.
- Add server-side import workers and scheduled trash retention cleanup.
- Add saved feed filters and deeper search.
- Add server-backed "recently viewed" history if cross-device continuity is required.

---

## 13. Phase 7.0 audit constraints (December 2026)

The audit did not change the architecture, but it changes what the architecture may claim. These constraints must be resolved before the Phase 9 backend is treated as safe:

1. **Tenancy is implicit.** `ResearchDatabase` holds one `workspace` and one `user`; `Project`, `Task`, `Milestone`, `Notebook`, `Paper`, `ResearchFile`, `Folder`, `GraphNode`, `GraphEdge`, `CitationLink`, and notifications have no `workspaceId`. Every query is global. The target schema and backfill are in `DATA_MIGRATION_STRATEGY.md`.
2. **Authorization is not centralized.** Only collaboration-adjacent services call `assertPermissionFor`. Core CRUD (projects, tasks, notebooks, experiments, decisions, files, library, snapshots, history) has no service-layer check. UI hiding is not authorization. The proposed permission matrix and `/api/v1` enforcement points are in `SECURITY_AND_PERMISSION_AUDIT.md` and `BACKEND_API_CONTRACT_PROPOSAL.md`.
3. **Persistence failure is silent.** `saveDatabase` catches quota/write errors and `mutateDb` returns success. The architecture must surface a typed persistence failure before any migration.
4. **Backup/restore is not a durability boundary.** The workspace export covers 16 collections, restore does not validate records or remap workspaces, and nested references are not remapped. See findings B-02/B-03/B-04 in `TEST_COVERAGE_AND_RISK_REGISTER.md`.
5. **The transport is not a contract.** Feature APIs call `readDb`/`mutateDb` directly. The proposed `ResearchClient` abstraction (`BACKEND_API_CONTRACT_PROPOSAL.md`) is the boundary to introduce before HTTP.
6. **Accessibility architecture is partial.** Radix primitives and labelled controls are in place, but there is no skip link/main landmark, the command palette lacks combobox semantics, and reduced motion is not applied globally. See `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md`.
7. **Tests certify happy paths, not safety.** There are no permission-denial, isolation, restore-integrity, quota, E2E, or accessibility tests. See `TEST_COVERAGE_AND_RISK_REGISTER.md`.

These are conditions on the extension plan above, not a redesign. The existing layering (page → feature API → mock client) is the right seam; it needs a client interface, server enforcement, and a tenant key.

---

## 14. Phase 7.1 remediation status (December 2026)

Phase 7.1 closed the 14 P1 findings without changing the feature surface, storage key, or existing records.

| Constraint | Phase 7.1 resolution |
| --- | --- |
| Implicit tenancy | Schema v8 backfills `workspaceId`/audit fields; mutations reject foreign records; derived reads filter to the active workspace. |
| Non-centralized authorization | Core services call `mutateAuthorized`/`assertPermissionFor`; comments use `comment:write`/`comment:moderate`; restore uses `data:restore`. |
| Silent persistence failure | `saveDatabase` validates, serializes, writes, and reads back; failures throw typed errors. Migrations are atomic. |
| Backup/restore not durable | Workspace backups cover 38 collections; restore validates envelope/schema/checksums/records/IDs/relationships and remaps workspace/references. |
| No transport contract | `WorkspaceTransport` + local adapter are the seam; feature services use it instead of importing the mock client. |
| Partial accessibility | Skip link and `main` landmark added; broader P2/P3 accessibility items remain. |
| Safety tests absent | `phase7-1.test.tsx` covers permissions, isolation, restore safety, persistence failure, migration failure, and the skip link. |

Residual P2/P3 risks remain, including CSV escaping, full command-palette combobox semantics, broader audit coverage, real E2E/axe automation, and server-side checksum/authentication for backups. Backend readiness is still **NOT READY** until the Phase 8 server contract enforces these boundaries.
