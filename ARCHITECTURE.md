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

---

## 15. Phase 7.2 architecture status (December 2026)

Phase 7.2 stabilised the frontend/domain/service seams and prepared a controlled Phase 8 migration without implementing the backend.

| Concern | Phase 7.2 resolution |
| --- | --- |
| Persistence coupling | Every feature service now depends on `@/services/transport`; only the transport module imports `@/services/mock/client`. Domain helpers moved to `@/services/domain/events` and `@/services/domain/directory`. |
| Server contract | `src/services/contracts/list-query.ts` defines the allow-listed list query and paginated response; `libraryApi` and `projectsApi` adopt it. `IDEMPOTENCY_KEY_HEADER`/`IF_MATCH_HEADER` and `VersionedRecord` are exported for Phase 8. |
| Export safety | `src/lib/csv.ts` guards spreadsheet formula injection and restores the guard on import. |
| Accessibility | Command palette follows the ARIA combobox pattern; avatars have accessible names; dashboard/research-log charts have text alternatives; reduced motion is applied globally; graph nodes support arrow-key focus; contrast tokens were raised. |
| Query client | Shared `queryClient` moved to `src/app/query-client.ts` so tests can clear caches without importing the provider. |
| Documentation | Added `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`, `SERVICE_CONTRACTS.md`, `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md`, `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md`, `DEPENDENCY_AND_SECURITY_REVIEW.md`, `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md`, and `PHASE_8_MIGRATION_ROADMAP.md`. |

The layering is now:

```
page/hook -> feature service -> @/services/transport -> local adapter (mock client)
                                                     -> (future) HttpTransport -> /api/v1
```

No backend, database, object store, authentication, external sync, webhook delivery, or new product feature was added. The storage key, schema v8, and v1 → … → v8 history are unchanged. Backend readiness remains **NOT READY** pending Phase 8 execution per the blueprint and roadmap.

## 16. Phase 8 WP-1 backend foundation (December 2026)

Phase 8 WP-1 adds the backend process, not the backend product. The frontend still runs on `localStorage["researchos.demo.db.v1"]` schema v8; no page, hook, feature service, storage key, migration, or user record changed. Backend readiness remains **NOT READY**.

### 16.1 Runtime shape

```
browser (unchanged localStorage adapter)
  -> (future) HttpTransport
       -> FastAPI app factory (backend/app/main.py)
            -> RequestContextMiddleware (X-Request-Id)
            -> error boundary (application/problem+json)
            -> /api/v1 operations router
            -> SQLAlchemy 2 engine -> psycopg 3 -> PostgreSQL 16
```

- `create_app(settings, db_probe)` is the only construction path. It is used by `uvicorn app.main:app`, tests, and future workers.
- Settings come from `pydantic-settings` with the `RESEARCHOS_` prefix. The default environment is `production`; `.env.example` opts into `development`.
- The development principal switch exists but is `false` and is rejected in production. There is no authentication middleware in WP-1.

### 16.2 Modules

| Path | Responsibility |
| --- | --- |
| `backend/app/main.py` | App factory, lifespan, engine/session/probe wiring, router registration |
| `backend/app/core/config.py` | Typed settings, validation, production safeguards |
| `backend/app/core/logging.py` | JSON/console logging, request correlation, secret redaction |
| `backend/app/core/middleware.py` | Request-ID generation/validation and access logging |
| `backend/app/core/errors.py` | Stable `ErrorCode` values, `AppError`, RFC 7807 handlers |
| `backend/app/api/v1/health.py` | `/health` and `/readiness` |
| `backend/app/db/base.py` | Declarative base and constraint naming convention |
| `backend/app/db/session.py` | Engine, session factory, request-scoped session dependency |
| `backend/alembic/` | Migration scaffold; no revisions yet |
| `backend/tests/` | Unit tests plus opt-in PostgreSQL integration test |

### 16.3 Database decision

Sync SQLAlchemy 2 with psycopg 3 is used with FastAPI. Each application instance creates its own engine and session factory on `app.state`; there is no module-level global pool. The lifespan disposes the engine on shutdown. Pool size, pool timeout, connect timeout, `pool_pre_ping`, and echo are configuration values.

WP-1 creates no tables and no Alembic revisions. `alembic upgrade head` is intentionally a no-op until WP-2 adds the schema.

### 16.4 Request and error contract

- Every HTTP response carries `X-Request-Id`. A supplied value is echoed only when it matches `^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$`; otherwise a `req_<uuid>` value is generated.
- Errors are `application/problem+json` with `type`, `title`, `status`, `code`, `detail`, `instance`, `requestId`, and optional `errors`.
- The unexpected-error handler logs the exception and returns a generic detail; internal exception text is never returned.
- The 500 handler adds `X-Request-Id` explicitly because Starlette's outer `ServerErrorMiddleware` bypasses inner middleware.

### 16.5 Operations endpoints

`GET /api/v1/health` is liveness only and performs no dependency calls. `GET /api/v1/readiness` runs `SELECT 1` and returns 200 with database latency or 503 problem+json. `GET /api/v1/openapi.json` is the versioned schema; `/docs` and `/redoc` can be disabled with `RESEARCHOS_DOCS_ENABLED=false`.

