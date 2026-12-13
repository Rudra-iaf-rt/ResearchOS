# ResearchOS — Implementation Status

Last updated: **December 11, 2026**

Current phase: **Phase 8.1 WP-2 - Reliability, retry, conflict, and pagination: complete, awaiting approval. Backend readiness: NOT READY.**

Phases 1–5 are preserved and regression-tested. Phase 6 adds a reusable provider adapter/registry layer, demo Zotero/ORCID/GitHub/Google Drive foundations, deterministic import and duplicate resolution, export/backup/restore with checksum verification, API-key lifecycle metadata, and simulated webhook management on top of the existing local demo architecture. Phase 7.1 closes the 14 P1 findings from the Phase 7.0 audit: persistence failures now throw, workspace backups are complete, restore is validated and atomic, project deletion cascades into Trash, core services enforce permissions, records carry workspace ownership, comment permissions are corrected, derived reads are workspace-scoped, and a transport/validation boundary now exists. No backend, PostgreSQL/MinIO/S3, Clerk, real OAuth/provider sync/webhook delivery, real API authentication, multi-device sync, realtime, cloud deployment, AI assistant, or new insights/templates system had been started before Phase 8; authentication remains deferred to Phase 9. Phase 8 WP-1 adds the FastAPI backend foundation described in section 12; it does not change frontend behavior, schema v8, storage, or user data. Phase 8 WP-2 creates the 44-table PostgreSQL schema with foreign keys, audit/concurrency columns, legacy ID mapping, and forced RLS; it adds no domain HTTP routes. Phase 8 WP-3 adds default-deny authentication, a development-only principal, server-side workspace selection, request-scoped RLS context, and `GET /api/v1/me`; it adds no domain CRUD and no real identity provider. Phase 8 WP-4 adds workspace-scoped CRUD and the allow-listed list contract for 21 collections with typed camelCase DTOs, soft delete plus Trash, and ETag/version responses; it adds no concurrency/idempotency middleware, audit/outbox, collaboration, data jobs, integrations, or ETL. Phase 8 WP-5 adds optimistic concurrency and idempotent writes. WP-6 adds append-only audit/provenance, a transactional outbox, and retention. WP-7 adds collaboration: shares, demo share links, invitations, distinct comment authoring/anchoring/threading, and review transitions. WP-8 adds durable import/export/backup/restore jobs with signed envelopes and atomic restore. WP-9 adds simulated integrations with vault-only secrets, API keys, and webhooks. WP-10 adds a v8-to-PostgreSQL ETL dry-run that verifies a real 38-collection backup, loads it into a dedicated staging workspace with `id_map` aliases, reconciles counts/checksums/foreign keys/nested references, and writes a signed report; it does not implement dual-run shadow or cutover. WP-11 adds a feature-flagged, read-only dual-run shadow that compares the twenty generic v1 list collections against the local snapshot, normalizes identity/date/array differences, reports mismatches, enforces a performance budget, and structurally cannot write to the server; the controlled window has an empty diff, and a real backend read bug (empty embedded project members and notebook entries) was fixed. Phase 8.1 WP-1 makes every server-bound local mutation a single atomic batch: one server transaction, one whole-batch idempotency key, `$ref` resolution for rows created earlier in the same batch, and an explicit per-operation result. The local mirror is committed only after a verifiable server receipt, and a durable localStorage journal replays or finishes an interrupted mutation after a restart. Definitive 4xx rejections clear the journal and leave both sides unchanged; network/5xx and local quota failures retain it as an explicitly recoverable pending operation. It adds no new tables, migrations, schema-version changes, or production auth.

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
| Phase 8 WP-1 | Backend foundation: FastAPI app factory, typed configuration, structured logging, request IDs, problem+json errors, health/readiness, PostgreSQL plumbing, Alembic scaffold, backend tests, CI | **Complete, awaiting approval** |
| Phase 8 WP-2 | Relational schema: 44 tables, tenancy/audit/version/soft-delete columns, foreign keys, `id_map`, system templates, forced RLS, reversible migrations, schema/RLS tests | **Complete, awaiting approval** |
| Phase 8 WP-3 | Identity and tenancy: default-deny auth, development-only principal, server-side workspace selection, strict request models, request-scoped RLS context, `GET /api/v1/me`, auth/tenancy tests | **Complete, awaiting approval** |
| Phase 8 WP-4 | Core CRUD and list contract: workspace-scoped CRUD for 21 collections, allow-listed filters/sort/search/pagination, camelCase DTOs, soft delete + Trash, ETag/version, dev identity bootstrap, CRUD/list tests | **Complete, awaiting approval** |
| Phase 8 WP-5 | Concurrency and idempotency: optimistic locking, `If-Match`/version conflicts, `Idempotency-Key` replay, tests | **Complete, awaiting approval** |
| Phase 8 WP-6 | Audit, outbox, and retention: append-only audit/provenance, transactional outbox with retries/dead-letter, retention/purge, tests | **Complete, awaiting approval** |
| Phase 8 WP-7 | Collaboration: shares, demo share links, invitations, anchored/threaded comments, review lifecycle, owner-share backfill, tests | **Complete, awaiting approval** |
| Phase 8 WP-8 | Data jobs: durable imports with server revalidation, exports/backups with signed envelopes, savepoint-atomic restore, retention, tests | **Complete, awaiting approval** |
| Phase 8 WP-9 | Integrations: simulated providers, vault-only secrets, idempotent syncs, hash-only API keys, safe webhooks with idempotent retries, tests | **Complete, awaiting approval** |
| Phase 8 WP-10 | ETL dry-run: real v8 backup verification, 38-collection accounting, staging load with `id_map`, reconciliation, signed report, CLI, tests | **Complete, awaiting approval** |
| Phase 8 WP-11 | Dual-run shadow: feature-flagged read-only comparison, 20-path matrix, canonicalizer/comparator, budget and zero-write guarantee, backend hydration fix, evidence report | **Complete, awaiting approval** |
| Phase 8 WP-12 | Cutover: feature-flagged server-authoritative write-through, local read mirror, natural-key id map, configuration-based rollback requiring a controlled rebuild and redeployment, real-server rehearsal, runbook | **Complete, awaiting approval** |
| Phase 8.1 WP-1 | Mutation atomicity and recovery: whole-mutation server batch with one transaction and one idempotency key, `$ref` for same-batch creates, durable local mutation journal, restart replay/recovery, explicit rejection vs recoverable outcomes | **Complete, awaiting approval** |
| Phase 8.1 WP-2 | Reliability: bounded request timeout and cancellation, same-key retry/backoff, circuit breaker, typed version-conflict surface, bounded/validated pagination, no-offline-queue documentation | **Complete, awaiting approval** |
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

