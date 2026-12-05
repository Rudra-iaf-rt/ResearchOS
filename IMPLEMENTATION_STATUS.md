# ResearchOS — Implementation Status

Last updated: **December 4, 2026**

Current phase: **Phase 7.1 — P1 remediation: complete, awaiting approval. Backend readiness: NOT READY.**

Phases 1–5 are preserved and regression-tested. Phase 6 adds a reusable provider adapter/registry layer, demo Zotero/ORCID/GitHub/Google Drive foundations, deterministic import and duplicate resolution, export/backup/restore with checksum verification, API-key lifecycle metadata, and simulated webhook management on top of the existing local demo architecture. Phase 7.1 closes the 14 P1 findings from the Phase 7.0 audit: persistence failures now throw, workspace backups are complete, restore is validated and atomic, project deletion cascades into Trash, core services enforce permissions, records carry workspace ownership, comment permissions are corrected, derived reads are workspace-scoped, and a transport/validation boundary now exists. No backend, PostgreSQL/MinIO/S3, Clerk, real OAuth/provider sync/webhook delivery, real API authentication, multi-device sync, realtime, cloud deployment, AI assistant, or new insights/templates system has been started; authentication remains deferred to Phase 9.

---

## 1. Phase overview

| Phase | Scope | Status |
| --- | --- | --- |
| Stage 1 | Core research workspace: auth shell, onboarding, dashboard, projects, tasks, milestones, notebooks, library, files, activity, settings, local demo data | Complete (baseline preserved) |
| Phase 1 | Daily Research Experience: Today dashboard, Research Log, Research Feed, Notifications, Quick Capture, Sync Indicator, development identity abstraction | Complete (approved) |
| Phase 2 | Research Knowledge Graph: shared graph canvas, project DAG, project tree, notebook outline, file tree, citation graph, knowledge graph | Complete (approved) |
| Phase 3 | Scientific Reasoning Engine: experiments, runs, hypotheses/evidence, decisions, snapshots, version history/diff/restore, Phase 1/2 integration | Complete (approved) |
| Phase 4 | Collaboration & Trust: sharing, reviews, comments, integrations, import, trash/recovery, workspace members | Complete (approved) |
| Phase 5 | Insights, Templates & Productivity: insights, templates, getting started, shortcuts guide, command palette expansion | Complete (approved) |
| Phase 6 | Integrations & Data Migration: adapter/registry architecture, demo Zotero/ORCID/GitHub/Drive, import, export/backup/restore, API keys, webhooks, activity | **Complete, awaiting approval** |
| Phase 7.0 | Evidence-based audit: six audit documents, risk register, backend contract, migration strategy, security and accessibility reviews | **Complete, awaiting approval** |
| Phase 7.1 | P1 remediation: persistence failure reporting, complete backup, validated atomic restore, project cascade delete/restore, service-layer authorization, workspace ownership/scoping, comment permissions, transport/validation boundary, skip link, safety tests | **Complete, awaiting approval** |
| Phase 7.2 | Remaining P2/P3 remediation | Not started |
| Phases 8—8 implementation | Backend work defined by the Stage 2+ specification | Not started |
| Phase 9 | Authentication (Clerk or equivalent) behind the identity provider | Not started (by design) |

---

## 2. Quality-gate results

Run from the repository root on December 4, 2026.

| Gate | Command | Result |
| --- | --- | --- |
| TypeScript | `npm run build` (`tsc -b`) | Pass, no diagnostics |
| Lint | `npm run lint` | Pass, no warnings or errors |
| Automated tests | `npm test` | Pass, **190 tests in 20 files** (18 Phase 7.1 tests) |
| Production build | `npm run build` | Pass; pre-existing chunk-size warnings only |
| Migration | `npm test` | v1 → … → v8 and v7 → v8 pass; IDs and user records preserved; v7 → v8 is idempotent |
| Console errors | Browser smoke test | None on Data & exports, Integrations, project detail, or the command palette |
| Persistence | Browser smoke test | v8 migration, provider config, exports, backups, and restored data survived reloads |
| Responsive | Browser smoke test | No page-level horizontal overflow at the embedded browser width (656 px, below the 768 px breakpoint). 390/768/1280 px emulation is unavailable in this harness (see Limitations) |
| Accessibility | Manual + shared-component review | Demo-only banners, labelled dialogs, confirmation prompts for destructive actions, labelled tables/toggles, skip link, and `main` landmark |

