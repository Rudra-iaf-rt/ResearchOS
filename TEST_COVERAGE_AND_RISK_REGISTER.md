# ResearchOS - Test Coverage and Risk Register

Audit: **Phase 7.0 - evidence-based audit after Phases 1-6**
Date: **December 3, 2026**
Scope: repository at `C:\Users\G Rudra\OneDrive\Desktop\ResearchOS`, database schema v7, 171 tests in 19 files.

This document is the canonical register for every finding referenced by the other Phase 7 audit documents. It does not change product code, data, migrations, or tests.

---

## 1. How to read this register

### Severity

| Severity | Meaning in this audit |
| --- | --- |
| **P0** | Active data loss, secret exposure, or a security breach reachable in the current shipped demo without special conditions. |
| **P1** | A correctness, integrity, isolation, or accessibility defect that must be fixed before a backend implementation can safely begin, or that materially misleads users about safety/persistence. |
| **P2** | A real defect or contract gap with a workaround, limited blast radius, or dependency on a future provider/backend. Fix before production. |
| **P3** | Low-impact polish, documentation, performance, or hygiene issue. Fix opportunistically. |

### Confidence

| Confidence | Meaning |
| --- | --- |
| **Verified** | Reproduced by reading the exact implementation or executing a command/test. |
| **Probable** | Strong code evidence, but the full runtime path was not exercised (for example viewport or screen-reader behaviour). |
| **Unknown** | Cannot be established in this environment; recorded as an assumption or an audit limitation. |

### Counts

| Severity | Count |
| --- | ---: |
| P0 | **0** |
| P1 | **14** |
| P2 | **41** |
| P3 | **10** |
| **Total** | **65** |

No P0 finding was confirmed. The P1 findings are concentrated in four areas: tenant isolation and permission enforcement, backup/restore completeness, persistence failure handling, and the absence of safety tests for those paths.

---

## 2. Test inventory and coverage map

### 2.1 Executed quality gates

| Gate | Command | Result |
| --- | --- | --- |
| Tests | `npm test` | **171 passed / 171**, 19 files |
| Lint | `npm run lint` | Pass, no output |
| Build and typecheck | `npm run build` (`tsc -b && vite build`) | Pass |
| Build warnings | same | Circular chunk `charts -> vendor -> charts`; chunks over 500 kB (`vendor` 718.77 kB, `charts` 391.84 kB, `editor` 354.48 kB) |
| Typecheck script | `npm run typecheck` (`tsc -b --noEmit`) | Not a reliable standalone gate; `npm run build` performs the real check |
| E2E | none configured | Not run |
| Accessibility automation | none configured | Not run |
| Coverage thresholds | none configured | Not measured |

### 2.2 Test files (19)

| File | Tests | What it actually covers |
| --- | ---: | --- |
| `src/features/graph/graph.test.tsx` | 28 | Graph validation/layout (including 200 nodes), focus URL state, filters, node detail, outline reorder, task tree, file tree, graph API payloads, citation filters |
| `src/features/collaboration.test.ts` | 22 | Sharing, reviews, comments, integrations, import validation/duplicates/overwrite, trash restore/permanent delete, members |
| `src/features/phase6.test.ts` | 22 | Adapters, parsers, duplicate precedence, import provenance, export formats, backup manifest/checksum, restore rollback/merge/clean, API keys, webhooks, provider connections, palette |
| `src/features/templates/templates.test.ts` | 12 | Template kinds/seed, CRUD, system protection, validation, derivations, grouping, prefill |
| `src/features/insights/insights.test.ts` | 10 | Filters/windows, metrics/trends, mode balance, zero data, stalled projects, current-state milestones |
| `src/features/research-log/research-log.test.ts` | 10 | CRUD, actor/workspace stamping, artifact resolution, activity, persistence, filters, summaries |
| `src/components/navigation/shortcuts.test.ts` | 9 | Shortcut groups, editable-target detection, help key, routes, duplicate command IDs, permission filtering |
| `src/features/reasoning.test.ts` | 7 | Experiments/runs, frozen parameters, hypothesis evidence counts, decisions, snapshot immutability/export, history restore, diff |
| `src/features/feed/feed.test.ts` | 6 | Merge/dedupe, sort, filters, grouping, momentum |
| `src/lib/format.test.ts` | 5 | Date/number/byte/duration formatting |
| `src/features/getting-started/getting-started.test.ts` | 5 | Zero/partial/complete states, dismissal, seeded counts |
| `src/features/demo-api.test.ts` | 4 | Local demo API flows and basic persistence |
| `src/services/identity/identity.test.ts` | 4 | Development principal/workspace, actor stamping, role permissions, assert/can |
| `src/features/auth/pages/login-page.test.tsx` | 3 | Login screen, validation, demo entry |
| `src/features/notifications/notifications.test.ts` | 3 | Sort, review seeds, unread counts, mark one/all |
| `src/services/mock/storage.test.ts` | 8 | v7 seed shape, migration chain preservation, reset |
| `src/lib/momentum.test.ts` | 8 | Day grid, bucketing, streak, calendar weeks, intensity |
| `src/app/router.test.tsx` | 1+ | Route rendering/guards |
| `src/features/library/lib.test.ts` | 4 | Library helpers |

> The per-file counts above come from the source test declarations and the executed suite. The total is authoritative: **171 tests in 19 files**.

### 2.3 Feature APIs with no test file of their own

`activity`, `artifacts`, `auth` (API only), `comments` (covered indirectly), `dashboard`, `decisions` (indirect), `evidence` (indirect), `experiments` (indirect), `files` (indirect), `history` (indirect), `hypotheses` (indirect), `import` (covered), `insights` (covered), `integrations` (covered), `library` (partial), `members` (covered), `milestones`, `notebooks`, `notifications` (covered), `projects` (partial), `reviews` (covered), `runs` (indirect), `search`, `settings/data` (covered), `sharing` (covered), `snapshots` (indirect), `tasks`, `trash` (covered), `workspace`.