---

## 11. Phase 7.2 result and exact next task

Phase 7.2 is complete. It stabilised the frontend/domain/service architecture and produced a controlled Phase 8 migration plan without implementing the backend.

### What changed

- **Service seam:** all 33 feature services now use `@/services/transport`; only the transport module imports the mock client. Domain event/directory helpers moved to `@/services/domain/*`.
- **List contract:** `src/services/contracts/list-query.ts` adds an allow-listed `ListQuery`/`PaginatedResponse`; `libraryApi.listPage` and `projectsApi.listPage` adopt it.
- **Export safety:** `src/lib/csv.ts` guards CSV formula injection and restores the guard on import.
- **Accessibility:** command palette combobox semantics, avatar names, chart alternatives, global reduced motion, graph arrow-key focus, and contrast fixes.
- **Tasks:** `tasksApi.assignees()` replaces the direct seed import; the task form reads `queryKeys.taskAssignees`.
- **Docs:** added the seven Phase 8 design documents and updated seven existing docs.

### P2/P3 triage

All 51 P2/P3 findings are triaged in `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md` section 8. The full reconciled matrix - with provenance, reason, required action, acceptance criteria, and the four Phase 9 deferrals - is in [`PHASE_7_REMAINING_FINDINGS_TRIAGE.md`](./PHASE_7_REMAINING_FINDINGS_TRIAGE.md):

- Closed in Phase 7.1: 2 (C-07, G-09).
- Closed in Phase 7.2: 6 (D-02, D-03, D-04, D-05, D-06, G-06).
- Partial: 6 (B-11, D-07, E-03, E-05, E-07, G-08).
- Phase 8: 32 findings (A-05 retention/purge and E-10 demo-marker separation were reclassified from Phase 9 in the final triage clarification).
- Phase 9 (auth/object storage/account migration): 4 findings (A-02, A-04, F-04, F-07).
- Accepted/documented: 1 (G-10, `npm run build` is the type gate).

### Verification

**214 tests / 23 files pass**, lint passes, and `npm run build` passes (real `tsc -b` typecheck). New suites: `list-query.test.ts` (10), `csv.test.ts` (5), `phase7-2.test.tsx` (9).

### Blockers

- Playwright/axe are not installed; E2E and axe gates are documented blockers, not claimed coverage.
- Major dependency advisories remain; runtime-first upgrades are recommended, not performed (see `DEPENDENCY_AND_SECURITY_REVIEW.md`).

### Preservation

Storage key `researchos.demo.db.v1`, schema v8, v1 → … → v8 migration history, and existing user data are unchanged. No reset, reseed, backend, database, ORM, object store, auth, external sync, webhook delivery, or new product feature was added.