---

## 3. Phase 5 requirement checklist

### Module 1 — Insights

| Requirement | Status | Implementation |
| --- | --- | --- |
| `/app/insights` route | Done | Lazy protected route in `app/router.tsx`; sidebar and command-palette entries |
| Date filters 7/30/90/custom | Done | `InsightsFilters` + `resolveInsightsWindow`; custom start/end inputs; inclusive range |
| Project filter | Done | Project select filters every metric, chart, funnel, and run calculation |
| Reset filters | Done | Returns to 30 days and All projects |
| Invalid custom dates | Done | Falls back to the last 30 days and shows “The custom dates were invalid, so the last 30 days are shown.” |
| Four stat cards | Done | Research time, tasks completed, experiment runs, notebook entries; real current/previous values and percent change |
| Sparklines | Done | Four `role="img"` labelled SVG sparklines from bucketed real records |
| Mode-balance chart | Done | Stacked bar by research mode from research-log durations in the selected range |
| Milestone burn-down | Done (honest current-state) | “Milestone position” by due date over the next eight weeks; explicitly labelled current-state, not historical burn-down |
| Stalled projects table | Done | Open projects with no research activity for ≥14 days; last activity from log, runs, notebooks, snapshots, and decisions; excludes project/task `updatedAt`; shows days stalled and open tasks |
| Publication funnel | Done (demo-labelled) | Marked demo mapping of library reading status; `Published` stays at 0 because no publication pipeline exists |
| Run success rate | Done | Succeeded/failed terminal runs in range; “No terminal runs” when none exist |
| Loading state | Done | Skeleton cards while the query loads |
| Empty state | Done | Exact copy “Not enough data yet for this range.” plus guidance |
| Error state | Done | Retry card; no fabricated data |
| No invented history | Done | Every metric is derived from database records; milestone and publication caveats are visible in the UI |

### Module 2 — Templates

| Requirement | Status | Implementation |
| --- | --- | --- |
| `/app/templates` route | Done | Lazy protected route; sidebar and command-palette entries |
| Four tabs | Done | Projects / Notebooks / Protocols / Experiments with counts |
| Responsive card grid | Done | `TemplateCard` grid with SVG preview, kind badge, System/Yours badge, and description |
| Seeded system templates | Done | 11 templates: 3 project, 3 notebook, 3 protocol, 2 experiment |
| System-template protection | Done | System cards expose only “Use template”; API rejects update/delete with a read-only error |
| User template CRUD | Done | `templatesApi.create/update/remove`; user templates persist in v6 |
| Delete confirmation | Done | Named alert dialog before deletion |
| Use Template | Done | Opens the existing project/notebook/experiment create dialog prefilled with editable template values |
| Save as Template (project) | Done | Project detail “More actions” → “Save as template” |
| Save as Template (notebook) | Done | Notebook editor “More actions” → “Save as template” |
| Derivation privacy | Done | Project templates omit collaborators/owner; notebook templates keep entry titles but not private note bodies |
| Validation | Done | Name ≥3 characters, description ≥10 characters; tags trimmed and blank tags removed |
| Persistence | Done | Templates live in `db.templates`; creation and deletion survive reloads |

### Module 3 — Getting Started

| Requirement | Status | Implementation |
| --- | --- | --- |
| Five steps | Done | Create project, log a session, write a notebook entry, add a paper, capture a snapshot |
| Derived from real records | Done | `countsFromDatabase` checks actual collections; no optimistic completion |
| Progress ring and text | Done | Accessible `role="progressbar"` ring plus “x of 5 steps complete” |
| Dismiss persistence | Done | `preferences.gettingStartedDismissedAt` via `settingsApi.updatePreferences` |
| Recalculated completion | Done | Recomputed on every dashboard load |
| Restore | Done | “Restore checklist” clears the dismissal timestamp |

### Module 4 — Shortcuts and command palette

