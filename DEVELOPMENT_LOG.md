# ResearchOS — Development Log

Newest entries first. This log records scope, decisions, problems, and verification for each implementation phase.

---

## December 4, 2026 — Phase 7.1 P1 remediation

### Scope completed

- Closed exactly the 14 P1 findings from `PHASE_7_AUDIT_REPORT.md`; no P2/P3 remediation or feature work.
- Persistence and migration safety:
  - `saveDatabase` now validates shape, serializes, writes atomically, reads back, and throws typed quota/serialization/unavailable/persistence errors.
  - `mutateDb` propagates failures instead of reporting success.
  - Schema **v8** adds deterministic, idempotent `workspaceId`/`createdBy`/`updatedBy` backfill over workspace-owned collections; system templates remain global.
  - A failed v7 → v8 migration throws `MigrationError` and leaves the stored v7 document untouched; unreadable/forward-version data is not overwritten.
- Backup and restore:
  - Added `features/settings/backup-schema.ts`: 38 full-backup collections, declared exclusions, sensitive field list, record schemas, relationship/manifest validators, and envelope parsing.
  - Workspace backups are `researchos.backup` envelopes with `complete: true`, workspace metadata, counts, payload checksum, collection checksums, and redaction notes.
  - Restore validates envelope/schema/checksum/records/duplicate IDs/relationships, requires explicit `remapWorkspace` for foreign backups, remaps IDs and nested references on merge, and replaces only complete-backup collections on clean.
  - Restore is atomic: validation or write failure leaves persisted data unchanged.
- Project deletion and Trash:
  - Project soft-delete now snapshots project-owned tasks, milestones, experiments, runs, hypotheses, evidence, decisions, snapshots, versions, graph nodes/edges, reviews, and comments in one Trash item.
  - Notebooks, papers, files, and folders are unlinked, not deleted; restore re-links them when possible.
  - Trash list/get/count/restore/remove enforce active-workspace guards.
- Authorization and tenancy:
  - Added `src/lib/errors.ts` (`AppError`/`ErrorCode`) and `src/services/validation` (Zod + `parseInput`).
  - Added `src/services/contracts` (`WorkspaceTransport`, `API_V1_PREFIX`) and `src/services/transport` local adapter.
  - Core services now authorize through `mutateAuthorized`/`assertPermissionFor`; added `comment:write`, `comment:moderate`, `graph:write`, `file:upload`, `share:manage`, and `data:restore` to the permission catalogue and role matrix.
  - v8 ownership/audit fields added to types; mutations reject foreign-workspace records; `scopeDatabaseToWorkspace` filters dashboard, search, feed, insights, and graph reads.
  - Backup/export require `data:export`; restore requires `data:restore`; the command palette and Data & exports UI follow the same gates.
- Accessibility:
  - Added a skip link to `#main` and a focusable `<main id="main">` landmark in `AppShell`.
- Tests and docs:
  - Added `src/features/phase7-1.test.tsx` (18 tests) covering persistence/migration failures, project cascade/restore, backup completeness/redaction, restore validation/remap/merge/clean, permission matrix, workspace isolation, transport contract, and skip link/main.
  - Updated v7 expectations in existing storage/Phase 6 tests to v8 and `data:restore`.
  - Updated `IMPLEMENTATION_STATUS.md`, `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, `DATA_MIGRATION_STRATEGY.md`, `SECURITY_AND_PERMISSION_AUDIT.md`, and this log.

### Decisions

- Phase 7.1 is remediation, not feature work. The storage key stays `researchos.demo.db.v1`; the v1 → … → v7 migration history is preserved and v8 is additive.
- No user data was reset, reseeded, replaced, or destructively restored during implementation.
- Every workspace-owned record gains ownership/audit metadata only when missing; existing IDs and provenance are preserved.
- Foreign-workspace backups are rejected unless the caller explicitly opts into `remapWorkspace: true`.
- Full backup intentionally excludes `analytics`, `user`, `workspace`, and `preferences`; the manifest declares them, and credential-shaped fields are stripped and recorded.
- `data:restore` is distinct from `data:export`; editors can export but only owners/admins can restore.
- P2/P3 findings remain out of scope.

### Problems and findings

- The seed database has no API-key rows, so the redaction test injects a credential-shaped field into an existing project record to verify sanitization and manifest reporting.
- Existing tests that hard-coded v7 or `data:export` for restore were updated to v8/`data:restore`; this reflects the intended schema/permission change, not a weakened assertion.
- Build/typecheck must be verified with `npm run build` because `npm run typecheck` is a no-op in this repository.

### Verification

- `npm test`: **190 passed / 190**, 20 files (18 Phase 7.1 tests).
- `npm run lint`: pass.
- `npm run build`: pass; pre-existing chunk-size warnings only.
- Migration: v1 → v8 and v7 → v8 pass; IDs/user records preserved; v7 → v8 idempotent.
- No destructive action was performed against the user's existing database during the test run; database-sensitive suites isolate `localStorage`.

### Follow-ups

- Stop after Phase 7.1 and await explicit approval.
- Do not begin Phase 7.2, Phase 8, backend implementation, or P2/P3 remediation until approved.
- Remaining open work: 41 P2 and 10 P3 findings, including CSV formula escaping, full combobox semantics, global reduced motion, broader audit coverage, real E2E/axe automation, and server-side pagination/concurrency/idempotency.

---

## December 3, 2026 — Phase 7.0 post-Phase-6 audit

### Scope completed

- Audited Phases 1-6 from source, tests, and executed gates rather than trusting completion claims.
- Produced six audit deliverables:
  - `PHASE_7_AUDIT_REPORT.md`
  - `BACKEND_API_CONTRACT_PROPOSAL.md` (`/api/v1`)
  - `DATA_MIGRATION_STRATEGY.md`
  - `SECURITY_AND_PERMISSION_AUDIT.md`
  - `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md`
  - `TEST_COVERAGE_AND_RISK_REGISTER.md`
- Updated `IMPLEMENTATION_STATUS.md`, `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, and this log with the audit outcome only.

### Decisions