**Exact next task:** stop after Phase 7.2 and await explicit approval. Do not begin Phase 8, backend implementation, or the migration roadmap until that approval is given.

## 12. Phase 8 WP-1 result and exact next task

### Result

Phase 8 WP-1 implemented the backend foundation only: a FastAPI app factory, typed environment configuration, structured JSON/console logging with secret redaction, request-ID middleware, RFC 7807-style problem+json errors, liveness and PostgreSQL readiness endpoints, versioned OpenAPI, sync SQLAlchemy 2 plus psycopg 3 plumbing, an Alembic scaffold with no revisions, a backend pytest suite, Ruff/mypy configuration, a non-root Docker image, Docker Compose PostgreSQL, and a four-job CI workflow.

### Verification

- Backend unit tests: **38 passed / 1 skipped** (live-PostgreSQL test skipped without a test URL).
- Backend integration: **1 passed** against PostgreSQL 16 on host port 55432.
- Ruff lint/format and mypy strict: pass.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- npm audit gate: pass with 12 baseline advisories and no new advisory.
- `pip-audit`: no known vulnerabilities.
- Docker API container healthy; host health/readiness return 200.

### Not included

No domain tables or CRUD, no authentication, no tenancy/RLS, no permissions, no audit/outbox, no durable jobs, no ETL, no shadow mode, and no cutover. The development principal is disabled and rejected in production. The service is not safe to expose publicly.

### Blocked or not run

GitHub Actions has not run; the workflow was only parsed locally. E2E, Playwright, axe, and the 390/768/1280 px viewport matrix remain uninstalled and unclaimed pending explicit dependency approval.

### Preservation

Frontend behavior, schema v8, storage key `researchos.demo.db.v1`, IDs, relationships, local adapter, and user data are unchanged.

**Exact next task:** stop after Phase 8 WP-1 and await explicit approval for WP-2. Do not begin the domain schema, migrations, CRUD, authentication, or tenancy work until that approval is given.

## 13. Phase 8 WP-2 result and exact next task

### Result

Phase 8 WP-2 implemented the PostgreSQL schema and tenant isolation: 44 application tables from the approved mapping, required tenancy/audit/version/soft-delete columns, foreign keys, `id_map` legacy aliases, a system-template exception, and RLS enabled and forced on 39 tenant tables plus `templates`.

### Verification

- Backend unit run: **39 passed / 45 skipped** without a test database.
- Backend integration: **46 passed** against PostgreSQL 16.
- Migration `upgrade -> downgrade base -> upgrade`: pass.
- `alembic check`: no drift.
- 44 application tables; 40 tables with RLS enabled and forced.
- Cross-workspace read/write denial and dangling-FK rejection tests pass.
- Ruff lint/format and mypy pass.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow was updated with migration round-trip and drift gates.

### Not included

No domain HTTP routes, authentication, tenancy middleware, permissions, audit/outbox, durable jobs, ETL, dual-run, shadow mode, or cutover. The local app remains authoritative.

**Exact next task:** stop after Phase 8 WP-2 and await explicit approval for WP-3 (identity and tenancy middleware). Do not begin WP-3 or any domain CRUD until that approval is given.

## 14. Phase 8 WP-3 result and exact next task

### Result

Phase 8 WP-3 implemented server-derived identity and tenancy. Authentication is default-deny beneath `/api/v1`; health, readiness, and the OpenAPI document are public. A development-only principal authenticates protected requests when explicitly enabled outside production, `X-Workspace-Id` selects among configured workspaces, foreign workspaces return 404, malformed values return 400, and `GET /api/v1/me` exposes the resolved principal. Request-scoped sessions set and clear `app.workspace_id` for RLS, and `StrictRequestModel` rejects client-supplied server-owned fields.

### Verification

- Backend unit run: **80 passed / 47 skipped** without a test database.
- Backend integration: **48 passed** against PostgreSQL 16.
- Live HTTP smoke test: `/me` 200 as the development principal; foreign workspace 404; development principal disabled 401 with `WWW-Authenticate: Bearer` and `X-Request-Id`; `/health` 200 unauthenticated.
- Ruff format/lint and mypy strict pass (57 files).
- `alembic check`: no drift; head remains `8f1c2b7a4d90`.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No domain HTTP routes, real authentication provider, permissions, audit/outbox, durable jobs, ETL, dual-run, shadow mode, or cutover. No migration was added. The local app remains authoritative.

**Exact next task:** stop after Phase 8 WP-3 and await explicit approval for WP-4 (core CRUD and list contract). Do not begin WP-4 or any domain CRUD until that approval is given.
## 15. Phase 8 WP-4 result and exact next task