Most core CRUD operations are exercised only indirectly through seeded data or page-independent helpers. There is no dedicated suite for `tasks`, `milestones`, `search`, `dashboard`, `projects` CRUD, `notebooks` CRUD, or `files` CRUD.

### 2.4 Critical paths with no assertions

1. Denying a write/delete to a `viewer` or `commenter` on core CRUD (projects, tasks, notebooks, experiments, decisions, files, library).
2. Reading or mutating a record that belongs to a second workspace.
3. Restoring a backup whose records carry a different `workspaceId`.
4. Restoring malformed-but-checksum-valid records (missing fields, wrong types, null entries).
5. A `localStorage` quota failure during any mutation or restore.
6. Cross-collection reference remapping after merge restore (`decision.artifacts`, `snapshot.manifest`, `review.artifactId`, comment anchors).
7. CSV formula injection on export.
8. Corrupt JSON or a future `version` value in `localStorage`.
9. Keyboard-only operation of the command palette, sidebar, and graph canvas.
10. 390 / 768 / 1280 px rendering.

---

## 3. Risk register

### Area A - Phase 1-6 limitations

| ID | Finding | Sev | Confidence | Evidence | Consequence | Remediation | Target |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A-01 | The product is a single-browser localStorage application. Every `readDb` loads and every `mutateDb` re-reads, mutates, and rewrites the whole database. There is no tab lock, revision check, or server merge. | P2 | Verified | `src/services/mock/client.ts:31-44`, `src/services/mock/storage.ts:153-187` | Two tabs can overwrite each other's changes; no cross-device collaboration; whole-DB cost per request. | Backend with row-level writes and optimistic concurrency (see `BACKEND_API_CONTRACT_PROPOSAL.md`); short term, add a `BroadcastChannel`/storage-event notice and a dirty-version warning. | Phase 8/9 |
| A-02 | Demo authentication accepts any syntactically valid email and any password of 6+ characters; the session is a client-side Zustand record with no token. | P2 | Verified | `src/features/auth/api.ts:18-41`, `src/store/auth-store.ts:12-33`, `src/features/auth/pages/login-page.tsx:42-55` | The login screen is a demo gate, not authentication. Anyone with browser access can sign in and read all local data. | Keep the demo banner; replace with Clerk/identity provider in Phase 9; never deploy publicly before that. | Phase 9 |
| A-03 | Zotero, ORCID, GitHub, Google Drive, API keys, and webhooks are deterministic simulations. | P2 | Verified | `src/features/integrations/registry.ts`, `src/features/integrations/adapters/*`, `src/features/integrations/api.ts` | Users could mistake a simulated connection or delivery for a real one. The UI already labels them, but exports and activity records must keep that label. | Preserve `simulated` flags; add a single demo-status component and enforce the label in every surface. | Phase 8 |
| A-04 | Files are metadata records only; there is no binary content, hash, MIME type, or object storage. | P3 | Verified | `src/features/files/api.ts:21-60`, `ResearchFile` in `src/types/index.ts` | Backup/restore and migration cannot recover file bytes. Snapshots are manifests, not archives. | Add object storage and content hashes when the backend exists; keep the metadata contract stable. | Phase 9 |
| A-05 | Activity is capped at 120 events and notifications at 80; trash has a 30-day `expiresAt` but no scheduled purge. | P3 | Verified | `src/services/mock/client.ts:76-77,117-118`; `src/features/trash/api.ts:33-45` | Audit history is silently truncated; expired trash can accumulate. | Server-side retention jobs; document the caps in the UI. | Phase 9 |
| A-06 | Every read parses and materialises the entire database; dashboard, graph, and search recompute from all collections on each call. | P2 | Verified | `src/services/mock/client.ts:31-34`; `src/features/dashboard/api.ts:7-42`; `src/features/search/api.ts:14-84` | Cost grows linearly with workspace size; large workspaces will freeze or hit quota. | Add pagination, indexes, and server queries; measure with a large fixture. | Phase 8/9 |
| A-07 | Production build emits a circular chunk warning and three chunks over 500 kB. | P3 | Verified | `npm run build` output | Slower first load on constrained networks. | Split chart/editor vendors; remove the `charts -> vendor -> charts` cycle. | Phase 8 |

### Area B - Data integrity, provenance, and portability