| Requirement | Status | Implementation |
| --- | --- | --- |
| `ShortcutsSheet` on `?` | Done | Opens outside inputs, textareas, selects, and contenteditable; Escape closes |
| Grouped shortcuts | Done | Navigation / Create / Editing / Graphs, using only shortcuts that exist |
| Focus restoration | Done | Returns focus to the element that opened the sheet |
| `g`-prefix navigation | Done | `g d/p/n/l/i/t` navigates to dashboard/projects/notebooks/log/insights/templates |
| Graph keyboard zoom | Done | `+`/`-`/`0` zoom and fit while the graph is visible; ignored in text entry and dialogs |
| Palette: Open Insights | Done | Navigate → Insights |
| Palette: Open Templates | Done | Navigate → Templates |
| Palette: Show Shortcuts | Done | Closes the palette and opens the guide |
| Palette: create actions | Done | Existing project/task/notebook/paper/upload/experiment/hypothesis/decision/snapshot actions |
| Palette: Snapshot / Today’s Log / Feed / Knowledge Graph | Done | Create snapshot and navigation entries |
| Palette: Toggle Theme | Done | Switches light/dark and closes the palette |
| No duplicates | Done | Pure descriptor module; duplicate-id test |
| Permission-aware | Done | Create actions filter on `artifact:write`/`log:write` |
| Search preserved | Done | Workspace search still merges with commands |

### Integration and navigation

| Requirement | Status | Implementation |
| --- | --- | --- |
| Sidebar | Done | Insights and Templates added to the workspace group |
| Routes | Done | Two new lazy protected routes; all earlier routes unchanged |
| Design language | Done | Navy/teal/indigo palette, existing cards, badges, charts, and motion patterns |
| Real actions only | Done | Every button calls a service; demo-only surfaces are labelled |

---

## 4. Phase 6 requirement checklist

### Module 1 — Adapter and registry architecture

| Requirement | Status | Implementation |
| --- | --- | --- |
| Reusable provider adapters | Done | `src/features/integrations/adapters/*` with a shared `ProviderAdapter` contract in `types.ts` |
| Central registry | Done | `registry.ts` exposes provider definitions, adapters, capability/event/scope catalogues; `lib.ts` re-exports for compatibility |
| Config validation without network I/O | Done | Pure `validateConfig` per provider with field-level errors |
| Demo previews | Done | Deterministic preview records, duplicate flags, and simulated summaries |
| Status vocabulary | Done | `not_connected`, `configuration_required`, `connected_demo`, `syncing`, `error`, `disconnected` |
| Error normalization | Done | Typed `IntegrationError` codes surfaced as toasts without secrets |

### Module 2 — Provider foundations

| Requirement | Status | Implementation |
| --- | --- | --- |
| Zotero | Done (demo) | Library ID/type config, preview, import through the import engine, sync job + external records |
| ORCID | Done (demo) | ORCID format validation, profile preview, identity import |
| GitHub | Done (demo) | Username config, repository preview, link/unlink to projects, external URLs |
| Google Drive | Done (demo) | Folder config, metadata-only file import, no content download |
| Slack | Preserved | Existing demo connection and disconnect behavior from Phase 4 |
| Clear demo labels | Done | Cards, dialogs, previews, and activity state “demo/simulated”; never claim live access |
| No secrets stored | Done | Provider API keys keep only `secretLastFour`; full tokens are never persisted or logged |

### Module 3 — Import and data migration

| Requirement | Status | Implementation |
| --- | --- | --- |
| BibTeX, CSV, JSON | Done | Existing parsers retained; JSON container shapes extended |
| ResearchOS exports | Done | `parseResearchOSExport` accepts export envelopes and backup `payload.papers` |
| Demo Zotero import | Done | Adapter preview feeds `importApi.createImportJob` + `executeImport` |
| Folder metadata import | Done | Drive folder metadata creates metadata-only file records |
| Deterministic duplicates | Done | DOI → external provider ID → normalized title + year |
| Mapping fields | Done | URL, citation, and external ID added to the mapping model |
| Provenance | Done | Original values, mapping, external ID, and provider stored on imported records |
| No data reset | Done | Imports are additive; existing records are never silently overwritten |

### Module 4 — Export, backup, and restore