### Result

Phase 8 WP-4 exposed the first workspace-owned domain routes. Twenty-one collections share one generated CRUD router: `projects`, `tasks`, `milestones`, `notebooks`, `notebook-entries`, `papers`, `files`, `folders`, `experiments`, `experiment-runs`, `hypotheses`, `evidence`, `decisions`, `snapshots`, `graph-nodes`, `graph-edges`, `activity`, `research-log`, `notifications`, `templates`, and `trash`. List endpoints implement the allow-listed `ListQuery` contract with pagination, stable sorting, search, and scalar/operator filters; invalid fields return 422 `VALIDATION_ERROR`. Writes reject server-owned fields, validate same-workspace references, apply audit values and version increments, and soft-delete into Trash with a serialized snapshot. Responses use camelCase DTOs matching `src/types/index.ts` and expose `ETag`; creates also set `Location`. A best-effort, idempotent development identity bootstrap makes real writes possible without changing the migration.

### Verification

- Backend unit run: **122 passed / 55 skipped** without a test database.
- Backend full run against PostgreSQL 16: **177 passed**; integration-only run: **56 passed**.
- Local smoke test: project create/list/get/patch/delete, trash listing, and invalid sort handling all behaved as specified.
- Ruff format/lint and mypy strict pass (64 files).
- `alembic check`: no drift; head remains `8f1c2b7a4d90`.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No concurrency or idempotency middleware, audit/outbox or retention jobs, collaboration, data import/export/backup jobs, integrations, ETL, dual-run, shadow mode, or cutover. No migration was added. The local app remains authoritative and no frontend HTTP adapter exists yet.

**Exact next task:** stop after Phase 8 WP-4 and await explicit approval for WP-5 (concurrency and idempotency middleware). Do not begin WP-5 or any later work package until that approval is given.

## 16. Phase 8 WP-5 result and exact next task

### Result

Phase 8 WP-5 made every generated collection safe under concurrent writers and client retries. `PATCH` and `DELETE` now require `If-Match` and lock the row before comparing versions; a stale version returns `409 VERSION_CONFLICT` with the current serialized entity and `ETag`. Missing preconditions return `428 PRECONDITION_REQUIRED`; malformed values return `400 BAD_REQUEST`. `POST` accepts `Idempotency-Key`; the reserved key and the domain write share one transaction, replaying the stored status/body/headers with `Idempotency-Replayed: true`, and rejecting the same key with a different request as `409 IDEMPOTENCY_KEY_REUSED`. Keys are workspace-scoped and expire after 24 hours. The new `idempotency_keys` tenant table is created by revision `5c7d9e1a3b42` with the standard audit columns, indexes, and forced RLS.

### Verification

- Backend unit run: **141 passed / 64 skipped** without a test database.
- Backend full run against PostgreSQL 16: **205 passed**; integration-marked run: **65 passed** (64 require PostgreSQL).
- `alembic upgrade head` applied `8f1c2b7a4d90 -> 5c7d9e1a3b42`; `alembic current` reports `5c7d9e1a3b42 (head)`; `alembic check` reports no drift.
- Ruff format/lint and mypy strict pass (70 formatted / 68 source files).
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No audit/outbox emission or retention purge, collaboration, data import/export/backup jobs, integrations, ETL, dual-run, shadow mode, or cutover. Expired idempotency rows are retained until the WP-6 purge job. The local app remains authoritative and no frontend HTTP adapter exists yet.

**Exact next task:** stop after Phase 8 WP-5 and await explicit approval for WP-6 (audit/outbox and retention jobs). Do not begin WP-6 or any later work package until that approval is given.

## 17. Phase 8 WP-6 result and exact next task

### Result

Phase 8 WP-6 added the append-only provenance and reliable-side-effect layer. Every successful generated create, update, and delete writes exactly one `audit_events` row in the same transaction, with canonical before/after hashes, sorted `changed_fields`, redacted metadata, the actor snapshot, request ID, and source. A database trigger rejects `UPDATE` and `DELETE`, so the ledger cannot be rewritten. A transactional outbox uses `(workspace_id, dedupe_key)` uniqueness for idempotent enqueue and `FOR UPDATE SKIP LOCKED` dispatch with exponential retry and dead-lettering, delivering at least once. Durable retention jobs purge trash (30 days), notifications (90 days), exports/backups (90 days), webhook deliveries (30 days), idempotency keys (24 hours), and finished outbox rows (30 days), auditing each destructive category and isolating failures per savepoint and per workspace. The loop is opt-in through `RESEARCHOS_BACKGROUND_JOBS_ENABLED`. The new `audit_events` and `outbox_messages` tenant tables are created by revision `7f3a1c9e2b60` with forced RLS.