| ID | Finding | Sev | Confidence | Evidence | Consequence | Remediation | Target |
| --- | --- | --- | --- | --- | --- | --- | --- |
| B-01 | Deleting a project only removes the project, its tasks, milestones, and project versions, and unlinks notebooks/papers/files. Experiments, runs, hypotheses, evidence, decisions, snapshots, and project/experiment reviews keep a dangling `projectId`; the trash snapshot does not capture them, so restore cannot restore them either. | P1 | Verified | `src/features/projects/api.ts:133-137`; `src/features/trash/api.ts:165-209`; `src/features/trash/api.ts:51-78` | The workspace can contain orphan reasoning records; a project restore silently omits its scientific history; permanent delete leaves unreachable records. | Define project-deletion policy (cascade soft-delete or block). Capture/replay all child collections in `TrashItem`. Add a referential-integrity test. | Phase 8 |
| B-02 | Workspace export/backup includes only 16 collections: `projects, tasks, milestones, notebooks, papers, files, experiments, experimentRuns, hypotheses, evidence, decisions, snapshots, comments, reviews, activity, researchLog`. It omits graph nodes/edges, citations, versions, folders, templates, shares, share links/invitations, members/member invitations, integrations, API keys, webhooks, import jobs, trash, notifications, preferences, user, workspace, sync jobs, external records, export jobs, backup manifests, and webhook deliveries. | P1 | Verified | `src/features/settings/data-api.ts:28-45,108-114` | A "workspace backup" is not a complete backup. Restoring it loses collaboration, graph, version, template, and configuration data. | Define backup completeness explicitly; either include every collection (with secret redaction) or rename the feature "partial data export". Add a manifest-completeness test. | Phase 8 |
| B-03 | Clean restore replaces records verbatim. It does not validate record shape, remap `workspaceId`, regenerate IDs, or check foreign keys. A checksum-valid backup from another workspace can inject records that later fail `assertWorkspace` or leak into lists that do not filter. | P1 | Verified | `src/features/settings/data-api.ts:515-579,617-671` | Cross-tenant data contamination once workspaces exist; malformed records crash pages; silent integrity loss. | Validate every record against a versioned schema; scope/remap to the target workspace; reject foreign records; run restore in a transaction. | Phase 8 |
| B-04 | Merge restore remaps only top-level scalar keys (`projectId`, `milestoneId`, `parentTaskId`, `notebookId`, `experimentId`, `hypothesisId`, `decisionId`, `paperId`, `fileId`, `snapshotId`, `taskId`) and `artifactId`/`artifactType`. It does not remap nested references such as `decision.artifacts[]`, `snapshot.manifest[]`, `experiment.artifactRefs[]`, `review.artifactId` for all types, or comment anchors. | P2 | Verified | `src/features/settings/data-api.ts:581-615,638-670` | Restored copies can point at the original record IDs or at records that were not restored, producing misleading links and broken detail pages. | Walk every known reference field, including nested arrays, using a typed reference map. Add round-trip tests. | Phase 8 |
| B-05 | `saveDatabase` catches every exception (including quota exhaustion) and returns normally; `mutateDb` then returns the updater result as if persistence succeeded. | P1 | Verified | `src/services/mock/storage.ts:179-187`; `src/services/mock/client.ts:36-44` | The UI, activity log, and restore report success while nothing was written. On reload the change is gone. This is silent data loss. | Make persistence failure fatal or surface a typed `PersistenceError`; add a quota test. | Phase 8 |
| B-06 | `loadDatabase` reseeds and overwrites storage when JSON is corrupt, when `version` is missing, or when `version` is greater than the current build. A corrupt JSON parse in the `catch` returns a seed in memory; the next mutation persists that seed over the user's data. | P2 | Verified | `src/services/mock/storage.ts:153-177` | Users can lose a workspace because of a transient parse error or because they opened an older build after a newer one. | Preserve the raw value under a quarantine key, show a recovery screen, never overwrite automatically, and support forward-version refusal with export. | Phase 8 |
| B-07 | Clean restore replaces only collections present in the payload. Older/partial backups therefore leave a mixed-generation workspace: restored projects with new tasks, or restored comments with old reviews. | P2 | Verified | `src/features/settings/data-api.ts:626-637`; warning at `562-565` | Silent inconsistency; users believe they restored a snapshot. | Require an explicit collection selection and show a diff; or treat clean restore as full replacement plus seed defaults. | Phase 8 |
| B-08 | Import overwrite mutates an existing paper in place, including DOI, tags, project, and provenance, without recording a version or preserving the previous record. | P2 | Verified | `src/features/import/api.ts:267-308`; no `recordArtifactVersion` call | An accidental overwrite cannot be undone from history. `originalValues` inside provenance is the only trace. | Record a paper version before overwrite; add an undo path; require a per-row confirmation. | Phase 8 |
| B-09 | `createImportJob` stores client-supplied `records`, `mapping`, `source`, and `status`. `executeImport` trusts each record's `status` and `mapped` values and does not re-run `validateMappedRecords` at execution time. | P2 | Verified | `src/features/import/api.ts:181-198,215-325`; validation lives in `validateImport` | A crafted job can mark invalid rows `valid`, inject fields, or bypass the duplicate check. In a server design this becomes an injection path. | Revalidate on the server at execution; derive status server-side; never accept client status/mapped output. | Phase 8 |
| B-10 | `previewRestore` casts `payload.papers` to `Paper[]` and dereferences `paper.doi`/`paper.title` without validating entries. `null`, a string, or a number in the array throws a TypeError instead of a clear validation error. | P2 | Verified | `src/features/settings/data-api.ts:537-546` | A corrupt or hostile backup crashes preview; error surface is a raw exception. | Validate shape before preview; return structured `RestoreValidationError` with row/field detail. | Phase 8 |
| B-11 | Core records have no `createdBy`, `updatedBy`, `deletedAt`, or `provenance` fields. `Project`, `Task`, `Milestone`, `Notebook`, `Paper`, `ResearchFile`, `Folder`, `GraphNode`, and `GraphEdge` rely on implicit ownership or nested `owner`/`author` people. | P2 | Verified | `src/types/index.ts` model definitions; only import provenance on `Paper` | Audit, attribution, and migration cannot answer who changed what. Activity events are a partial substitute but are capped. | Add audit columns and a mutation log at the service boundary; backfill `createdBy` from seed/activity where possible. | Phase 8 |
| B-12 | There is no referential-integrity check on load, restore, delete, or import. Dangling IDs are accepted and only surface as missing labels. | P2 | Verified | `src/services/mock/storage.ts:153-177`; `src/features/settings/data-api.ts:617-671` | Broken graphs, comments, reviews, and snapshots are possible without an error. | Add integrity validation (nullable references allowed only where modelled) and a repair report. | Phase 8 |
| B-13 | Import cancellation is a module-level `Set` in memory. A reload loses it, and another tab cannot cancel the job. | P3 | Verified | `src/features/import/api.ts:221,247,328,361,365-378` | Cancellation may be ignored after a refresh; UI can disagree across tabs. | Persist cancellation state on the job; make the worker/server own cancellation. | Phase 8 |