| Requirement | Status | Implementation |
| --- | --- | --- |
| JSON workspace export | Done | `createExport` with workspace scope |
| CSV library export | Done | Escaped rows with stable headers |
| BibTeX export | Done | `@article` entries with escaped fields |
| Markdown notebook export | Done | TipTap content converted to Markdown |
| JSON project export | Done | Project-scoped payload |
| Scope/format validation | Done | Mismatched formats reject with a readable error |
| Backup manifest | Done | Version, record counts, timestamp, and SHA-256 checksum |
| Verified restore | Done | Checksum recomputed before any write; tampered payloads are rejected |
| Merge restore | Done | Incoming records receive new IDs; existing data is preserved |
| Clean restore | Done | Explicit confirmation replaces exported collections only |
| Rollback on failure | Done | Restore computes the replacement DB inside `mutateDb`; a thrown error leaves persisted data unchanged |
| History | Done | Export jobs and backup manifests appear in Data & exports |

### Module 5 — API key lifecycle

| Requirement | Status | Implementation |
| --- | --- | --- |
| Create modal | Done | Name, scopes, and expiry; Zod validation |
| Scopes | Done | Shared scope catalogue with at least one required |
| Expiry | Done | `expiresInDays` converted to `expiresAt`; expired keys rejected |
| One-time demo token | Done | Obvious fake prefix, shown once, stored only as prefix + last four |
| Revoke confirmation | Done | Named confirmation dialog; already-revoked keys rejected |
| Simulated usage | Done | Local usage counter and last-used timestamp; no request is made |
| Metadata only | Done | No secret is written to `localStorage` or logs |

### Module 6 — Webhook management

| Requirement | Status | Implementation |
| --- | --- | --- |
| HTTPS validation | Done | Schema and API reject non-HTTPS URLs |
| Event selection | Done | Typed event catalogue; at least one event required |
| Create/edit/enable/delete | Done | Full CRUD with confirmation on delete |
| Simulated delivery history | Done | Per-webhook deliveries with status, attempt, and HTTP code |
| Retry | Done | Simulated retry increments attempts; disabled webhooks cannot retry |
| Payload preview | Done | Typed envelope rendered as JSON in a dialog |
| No network delivery | Done | Test and retry are explicitly simulated |

### Module 7 — Activity, navigation, and command palette

| Requirement | Status | Implementation |
| --- | --- | --- |
| `/app/settings/data` | Done | Lazy protected route with Export / Backup / Restore / History tabs |
| `?tab=` deep links | Done | Controlled tabs initialize from the query string |
| Sidebar | Done | “Data & exports” added to the settings group |
| Palette: Open integrations | Done | Navigates to `/app/settings/integrations` |
| Palette: Import research data | Done | Existing import command retained |
| Palette: Export workspace | Done | Permission: `data:export`; opens the export tab |
| Palette: Create backup | Done | Opens the backup tab |
| Palette: Restore backup | Done | Opens the restore tab |
| Palette: Manage API keys | Done | Opens `#api-keys` with hash scrolling |
| Palette: Manage webhooks | Done | Opens `#webhooks` with hash scrolling |
| Activity and notifications | Done | Integration, export, backup, and restore actions appear in the activity feed |

### Module 8 — Security, honesty, and quality

| Requirement | Status | Implementation |
| --- | --- | --- |
| Demo/real labelling | Done | Every provider, token, and delivery states that it is simulated |
| No secret leakage | Done | Config strips full secrets; tokens are one-time display only |
| Confirmation for destructive actions | Done | Disconnect, revoke, delete webhook, clean restore, overwrite import |
| Every visible button acts | Done | Buttons call services or open labelled dialogs; disabled states are explained |
| Regression of Phases 1–5 | Done | 171 tests pass, including all earlier suites |
| Docs | Done | All five project documents updated for Phase 6 |

---

## 4A. Phase 7.1 P1 remediation checklist

Exactly the 14 P1 findings from `PHASE_7_AUDIT_REPORT.md` were addressed; P2/P3 work was not started.