### Verification

- Backend unit run: **148 passed / 90 skipped** without a test database.
- Backend full run against PostgreSQL 16: **238 passed**; integration-marked run: **91 passed**.
- `alembic upgrade head` applied `5c7d9e1a3b42 -> 7f3a1c9e2b60`; `alembic current` reports `7f3a1c9e2b60 (head)`; `alembic check` reports no drift.
- Ruff format/lint and mypy strict pass (80 formatted / 78 source files).
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No collaboration (WP-7), data import/export/backup jobs (WP-8), integrations or real webhook producers (WP-9), or ETL/dual-run/shadow/cutover (WP-10). No audit or outbox HTTP endpoints were added, and no frontend HTTP adapter exists. The local app remains authoritative.

**Exact next task:** stop after Phase 8 WP-6 and await explicit approval for WP-7 (collaboration: shares, links, invitations, comments, reviews with effective permission). Do not begin WP-7 or any later work package until that approval is given.

## 18. Phase 8 WP-7 result and exact next task

### Result

Phase 8 WP-7 added collaboration: shares, demo share links, invitations, anchored comments, and review requests. Authorization is an **effective permission** equal to the workspace role intersected with the artifact share role, so neither side can widen the other. Owner shares are materialized for every project, notebook, experiment, and decision at creation, and a data-only migration backfills existing artifacts. `GET /shares` is read-only. The share lifecycle includes duplicate rejection, last-owner protection, physical delete with re-add, and `If-Match` versioning. Invitations are pending-only cancellable and reject duplicates and existing members. Share links are one per artifact, rotated on every upsert, returned raw only once, and stored as SHA-256 hashes. Comments support root/reply threading, flattening, anchors restricted to notebook entries with `0 <= from < to`, author/owner/moderator edit rules, and resolve/reopen. Reviews enforce the frontend lifecycle (`open -> in_review -> approved | changes_requested`), reject approve-from-open, restrict transitions to the reviewer/requester/workspace owner with workspace `review:submit`, and cascade discussion comments on delete. Every collaboration write emits exactly one audit event; the derived owner share intentionally emits none.

### Verification

- Backend full run against PostgreSQL 16: **379 passed**.
- WP-7 collaboration suite: **134 passed**; permission units: **7 passed**.
- `alembic upgrade head` applied `7f3a1c9e2b60 -> 9b1e4c7d2a63`; `alembic current` reports `9b1e4c7d2a63 (head)`; `alembic check` reports no drift.
- Ruff format/lint and mypy strict pass (85 formatted / 83 source files).
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No data import/export/backup jobs (WP-8), integrations (WP-9), or ETL/dual-run/shadow/cutover (WP-10). No public share-link redemption or email delivery. No frontend HTTP adapter exists; the local app remains authoritative.

**Exact next task:** stop after Phase 8 WP-7 and await explicit approval for WP-8 (data jobs: import/export/backup/restore). Do not begin WP-8 or any later work package until that approval is given.

## 19. Phase 8 WP-8 result and exact next task

### Result

Phase 8 WP-8 added durable data jobs. Imports are validated on the server, stored as jobs with only source rows and a mapping, and revalidated again on execution, so a client-supplied `status` or `mapped` value is accepted and ignored. Re-execution is idempotent and cancellation persists across reloads. Exports and backups produce a signed JSON envelope with a SHA-256 payload checksum, an HMAC-SHA256 signature, per-collection checksums, counts, workspace identity, and explicit exclusions; CSV keeps the frontend formula-injection guard. Restore verifies the checksum and signature before writing, requires `confirm=true`, validates every referenced id, restricts clean restore to complete backups, and applies every write inside one savepoint so a failed restore leaves the workspace unchanged. Cross-workspace restores require explicit remapping, and share-link token hashes are regenerated on remap and merge collisions. A successful restore emits `data.restore`. Expired export/backup artifacts are purged by the WP-6 retention job. Migration `c4e8a1f6b920` adds `import_jobs.project_id` and `backup_manifests.payload`/`signature`.

### Verification

- Backend full run against PostgreSQL 16: **404 passed**.
- WP-8 data-job suite: **13 unit passed**, **11 integration passed**.
- `alembic upgrade head` applied `9b1e4c7d2a63 -> c4e8a1f6b920`; `alembic current` reports `c4e8a1f6b920 (head)`; `alembic check` reports no drift.
- Ruff format/lint and mypy pass (93 formatted files).
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No integrations (WP-9), ETL/dual-run/shadow/cutover (WP-10), or object storage. No frontend HTTP adapter exists; the local app remains authoritative.