- Phase 7.0 is an audit, not remediation. No feature, schema, migration, seed, permission, or test was changed.
- Findings use P0-P3 severity and Verified/Probable/Unknown confidence; the canonical register is `TEST_COVERAGE_AND_RISK_REGISTER.md`.
- Verdict: **READY WITH CONDITIONS** for the audit gate; **NOT READY** for backend implementation.

### Problems and findings

- **65 findings: 0 P0, 14 P1, 41 P2, 10 P3.**
- P1 themes: silent persistence failure (B-05), incomplete backup (B-02), unsafe restore (B-03), project-deletion orphans (B-01), missing service-layer authorization (C-01), no tenant key (C-02), comment writes gated by `artifact:read` (C-03), no skip link/main (D-01), no transport/validation contract (E-01/E-02), no ETL/tenancy migration plan (F-01/F-02), and missing authz/restore tests (G-01/G-02).
- Alternate viewer/editor/commenter identities could not be exercised because the development provider always returns the owner; recorded as G-09 and not patched.
- Real 390/768/1280 and screen-reader checks were unavailable; recorded as audit limitations.

### Verification

- `npm test`: **171/171 passed**, 19 files.
- `npm run lint`: pass.
- `npm run build`: pass; circular `charts -> vendor -> charts` chunk and >500 kB warnings only.
- No data reset, reseed, restore, import overwrite, or destructive action was performed.

### Follow-ups

- Await explicit approval of the findings and remediation sequence. Do not start remediation, backend work, or Phase 8 before that approval.

---

## December 3, 2026 — Phase 6 completion and verification

### Scope completed

- Added Phase 6 domain and persistence:
  - `IntegrationCapability`, `ProviderStatus`, `IntegrationError`, `IntegrationData`, `IntegrationSyncJob`, `IntegrationExternalRecord`, `ExportJob`, `BackupManifest`, and `WebhookDelivery`
  - `DemoApiKey.expiresAt`, `lastUsedAt`, and `usageCount`
  - `ResearchDatabase.integrationSyncJobs`, `integrationExternalRecords`, `exportJobs`, `backupManifests`, and `webhookDeliveries`
  - Database version **7** with additive v6 → v7 migration; v7 collections initialize empty and existing API-key records are backfilled
- Built the reusable adapter architecture:
  - `features/integrations/types.ts` defines the adapter contract, status derivation, and error normalization
  - `registry.ts` owns provider definitions, capabilities, config fields, demo records, events, and scopes; `lib.ts` re-exports for compatibility
  - Pure adapters for Zotero, ORCID, GitHub, and Google Drive under `adapters/`; Slack retains its Phase 4 demo behavior
- Extended `integrationsApi`:
  - `overview`, `providerStatus`, `connect`, `saveProviderConfig`, `previewSync`, `listSyncJobs`, `listExternalRecords`
  - `importZotero`, `importOrcid`, `importDriveMetadata`, `linkRepository`, `unlinkExternalRecord`
  - API-key expiry and simulated usage; webhook delivery history, retry, and payload preview
  - Connection secrets are reduced to `secretLastFour`; full provider keys are never persisted
- Improved import and migration:
  - JSON and ResearchOS-export parsers, including backup `payload.papers` and `data/payload` containers
  - Mapping supports URL, citation, and external ID; provenance stores mapping, original values, external ID, and provider
  - Deterministic duplicate precedence: DOI → external provider ID → normalized title + year
  - Zotero imports reuse `createImportJob` + `executeImport`; Drive metadata is marked `metadataOnly`
- Added export, backup, and restore:
  - `features/settings/data-api.ts` supports workspace JSON, library CSV/BibTeX, notebook Markdown, and project JSON
  - Backup manifests include schema version, record counts, timestamp, and a pure SHA-256 checksum
  - `previewRestore` verifies integrity before writes; `restoreBackup` supports merge (new IDs) and explicit clean restore
  - Restore computes the replacement database inside `mutateDb`, so a thrown error leaves persisted data untouched
- Added the Data & exports UI at `/app/settings/data` with Export / Backup / Restore / History tabs and `?tab=` deep links.
- Completed the integration UI:
  - Registry-driven provider cards, status badges, connect dialog, manage/preview dialog, sync activity
  - API-key create modal with scopes, expiry, one-time token reveal, usage display, simulated use, revoke confirmation
  - Webhook create/edit, enable toggle, delete confirmation, per-webhook delivery history, retry, payload preview
  - GitHub linked repositories rendered on project detail
- Extended navigation and commands:
  - Sidebar “Data & exports”
  - Palette: Open integrations, Data & exports, Export workspace, Create backup, Restore backup, Manage API keys, Manage webhooks, with permission gating and hash scrolling
- Added `src/features/phase6.test.ts` (22 tests) and expanded `storage.test.ts` to v7 and v6 → v7 coverage.

### Decisions

- Reused `db.integrations` for provider connections instead of duplicating the collection.
- Kept `connectDemo` and Phase 4 webhook behavior intact while adding config-aware methods, so earlier tests and UI continue to pass.
- Stored only `secretLastFour` plus non-secret config fields; demo API tokens remain one-time display strings and are never persisted.
- Used SHA-256 over the serialized payload as an integrity check, explicitly not as authentication or encryption.
- Chose deterministic duplicate precedence over fuzzy matching to keep imports reproducible and testable.
- Computed restore inside `mutateDb` to obtain rollback-on-error without adding a separate transaction layer.
- Used `category: "integration"` for export/restore activity and `kind: "system"` notifications to avoid widening the activity/notification unions.
- Added deep links (`?tab=`, `#api-keys`, `#webhooks`) rather than duplicating pages or dialogs.

### Problems and fixes

- The production build initially failed because `integrations-page.tsx` imported `ProviderStatus` from the feature `types` barrel; corrected the import to `@/types`.
- `checksum.ts` failed lint for a `prefer-const` violation; corrected to `const`.
- The ResearchOS export parser initially missed backup envelopes whose records live under `payload.papers`; added `payload.papers`, `payload.library`, and `payload.items` candidates.
- Documentation files contain console-encoding mojibake for some dashes/quotes; edits used the UTF-8 read view and exact anchors instead of shell-rendered text.