### 16.6 Security posture

WP-1 is infrastructure, not an exposed service. There is no authentication, authorization, tenancy, RLS, CORS policy, rate limit, or domain endpoint. The development principal cannot be enabled in production, debug cannot be enabled in production, secrets are redacted from logs, and the Docker image runs as a non-root user. The service must not be exposed publicly.

### 16.7 Deployment

`docker-compose.yml` runs PostgreSQL 16 and an optional `api` profile. The database publishes host port **55432** because an unrelated host PostgreSQL already listens on 5432; inside the compose network it remains 5432. The API image is built from `backend/Dockerfile` with hash-locked requirements and a health check.

### 16.8 Boundaries preserved

No frontend behavior, schema v8, storage key, identifiers, relationships, local adapter, frontend test count, or user data changed. WP-1 adds no domain CRUD, real auth, tenancy/RLS, audit/outbox, jobs, ETL, shadow mode, or cutover.

## 17. Phase 8 WP-2 relational schema and RLS (December 2026)

WP-2 creates the PostgreSQL schema from `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`. It does not add domain HTTP routes; the `/api/v1` surface is still operations-only.

### 17.1 Schema shape

There are **44 application tables**:

- 40 domain tenant-owned tables with `workspace_id NOT NULL` (plus the workspace-scoped infrastructure tables `audit_events`, `outbox_messages`, and `idempotency_keys`).
- `templates`, whose `workspace_id` is nullable for global system templates.
- `users`, `workspaces`, and `user_preferences`, which are global or account-scoped.

The 38 persisted collections map onto the tenant tables; `notebooks` is split into `notebooks` and `notebook_entries`, and `project_members` is added for project membership. Identity and legacy-alias tables complete the set. `id_map` is tenant-owned and workspace-scoped.

### 17.2 Common contract

Every tenant table has:

`id`, `workspace_id`, `created_at`, `created_by`, `updated_at`, `updated_by`, `version`, `deleted_at`, `deleted_by`.

- IDs are UUIDv7 values issued by the application, with `gen_random_uuid()` as a database fallback for raw inserts.
- `workspace_id` references `workspaces(id)` with `ON DELETE CASCADE` and is indexed.
- `created_by`, `updated_by`, and `deleted_by` reference `users(id)` with `ON DELETE SET NULL`.
- `version` defaults to 1 for optimistic concurrency.
- `created_at` and `updated_at` default to `now()`.

### 17.3 Relationships

Foreign keys are enforced for every typed relationship: projects to workspaces, tasks to projects/milestones/parent tasks, notebook entries to notebooks, citations to papers, runs to experiments, graph edges to graph nodes, comments to parent comments, integration records to connections/jobs, deliveries to webhooks, and backup manifests to export jobs. Polymorphic `artifact_type` + `artifact_id` references stay untyped by design.

### 17.4 Row-level security

RLS is enabled and forced on every table that carries `workspace_id` (43 tables) and on `templates`:

```sql
USING (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)
WITH CHECK (workspace_id = NULLIF(current_setting('app.workspace_id', true), '')::uuid)
```

`templates` additionally allows `workspace_id IS NULL` for system-template reads, but only workspace-owned writes.

A missing `app.workspace_id` yields NULL, so an unauthenticated connection sees no tenant rows. WP-3 sets the setting from the authenticated principal. The local compose `researchos` user is a superuser and therefore bypasses RLS; the integration test uses a non-superuser role to prove denial.

### 17.5 Migrations

| Revision | Purpose |
| --- | --- |
| `2d5f833c0997` | Initial schema: 44 tables, indexes, foreign keys, checks. |
| `8f1c2b7a4d90` | Enable and force RLS and create `tenant_isolation` policies. |

`alembic upgrade head`, `alembic downgrade base`, `alembic upgrade head`, and `alembic check` all succeed. No ETL, dual-run, domain CRUD, or tenancy middleware exists yet.

### 17.6 Boundaries preserved

No frontend source, schema v8 local storage, storage key, IDs, relationships, local adapter, or user data changed. The local app remains authoritative until the later cutover work packages.

## 18. Phase 8 WP-3 identity and tenancy middleware (December 2026)

WP-3 makes the API default-deny and derives the workspace server-side. It still ships **no domain routes**: the only protected endpoint is `GET /api/v1/me`, which exposes the resolved principal for clients and diagnostics.

### 18.1 Authentication model

Authentication is applied beneath the configured API prefix (`/api/v1` by default):

- Public paths: `/api/v1/health`, `/api/v1/readiness`, and `/api/v1/openapi.json`.
- Every other `/api/v1` path is authenticated **before routing**, so an unknown protected path returns 401 instead of 404 and cannot leak whether a route exists.
- Missing or unavailable credentials return 401 `UNAUTHENTICATED` as `application/problem+json` with `WWW-Authenticate: Bearer`.
- Paths outside the API prefix (for example `/`, `/docs`) are not authentication-protected.