### Area C - Workspace isolation and permissions

| ID | Finding | Sev | Confidence | Evidence | Consequence | Remediation | Target |
| --- | --- | --- | --- | --- | --- | --- | --- |
| C-01 | Only 11 feature modules contain permission checks (`collaboration`, `comments`, `import`, `integrations`, `members`, `research-log`, `reviews`, `settings`, `sharing`, `templates`, `trash`). At least 15 modules do not: `projects`, `tasks`, `milestones`, `notebooks`, `experiments`, `runs`, `hypotheses`, `evidence`, `decisions`, `snapshots`, `history`, `library`, `files`, `graph`, `activity`, `notifications`, `artifacts`, `search`, `dashboard`, `feed`, `workspace`, `insights`. Core remove paths call `softDeleteArtifact` without `artifact:delete`. | P1 | Verified | Permission-check inventory; e.g. `src/features/projects/api.ts:133-137`, `src/features/library/api.ts`, `src/features/files/api.ts`, `src/features/tasks/api.ts`, `src/features/decisions/api.ts`, `src/features/snapshots/api.ts:197-210`, `src/features/history/api.ts` | A viewer/commenter identity (once Phase 9 supplies one) could edit or delete most of the workspace. Hiding buttons is the only current control. | Put authorization in the service/API layer for every mutation, not only in UI. Add a permission matrix test. | Phase 8 |
| C-02 | The database holds one `db.workspace` and one `db.user`. `Project`, `Task`, `Milestone`, `Notebook`, `Paper`, `ResearchFile`, `Folder`, `GraphNode`, `GraphEdge`, `CitationLink`, `Notification`, and analytics records have no `workspaceId`. List APIs return every record. `assertWorkspace` only checks records that happen to carry the field. | P1 | Verified | `src/types/index.ts`; `src/features/projects/api.ts:28`; `src/features/library/api.ts:19`; `src/features/collaboration/access.ts:76-83` | There is no enforceable tenant boundary. A second workspace would see and mutate the first workspace's core data. | Add `workspaceId` to every tenant-owned table/model and scope every query; enforce RLS in PostgreSQL. | Phase 8/9 |
| C-03 | Comment create, reply, resolve, and reopen call `assertPermissionFor(identity, "artifact:read")`. A `viewer` has exactly `artifact:read`. | P1 | Verified | `src/features/comments/api.ts:102-104,153-155,212-214,232-234`; `src/services/identity/types.ts:88-89` | A read-only viewer can create comments, reply, resolve, and reopen threads. "Viewer" is not read-only. | Use a dedicated `comment:write`/`comment:moderate` permission; require `artifact:write` for create/reply and owner/moderator for resolve. | Phase 8 |
| C-04 | Artifact-level `ShareRole` (`owner/editor/commenter/viewer`) is persisted and displayed but never consulted when reading or mutating the artifact. Access is decided only by the single workspace role. | P2 | Verified | `src/features/sharing/api.ts:101-170`; `src/features/collaboration/access.ts` | Per-artifact sharing is decorative; a share viewer still has whatever the workspace role allows. | Resolve effective permission as workspace role intersected with share role; add deny tests. | Phase 8 |
| C-05 | `sharingApi.listShares` is a read-looking method that calls `mutateDb` and inserts an owner share if missing. | P2 | Verified | `src/features/sharing/api.ts:145-170`, `101-130` | A GET-like call writes data, can race/duplicate under concurrent tabs, and pollutes activity-free state. | Materialize owner shares at artifact creation or migration; make list read-only. | Phase 8 |
| C-06 | `templatesApi.list` and `get` return every template and do not filter by `workspaceId`; only create/update/remove require `artifact:write`. | P2 | Verified | `src/features/templates/api.ts:41-54` | Templates are global across workspaces despite carrying `workspaceId`. | Filter list/get by current workspace; make system templates explicit global records. | Phase 8 |
| C-07 | Restore is gated by `data:export`, the same permission used to export, rather than a destructive/admin permission such as `workspace:manage` or `data:restore`. | P2 | Verified | `src/features/settings/data-api.ts:621-622`; `src/services/identity/types.ts:57-90` | In a future role model, an editor with export rights could replace workspace data. | Add `data:restore` (owner/admin only) and require explicit confirmation. | Phase 8 |
| C-08 | Review transitions call `assertReviewerOrOwner` but do not assert `review:submit`. Create does assert it. Semantic intent is defensible (reviewer acts), but the permission contract is inconsistent and easy to misread. | P2 | Verified | `src/features/reviews/api.ts:107` vs `178-181`; `src/services/identity/types.ts` | If a viewer is ever assigned as reviewer, they can approve/request changes. | Define transition permissions explicitly (reviewer must hold `review:submit`; owner override) and test. | Phase 8 |

### Area D - Accessibility and responsive