**Exact next task:** stop after Phase 8 WP-8 and await explicit approval for WP-9 (integrations). Do not begin WP-9 or any later work package until that approval is given.


## 20. Phase 8 WP-9 result and exact next task

### Result

Phase 8 WP-9 added simulated provider integrations with vault-only secrets. Connections store only non-secret configuration plus the secret's last four characters; the full value lives in an app-level `SecretVault` (`InMemorySecretVault` by default) and never enters PostgreSQL or logs. The provider catalogue validates configuration, derives account labels from user input, and produces deterministic previews. Syncs are provider-scoped: Zotero creates paper rows, Google Drive creates metadata-only file rows, and ORCID/GitHub/Slack link external provenance; every sync persists a job and external records and is idempotent per workspace/provider/external id. API keys use `ros_key_<token>` and store only a SHA-256 hash, prefix, and last four characters; the full token is returned exactly once at creation. Webhooks validate public HTTPS targets, reject credentials/local/private hosts, and record simulated deliveries; retries are idempotent on `Idempotency-Key` and replays emit no second audit event. Simulation is explicit metadata (`simulated: true`, `environment: "demo"`) rather than a demo literal. Reads require `artifact:read`; connect/update/disconnect/sync/key/webhook writes require `integration:manage`, which editors and viewers lack. Migration `e9b2d7c4a110` adds `api_keys.key_hash` and `webhook_deliveries.idempotency_key`.

### Verification

- Backend full run against PostgreSQL 16: **438 passed**.
- WP-9 suite: **24 unit passed**, **10 integration passed**.
- `alembic upgrade head` applied `c4e8a1f6b920 -> e9b2d7c4a110`; `alembic current` reports `e9b2d7c4a110 (head)`; downgrade to `c4e8a1f6b920` and re-upgrade succeed; `alembic check` reports no drift.
- Ruff format/lint and mypy pass (73 source files).
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No ETL, shadow, dual-run, or cutover (WP-10), no object storage, and no real provider network calls. The vault is process-local, so secrets do not survive a restart; production must replace it with a KMS-backed implementation and key hashing should move to a slow KDF. No frontend HTTP adapter exists; the local app remains authoritative.

**Exact next task:** stop after Phase 8 WP-9 and await explicit approval for WP-10 (ETL dry-run, shadow, and cutover). Do not begin WP-10 or any later work package until that approval is given.


## 21. Phase 8 WP-10 result and exact next task

### Result

Phase 8 WP-10 added the v8-to-PostgreSQL ETL dry-run. It accepts only a complete `researchos.backup` envelope at schema version 8 and verifies the payload checksum with JavaScript-compatible serialization, every per-collection checksum, the manifest counts, and the source relationship graph before writing. All 38 backup collections are accounted for: 37 map to target tables and `backupManifests` is explicitly excluded; `analytics`, `user`, `workspace`, and `preferences` are documented non-payload exclusions. Accepted records are written under a dedicated staging workspace with new UUIDv7 keys and `id_map(collection, legacy_id, new_id)` aliases; the source workspace id is provenance only. Structural problems (missing/duplicate id, missing required reference, unknown artifact type) are errors that refuse a committed run, while unresolvable graph-edge and citation endpoints are warnings with ids and reasons. Embedded person snapshots are preserved while live keys resolve through the workspace directory. A dry-run performs the whole load and reconciliation in one transaction and rolls it back; `--commit` persists staging until explicit cleanup. Reconciliation verifies source checksum, ID accounting, counts, field fidelity, target checksums, foreign keys, nested references, tenancy, duplicate ids, person snapshots, unknown fields, and checksum agreement. The run produces an HMAC-SHA256-signed report. WP-10 adds no schema migration and no public HTTP route.

### Verification

- Backend full run against PostgreSQL 16: **490 passed**.
- WP-10 suite: **45 unit passed**, **7 integration passed**.
- Real-fixture dry-run: all 12 reconciliation checks pass; **0 critical / 42 warning** quarantines (36 graph edges, 6 citations); 6 users, 138 person snapshots (137 by id, 1 by identity), 1 alias, 0 unresolved; projectMembers 16, notebookEntries 8, documents 0.
- Source payload checksum `b75233d1ec44298e98df5b3c6c8e55596088c1cba50d2bdc3e84c3a570fa2b2d` verified; signed-report digest recomputed and signature verified.
- Committed evidence: staging workspace with 6 project rows and 6 project `id_map` rows; cleanup removed the workspace, its project rows, and aliases, leaving no staging artifacts.
- Ruff format/lint and mypy pass (113 files formatted, 82 source files checked); `alembic check` reports no drift at `e9b2d7c4a110`.
- Frontend regression: **214 passed / 214**, lint pass, build pass.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No WP-11 dual-run shadow, no WP-12 cutover, no frontend HTTP adapter, and no production data migration. The committed staging path is an operator tool; it does not switch the application to PostgreSQL. E2E, Playwright, axe, device, and viewport verification remain uninstalled pending approval.