### Verification

- `npm test` — **171 passed / 171**, 19 files (22 Phase 6 tests, 8 storage tests).
- `npm run lint` — pass, no warnings or errors.
- `npm run build` — pass; only pre-existing chunk-size warnings.
- Browser smoke test at 656 px on December 3, 2026:
  - `/app/settings/data` rendered all four tabs; JSON export downloaded 173 records; backup produced a v7 manifest with 172 records and a SHA-256 checksum; history listed both jobs; restore showed the JSON input and checksum caveat.
  - `/app/settings/integrations` rendered all providers with demo labels; Zotero connected with only the last four secret characters persisted; the preview showed four demo references/collections.
  - API-key creation showed a one-time `demo_not_a_real_key_token_…`; storage contained only prefix/last four and metadata; simulated use incremented the counter.
  - Webhook “Test (simulated)” created a `simulated_success` delivery with a typed payload containing `"simulated": true`.
  - Command palette search for “export” exposed the Data & integrations commands; “Export workspace” navigated to `/app/settings/data?tab=export`.
  - Project detail rendered the Linked repositories card.
  - No console errors were recorded on the checked surfaces.
- Responsive verification remains limited to the embedded 656 px width; 390/768/1280 px emulation is unavailable in this harness.

### Follow-ups

- Await explicit approval of Phase 6 before starting Phase 7.
- Real OAuth, provider sync, encrypted credential storage, signed backups, authenticating API keys, and outbound webhook delivery remain deferred to the backend/authentication phases.
- Browser smoke artifacts (one demo connection, one demo key, export/backup manifests, one simulated delivery) remain in the local demo database; no seeded record was reset or replaced.

---

## December 2, 2026 — Phase 5 completion and verification

### Scope completed

- Added the Phase 5 domain and persistence:
  - `ResearchTemplate`, `TemplateKind`, `TemplateDefinition`, and `TemplateEntrySeed`
  - `ResearchDatabase.templates` and `AppPreferences.gettingStartedDismissedAt`
  - Database version **6** with additive v5 → v6 migration
- Added 11 seeded system templates in `services/mock/template-seed.ts` (3 project, 3 notebook, 3 protocol, 2 experiment).
- Built the Insights feature:
  - `features/insights/lib.ts` for windows, metrics, trends, sparkline buckets, mode balance, current-state milestones, demo funnel, run success, and stalled projects
  - `features/insights/api.ts` and `/app/insights`
  - Filters for 7/30/90/custom ranges, project, and reset; exact empty copy; loading/error states
  - Stalled-project detection from logs, runs, notebooks, snapshots, and decisions (never project/task `updatedAt`)
- Built the Templates feature:
  - `templatesApi` CRUD with validation and system-template protection
  - Derivations from projects, notebooks, and experiments
  - `/app/templates` with four tabs, SVG preview cards, System/Yours badges
  - “Use template” prefills the existing project/notebook/experiment create dialogs
  - “Save as template” in project detail and notebook editor, with delete confirmation
- Added the Getting Started checklist:
  - Five steps derived from real records, progress ring, dismiss/restore via preferences
- Added the shortcut and command surfaces:
  - `ShortcutsSheet` on `?`, grouped catalogue, Escape close, focus restoration
  - `g`-prefix navigation, graph `+`/`-`/`0` zoom/fit
  - Pure command descriptor catalogue with permission filtering and duplicate detection
  - Palette additions: Insights, Templates, Show Shortcuts, Create Snapshot, Today’s Log, Feed, Knowledge Graph, Toggle Theme
- Added sidebar entries, lazy routes, and query keys for insights/templates.

### Decisions

- Insights are computed from existing records; no derived analytics collection is persisted.
- The milestone chart is labelled current-state because the schema stores only current milestone status.
- The publication funnel is explicitly a demo mapping of library reading status; `Published` stays at 0.
- Protocol templates reuse the existing notebook creation flow rather than adding a new editor.
- Notebook-derived templates copy entry titles only, never private note bodies.
- Stalled projects ignore project/task `updatedAt` so task churn cannot mask missing research activity.
- The command catalogue was extracted to a pure module so duplicates, navigation targets, and permissions are testable without rendering.

### Problems and resolutions

- The seed initially left no project stalled for 14 days; `log_19` was moved to `daysAgo(18)` so `proj_amr` qualifies at 16 days.
- The first contenteditable check relied only on `isContentEditable`, which is false for a detached test element; `isEditableTarget` now also checks the `contenteditable` attribute and closest editable ancestor.
- Radix Select/Tabs need synthetic pointer events in the embedded browser; verification used keyboard events on the focused option where pointer clicks did not commit.
- Template deletion appeared to lag because the mutation is async; re-reading localStorage after the toast confirmed persistence.

### Verification

- `npm test`: **148 tests in 18 files** pass (21 Phase 5 tests across insights, templates, getting started, shortcuts/command catalogue, and v6 migrations).
- `npm run lint`: clean.
- `npm run build`: **3,669 modules**; only the pre-existing chunk-size/circular-chunk warnings.
- Browser verified:
  - Insights 7/30/90/custom, invalid custom fallback, project filter, reset, exact empty copy, stalled row (`proj_amr`, 16 days)
  - Templates: 11 cards, prefill dialog, save from project detail, save from notebook editor, delete confirmation, system templates expose no delete action
  - Getting Started: 100% state, dismiss persistence, restore
  - `?` opens/closes the shortcut sheet, focus returns to the opener, typing in inputs/contenteditable is ignored
  - `g` then `i` navigates to Insights; command palette navigates to Templates and opens the shortcut sheet and theme toggle
  - No page-level overflow or console errors at the 656 px embedded width on dashboard, insights, templates, project detail, notebook editor, and research log

### Follow-ups

- Historical milestone analytics requires an event-history store and is deferred.
- Real publication tracking and AI-generated insights/templates remain out of scope.
- Shared/team template libraries wait for the Phase 9 backend.

---

## December 2, 2026 — Phase 4 completion and verification

### Scope completed