| ID | Finding | Sev | Confidence | Evidence | Consequence | Remediation | Target |
| --- | --- | --- | --- | --- | --- | --- | --- |
| D-01 | There is no skip link and no `<main>` landmark with a target id. The shell always renders sidebar and header before page content. | P1 | Verified | `src/components/layout/app-shell.tsx:100-150`; grep for `Skip to`/`id="main"` returned no matches | Keyboard and screen-reader users must traverse the full navigation on every route. Fails WCAG 2.4.1 (Level A) and weakens 1.3.1/2.4.6. | Add a visible-on-focus "Skip to content" link and `<main id="main" tabIndex={-1}>`. | Phase 8 |
| D-02 | Sidebar section labels use `text-white/30` on the navy sidebar. Measured contrast is **2.25:1**. Light-theme `--muted-foreground` on `--background` measures **4.49:1** (just below 4.5). Placeholder `muted-foreground/70` on white measures **2.71:1**. | P2 | Verified | `src/components/layout/sidebar.tsx:328,346,367,388`; `src/styles/index.css:24`; `src/components/shared/search-input.tsx:31` | Section labels and some secondary text fail WCAG AA for normal text. Placeholders are exempt from 1.4.3 but still low for readability. | Raise sidebar label opacity to at least `text-white/60` (measured 6.4+); darken light muted foreground; use a stronger placeholder token. | Phase 8 |
| D-03 | `PersonAvatar` renders initials with no `aria-label`, `title`, or visually hidden name; `AvatarGroup` does not describe the people or overflow. | P2 | Verified | `src/components/shared/avatar-group.tsx:5-22,24-54` | Screen readers announce only initials ("MC") with no identity. | Add `role="img"` + `aria-label={person.name}` on each avatar and an accessible group label including overflow. | Phase 8 |
| D-04 | The command palette input has `aria-label` but the result list has no combobox/listbox/option semantics and no `aria-activedescendant`; arrow-key selection is not announced. | P2 | Verified | `src/components/navigation/command-palette.tsx:272-340` | Screen-reader users cannot tell which command is selected or how many results exist. | Implement the ARIA combobox pattern (`role="combobox"`, `aria-expanded`, `aria-controls`, `role="listbox"`, `role="option"`, `aria-selected`, `aria-activedescendant`). | Phase 8 |
| D-05 | The dashboard activity `AreaChart` and research-log `BarChart` have no `role="img"` or text alternative. Insights charts do have labelled `role="img"` wrappers. | P2 | Verified | `src/features/dashboard/pages/dashboard-page.tsx:575-630`; `src/features/research-log/pages/research-log-page.tsx:198-235`; positive examples in `src/features/insights/components/insights-charts.tsx:71-72,206-207,278-279,377-378` | Non-visual users lose the trend/focus data. Inconsistent with the accessible insights charts. | Wrap each chart with `role="img"` and a summary `aria-label`; keep the data table or text summary. | Phase 8 |
| D-06 | `preferences.reduceMotion` is stored in the database and settings, but no global class or media query applies it. Only one component uses `motion-reduce:transition-none`. | P2 | Verified | `src/types/index.ts:396`; `src/services/mock/seed.ts:2481`; `src/features/getting-started/components/getting-started-card.tsx:51` | Users who request reduced motion still get framer-motion transitions and chart animations. | Honour the preference globally (`document.documentElement` class + CSS) and respect `prefers-reduced-motion`. | Phase 8 |
| D-07 | Graph nodes are `role="button"` with Enter/Space and labels, but the canvas/edges are not keyboard navigable, pan/zoom are pointer-only (buttons exist for zoom), and focus order across a dense graph is not managed. | P2 | Verified | `src/features/graph/components/graph-node-card.tsx:55-83`; `src/features/graph/components/graph-canvas.tsx:230-310` | Keyboard users cannot explore the graph structure or reach off-screen nodes reliably. | Add roving tabindex/list view, keyboard pan/zoom, edge descriptions, and a table alternative for the graph. | Phase 8 |
| D-08 | Responsive behaviour is implemented with `overflow-x-auto` + `min-w-[760px]` tables, fixed-width controls (`w-[92px]`, `w-[160px]`, `w-[232px]` node cards), and responsive grids. Only 656 px was checked. 390/768/1280 px were not exercised. | P2 | Probable | `src/features/experiments/pages/experiments-page.tsx:270-271`; `src/features/graph/components/citation-graph-tab.tsx:170-278`; `src/features/graph/components/graph-node-card.tsx:84` | Possible horizontal scrolling and cramped controls at 390 px; no evidence of breakage at 768/1280. | Add Playwright viewport tests; confirm no page-level overflow at 390/768/1280; provide card/list fallbacks for wide tables. | Phase 8 |

### Area E - Service and API contract readiness