WP-3 has no real identity provider. A development resolver authenticates the configured development user only when `RESEARCHOS_DEV_PRINCIPAL_ENABLED=true` and the environment is not `production`. Production rejects the flag at startup and continues to return 401 for protected requests until Phase 9 adds OIDC/Clerk.

### 18.2 Modules

| Path | Responsibility |
| --- | --- |
| `backend/app/identity/roles.py` | Workspace role vocabulary shared with configuration. |
| `backend/app/identity/principal.py` | Immutable `Principal` with user, workspace, role, and auth mode. |
| `backend/app/identity/errors.py` | 401 challenge and workspace-not-found helpers. |
| `backend/app/identity/resolver.py` | `PrincipalResolver` protocol and `DevPrincipalResolver`. |
| `backend/app/identity/middleware.py` | Default-deny ASGI middleware and problem responses. |
| `backend/app/identity/tenancy.py` | `get_principal` and `require_workspace` dependencies. |
| `backend/app/api/requests.py` | `StrictRequestModel` rejection of server-owned fields. |
| `backend/app/api/v1/identity.py` | `GET /api/v1/me`. |
| `backend/app/schemas/identity.py` | `PrincipalResponse` DTO. |
| `backend/app/db/session.py` | Request-scoped `app.workspace_id` set/clear. |

### 18.3 Principal and workspace resolution

The resolver attaches a `Principal` to the ASGI scope state; FastAPI exposes it as `request.state.principal`.

- `userId`, `workspaceId`, role, and display name are server-owned values.
- `X-Workspace-Id` (configurable via `RESEARCHOS_WORKSPACE_HEADER`) selects among the workspaces configured for the development principal.
- A missing or blank header uses the default development workspace.
- A malformed header returns 400 `BAD_REQUEST`.
- A workspace outside the configured set returns 404 `NOT_FOUND`, not 403, so the API does not confirm that a foreign workspace exists.
- `require_workspace` applies the same rule to a `/workspaces/{workspaceId}` path segment and returns 404 on mismatch.

`StrictRequestModel` rejects `workspaceId`/`workspace_id`, `createdBy`, `createdAt`, `updatedBy`, `updatedAt`, `version`, and soft-delete fields even when a DTO accidentally declares one. Unknown fields are rejected. WP-4 write DTOs inherit it.

### 18.4 Request-scoped RLS context

`get_session` writes the principal's workspace to the connection-local `app.workspace_id` setting with `set_config(..., false)`, commits the setup, and clears the setting before the connection returns to the pool. A route error does not leave the setting behind. If the setting cannot be written, the session is invalidated and the error propagates.

The compose `researchos` user remains a superuser and bypasses RLS; production must use a non-superuser application role. RLS policies themselves are unchanged from WP-2.

### 18.5 Boundaries preserved

No migration was added; the schema remains at `8f1c2b7a4d90`. No frontend source or test changed, and schema v8, `researchos.demo.db.v1`, IDs, relationships, the local adapter, and user data are untouched. WP-3 adds no domain CRUD, real auth provider, permissions, audit/outbox, jobs, ETL, shadow mode, or cutover.
## 19. Phase 8 WP-4 core CRUD and list contract (December 2026)

WP-4 exposes the first workspace-owned domain routes. Every collection uses the same generated router, so tenancy scoping, audit fields, soft delete, validation, and pagination are implemented once rather than per resource.

### 19.1 Route shape

```
GET    /api/v1/workspaces/{workspaceId}/{collection}
POST   /api/v1/workspaces/{workspaceId}/{collection}
GET    /api/v1/workspaces/{workspaceId}/{collection}/{id}
PATCH  /api/v1/workspaces/{workspaceId}/{collection}/{id}
DELETE /api/v1/workspaces/{workspaceId}/{collection}/{id}
```

Collections: `projects`, `tasks`, `milestones`, `notebooks`, `notebook-entries`, `papers`, `files`, `folders`, `experiments`, `experiment-runs`, `hypotheses`, `evidence`, `decisions`, `snapshots`, `graph-nodes`, `graph-edges`, `activity`, `research-log`, `notifications`, `templates`, and `trash`. Trash exposes list and get only; templates are readable system/global rows but only workspace-owned templates are writable.

### 19.2 Modules

| Path | Responsibility |
| --- | --- |
| `backend/app/api/list_query.py` | Allow-listed `ListQuery` normalisation, filtering, search, stable sort, pagination, and `PaginatedResponse` metadata. |
| `backend/app/api/resources.py` | Declarative `RESOURCE_SPECS` and the generic CRUD router factory. |
| `backend/app/schemas/resources.py` | camelCase response/create/update DTOs matching `src/types/index.ts`. |
| `backend/app/db/bootstrap.py` | Idempotent development identity provisioning for real writes. |

### 19.3 List query contract

The backend mirrors `src/services/contracts/list-query.ts`:

- `page` (1-based, default 1), `pageSize` (default 25, maximum 200).
- `sortBy` and `sortOrder` restricted to per-collection allow-lists; sorting is stable with `id` as the tie-breaker.
- `search` uses case-insensitive substring matching on allow-listed columns only.
- `filters` accepts a JSON object or `filter.<field>` / `filter[<field>]` parameters. Values may be scalars (equality) or `eq`, `neq`, `in`, and `contains` operator objects.
- Unknown sort fields, filter fields, search on a non-searchable collection, unsupported operators, and `pageSize > 200` return 422 `VALIDATION_ERROR` with a field-level error.