| Finding | Resolution | Implementation |
| --- | --- | --- |
| B-01 | Done | Project soft-delete snapshots and removes project-owned tasks, milestones, experiments, runs, hypotheses, evidence, decisions, snapshots, versions, graph nodes/edges, reviews, and comments into one Trash item. Notebooks, papers, files, and folders are unlinked, not deleted. Restore re-inserts the owned records and re-links shared artifacts. |
| B-02 | Done | Workspace backups now cover 38 collections, including graph, versions, folders, templates, collaboration, integrations, keys, webhooks, import/export/backup job records, trash, notifications, and delivery records. `analytics`, `user`, `workspace`, and `preferences` are declared exclusions in the manifest. |
| B-03 | Done | Restore validates the envelope, schema version, checksum, per-collection checksums, records, duplicate IDs, and relationships; remaps foreign workspaces only with `remapWorkspace: true`; merges assign new IDs and remap references; clean restore is explicit and atomic. |
| B-05 | Done | `saveDatabase` throws typed quota/serialization/persistence errors, validates the shape before writing, and reads back to catch silent drops. `mutateDb` surfaces the failure to the caller instead of reporting success. A failed v7 → v8 migration never overwrites the previous database. |
| C-01 | Done | Core feature services authorize at the service boundary: projects, tasks, milestones, notebooks, files, experiments, runs, hypotheses, evidence, decisions, snapshots, history, library, graph, activity, notifications, artifacts, search/dashboard/feed/insights reads, workspace, comments, trash, sharing, reviews, members, import, and data export/restore. |
| C-02 | Done | Schema v8 backfills `workspaceId`, `createdBy`, and `updatedBy` on workspace-owned records. Mutations reject foreign-workspace records, and derived reads (`dashboard`, `search`, `feed`, `insights`, `graph`, Trash) filter to the active workspace. |
| C-03 | Done | Comment writes use `comment:write`; moderation/resolve/reopen use `comment:moderate`. Editors and commenters get the intended permissions; viewers remain read-only. |
| D-01 | Done | `AppShell` renders a “Skip to main content” link targeting `<main id="main" tabIndex={-1}>`. |
| E-01 | Done | Added `src/services/contracts` (versioned `WorkspaceTransport`, `API_V1_PREFIX`) and `src/services/transport` local adapter. Feature services read/write through the contract instead of importing the mock client directly. |
| E-02 | Done | Added a Zod validation layer (`src/services/validation`) and a typed error taxonomy (`src/lib/errors.ts`) for validation, permission, workspace, persistence, storage, serialization, database, migration, restore, and integration failures. |
| F-01 | Done | The local v8 tenancy/audit backfill is implemented and tested for v1 → v8 and v7 → v8; the relational ETL remains the target plan in `DATA_MIGRATION_STRATEGY.md`. |
| F-02 | Done | Workspace ownership is persisted and enforced for core records; backup payloads strip credential-shaped fields and record the excluded field names in the manifest. |
| G-01 | Done | Added an injectable test identity provider plus permission-denial and audience tests for owner/editor/commenter/viewer behavior. |
| G-02 | Done | Added `src/features/phase7-1.test.tsx`: quota/serialization/migration failure, project cascade/restore, backup completeness/secret exclusion, restore tamper/forward-version/schema/duplicate/cross-workspace/remap/merge/clean, permission matrix, workspace isolation, transport contract, and skip-link/main landmark. |

---

## 5. Database and persistence