| ID | Finding | Sev | Confidence | Evidence | Consequence | Remediation | Target |
| --- | --- | --- | --- | --- | --- | --- | --- |
| E-01 | Feature APIs call `readDb`/`mutateDb` directly and return UI-shaped objects. There is no transport interface, version prefix, request builder, or server contract. | P1 | Verified | `src/services/mock/client.ts:31-44`; every `src/features/*/api.ts` | Swapping to HTTP requires rewriting every feature module. There is no contract to test against. | Introduce a `ResearchClient` interface and `/api/v1` HTTP implementation behind it; keep feature APIs as adapters. | Phase 8 |
| E-02 | There is no runtime request/response validation at service boundaries; TypeScript types are erased. Errors are `throw new Error("message")` with no code, status, field, or request id. | P1 | Verified | `src/services/mock/client.ts`; error sites across `src/features/**/api.ts` | Invalid payloads reach storage; clients cannot distinguish validation, auth, conflict, and server errors. | Adopt Zod (already a dependency) or equivalent at the boundary; define RFC 7807-style errors with stable codes. | Phase 8 |
| E-03 | List methods return whole arrays; there is no pagination, filter, sort, or sparse-field contract. Search slices to 4 per group. | P2 | Verified | `src/features/projects/api.ts:28`; `src/features/library/api.ts:19`; `src/features/search/api.ts:30-84` | The backend cannot paginate without breaking callers; large lists will be slow. | Add cursor pagination and explicit filter/sort params in `/api/v1`; keep default page sizes. | Phase 8 |
| E-04 | Query keys are global (`["projects"]`, `["papers"]`, `["graph"]`) with no workspace, filter, or page dimension. | P2 | Verified | `src/lib/query-keys.ts:1-69` | Cache collisions across workspaces and stale data after filter/page changes. | Key by workspace and normalised query params; use `placeholderData` for paging. | Phase 8 |
| E-05 | Error handling is string-based and inconsistent; some APIs return `{ id }`, others the entity, others summaries. | P2 | Verified | `src/features/**/api.ts` | Generated clients and UI cannot rely on a stable error/response shape. | Define response envelopes and error codes; document per endpoint in `BACKEND_API_CONTRACT_PROPOSAL.md`. | Phase 8 |
| E-06 | Mutations have no idempotency key, ETag/If-Match, row version, or conflict response. | P2 | Verified | all `mutateDb` calls; no version field on core models | Retries can duplicate records; concurrent edits silently overwrite. | Add `version` columns, `If-Match`, `Idempotency-Key` for POSTs, and 409 conflicts. | Phase 8 |
| E-07 | Actor/workspace stamping is inconsistent: Activity and research log carry `workspaceId`; comments/reviews/shares do; core project/task/notebook/paper/file records do not. Some records use `createdBy`, others only nested `owner`. | P2 | Verified | `src/services/mock/client.ts:81-119`; `src/types/index.ts` | Attribution and tenant scoping are partial; migration must infer missing values. | Standardise audit columns on every table and stamp them at one boundary. | Phase 8 |
| E-08 | Import is an async loop with an `onProgress` callback and an in-memory cancel set; there is no job resource, status endpoint, or resumable cursor. | P2 | Verified | `src/features/import/api.ts:215-378` | A server implementation cannot resume or report progress reliably; multi-device jobs diverge. | Model imports as durable jobs with status, progress, cursor, and cancellation endpoints. | Phase 8 |
| E-09 | Dates are ISO strings or date-only strings, generated with client-local `new Date()`; there is no timezone or locale contract. | P2 | Verified | `src/features/**/api.ts`; `src/lib/format.ts` | Backend/UI disagreements around day boundaries, due dates, and activity timestamps. | Store UTC timestamps, date-only fields as `DATE`, and send timezone/locale where display depends on it. | Phase 8 |
| E-10 | Demo markers (`simulated: true`, `demo_not_a_real_key_`, "not configured") are embedded in records and UI copy. | P3 | Verified | `src/features/settings/data-api.ts:411`; `src/features/integrations/api.ts`; `src/features/auth/api.ts` | Risk of demo flags leaking into a production contract or export. | Keep flags out of shared DTOs; strip them in production builds or make them explicit environment metadata. | Phase 9 |

### Area F - localStorage to backend migration readiness

| ID | Finding | Sev | Confidence | Evidence | Consequence | Remediation | Target |
| --- | --- | --- | --- | --- | --- | --- | --- |
| F-01 | There is no ETL mapping, normalisation plan, or target schema. The 30+ collections are stored as denormalised arrays, with embedded people, configs, manifests, and HTML. | P1 | Verified | `src/types/index.ts`; `src/services/mock/storage.ts`; `DATA_MIGRATION_STRATEGY.md` is the first mapping | Migration would be ad hoc and lossy; relationships and tenancy are undefined. | Adopt the mapping and phased cutover in `DATA_MIGRATION_STRATEGY.md`; build a dry-run exporter. | Phase 8 |
| F-02 | Tenancy and audit fields required by a multi-user backend are missing on core entities (see C-02, B-11). | P1 | Verified | `src/types/index.ts`; `src/services/identity/types.ts` | Cannot enforce RLS or attribute changes after migration without inference. | Add `workspaceId`, `createdBy`, `updatedBy`, `createdAt`, `updatedAt`, `deletedAt`, `version` to every tenant table. | Phase 8 |
| F-03 | Nested structures need explicit schemas: notebook `entries[].content` is TipTap HTML; experiment `parameters[]`, decision `alternatives[]`, snapshot `manifest[]`, integration `config`, webhook `events[]`, and comment `anchor` are embedded JSON. | P2 | Verified | `src/types/index.ts`; `src/features/notebooks/api.ts`; `src/features/snapshots/api.ts`; `src/features/integrations/api.ts` | Blind JSONB migration preserves bytes but blocks querying, validation, and safe rendering. | Define JSONB schemas with version fields; keep HTML sanitised at render; index searchable fields. | Phase 8 |
| F-04 | There are no file bytes, hashes, or object keys to migrate. | P2 | Verified | `src/features/files/api.ts`; `ResearchFile` | File metadata migrates, content does not. Users may believe files were backed up. | Add object storage in Phase 9; mark metadata-only files explicitly in the UI and export. | Phase 9 |
| F-05 | No row version or optimistic concurrency; last write wins. | P2 | Verified | `src/services/mock/client.ts:36-44` | Concurrent edits after migration will overwrite each other unless the contract adds versions. | Add `version` and `If-Match`; return 409 with the current entity. | Phase 8 |
| F-06 | IDs are generated client-side by `uid(prefix)` using `Math.random()` and `Date.now()`. Seeds are generated at runtime, not from a deterministic fixture file. | P3 | Verified | `src/lib/format.ts:85-87`; `src/services/mock/seed.ts` | Collision risk is low but IDs are not server-authoritative; reproducible migration fixtures are harder. | Let the server issue UUIDv7/ULID; keep client IDs only as import aliases. | Phase 8 |
| F-07 | User, workspace, preferences, and profile records are not part of the export, so account migration is undefined. | P3 | Verified | `src/features/settings/data-api.ts:28-45`; `src/services/mock/seed.ts` user/workspace | Users would need to recreate identity/preferences. | Add a separate account/profile export or migrate from the identity provider. | Phase 9 |
| F-08 | The backup schema version is a single integer (7) with no field-level versioning or migration functions for older payloads. | P3 | Verified | `src/features/settings/data-api.ts:25,485-493` | Future field changes cannot be migrated precisely; only whole-collection acceptance/rejection. | Add per-collection schema versions and migration functions. | Phase 8 |