- Added the Collaboration & Trust domain and persistence:
  - `Share`, `ShareLink`, `ShareInvitation`, `ReviewRequest`, `Comment`, `IntegrationConnection`, `DemoApiKey`, `WebhookConfig`, `ImportJob`, `TrashItem`, `WorkspaceMember`, and `MemberInvitation`
  - Mock database **version 5** with the twelve Phase 4 collections
  - Additive v4 → v5 migration driven by `services/mock/collaboration-seed.ts`; no Stage 1/Phase 1/Phase 2/Phase 3 record is replaced
- Built sharing on projects, notebooks, experiments, and decisions:
  - Shared `ShareDialog` with People and Link tabs, role selects (Owner/Editor/Commenter/Viewer), email invitations, pending-only invitation list, cancel, remove confirmation, and last-owner protection
  - Link sharing with enable/disable, view/comment access, 7/30/never expiry, and local demo-link copy
  - `sharingApi` persists shares, invitations, and links; every mutation writes activity
- Built reviews at `/app/reviews`:
  - Assigned / Requested by me / Completed tabs, `ReviewRow`, URL-focused `ReviewSidePanel` (`?review=`), read-only artifact preview, discussion, and lifecycle actions
  - `RequestReviewModal` wired into notebook, project, experiment, and decision surfaces
  - Service-enforced lifecycle `open → in_review → approved / changes_requested`, with reopen and notification/activity on every transition
- Built comments:
  - Notebook text-selection anchoring using TipTap `from`/`to` positions, entry ID, and quote; floating selection action; composer, replies, resolve/reopen, and delete-own
  - Stale anchors are detected and reported, never silently reattached
  - Graph node comments scoped by node ID; review discussion reuses the same service
  - `commentsApi` with notification and activity writes
- Built `/app/settings/integrations`:
  - Zotero, ORCID, Google Drive, GitHub, and Slack demo connection cards with mock scopes, connect/manage/disconnect confirmations
  - One-time nonfunctional API tokens (`demo_not_a_real_key_…`) stored only as prefix + last four
  - Local webhook configuration and a deterministic “Test (simulated)” action with no network request
- Built `/app/import`:
  - Five-step Source → Upload → Map → Review → Import wizard
  - Real local BibTeX and CSV parsing (braced/nested fields, quoted fields, CRLF, embedded newlines)
  - Demo Zotero dataset, metadata-only folder fallback, editable mapping, validation, DOI-then-title duplicate detection, progress, summary, provenance, and history
  - Duplicates are skipped unless overwrite is explicitly confirmed
- Built `/app/trash`:
  - `softDeleteArtifact` is now the single deletion path for projects, notebooks, experiments, decisions, papers, files, and tasks
  - Type/project/date filters, bulk selection, restore, bulk restore, permanent-delete confirmation, and 30-day cleanup on page load
  - Snapshots preserve original IDs and owned relationships; restore reports warnings for changed links
- Built `/app/settings/members`:
  - Member table with role/status/joined columns, owner-only role changes, invite modal, pending-invitation resend/cancel, and removal confirmation
  - Service-layer enforcement of roles, last-owner protection, self-removal protection, and workspace isolation
- Integrated Phase 4 into the existing shell: sidebar Manage/Settings groups, command-palette entries, activity categories, notification kinds/icons/filters, and destructive copy that names Trash and 30-day recovery.
- Added `src/features/collaboration.test.ts` (22 tests) and updated storage tests for version 5 and the v4 → v5 migration.

### Decisions

1. **One additive v5 migration; never reset the user database.**
   Phase 4 appends twelve collections through a dedicated collaboration seed builder. The storage key stays `researchos.demo.db.v1`, and a v4 database keeps every earlier record while gaining the Phase 4 fixtures.

2. **One permission boundary for all collaboration mutations.**
   Services resolve the actor through `getCollaborationContext()` and call `assertPermissionFor()` before writing. UI disabling is a convenience, not the enforcement mechanism.

3. **Soft deletion is the only deletion path.**
   Existing remove APIs delegate to `softDeleteArtifact`. The trash snapshot stores the original artifact plus owned records so restore can preserve IDs and relationships.

4. **Anchors are validated positions, not fuzzy matches.**
   Notebook anchors store TipTap `from`/`to`, entry ID, and quote. The service rejects missing entries and invalid ranges; the UI reports stale anchors instead of guessing a new location.

5. **Demo tokens are obviously nonfunctional.**
   API keys use the `demo_not_a_real_key_` prefix, are shown once, and are stored only as prefix + last four. The full value is never logged or persisted.

6. **Simulated behavior is labeled at the point of use.**
   OAuth, email, provider sync, webhook delivery, and folder binary import all state that no external action occurs. The integration page has a “What stays local” trust-boundary panel.

7. **Duplicates require explicit confirmation.**
   Import skips duplicate DOI/title matches by default. Overwrite only runs when the operator enables it, and the overwritten paper keeps its ID while gaining provenance for the new import job.

8. **Reviews are service-enforced state machines.**
   `reviewTransitions` defines allowed moves; every transition stamps timestamps, writes activity, and pushes a notification. Reopen returns a terminal review to `in_review`.

### Problems and resolutions

| Problem | Resolution |
| --- | --- |
| `ShareDialog` crashed with `getFieldState … null` | Wrapped the invite fields in `<Form {...form}>` so `FormField` had the form context; browser-verified no console errors |
| Cancelled share invitations still appeared under pending | Filtered the rendered invitation list to `status === "pending"` |
| Review side panel showed stale data after a transition | Re-derived `activeReview` from the refreshed `reviews` query instead of holding a snapshot |
| Import overwrite could replace the paper title with a blank mapped value | Guarded overwrite so a blank mapped title falls back to the existing title |
| TypeScript build errors around mapped records and promoted subtasks | Exported `ParsedSourceRecord` and corrected the `promotedSubtasks` typing |
| Trash permanent-delete icon button had no accessible name | Added `aria-label={\`Delete ${item.label} permanently\`}` |
| Radix tabs/selects/dialogs did not open with plain automation clicks | Dispatched synthetic `pointerdown`/`pointerup`/`mousedown` events; selected options via pointer events or arrow keys |
| Text-selection floating comment action could not be triggered by synthetic selection | ProseMirror ignored the synthetic range; the anchored-comment service path is covered by automated tests, and the limitation is documented |
| Embedded browser content width is fixed at 656 px | Page-level overflow checked at 656 px (below the 768 px breakpoint); 390/768/1280 emulation unavailable in this harness |