- Database version **8** in `researchos.demo.db.v1`; v1 → v2 → v3 → v4 → v5 → v6 → v7 → v8 migration is additive and never resets user data.
- New in v6: `templates` and `preferences.gettingStartedDismissedAt`.
- New in v7: `integrationSyncJobs`, `integrationExternalRecords`, `exportJobs`, `backupManifests`, and `webhookDeliveries`.
- New in v8: optional `workspaceId`, `createdBy`, and `updatedBy` ownership/audit fields on workspace-owned collections. No top-level collections were added or removed, and no IDs changed.
- v8 backfill is deterministic and idempotent: it fills only missing fields, preserves existing provenance, uses `createdBy`/owner/author/uploader/requester/reviewer IDs when present, and treats system templates as global. Re-running it does not rewrite stamped records.
- Existing API-key records gained `expiresAt`, `lastUsedAt`, and `usageCount`; tokens were never stored, so there is no secret to migrate.
- Migration paths tested: v4 → v5 → v6, v6 → v7, v1 → … → v8, and v7 → v8; project, notebook, research-log, and API-key IDs are preserved, and new collections initialize to empty arrays.
- A migration write failure throws `MigrationError` and leaves the last valid stored database untouched; unreadable or forward-version data is never overwritten silently.
- Phase 5 seed counts are unchanged: **11 system templates** (3 project, 3 notebook, 3 protocol, 2 experiment) and a null dismissal timestamp.
- `log_19` remains at `daysAgo(18)` so the seeded `proj_amr` project appears in the stalled-projects table.
- All writes go through the transport/mock client and then `mutateDb`; reads go through the transport/`readDb`; no page imports seed arrays.
- Full workspace backups include 38 collections; `analytics`, `user`, `workspace`, and `preferences` are intentional exclusions listed in the manifest. Credential-shaped fields are stripped and recorded in `manifest.excludedFields`.
- Restore computes the replacement database inside one mutation. Validation failures throw before the write, so persisted data is unchanged; merge remaps colliding IDs and nested references; clean restore only replaces complete-backup collections and keeps workspace/profile/preferences.
- Backup checksums are pure SHA-256 over the serialized payload plus per-collection checksums; they detect tampering and accidental corruption but are not signatures or authentication.

---

## 6. Phase 1–5 preservation

- Dashboard, Projects, Project detail, Tasks, Notebooks, Notebook editor, Library, Files, Feed, Activity, Notifications, Knowledge Graph, Project DAG, Project Tree, Research Log, Experiments, Hypotheses, Decisions, Snapshots, Reviews, Import, Trash, Members, Integrations, Insights, Templates, and Settings all loaded without console errors in the regression pass.
- Existing routes, design tokens, shared components, and mock APIs keep their behavior.
- The v6 → v7 migration appends integration/export/backup/webhook collections and key metadata; v7 → v8 backfills ownership/audit fields without replacing any Stage 1 or Phase 1–6 record.
- The identity provider remains the single permission boundary; editor/commenter/viewer roles now have distinct service-layer permissions, and `data:restore` is separate from `data:export`.
- Phase 4 integration behavior is preserved: `connectDemo` still reports `"connected"`, disconnect removes the connection, and webhook demo tests still return `{ ok: true, simulated: true }`.
- Phase 5 insights, templates, getting started, shortcuts, and command-palette entries remain intact; the restore command now requires `data:restore`.
- Phase 7.1 did not change the local-only architecture, provider simulations, or deferred authentication.

---

## 7. Known limitations

1. **Local browser only.** All records live in `localStorage`; there is no server, multi-device sync, or realtime collaboration.
2. **Providers are demo adapters.** Zotero, ORCID, GitHub, and Google Drive validate configuration and produce deterministic previews/imports; they never call a real API or complete OAuth.
3. **Secrets are not vaulted.** Provider API keys are reduced to a four-character suffix in the stored config; full demo API-key tokens are shown once and never persisted.
4. **Import coverage is bounded.** Supported inputs are BibTeX, CSV, JSON, ResearchOS exports, demo Zotero records, and Drive folder metadata. PDF, RIS, EndNote, and Mendeley are not parsed.
5. **Duplicate matching is deterministic, not fuzzy.** DOI, then external provider ID, then normalized title + year are used; near-duplicates outside those rules require manual review.
6. **Exports are a subset.** CSV is library-scoped, Markdown is notebook-scoped, and project export is JSON; there is no PDF/DOCX or full-database CSV.
7. **Backups are unencrypted and unsigned.** Integrity uses a SHA-256 checksum, not authentication or encryption; a checksum detects accidental edits but is not a security boundary.
8. **Restore is local.** A failed restore aborts before saving, but there is no server-side snapshot or cross-device rollback.
9. **API keys are nonfunctional.** They exercise scope/expiry/revocation UI and simulated usage only; they cannot authenticate anywhere.
10. **Webhooks never deliver.** Delivery history, retries, and payload previews are simulated locally.
11. **Responsive verification is harness-limited.** The embedded browser has a fixed 656 px content width; 390/768/1280 emulation is unavailable. Page-level overflow was checked at 656 px.
12. **Caps.** Activity is capped at 120 events and notifications at 80; delivery history is trimmed per webhook.
13. **Backup coverage is complete for workspace collections.** The 38-collection workspace backup includes graph, versions, folders, templates, collaboration, integrations, keys, webhooks, import/export/backup jobs, trash, notifications, and delivery records; `analytics`, `user`, `workspace`, and `preferences` are declared exclusions. (Resolved B-02.)
14. **Core CRUD is authorized at the service layer.** Projects, tasks, milestones, notebooks, files, experiments, runs, hypotheses, evidence, decisions, snapshots, history, library, graph, activity, notifications, artifacts, workspace, insights, comments, trash, and data export/restore assert permissions before mutating; the demo is still single-owner, so this is defense-in-depth until Phase 9. (Resolved C-01/C-03.)
15. **Records carry workspace ownership.** v8 backfills `workspaceId`/audit fields, mutations reject foreign-workspace records, and derived reads filter to the active workspace; legacy records without a stamp are treated as active. (Resolved C-02.)
16. **Remaining P2/P3 findings are not closed.** The audit register still lists 41 P2 and 10 P3 items (for example CSV formula escaping, broader audit-log coverage, full combobox semantics, and real E2E/accessibility automation). These were intentionally out of scope for Phase 7.1.
17. **Authorization is still client-local.** Service-layer checks and workspace filters are enforced in the browser bundle; direct `localStorage` edits remain possible. Server enforcement is required before multi-user deployment.