### Area G - Testing gaps and production risks

| ID | Finding | Sev | Confidence | Evidence | Consequence | Remediation | Target |
| --- | --- | --- | --- | --- | --- | --- | --- |
| G-01 | No test denies a write/delete to a viewer, commenter, or non-member, and no test proves a second workspace cannot read/mutate core records. The suite runs as the single owner. | P1 | Verified | test inventory; `src/services/identity/identity.test.ts` asserts only the owner; `TESTING.md` known gap 9 | Permission regressions are invisible; the audit cannot certify isolation. | Add an injectable test identity provider and a role/tenant matrix suite. | Phase 8 |
| G-02 | Backup/restore tests cover rollback, merge, and clean but not malformed records, foreign `workspaceId`, nested references, missing collections, quota failure, or preview crashes. | P1 | Verified | `src/features/phase6.test.ts` (22 tests); `src/features/settings/data-api.ts` | The riskiest data paths are the least tested; silent corruption can ship. | Add property/fixture tests for every restore branch and a quota mock. | Phase 8 |
| G-03 | No E2E runner (Playwright/Cypress) and no real viewport matrix. Browser checks were manual at 656 px. | P2 | Verified | `package.json`; no `.github`; `TESTING.md` known gaps 1, 3, 19 | Route, dialog, upload, and responsive regressions are caught late or not at all. | Add Playwright with 390/768/1280 projects, seeded storage, and smoke flows. | Phase 8 |
| G-04 | No automated accessibility checks (axe) and no visual regression. | P2 | Verified | `package.json`; test inventory | Contrast, ARIA, and focus regressions are manual-only. | Add `@axe-core/playwright` to E2E and screenshot snapshots for key screens. | Phase 8 |
| G-05 | No performance/load test. The only scale evidence is a 200-node layout unit test. | P2 | Verified | `src/features/graph/graph.test.tsx:120-123` | Full-DB reads and graph materialisation may not scale; no budget exists. | Add fixtures at 1k/10k records; measure TTI, query time, and bundle size. | Phase 8 |
| G-06 | No test for CSV formula injection or BibTeX escaping. | P2 | Verified | `src/features/settings/data-api.ts:221-273` | Exported files opened in Excel can execute formulas (`=`, `+`, `-`, `@`). | Prefix dangerous cells with `'` or use a safe CSV library; test. | Phase 8 |
| G-07 | No CI configuration; gates are run manually. | P2 | Verified | repository root has no `.github`; `package.json` scripts only | Regressions depend on developer discipline. | Add a CI workflow: install, typecheck/build, lint, test, then E2E. | Phase 8 |
| G-08 | Storage tests cover migrations and reset but not corrupt JSON, missing version, forward version, or quota failure. | P2 | Verified | `src/services/mock/storage.test.ts` | The data-loss branches in B-05/B-06 are untested. | Add localStorage fault-injection tests. | Phase 8 |
| G-09 | The development identity provider is hard-wired and always returns the owner. There is no injection point or role switch, so alternate-role tests are blocked without code changes. | P2 | Verified | `src/services/identity/index.ts:13`; `src/services/identity/development-provider.ts:19-51` | The most important authorization paths cannot be exercised. | Make the provider injectable in tests (factory or override) without changing production behaviour. | Phase 8 |
| G-10 | `npm run typecheck` is `tsc -b --noEmit`. With project references and build info, it can report success without a full check; the real gate is `npm run build`. | P3 | Verified | `package.json:7-12`; tsconfig files | A developer may believe typecheck passed when only the build catches an error. | Use `tsc -b --force` or document that build is the type gate. | Phase 8 |
| G-11 | No coverage collection or threshold; coverage percentage is unknown. | P3 | Verified | `vitest.config.ts`; `package.json` | Dead or untested paths are not visible. | Enable v8 coverage with thresholds for `src/features` and `src/services`. | Phase 8 |

---

## 4. Findings by severity

### P1 (14)

| ID | One-line summary |
| --- | --- |
| B-01 | Project deletion orphans reasoning artifacts; trash cannot restore them |
| B-02 | Workspace backup omits 18+ collections |
| B-03 | Clean restore does not validate records or remap workspace |
| B-05 | Persistence failures are swallowed; UI reports false success |
| C-01 | Core CRUD APIs have no permission checks |
| C-02 | No workspaceId on core models; no tenant boundary |
| C-03 | Comment mutations require only `artifact:read` |
| D-01 | No skip link or main landmark |
| E-01 | No versioned transport boundary |
| E-02 | No runtime validation or structured error contract |
| F-01 | No ETL/normalisation plan |
| F-02 | Missing tenancy/audit fields |
| G-01 | No permission/isolation tests |
| G-02 | No backup/restore integrity tests |

### P0 (0)

No issue met the P0 bar. The demo has no server-side secrets, no real credentials, and no network boundary. The most severe current-scope outcome is silent local data loss (B-05) or corrupt restore (B-03), which is P1 because it requires a user action or a failing device, not a remote attacker.

---

## 5. Top 10 risks