### Verification

- `npm run lint` — pass, no warnings or errors.
- `npm test` — **111 tests across 14 files**, all passing (22 in `collaboration.test.ts`; storage suite 6 tests including v4 → v5).
- `npm run build` — pass; **3,653 modules transformed**; only the pre-existing >500 kB chunk-size warning.
- Browser smoke test on December 2, 2026:
  - **Reviews:** tabs and counts; request modal from the notebook editor; lifecycle start/approve/reopen; discussion; notification and activity updates.
  - **Sharing:** People invite, duplicate rejection, pending state, cancel, role change, remove confirmation; link enable/disable, access/expiry, copy; last-owner protection.
  - **Comments:** notebook create/reply/resolve/delete-own; graph-node sheet scoped to the node; review discussion.
  - **Import:** real 2-record BibTeX upload, mapping, validation (2 valid), execution (2 imported), provenance and history persisted; duplicate behavior covered by tests.
  - **Trash:** seeded item restored; imported paper moved to Trash from the library, listed with 30-day retention, then permanently deleted with confirmation.
  - **Members:** invite, resend counter, cancel confirmation, role change persisted, removal confirmation, last-owner/self-removal protection.
  - **Integrations:** connect/manage/disconnect for demo providers; API key shown once and only prefix/last-four persisted; webhook simulated test persisted `success` with no network.
  - **Integration surfaces:** sidebar Manage/Settings groups; command palette entries; notifications and activity reflected Phase 4 events.
  - **Regression:** Phase 1–3 routes and modified artifact surfaces loaded with no console errors.
  - **Responsive:** no page-level horizontal overflow at 656 px; wide member/integration tables scroll inside their cards. Full 390/768/1280 emulation is unavailable in this harness.

### Follow-ups

- Phase 5 is intentionally not started.
- Real multi-user accounts, email delivery, OAuth/provider sync, signed webhook delivery, server-side import workers, and scheduled trash cleanup remain deferred to the backend/authentication phases.
- Remaining accessibility findings are shared muted-text/avatar contrast and global header control names from earlier phases.

---

## November 24–25, 2026 — Phase 3 completion and verification

### Scope completed

- Added the Scientific Reasoning Engine domain and persistence:
  - `Experiment`, `ExperimentRun`, `Hypothesis`, `HypothesisEvidence`, `ResearchDecision`, `ResearchSnapshot`, `ArtifactVersion`, and their status/union types
  - Mock database **version 4** with `experiments`, `experimentRuns`, `hypotheses`, `evidence`, `decisions`, `snapshots`, and `versions`
  - Additive v3 → v4 migration that preserves every Stage 1/Phase 1/Phase 2 record
- Built Experiments at `/app/experiments` and `/app/experiments/:id`: search/filter/sort, table + grid, create/edit modal with key/value parameters, detail tabs, status transitions, notes, artifacts, history, and snapshots.
- Built the run workflow: queued → running → succeeded/failed, immutable parameter snapshots, timestamps/duration, logs, artifacts, expandable rows, and an explicitly mock Reproduce dialog.
- Built Hypotheses at `/app/hypotheses`: four-column Kanban with drag/menu movement, evidence side panel, supports/contradicts/neutral counts, linked experiments, and confirmation before final promotion.
- Built Decisions at `/app/decisions`: ADR-style cards grouped by project, dynamic alternatives, project-scoped artifact links, `?focus=` detail drawer, status controls, and edit modal.
- Built Snapshots at `/app/snapshots`: project grouping, candidate manifest, immutable manifest entries, detail table, real JSON export, optional DOI honesty, and delete confirmation.
- Built the shared `HistoryDrawer` and `DiffViewer`; wired notebook, experiment, and project history with compare and restore.
- Integrated reasoning events into activity, feed, and notifications; materialized reasoning nodes/edges into the existing Project DAG and Knowledge Graph; replaced Phase 3 graph placeholder actions with real navigation.
- Added the four command-palette quick actions and the sidebar entries (Workspace: Experiments, Hypotheses, Decisions; Insights: Snapshots).
- Added `src/features/reasoning.test.ts` (7 tests) and updated storage tests for version 4 and the v3 → v4 migration.

### Decisions

1. **Extend the database; never replace it.**
   Phase 3 is a v4 migration on top of the existing graph database. Seed reasoning records reuse existing graph IDs (`exp_*`, `run_*`, `hyp_*`, `dec_*`) so Phase 2 views remain coherent.

2. **Runs freeze parameters at creation.**
   `runsApi.create` clones the experiment parameter array. Editing the experiment later does not alter historical runs, which is the auditability requirement.

3. **Reproduction is deliberately mock.**
   The Reproduce dialog states that no computation, worker, or run is created. Real execution belongs behind the future backend, not a misleading UI claim.

4. **Snapshots are immutable metadata manifests.**
   Manifest entries are written once at creation. Detail views read the stored entries rather than live artifacts, so later edits cannot rewrite history. Export is a real JSON document, not a fake download.

5. **DOI is only shown when real.**
   The optional DOI field is stored as supplied; the UI says “Not assigned” otherwise and never invents a DOI.

6. **History uses content + structured data.**
   `ArtifactVersion.content` is plain text for diffs; `data` is a structured snapshot for lossless restore. Notebook autosave dedupes identical content, and restore always appends a new version.

7. **One history drawer for every artifact.**
   `HistoryDrawer` owns selection limits, the Current badge, Compare/Restore gating, and restore confirmation. Notebook, experiment, and project pages only supply the artifact identity.

8. **Markdown diffs are text diffs.**
   Markdown mode compares the plain-text rendering; table mode parses pipe-delimited rows and highlights added/removed/changed cells.

9. **Reasoning records become graph nodes, not a second graph.**
   `graphApi` materializes experiments, runs, hypotheses, and decisions from stored records and links them with existing edge types. `GraphCanvas` was not rewritten, and no relationship is invented without a stored reference.