`PaginatedResponse<T>` returns `items`, `page`, `pageSize`, `totalItems`, `totalPages`, `hasNextPage`, and `hasPreviousPage`.

### 19.4 Write behaviour

- The workspace comes from the resolved principal; a foreign `{workspaceId}` returns 404.
- `workspaceId`, audit fields, `version`, and soft-delete fields are rejected by `StrictRequestModel`.
- Created rows receive server-owned `createdBy`/`updatedBy`, version 1, timestamps, and person snapshots for owner/author/actor/assignee fields.
- Referenced project/notebook/experiment/hypothesis/graph rows are validated against the same workspace; a missing or foreign reference is a 422 field error.
- `PATCH` applies only supplied fields and increments `version`.
- `DELETE` soft-deletes, increments `version`, and creates a `TrashItem` with a serialized snapshot, `expiresAt` 30 days out, and a singular `artifactType` (`project`, `task`, `notebook`, `paper`, `file`, `experiment`, `decision`, `hypothesis`).
- Single-resource responses expose `ETag: "<version>"`; create responses also set `Location`. `If-Match` enforcement and idempotency replay remain WP-5.

### 19.5 Development identity bootstrap

The schema ships without seeded rows. When `RESEARCHOS_DEV_PRINCIPAL_ENABLED=true` and `RESEARCHOS_DEV_IDENTITY_AUTOPROVISION=true`, startup creates the configured user, workspace(s), and membership with `ON CONFLICT DO NOTHING`. The bootstrap is best-effort: an unreachable database logs a warning and readiness reports the failure. Unit tests disable autoprovision so they never require PostgreSQL.

### 19.6 Boundaries preserved

No migration was added; the schema remains at `8f1c2b7a4d90`. WP-4 does not add concurrency/idempotency middleware (WP-5), audit/outbox or retention jobs (WP-6), collaboration (WP-7), data jobs (WP-8), integrations (WP-9), or ETL/shadow/cutover (WP-10). Schema v8, `researchos.demo.db.v1`, IDs, relationships, the local adapter, and user data are unchanged.

## 20. Phase 8 WP-5 concurrency and idempotency (December 2026)

WP-5 makes the WP-4 writes safe under concurrent users and client retries. The implementation is shared by every generated collection, so no resource re-implements locking or replay.

### 20.1 Optimistic concurrency

- Every tenant row already has an integer `version`; single-resource responses expose `ETag: "<version>"`.
- `PATCH` and `DELETE` require `If-Match`. `parse_if_match` accepts `"3"`, `3`, and `W/"3"`.
- A missing or blank `If-Match` returns `428 PRECONDITION_REQUIRED`; a malformed value returns `400 BAD_REQUEST`.
- The handler selects the row with `SELECT ... FOR UPDATE` before comparing versions, so the check and the write are serialised per row.
- A mismatch returns `409 VERSION_CONFLICT` with the current serialized entity in `current` and the current `ETag` header. The client can reload or merge without a second read.
- Immutable/system-template checks run before precondition parsing, so a system template still returns `404` rather than `428`.
- A successful update or delete increments `version` once.

### 20.2 Idempotent create

- `POST` accepts `Idempotency-Key` (1-200 characters). Keys are scoped to the active workspace, not global.
- The key row stores the actor, method, path, SHA-256 of the canonical request body, status, response status/body/headers, and a 24-hour `expires_at`.
- The key reservation and the domain write share one transaction. If the domain write fails, the reservation rolls back with it.
- Replaying the same key and body returns the stored status, body, and headers plus `Idempotency-Replayed: true`; no second row is created.
- Reusing a key with a different method, path, or body returns `409 IDEMPOTENCY_KEY_REUSED`.
- The scope is `(workspace_id, actor_id, method, path, key)`, so two principals, operations, or workspaces do not collide on the same key text.
- If a concurrent request currently holds the key, the second request either waits for the unique constraint and replays the committed response or returns `409 CONFLICT` while the original is still in flight. An expired five-minute in-progress lease is reclaimed instead of blocking for the full TTL.
- A single-resource create stores its `result_id`; replaying the key after that record is deleted returns `409 IDEMPOTENCY_REPLAY_STALE` rather than the stale `201` body.
- Expired rows are purged by the WP-6 24-hour retention job per workspace. The scope unique constraint keeps replaying a key until that purge runs.

### 20.3 Schema and modules

| Path | Responsibility |
| --- | --- |
| `backend/app/models/idempotency.py` | `IdempotencyKey` tenant table. |
| `backend/alembic/versions/5c7d9e1a3b42_add_idempotency_keys.py` | Creates the table, indexes, and forced RLS policy. |
| `backend/app/api/concurrency.py` | `parse_if_match`, `require_version`, `request_hash`, `begin_idempotent`, `complete_idempotent`. |
| `backend/app/api/resources.py` | Applies the helpers to generated create/patch/delete handlers. |
| `backend/app/core/errors.py` | Adds `VERSION_CONFLICT`, `IDEMPOTENCY_KEY_REUSED`, `PRECONDITION_REQUIRED`, and `AppError.extra` fields in the problem body. |