**Exact next task:** stop after Phase 8 WP-10 and await explicit approval for WP-11 (dual-run shadow). Do not begin WP-11, WP-12, or any later work package until that approval is given.


## 22. Phase 8 WP-11 result and exact next task

### Result

Phase 8 WP-11 added the dual-run shadow. A feature-flagged client module (`src/services/shadow/`) compares the authoritative local snapshot with the read-only v1 API for the twenty generic workspace collections: projects, tasks, milestones, notebooks, papers, files, folders, experiments, experiment runs, hypotheses, evidence, decisions, snapshots, graph nodes, graph edges, activity, research log, notifications, templates, and trash. Server-owned, remapped, and audit fields are removed; date-only columns match same-day timestamps; object arrays compare order-insensitively; scalar arrays keep order; records are paired by content then natural key; and missing, extra, and field-level differences are reported. The read-only HTTP client follows pagination, counts requests, and exposes no write method, so server write traffic is structurally zero. The window records duration against a configurable budget and fails on any difference, error, budget overrun, or write request. The probe is mounted once in the app and is inert unless `VITE_SHADOW_READ` plus a base URL and workspace are configured; rollback is a flag flip. A controlled real-server run found and fixed a genuine backend read bug: embedded `ProjectResponse.members` and `NotebookResponse.entries` were always empty because the DTO lists had no ORM relationship. `ResourceSpec` now has an optional hydration hook used by projects and notebooks on both list and get.

### Verification

- Controlled real-server evidence (2 iterations, 15,000 ms budget): **20/20 collections, 0 differences, 0 errors, 40 GET requests, 0 server writes**, 1,074 ms elapsed, `withinBudget=true`, `passed=true`.
- Known ETL exclusions: 36 graph edges and 6 citations per pass (72 across two passes); `graphEdges` compared 62 rows per pass with `diff=0`.
- Backend full run against PostgreSQL 16: **492 passed** (490 prior + 2 hydration tests).
- Frontend full run: **248 passed, 1 skipped** (214 prior + 34 shadow unit tests; the gated real-server test is the skip without env).
- Shadow suite: **34 passed, 1 skipped** without env; **1 passed** with the real server.
- Staging cleanup after evidence: `id_map=0`, staging workspaces `0`, ETL global templates `0`.
- TypeScript, ESLint, build, Ruff lint/format, mypy (`app tests`), and `alembic check` pass; head remains `e9b2d7c4a110`.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No WP-12 cutover, no server writes, no real-user shadow window, and no frontend switch away from local storage. Dedicated collaboration, data-job, and integration read routes and the nested `notebook-entries` list route are outside the 20-collection matrix and were not shadowed. The evidence is a controlled dual-run against one real v8 fixture, not production traffic. E2E, Playwright, axe, device, and viewport verification remain uninstalled pending approval.

**Exact next task:** stop after Phase 8 WP-11 and await explicit approval for WP-12 (cutover). Do not begin WP-12 or any later work package until that approval is given.


## 23. Phase 8 WP-12 result and exact next task

### Result

Phase 8 WP-12 added the feature-flagged cutover transport. The server becomes authoritative for writes only when `VITE_SERVER_AUTHORITATIVE` (alias `VITE_CUTOVER_WRITE`) plus a base URL and workspace are configured; the local database stays the durable read mirror and the default remains local. A mutation runs against a clone, the diff is pushed to the server, and only on success is the clone committed locally, so a server failure leaves the mirror untouched. Cutover covers the 20 writable generic v1 collections plus read-only trash, with `notebookEntries` treated as a synthetic stream flattened from notebook entries; collaboration, history versions, data jobs, and integrations stay local-only and are documented as not cut over. Rows are paired to server rows by natural key (canonical-content fallback) into `researchos.cutover.idmap.v1:<workspaceId>`; missing identities abort before any request. Creates use `Idempotency-Key`; updates and deletes use `If-Match`; dates truncate to day granularity; foreign keys are remapped; server soft delete maps to local `deletedAt`; restoring a soft-deleted row is rejected because the server has no undelete. Rollback is a single flag flip. The cutover module is imported lazily from the transport boundary, so a default install keeps its pre-cutover import graph. The runbook is `PHASE_8_WP12_CUTOVER_RUNBOOK.md` and the A-L report is `PHASE_8_WP12_CUTOVER_REPORT.md`.

### Verification