10. **Notifications and activity are additive.**
    `pushNotification` and `logActivity` are shared helpers. Creates, run finishes, evidence, promotions, snapshots, and restores all flow into the existing Phase 1 surfaces.

11. **Table wrappers need positioning for `sr-only`.**
    Screen-reader-only labels are absolutely positioned. Inside a horizontally scrollable table, an unpositioned wrapper let those labels escape the scroll clip and created document-level horizontal overflow on mobile. Adding `relative` to each table wrapper fixed Experiments, Snapshots, run details, manifests, and diffs.

### Problems and resolutions

| Problem | Resolution |
| --- | --- |
| Seed experiment history existed for only two experiments | Documented the selective seed and verified history/compare on `exp_cortical_cohort_a`; other experiments gain versions when edited or restored |
| Browser session/localStorage reset during verification | Re-opened the demo workspace and repeated the affected checks; all mutations then survived reloads |
| Feed showed 0 events immediately after the environment reset | React Query had cached the pre-reset empty result; a reload rendered 45 events, including Phase 3 activity. Not a Phase 3 data bug |
| Mobile horizontal overflow on Experiments and Snapshots | `sr-only` table labels escaped the scroll container because the wrapper was static; added `relative` to table wrappers |
| Radix menus/dialogs did not open with a plain `.click()` in automation | Dispatched real pointer events and used the active element for Escape keydown |
| Hypothesis drag initially did not persist in automation | Dispatched `dragstart` and `dragover`/`drop` in separate evaluate calls; persistence then verified in storage |
| Graph node click did not select with a bare click | Clicked the inner `role="button"` node card; `?focus=` and the detail panel then behaved correctly |

### Verification

- `npm run typecheck` — pass.
- `npm run lint` — pass.
- `npm test` — **88 tests across 13 files**, all passing (7 in `reasoning.test.ts`, 5 storage tests).
- `npm run build` — pass; **3,622 modules transformed**; only pre-existing chunk-size/circular-chunk warnings.
- Browser smoke test on November 24–25, 2026:
  - **Experiments:** 8 seed rows; search/filter/sort; modal validation and creation; detail tabs; 2 seed runs; run transition controls and allowed-next copy; expandable run details; mock Reproduce dialog; history versions/Current/diff (+1/−1) across text/Markdown/Table modes.
  - **Hypotheses:** four columns; real drag persistence (`testing` stored, columns 0/4/5/0); side panel; evidence form added a supporting entry and incremented counts; final promotion opened the confirmation alert.
  - **Decisions:** 4 cards across project groups; `?focus=dec_ica_components` detail; dynamic alternatives and project-scoped artifact suggestions in the edit modal.
  - **Snapshots:** 3 seeded snapshots grouped by project; detail manifest table; real `application/json` export; created a 10-entry snapshot; delete confirmation removed it without touching source records.
  - **History:** notebook v1/v2 → restore created v3 and kept v1/v2; project v1/v2 with Current; experiment v1/v2 compare with +1/−1.
  - **Command palette:** New experiment, New hypothesis, New decision, and Create snapshot all opened their real dialogs.
  - **Integration:** activity gained hypothesis/evidence/snapshot/restore events; notifications gained “Evidence recorded”, “Hypothesis supported”, and “Version restored”; feed showed 45 events after reload; Project DAG rendered 25 nodes including reasoning nodes and navigated to the experiment.
  - **Phase 1/2 regression:** Dashboard, Projects, Project detail, Tasks, Notebooks, Notebook editor, Library, Files, Feed, Activity, Notifications, Knowledge Graph, Project DAG, Project Tree, Research Log, and Settings loaded with no console errors.
  - **Responsive:** 390, 768, and 1280 px via same-origin iframes; zero horizontal overflow on Experiments, Experiment detail, Hypotheses, Decisions, and Snapshots after the wrapper fix.
  - **Accessibility:** Lighthouse 0.95–0.96 on the four new list pages; remaining findings are shared muted-text/avatar contrast and global search/profile accessible-name mismatch.

### Follow-ups

- Phase 4 is intentionally not started.
- Document version restore, binary snapshot archives, and real run execution remain deferred (see `IMPLEMENTATION_STATUS.md`).
- Backend, authentication, realtime, workspace-scoped queries, and real sync remain deferred.

---

## November 23, 2026 — Phase 2 completion and verification

### Scope completed

- Added the shared research-knowledge graph layer:
  - `GraphNode`/`GraphEdge` domain types, validation, layout, filter, outline, task-tree, and file-tree helpers
  - `GraphCanvas` with custom node cards, directional/dashed edges, hover labels, filters/legend/toolbar/empty slots, zoom/fit, minimap, layout selector, and keyboard-accessible nodes
  - Shared `NodeDetailPanel`, graph filters, and `?focus=` URL state
- Built the Project DAG at `/app/projects/:id/graph`, including type/status filters, show/hide runs, experiment/run placeholders, snapshot placeholder, reset/fit, and real PNG export.
- Built the Project Tree at `/app/projects/:id/tree` with expand/collapse, inline rename, drag re-parent, status pills, due dates, and a details panel.
- Added `NotebookOutline` to the Notebook Editor right rail and `FileTree` to the File Manager left rail.
- Added the Library Citation Graph tab and the cross-artifact Knowledge Graph at `/app/knowledge`.
- Extended the mock database to **version 3** with `graphNodes`, `graphEdges`, and `citations`, plus a v2 → v3 migration that preserves all existing records.
- Added graph APIs, query keys, realistic connected seeds, and 28 graph-focused automated tests (80 total).

### Decisions

1. **One canvas, many graph views.**
   `GraphCanvas` owns layout computation, node/edge rendering, focus dimming, zoom/fit, minimap, and layout selection. Project DAG, Knowledge Graph, and Citation Graph supply data and slots rather than reimplementing the canvas.

2. **Layouts stay pure and deterministic.**
   `computeLayout` uses dagre for layered layouts and deterministic rings/grids for radial/manual. Layout, related IDs, and flow nodes/edges are memoized so only structural changes recalculate positions.