The migration adds one tenant table with the standard audit, version, soft-delete columns and `ENABLE`/`FORCE ROW LEVEL SECURITY` plus the `tenant_isolation` policy, matching every other workspace-owned table. The schema head is now `5c7d9e1a3b42`.

### 20.4 Retry policy

| Response | Client action |
| --- | --- |
| `428 PRECONDITION_REQUIRED` | Re-send with the current `ETag` as `If-Match`. |
| `409 VERSION_CONFLICT` | Do not blind-retry. Use `current`, reapply the intended change, and re-send with its `ETag`; or surface the conflict. |
| `409 IDEMPOTENCY_KEY_REUSED` | Treat as a client bug: a new request needs a new key; a retry must use the identical body. |
| `409 CONFLICT` (key in flight) | Wait briefly and retry the same key and body. |
| Timeout or `5xx` after a `POST` | Retry with the same `Idempotency-Key` and identical body; the server replays or completes once. |
| `2xx` | Never replay a `PATCH`/`DELETE` without a fresh `If-Match`. |

### 20.5 Boundaries preserved

WP-5 does not add audit/outbox emission or retention jobs (WP-6), collaboration (WP-7), data jobs (WP-8), integrations (WP-9), or ETL/shadow/cutover (WP-10). Schema v8, `researchos.demo.db.v1`, IDs, relationships, the local adapter, and user data are unchanged, and the frontend was not modified.

## 21. Phase 8 WP-6 audit, outbox, and retention (December 2026)

WP-6 adds an append-only audit ledger, a transactional outbox for reliable side effects, and durable retention/purge jobs. It is the provenance and delivery layer for every later work package.

### 21.1 Audit emission

- Every successful generated `POST`, `PATCH`, and `DELETE` writes exactly one `audit_events` row in the same transaction as the domain change.
- A rejected or failed write writes no audit event because the transaction rolls back, including a failure while inserting the audit row itself.
- Each event records `workspace_id`, actor (`actor_id`, `actor_role`, `person_snapshot`), `action` (for example `project.create`), `target_type`, `target_id`, optional `project_id`, `occurred_at`, `request_id`, `source`, and optional `ip`/`user_agent`.
- `before_hash` and `after_hash` are SHA-256 hex digests of canonical JSON snapshots. Full row values, file bodies, and secrets are never copied into the ledger.
- `changed_fields` lists the sorted column names that differ. Create diffs against `None`; delete diffs before against `None`.
- `metadata` is recursively redacted: keys matching password, secret, token, API-key, and authorization names become `[REDACTED]`. The same redaction protects outbox payloads.
- System jobs write through `record_system_change` with the reserved actor `00000000-0000-7000-8000-000000000000`, `actor_role="system"`, and `created_by=NULL`, so no user foreign key is required.
- A database trigger rejects `UPDATE` and `DELETE` on `audit_events`; the ledger is append-only even for the application role.

### 21.2 Transactional outbox

- Producers call `enqueue(...)` in the same transaction as their domain write. The `(workspace_id, dedupe_key)` unique constraint makes enqueue idempotent; re-enqueuing the same key returns the existing row without changing its state.
- `enqueue_notification` and `enqueue_webhook_delivery` are typed helpers over the generic `request` topic pattern. Later work packages register topic handlers; WP-6 ships the infrastructure and stub-handler tests, not real notification or webhook producers.
- `dispatch_pending` claims due rows with `FOR UPDATE SKIP LOCKED`, invokes the registered handler, and commits each result independently.
- Delivery is at-least-once. A handler that fails rolls back its own effects and schedules an exponential retry; after the maximum attempts the row becomes `dead` with `last_error` instead of disappearing. Consumers must dedupe by `dedupe_key`.
- A missing handler is treated as a retryable failure, so unregistered topics become visible dead letters rather than silent drops.
- Both dispatch and retention filter by `workspace_id` in addition to RLS because the local compose role is a superuser and bypasses policies.

### 21.3 Retention and purge

| Category | Period | Timestamp |
| --- | --- | --- |
| `trash_items` | 30 days (uses `expires_at`) | `expires_at` |
| `notifications` | 90 days | `created_at` |
| `export_jobs` | 90 days | `created_at` |
| `backup_manifests` | 90 days | `created_at` |
| `webhook_deliveries` | 30 days | `requested_at` |
| `idempotency_keys` | 24 hours | `expires_at` |
| `outbox_messages` | 30 days, finished rows only | `updated_at` |

- `purge_workspace` runs each category in its own nested savepoint, so one failing table does not roll back the others. Deletions are only purged when eligible; pending outbox rows and fresh rows are never touched.
- A category with `deleted > 0` writes one `retention.purge` audit event in the same savepoint with `category`, `deleted`, and `cutoff` metadata.
- `run_retention_for_all_workspaces` sets `app.workspace_id` per tenant and commits each workspace separately, so one tenant's failure cannot leak into another.
- A repeat run is idempotent: eligibility is derived from durable timestamps, so no row is deleted twice and no empty purge is audited.