| Rank | Risk | Drivers | Why it matters |
| ---: | --- | --- | --- |
| 1 | Silent data loss on write/quota | B-05, A-01, B-06 | A user sees success and loses the change on reload; no error, no recovery. |
| 2 | Backup is not a backup | B-02, B-03, B-07, G-02 | Users may rely on an incomplete archive and lose collaboration/graph/history data. |
| 3 | No tenant boundary | C-02, C-01, F-02, G-01 | A backend built on this model would leak data across workspaces. |
| 4 | Restore injects invalid/foreign data | B-03, B-04, B-10 | A crafted or stale backup corrupts the workspace and can crash pages. |
| 5 | Core writes are unauthorized | C-01, C-03, C-04 | Viewer/commenter roles are not enforced; UI hiding is the only control. |
| 6 | Project deletion destroys provenance | B-01 | Scientific history becomes unreachable and unrestorable. |
| 7 | Import trusts the client | B-09 | Server-side import would accept forged statuses and invalid records. |
| 8 | Accessibility Level A blockers | D-01, D-02, D-04 | Keyboard/screen-reader users cannot reliably use the app; AA claims are unsupported. |
| 9 | No contract or validation | E-01, E-02, E-05 | Backend integration will be a rewrite, not a swap; errors are untyped. |
| 10 | Testing blind spots | G-01, G-02, G-03, G-08 | The highest-risk paths (authz, restore, quota) have no tests. |

---

## 6. Proposed additional audit tests (not implemented)

All of the following can be added without changing product behaviour. They are proposals for Phase 8, not changes made in Phase 7.0.

| Test | Type | File | Assertion |
| --- | --- | --- | --- |
| Role/tenant matrix | Unit | `src/features/permissions.test.ts` | For each role and each mutating API, owner/admin/editor succeed where allowed; commenter/viewer are denied with the correct error. |
| Second workspace isolation | Unit | `src/features/isolation.test.ts` | Seed two workspaces; every list returns only current-workspace rows; every get/update/delete of a foreign ID throws. |
| Comment viewer write | Unit | `src/features/collaboration.test.ts` | A viewer cannot create/reply/resolve/reopen; commenter can. |
| Project delete integrity | Unit | `src/features/trash.test.ts` | Delete a project with experiments/hypotheses/decisions/snapshots; assert no dangling `projectId`; restore restores all children. |
| Backup completeness | Unit | `src/features/phase6.test.ts` | Export workspace; assert manifest collection set equals the declared complete set and every collection is non-lossy. |
| Restore schema rejection | Unit | `src/features/phase6.test.ts` | Null record, wrong type, missing id, and foreign workspace are rejected with field-level errors; DB unchanged. |
| Nested reference remap | Unit | `src/features/phase6.test.ts` | Merge a backup with decisions/snapshots/reviews/comments; every nested reference points at the new ID. |
| Quota failure | Unit | `src/services/mock/storage.test.ts` | Mock `setItem` to throw; mutation surfaces a persistence error and does not report success. |
| Corrupt/forward DB | Unit | `src/services/mock/storage.test.ts` | Corrupt JSON is not overwritten; version 8 is refused with a recovery path. |
| CSV injection | Unit | `src/features/settings/data-api.test.ts` | Titles beginning `= + - @` are neutralised in CSV output. |
| Palette semantics | Component | `src/components/navigation/command-palette.test.tsx` | `role=combobox`, `aria-activedescendant`, arrow keys, Enter, Escape, result count. |
| Skip link and landmarks | Component | `src/components/layout/app-shell.test.tsx` | Skip link is first focusable, targets `#main`, `<main>` exists. |
| Axe scan | E2E | `e2e/a11y.spec.ts` | Zero serious/critical axe violations on dashboard, projects, notebooks, graph, data. |
| Responsive matrix | E2E | `e2e/responsive.spec.ts` | 390/768/1280: no page-level horizontal overflow; dialogs remain usable. |
| Restore in browser | E2E | `e2e/data.spec.ts` | Upload a fixture backup, preview, clean/merge restore, reload, verify counts and rendered labels. |

---

## 7. Recommended remediation sequence

1. **Stop the bleeding (P1 data):** B-05 (fail loudly), B-06 (quarantine corrupt data), B-01 (delete policy + full trash capture), B-02 (complete backup or relabel).
2. **Make restore safe (P1/P2):** B-03, B-04, B-07, B-10, C-07 - schema validation, workspace remap, nested reference map, explicit collection selection, admin permission.
3. **Enforce authorization (P1/P2):** C-01, C-03, C-04, C-05, C-06, C-08 - service-layer permission matrix, dedicated comment permissions, share-role resolution, read-only `listShares`.
4. **Add tenancy (P1 migration):** C-02, F-02 - `workspaceId` and audit fields; scope every query; RLS design.
5. **Define the contract (P1):** E-01, E-02, E-03..E-09 - client interface, `/api/v1`, Zod, errors, pagination, concurrency, dates.
6. **Make it accessible (P1/P2):** D-01..D-08 - skip link/main, contrast, avatars, palette, charts, motion, graph, viewport tests.
7. **Close the test gaps (P1/P2):** G-01, G-02, G-03, G-08, G-09 - injectable identity, authz/isolation/restore/quota tests, Playwright, axe.
8. **Hygiene (P3):** A-07, E-10, F-06..F-08, G-10, G-11.

---

## 8. Audit limitations

1. The development identity provider always returns the owner. Alternate roles could not be exercised without changing the provider injection point; the audit documents this as G-09 and does not modify code.
2. The embedded browser exposes a fixed ~656 px content width. 390/768/1280 px behaviour is **Probable**, not Verified, and no screen-reader was available.
3. There is no CI history or coverage report; quality-gate results are from this session's commands.
4. No destructive restore/import was performed against the real demo database. Restore/import findings come from code reading plus the existing test suite. No seed, migration, or user data was reset.
5. No network/provider traffic exists to inspect; integration security is assessed as a demo contract, not as a live OAuth implementation.
6. Findings about future backend behaviour are marked by target phase, not asserted as current production vulnerabilities.