3. **Focus lives in the URL.**
   `useGraphFocus` validates `?focus=` against the current node IDs, pushes history for user selections, replaces history only to clean invalid IDs, and removes the parameter when focus is cleared. All graph views share it.

4. **Graph reads derive from database truth.**
   `graphApi` materializes artifact nodes from projects, papers, notebooks, and files, adds seeded graph nodes/edges, validates edges, and filters per view. Invalid references are dropped rather than rendered as broken connections.

5. **Decisions are a first-class node type.**
   The required node list was retained and extended with `decision`, represented in the seeded knowledge graph and type filters.

6. **External citation nodes are explicitly mock.**
   A small set of reference-only paper nodes (`inLibrary: false`) makes the library/year filters meaningful and are labelled “Reference only · not verified” in the detail panel.

7. **Manual layout is read-only.**
   Stored `metadata.position` coordinates and a deterministic grid are honoured, but dragging a node does not rewrite the seed. Graph editing is deferred.

8. **PNG export avoids animation frames.**
   `html-to-image`'s `toPng` waits on `requestAnimationFrame`, which is paused in the occluded automated window. Export now uses `toSvg` plus a manual canvas draw, producing a real PNG without that dependency.

9. **Tree and file mutations validate before writing.**
   `tasksApi.reparent` rejects self/descendant/cross-project/second-level parents before mutation; `filesApi.moveFolder` rejects self/descendant targets before mutation. Failed operations leave the stored record untouched.

10. **Outline reorder operates on serialized sections.**
    `moveOutlineSection` moves a heading and its full section in the document HTML, so formatting is preserved and autosave persists the reorder. Invalid “inside itself” moves are no-ops.

11. **Empty filters show intent, not a lone seed.**
    The citation filter keeps the seed visible by design. When filters reduce the neighbourhood to only the seed, the tab renders the empty-filter state instead of a disconnected card.

### Problems and resolutions

| Problem | Resolution |
| --- | --- |
| PNG export hung in the automated window | Replaced `toPng` with `toSvg` + manual canvas draw |
| Selecting nodes created duplicate `?focus=` history entries | Only push when the resolved focus actually changes; use replace for invalid-ID cleanup |
| Radial layout cards overlapped for small rings | Ring radius now scales with the number of nodes in the ring |
| Outline drag used stale indices after filtering | Reorder by heading ordinal resolved from the current HTML |
| Filtering citations could hide every neighbour but leave the seed | Treat “only the seed remains” as an empty-filter state |
| Snapshot/tree rename/filter Escape handling could lose focus | Explicit trigger refs restore focus; Radix Escape is handled with real keydown |
| Project DAG edge labels were pluralised incorrectly at 1 | Added singular/plural count helpers |
| Responsive verification was limited by the embedded viewport | Verified 900 px and 1280 px with same-origin iframes; direct viewport 656 px |

### Verification

- `npm run typecheck` — pass.
- `npm run lint` — pass.
- `npm test` — 80 tests across 12 files, all passing (28 in `graph.test.tsx`).
- `npm run build` — pass; 3,581 modules transformed; only pre-existing chunk warnings.
- Browser smoke test on November 23, 2026:
  - **Project DAG:** all four layouts (25 nodes), minimap toggle, wheel zoom, show/hide runs (25 → 18 → 25), reset/fit, singular labels, snapshot modal open/close with Escape focus restore, PNG export (82 KB `image/png`).
  - **Project Tree:** three-level rows, collapse/expand, selection/details, complete/reopen persisted, inline rename persisted, drag re-parent, invalid project drop prevented, rename dialog Escape focus restore.
  - **Notebook Outline:** three headings extracted, click-to-scroll, live sync to four headings, drag reorder with formatting preserved and autosave persisted, empty state, collapse/expand, hidden below `lg`.
  - **File Tree:** collapse/expand, file drag into/out of folders, size roll-up (7 MB), folder rename persisted and reverted, create/delete folder, move-to-project/unlink, invalid folder-into-descendant drop prevented.
  - **Citation Graph:** radius 1 (3 nodes), seed click opens the existing paper sheet, radius 2 (4 nodes including one reference-only node), “Only in my library” (3 of 4), year filter empty state + reset, seed change to Theta–gamma (4 of 4), topic filter (2 of 4), layout selector (Radial applied).
  - **Knowledge Graph:** 28 nodes across six types, project filter (5 nodes), paper-type filter (28 → 21 → 28), direct `?focus=` load and reload, invalid focus cleanup, details panel, URL clear on close, Escape focus restore.
  - **Phase 1 regression:** Today, Research Log, Research Feed, Notifications popover, Quick Capture (`C`), and all Sync simulator states verified with no console errors.
  - **Responsive:** 656 px direct (mobile), plus 900 px and 1280 px via same-origin iframes; zero horizontal overflow on Today, Project DAG, Project Tree, Knowledge Graph, Files, Library citation tab, Notebooks, and Feed. Sidebar is 260 px and visible at 1280, hidden with the nav trigger at 900/656.
  - **200-node stress:** 200 nodes / 228 edges laid out five times per layout in the browser; dagre-lr 49.7–86.9 ms, dagre-tb 48.0–69.4 ms, radial 0.1–1.5 ms. No FPS claim.

### Follow-ups

- Phase 3 is intentionally not started.
- Graph authoring and artifact linking are not implemented.
- Citation data remains mock and unverified.
- Backend, authentication, realtime, and workspace-scoped queries remain deferred.

---

## November 20, 2026 — Phase 1 completion and verification

### Scope completed

- Finished the Phase 1 Daily Research Experience:
  - Today dashboard extensions
  - Research Log
  - Research Feed
  - Notifications inbox
  - Global Quick Capture (`C`)
  - Sync Indicator with a demo state simulator
  - Development identity provider and centralized permissions
- Added Phase 1 automated tests and documentation.
- Re-ran all quality gates and completed browser smoke testing.

### Decisions

1. **Database version 2 with an in-place migration.**
   The existing `researchos.demo.db.v1` key is retained so Stage 1 data is not lost. `upgradeDatabase` adds the `researchLog` collection and review notifications, then writes version 2 back to storage. A database newer than the app is replaced with a fresh seed rather than parsed blindly.