- Controlled real-server rehearsal against a fresh WP-10 staging workspace: steps create, update, soft-delete, rollback, mirror, cleanup all `ok`; **50 requests, 11 writes, 4 creates, 3 updates, 4 deletes, 0 conflicts, 0 errors**; `passed=true`.
- Rollback: server counts and request count unchanged; local mirror retained updates, the soft delete, and a local-only post-rollback notification.
- Server access log: `201` creates, `200` updates/delete, no `409`/`428`/`5xx`.
- Cutover unit suite: **35 passed** in 6 files; gated real-server rehearsal: **1 passed** with env.
- Frontend full: **283 passed, 2 skipped**, 36 files (34 passed / 2 skipped; the two skips are the WP-11 and WP-12 gated harnesses without credentials).
- Backend full against PostgreSQL 16: **492 passed**.
- TypeScript, ESLint, build, Ruff lint/format, mypy (`app tests`), and `alembic check` pass; head remains `e9b2d7c4a110`.
- Staging cleanup after evidence: staging workspaces `0`, `id_map` `0`, ETL global templates `0`.
- GitHub Actions has not run; the workflow has not been executed locally.

### Not included

No S13 decommission, no server-authoritative reads (reads stay on the local mirror), no real-user cutover window, no dedicated collaboration/data-job/integration cutover, no soft-delete restore, and no long-duration soak. The evidence is one controlled rehearsal against a single v8 staging workspace, not production traffic. E2E, Playwright, axe, device, and viewport verification remain uninstalled pending approval. The backend remains **NOT READY** for production.

**Exact next task:** stop after Phase 8 WP-12 and await explicit approval. Do not begin WP-13/S13 decommission, a real-user cutover window, or any later work package until that approval is given.

## 24. Phase 8.1 WP-2 result and exact next task

### Result

Phase 8.1 WP-2 hardened the cutover transport around the WP-1 atomic-batch guarantees. Every attempt now has a bounded deadline (`AbortController` + `Promise.race`, `CutoverTimeoutError`), and a timeout is treated as an unknown outcome rather than proof the server did not commit. `mutate(updater, { signal })` and `batch(operations, key, { signal })` support cancellation; a pre-sent abort clears the journal, while an after-send abort raises `CutoverCancellationError` and retains it for replay. Retries are bounded with exponential backoff and `Retry-After`, and always reuse the same method, body, and `Idempotency-Key`; only reads, creates, and whole batches retry, never updates/deletes, and never on `401`/`403`/`409 VERSION_CONFLICT`/`422`/`428`. A circuit breaker opens after repeated transient failures, probes once half-open after a cooldown, and never discards a pending journal. `409 VERSION_CONFLICT` now raises `CutoverConflictError` with the current server row, attempted payload, and pre-change local record without overwriting local state. Pagination is bounded by `maxPages` and rejects malformed metadata, repeated pages, duplicate ids, and empty pages that claim more data. No offline write queue was added; that limitation is documented rather than implied. Production wiring configures a 15 s timeout, 3 attempts, and a 5-failure/10 s circuit. The report is `PHASE_8_1_WP2_RELIABILITY_REPORT.md`.

### Verification

- Frontend full: **317 passed, 2 skipped**, 35 passed files plus 2 env-gated evidence files; WP-1 baseline was 297 passed, 2 skipped, so WP-2 added 20 tests.
- Client suite: **18 passed** (7 prior + 11 WP-2). Transport suite: **24 passed** (15 prior + 9 WP-2). Journal suite: **6 passed**, unchanged.
- Required WP-2 behaviours covered: lost-response retry after commit, same-key 503 retry, no retry on auth/validation/version conflict, in-flight timeout, pre/post-send cancellation, circuit open/half-open, bounded/malformed/repeated/duplicate pagination, conflict preservation, circuit-open journal retention, concurrent mutation serialization, and reload recovery with persisted stores.
- Backend full against PostgreSQL 16: **508 passed**, unchanged from WP-1.
- TypeScript, ESLint, build, Ruff lint/format, mypy (`app tests`), and `alembic check` pass; head remains `e9b2d7c4a110`.
- The running API container was not rebuilt; verification used the FastAPI test client against the real PostgreSQL instance.

### Not included

No backend change, no schema or migration change, no conflict-dialog UI, no offline write queue, no shadow-client pagination hardening, and no browser-to-API E2E. The circuit breaker is in-memory and resets on reload; the durable journal still governs recovery. The backend remains **NOT READY** for production.

**Exact next task:** stop after Phase 8.1 WP-2 and await explicit approval for WP-3 (operation-specific idempotency and workspace-scoped `id_map`). Do not begin WP-3 or any later work package until that approval is given.