### 21.4 Scheduling

- The in-process loop is opt-in through `RESEARCHOS_BACKGROUND_JOBS_ENABLED` (default `false`) and `RESEARCHOS_BACKGROUND_JOBS_INTERVAL_SECONDS` (default `60`, minimum `5`).
- When enabled, the FastAPI lifespan starts `run_periodic`, which runs one outbox dispatch and one retention pass per tick in a worker thread; the loop stops when the application shuts down.
- A failed tick is logged and does not kill the loop. Production deployments may instead run the same `run_jobs_once` function from an external scheduler.

### 21.5 Schema and modules

| Path | Responsibility |
| --- | --- |
| `backend/app/models/audit.py` | `AuditEvent` tenant table. |
| `backend/app/models/outbox.py` | `OutboxMessage` tenant table with dedupe uniqueness. |
| `backend/app/audit/events.py` | Snapshot, hash, diff, redaction, `record_change`, `record_system_change`. |
| `backend/app/jobs/outbox.py` | `enqueue`, typed helpers, `dispatch_pending`, retry/backoff/dead-letter. |
| `backend/app/jobs/retention.py` | Policies, `purge_workspace`, `run_retention_for_all_workspaces`. |
| `backend/app/jobs/scheduler.py` | `run_jobs_once`, `run_periodic`, handler registry. |
| `backend/app/api/resources.py` | Emits one audit event per successful create/update/delete. |
| `backend/alembic/versions/7f3a1c9e2b60_add_audit_events_and_outbox.py` | Creates both tables, indexes, forced RLS, and the append-only trigger. |

The migration adds two tenant tables with the standard audit, version, and soft-delete columns, `ENABLE`/`FORCE ROW LEVEL SECURITY`, and the `tenant_isolation` policy. The schema head is now `7f3a1c9e2b60`.

### 21.6 Boundaries preserved

WP-6 does not add collaboration (WP-7), data jobs (WP-8), integrations or real webhook producers (WP-9), or ETL/shadow/cutover (WP-10). It does not expose audit or outbox HTTP endpoints, and the local frontend adapter remains authoritative. Schema v8, `researchos.demo.db.v1`, IDs, relationships, the local adapter, and user data are unchanged.

## 22. Phase 8 WP-7 collaboration (December 2026)

WP-7 adds artifact sharing, demo share links, invitations, anchored comments, and review requests on top of the WP-4 resources and the WP-6 provenance layer. Every route is workspace-scoped and authorization uses an **effective permission**: the workspace role intersected with the artifact share role.

### 22.1 Effective permission

- Two independent role systems exist. The workspace role comes from the authenticated principal (`owner`, `admin`, `editor`, `commenter`, `viewer`). The share role comes from the person's grant on one artifact (`owner`, `editor`, `commenter`, `viewer`).
- The effective permission set for one artifact is `workspace_permissions(role) & share_permissions(share_role)`. Neither side can widen the other: a workspace owner shared as `viewer` can read but not write, and an artifact owner whose workspace role is `viewer` can still only read.
- No share grant yields an empty effective set. Reads and writes then return `403 FORBIDDEN`.
- Owner shares are materialized when a project, notebook, experiment, or decision is created. The owner ID is the record's `owner_id` (or `author_id` for notebooks), the share role is `owner`, and the row is derived bookkeeping, so it emits no audit event. WP-6 still sees exactly one event per generated write.
- `GET /shares` is read-only. It never invents a row on read; an artifact with no owner share returns `403` because the permission check requires a grant.
- The matrices mirror `ROLE_PERMISSIONS` in `src/services/identity/types.ts` and the share-role metadata in `src/features/collaboration/access.ts`.

### 22.2 Permission matrices

Workspace roles:

| Role | Permissions |
| --- | --- |
| `owner`, `admin` | All permissions. |
| `editor` | read, write, delete, log, review, comment write/moderate, graph, file, share, data export. |
| `commenter` | read, log, review, comment write. |
| `viewer` | read. |

Share roles (artifact-scoped only; workspace-only codes never come from a share):

| Share role | Effective artifact permissions |
| --- | --- |
| `owner` | read, write, delete, log, review, comment write/moderate, graph, file, share, data export. |
| `editor` | Same as owner except artifact delete. |
| `commenter` | read, log, review, comment write. |
| `viewer` | read. |