2. **Research log entries are the source of truth for focus time.**
   Activity events are still written for the timeline, but they carry a `researchLogId` back-reference. The feed skips those activity events and renders the research log entry instead, preventing duplicate rows.

3. **One normalized feed shape.**
   `ResearchFeedItem` merges activity and log fields (`source`, `category`, `action`, `target`, `actor`, `artifact`, `mode`, `durationMinutes`). Pages filter one array instead of branching by source.

4. **Artifacts are resolved from database truth.**
   The form submits a `type:id` key. `resolveArtifact` validates it against projects, tasks, notebooks, papers, files, and milestones, so stale or fabricated references become `null` instead of broken links.

5. **Identity is injected, not referenced.**
   `identityProvider` is a singleton selected in one file. Feature APIs call `identityProvider.getIdentity()`; pages use `useIdentity`/`usePermissions`. The development provider resolves the demo profile from the database, and the owner role supplies permissions. Swapping in a Clerk provider in Phase 9 does not require feature changes.

6. **Quick Capture reuses the full form.**
   Instead of a second form, `ResearchLogFormDialog` supports a `quick` variant and is opened through the existing `CreateDialogsProvider` with kind `"log"`. The `C` handler ignores typing targets, modifier chords, and open dialogs.

7. **Sync is explicitly simulated.**
   `useSyncStore` is non-persisted and drives only the indicator. The popover exposes all four states so reviewers can inspect the design, and labels the simulation clearly.

8. **Momentum math is centralized.**
   `src/lib/momentum.ts` owns day bucketing, intensity, streaks, calendar weeks, totals, and active-day counts. Dashboard, Research Feed, and the calendar component share it, avoiding three subtly different implementations.

9. **Recently opened artifacts are UI state.**
   `ui-store` keeps up to ten recent projects/notebooks/papers with a timestamp. It is persisted because it is device UI state, not research data, and gives "Continue working" a useful fallback without extra API calls.

10. **Notifications stay in the mock provider.**
    The existing `AppNotification` shape was extended with the `review` kind. The header popover and the inbox share `notificationKindMeta` for consistent labels and tones.

### Problems and resolutions

| Problem | Resolution |
| --- | --- |
| Feed duplicated logged work because logging also created an activity event | Added `researchLogId` to activity events and filtered those events out of the feed |
| Existing Stage 1 databases had no `researchLog` collection | Added a v1 → v2 migration with seeded log/review data while preserving existing collections |
| Dashboard had no concept of "recently opened" items | Added persisted `recentArtifacts` to `ui-store` and recorded views on project, notebook, and paper open |
| Quick Capture could fire while typing in another form | Guard checks tag name, `contentEditable`, modifier keys, and open `role="dialog"` |
| Some dashboard cards were computed in multiple places | Extracted shared momentum helpers and reused the log view builder |
| Review notifications had no icon/tone mapping in the header | Replaced the local `kindTone` map with shared `notificationKindMeta` |
| Lazy routes initially appeared as "Loading page" during smoke tests | Waited for page-specific text; confirmed the lazy chunks load and no errors are logged |

### Verification

- `npm run typecheck` — pass.
- `npm run lint` — pass.
- `npm test` — 51 tests across 11 files, all passing.
- `npm run build` — pass; 3,234 modules transformed.
- Browser smoke test on November 20, 2026:
  - Demo login succeeded.
  - Today dashboard showed momentum, scored focus totals, today's log, review requests, overdue tasks, and deadlines.
  - Research Log rendered 27 entries after the smoke-test entry, correct summary cards, chart, and filters.
  - Research Feed rendered 42 events, filtered to 26 research-log events, and opened a day drawer.
  - Notifications rendered 7 items; the `?tab=reviews` deep link activated the Reviews tab; tab switching worked.
  - Pressing `C` opened Quick Capture. A 45-minute Analysis entry was created, appeared on Today/Log/Feed, and persisted after reload. The entry was removed afterward, restoring the seeded demo.
  - Create menu → Log research activity, command palette entries, the help shortcut card, and the sync simulator states were verified.
  - No console errors or warnings were recorded.

### Follow-ups

- Phase 2 is intentionally not started.
- Browser tests did not cover narrow mobile widths; see `TESTING.md` for the outstanding manual checklist.
- Notification creation is still seed-only.

---

## November 19, 2026 — Phase 1 foundations

### Scope completed

- Added Phase 1 domain types: `ResearchMode`, `ArtifactType`, `ArtifactRef`, `ResearchLogEntry`, `ResearchFeedSource`, `ResearchFeedItem`; extended `ActivityCategory` and `NotificationKind`.
- Extended `ActivityEvent` with optional `workspaceId`, `mode`, `artifact`, and `researchLogId`.
- Built the development identity layer (`types`, `development-provider`, singleton selection, React hooks).
- Added `src/lib/momentum.ts` and the shared momentum calendar.
- Upgraded seed data with 26 research log entries and 3 review notifications.
- Implemented database v2 and the v1 → v2 migration.
- Added API services for artifacts, workspace members, research log, feed, and notifications.
- Built the Research Log page and form, Research Feed page and items, day drawer, Notifications page, and sync indicator.
- Integrated routing, sidebar, header, Create menu, command palette, help menu, notifications popover, and Quick Capture.
- Extended the dashboard API and page with Phase 1 sections.

### Notes

- Stage 1 behavior and routes were preserved throughout.
- The mock provider stayed the only persistence mechanism; no network requests were introduced.

---

## Stage 1 baseline (before Phase 1)

- React + TypeScript + Vite workspace shell with local demo authentication.
- Dashboard, projects, tasks, milestones, notebooks, library, files, activity, settings, and onboarding.
- Shared design system (Tailwind tokens, Radix primitives, shared cards/tables/empty states).
- Local demo database seeded with six projects, notebooks, papers, files, tasks, milestones, and activity.
- Lazy-loaded app routes and manual vendor chunks.
- Baseline automated tests for demo APIs, login, routing, library helpers, and formatting.