---

## 8. Deferred placeholders (justified)

1. **Real OAuth and provider sync.** Requires server-side OAuth apps, token storage, rate limiting, and provider clients; out of scope for the local demo.
2. **Server-side export/backup.** Encryption, signed manifests, object storage, and scheduled backups require the Phase 9 backend.
3. **Real API authentication and webhook delivery.** Requires an API gateway, key hashing, replay protection, and a delivery worker.
4. **Advanced import formats and fuzzy entity resolution.** Requires parsers for PDF/RIS/EndNote and a review UI for probabilistic merges.
5. **Historical milestone analytics and a shared template library.** Retained from Phase 5; both require additional history/backend infrastructure.

---

## 9. Phase 7.0 audit result and exact next task

Phase 7.0 is complete. It did not change product behaviour or data. It produced:

- `PHASE_7_AUDIT_REPORT.md` — main report and verdict
- `BACKEND_API_CONTRACT_PROPOSAL.md` — proposed `/api/v1` contract
- `DATA_MIGRATION_STRATEGY.md` — v7 to relational migration plan
- `SECURITY_AND_PERMISSION_AUDIT.md` — authorization, tenancy, secrets, restore
- `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md` — WCAG and viewport review
- `TEST_COVERAGE_AND_RISK_REGISTER.md` — canonical 65-finding register

Audit result: **0 P0, 14 P1, 41 P2, 10 P3**. Quality gates remain green (171/171 tests, lint, build). Formal verdict: **READY WITH CONDITIONS**; backend readiness: **NOT READY**.

---

## 10. Phase 7.1 remediation result and exact next task

Phase 7.1 is complete. It closed all 14 P1 findings without resetting data, changing the storage key, breaking feature-service consumers, or weakening validation/tests.

- Persistence failures now raise typed errors; migrations are atomic and never overwrite the last valid database.
- Workspace backups cover 38 collections and strip credential-shaped fields.
- Restore validates the envelope, schema, checksums, records, duplicate IDs, and relationships; foreign workspaces require explicit remapping; merge remaps IDs/references; clean restore is explicit and atomic.
- Project deletion cascades owned reasoning records into one Trash item; shared library artifacts are unlinked and re-linked on restore.
- Core mutations and destructive operations enforce permissions at the service layer; comments use `comment:write`/`comment:moderate`; `data:restore` is separate from `data:export`.
- Schema v8 backfills `workspaceId`/audit fields deterministically and idempotently; derived reads are workspace-scoped.
- A versioned transport contract and Zod validation/error taxonomy establish the backend seam.
- The shell has a skip link and `main` landmark; the new suite covers permissions, isolation, restore safety, quota/migration failure, and accessibility.

Verification: **190 tests / 20 files pass**, lint passes, and `npm run build` passes.

**Exact next task:** stop after Phase 7.1 and await explicit approval. Do not begin Phase 7.2, Phase 8, backend implementation, or P2/P3 remediation until that approval is given.