### 22.3 Routes

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/shares?artifactType=&artifactId=` | List shares, owner first. Read-only. |
| `GET` | `/shares/{id}` | Read one share with `ETag`. |
| `POST` | `/shares` | Grant a workspace member access. |
| `PATCH` | `/shares/{id}` | Change a share role (`If-Match`). |
| `DELETE` | `/shares/{id}` | Physically remove a grant (`If-Match`). |
| `GET` | `/share-invitations?artifactType=&artifactId=` | List invitations. |
| `POST` | `/share-invitations` | Store a pending demo invitation (no email sent). |
| `POST` | `/share-invitations/{id}/cancel` | Cancel a pending invitation. |
| `GET` | `/share-links?artifactType=&artifactId=` | List demo links; tokens redacted. |
| `PUT` | `/share-links` | Create or rotate one link; returns the raw token. |
| `GET` | `/comments?artifactType=&artifactId=` | List comments for an artifact. |
| `GET` | `/comments/{id}` | Read one comment with `ETag`. |
| `POST` | `/comments` | Create a root comment, optionally anchored. |
| `POST` | `/comments/{id}/reply` | Reply in a thread (replies flatten to the root). |
| `PATCH` | `/comments/{id}` | Edit a comment (`If-Match`). |
| `POST` | `/comments/{id}/resolve` | Resolve a root thread. |
| `POST` | `/comments/{id}/reopen` | Reopen a resolved thread. |
| `DELETE` | `/comments/{id}` | Soft-delete a thread and its replies (`If-Match`). |
| `GET` | `/reviews?artifactType=&artifactId=` | List visible reviews, newest first. |
| `GET` | `/reviews/{id}` | Read one review with `ETag`. |
| `GET` | `/reviews/{id}/preview` | Plain-text artifact preview for the reviewer. |
| `POST` | `/reviews` | Request a review. |
| `POST` | `/reviews/{id}/transitions` | Move through the review lifecycle. |
| `DELETE` | `/reviews/{id}` | Soft-delete a review and its discussion (`If-Match`). |

All routes live under `/api/v1/workspaces/{workspaceId}`.

### 22.4 Lifecycles and invariants

- **Shares:** create rejects a second grant for the same person (`409`), unknown or inactive members (`422`), and unsupported artifact types (`422`). A physical delete frees the `(artifact_type, artifact_id, person_id)` uniqueness so the person can be re-added.
- **Last owner:** changing the last `owner` share to another role, or deleting it, returns `409`. Promotion to `owner` is allowed before a downgrade.
- **Invitations:** email is trimmed and lower-cased and must match a simple address pattern. A duplicate pending invitation for the same artifact and email returns `409`, as does inviting an active member who already holds a share. Cancel is a pending-only transition.
- **Share links:** one active link per artifact, rotated on every upsert. The raw token (`demo_share_<hex>`) is returned only by the upsert response; reads always show `token: null` and store only the SHA-256 hash.
- **Comments:** authoring requires effective `comment:write`; editing and deleting require the author, the workspace owner, or effective `comment:moderate`. Anchors are only valid on notebook comments, must reference a live entry of that notebook, and need `0 <= from < to`. Replies have no anchor and flatten to the root. Resolve/reopen require effective `comment:moderate`, apply only to root comments, and deleting a root soft-deletes its replies in the same transaction.
- **Reviews:** creation requires effective `review:submit`, an active workspace reviewer other than the requester, and no other active review by that reviewer on the artifact. Statuses are `open -> in_review -> approved | changes_requested`, and both terminal states can reopen to `in_review`. Approving from `open` is rejected. Transitions require workspace `review:submit` and the actor must be the reviewer, requester, or workspace owner. Delete requires workspace `artifact:delete` and the requester or workspace owner.
- **Visibility:** review list, read, and preview are allowed for effective artifact readers and for the reviewer, requester, or workspace owner.

### 22.5 Concurrency and audit

- `ETag` is the record `version`. `PATCH`/`DELETE` on shares, comments, and reviews require `If-Match`; a missing header is `428`, a stale version is `409`. Review transitions and comment resolve/reopen are state-validated actions and do not require `If-Match`.
- Every successful collaboration write emits exactly one audit event (`share.*`, `share_invitation.*`, `share_link.*`, `comment.*`, `review.*`) with the artifact `project_id` when one exists. Derived owner-share rows are the only exception and intentionally emit none.
- Duplicate or invalid transitions return `409 CONFLICT`; DTO validation and lifecycle input errors return `422 VALIDATION_ERROR`.

### 22.6 Schema and modules

| Path | Responsibility |
| --- | --- |
| `backend/app/permissions/__init__.py` | Permission catalogue, workspace/share matrices, intersection, review transitions. |
| `backend/app/permissions/artifacts.py` | Artifact and comment-target resolution, member snapshots, effective checks, owner-share materialization. |
| `backend/app/schemas/collaboration.py` | camelCase request/response DTOs. |
| `backend/app/api/collaboration.py` | Five routers, authorization, lifecycles, `ETag`, audit emission. |
| `backend/app/api/resources.py` | Materializes owner shares on project/notebook/experiment/decision create. |
| `backend/app/api/router.py` | Registers the collaboration router. |
| `backend/alembic/versions/9b1e4c7d2a63_backfill_owner_shares.py` | Backfills owner shares for existing artifacts. |

Revision `9b1e4c7d2a63` is data-only: it inserts an owner share for each existing project, notebook, experiment, and decision that has an owner and no existing share row for that person. It never overwrites an explicit grant, and its downgrade is a documented no-op so explicit owner grants are never deleted. The schema head is now `9b1e4c7d2a63`.

### 22.7 Boundaries preserved

WP-7 does not add data jobs (WP-8), integrations (WP-9), or ETL/shadow/cutover (WP-10). It does not expose a public share-link redemption endpoint; links are stored demo artifacts only. Schema v8, `researchos.demo.db.v1`, IDs, relationships, the local adapter, and user data are unchanged.

## 23. Phase 8.1 WP-5 sync and workspace context (December 2026)

The cutover is deliberately partial. WP-5 makes that explicit and adds an
opt-in path for a second client to converge on the same server state.

### 23.1 Collection coverage

`src/services/cutover/coverage.ts` is the single source of truth for what the
cutover covers. It classifies every `ResearchDatabase` key exactly once:

- **writable (20):** pushed through the atomic batch transport and exposed on the
  sync feed;
- **read-only (1):** `trash`, derived by the server from soft deletes;
- **local-only (23 + derived + documents):** collaboration, versions, citations,
  integrations, data jobs, `analytics`, and the singleton documents.

`coverageSummary()` feeds `cutoverStatus()`, which always reports
`authority: "partial"`. A test asserts that adding a database key without a
classification fails.

### 23.2 Server change feed

`backend/app/api/sync.py` reads the append-only `audit_events` ledger. New events
carry a PostgreSQL transaction ID. Repeatable-read requests materialize the
current row state and page only below the snapshot's transaction frontier,
which prevents an earlier transaction that commits late from falling behind
the cursor. The same frontier defines the snapshot checkpoint. Each cursor is
bound to its workspace.

### 23.3 Client sync engine

The cutover transport initializes with a snapshot or pulls from an existing
checkpoint before serving application reads. An invalid checkpoint triggers a
snapshot. It applies each page to a copy of the mirror, persists the mirror and
updates the ID map before advancing the checkpoint. The client translates
foreign references, hydrates notebook entries, and keeps unmapped local drafts
during resync. Subsequent reads use the mirror until the next reload.

### 23.4 Workspace-scoped context

The default runtime context binds the API client, mirror, ID map, journal, and
checkpoint to the API URL and workspace ID. Workspace selection is configured
per deployment. A full page navigation starts a fresh application query cache.
The registry remains available for callers that manage their own contexts.

### 23.5 Compatibility

Migration `e6f2c8a4d901` adds an index and a nullable transaction-ID column.
Historical audit events keep their original values. The initial snapshot
provides their current state. Legacy browser storage remains available in
local mode or for manual reconciliation. Cutover authority remains partial.

## 24. Phase 8.1 WP-6 operational hardening (December 2026)

WP-6 closes the backend operational findings E-1 and E-3 through E-10; E-2 was
already delivered by WP-4 CORS.

### 24.1 Request pipeline

The ASGI stack starts with security headers and request correlation, followed
by TrustedHost, CORS, the request deadline, rate limiting, authentication, and
the request body size gate. Preflights run before authentication. Allowed
origins receive CORS headers on body, rate, and deadline rejections.

- The packaged API uses one worker and a fixed-window rate limiter keyed by
  client address. The store tracks up to 4,096 addresses per window.
  Multi-replica deployments require shared enforcement.
- The body gate rejects oversized requests before endpoint parsing. The
  deadline can send a 504 before an active handler completes. The handler
  keeps ownership of its database session until it exits.
- `TrustedHostMiddleware` is enabled whenever `RESEARCHOS_TRUSTED_HOSTS` is
  non-empty.
- `app/core/startup.py` refuses a production process with the development
  backup key, no trusted hosts, or no retention owner.

### 24.2 Database pool

`build_engine` now applies `database_pool_size`, `database_pool_overflow`,
`database_pool_recycle_seconds`, and the existing timeout, while keeping
pre-ping. An integration test holds the only connection, proves the next
checkout times out, releases it, and proves recovery.

### 24.3 Duplicate-safe consumers

The dispatcher claims one row per transaction. An interrupted worker releases
its uncommitted row lock, so another worker can retry the message. The
retention engine checks eligibility and counts deletions in one statement,
audits actual deletions transactionally, and logs failed categories for review.

Outbox delivery stays at-least-once. `app/jobs/consumers.py` introduces
`consumer_receipts` keyed by `(workspace_id, consumer, dedupe_key)`.
`process_once` inserts the receipt in the same savepoint as the handler side
effect, so a replay after a worker crash performs no work. A failing handler
rolls back the receipt, leaving the retry clean. Retention purges receipts after
30 days. The table is created by migration `d4e6a9c1f205` with forced RLS.

### 24.4 Append-only ledger deletion model

The audit trigger still rejects every `UPDATE` and `DELETE`. E-10 is fixed by
removing the ledger's user foreign keys (actor identity lives in plain UUID
columns plus `person_snapshot`) and changing its workspace foreign key to
`RESTRICT`. Deleting a user no longer triggers `SET NULL` updates, and deleting
a workspace with history fails explicitly instead of forcing a trigger disable.
Workspaces remain soft-deleted; a privileged archival purge is later work.

### 24.5 Boundaries preserved

WP-6 adds one forward migration and does not reset the local database, delete
user data, change `researchos.demo.db.v1`, downgrade schema v8, rewrite an
existing migration, drop quarantined edges/citations, auto-merge, add production
auth/object storage, or perform an irreversible cutover. WP-7 and later work are
not started.
