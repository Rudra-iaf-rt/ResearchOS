# ResearchOS — Testing

Last updated: **December 4, 2026**

---

## 1. Test stack

| Layer | Tool |
| --- | --- |
| Unit and integration | Vitest 2 |
| DOM environment | jsdom |
| Component rendering | Testing Library |
| Mock latency | 0 ms when `MODE === "test"` |
| Test setup | `src/test/setup.ts` (includes jest-dom matchers) |
| Configuration | `vitest.config.ts` (`globals: true`, `restoreMocks: true`) |

No browser runner existed before Phase 8.1 WP-4. Older phase browser checks were manual. Phase 8.1 WP-4 adds a Playwright browser E2E (`e2e/browser-cutover.spec.ts`) that drives the real Vite app in installed Chrome against a real API and an isolated PostgreSQL database.

---

## 2. Commands

```bash
npm run typecheck   # tsc -b --noEmit
npm run lint        # eslint .
npm test            # vitest run
npm run test:watch  # vitest
npm run build       # tsc -b && vite build
npm run test:e2e:prepare  # create and migrate researchos_wp4_e2e
npm run test:e2e          # prepare + Playwright browser cutover test
```

---

## 3. Latest results

Recorded December 13, 2026 (after Phase 8.1 WP-6).

| Gate | Result |
| --- | --- |
| Typecheck | Pass (`tsc -b --noEmit`) |
| Lint | Pass, no warnings or errors |
| Frontend tests | **341 passed, 2 skipped**, 39 passed files plus 2 env-gated evidence files |
| Backend tests | **611 passed, 2 skipped** against PostgreSQL 16 (`RESEARCHOS_TEST_DATABASE_URL`) |
| Backend sync suite | **5 passed** (`tests/test_sync_integration.py`) |
| Backend static | `ruff check`, `mypy app`, `alembic check` pass |
| Migration suite | **2 passed** against the disposable `researchos_wp3_migration` database |
| Browser E2E | **1 passed** (`npm run test:e2e`, installed Chrome, isolated `researchos_wp4_e2e`) |
| Build | Pass; pre-existing chunk warnings only |

### WP-1 atomicity and recovery tests

| Area | Evidence |
| --- | --- |
| Backend batch | `tests/test_batch_integration.py`: 16 tests for `$ref` parent/child creates, failure on first/middle/final operation with zero rows and zero audit events, version-conflict rollback, update+delete commit, replay, same-key/different-body 409, failed-key reuse, read-only collection, duplicate/unknown refs, `If-Match` requirement, 200-operation limit, empty body, audit actor |
| Client contract | `src/services/cutover/client.test.ts`: batch URL, `Idempotency-Key`, camelCase body, stats, malformed response |
| Durable journal | `src/services/cutover/journal.test.ts`: memory/localStorage round-trip, workspace scoping, quota error, corrupt/unsupported entry, dropped-write detection |
| Transport recovery | `src/services/cutover/transport.test.ts`: one atomic batch per mutation, `$ref` mapping, per-field updates, soft delete, lost response, restart replay without duplicates, server-committed recovery after local quota failure, journal-save abort before network, definitive 4xx clears journal, transient 5xx retains it, missing identity/restore guards |

### WP-2 reliability, retry, conflict, and pagination tests

| Area | Evidence |
| --- | --- |
| Client reliability | `src/services/cutover/client.test.ts` (18 total; +11): lost-response retry with the same key/body, transient 503 retry, no retry on `401`/`403`/`409 VERSION_CONFLICT`/`422`/`428`, in-flight timeout, post-send and pre-send cancellation, circuit open/half-open/closed, max-page guard, malformed `totalPages`/`hasNextPage`, repeated page, duplicate ids |
| Transport reliability | `src/services/cutover/transport.test.ts` (24 total; +9): retry after server commit + lost response, timeout retains a pending journal then replays, after-send cancellation retains the journal, pre-send cancellation clears it, already-cancelled mutation sends nothing, version-conflict payload preserves local state, circuit-open journal retention, one mutation at a time, reload recovery with persisted journal/id-map stores |
| Unchanged | Journal suite (6) and backend suite (508) are unchanged from WP-1 |

### Phase 8.1 WP-5 coverage, cursor sync, and workspace context tests

| Area | Evidence |
| --- | --- |
| Collection coverage | `src/services/cutover/coverage.test.ts` (4): every `ResearchDatabase` key classified exactly once; `20 writable / 1 read-only / 23 local-only / 44 total`; local-only streams never appear in the writable specs; missing, unknown, and duplicate keys fail |
| Cursor sync (frontend) | `src/services/cutover/sync.test.ts` (6): two independent sessions converge from one feed; multi-page updates and deletes; rejected checkpoint preserves the old position and forces resync; resync removes deleted mapped rows but keeps local drafts; embedded notebook entries hydrate parent-first; unmapped local rows survive snapshot replacement |
| Workspace context | `src/services/cutover/context.test.ts` (5): per-workspace client, id map, journal, and checkpoint keys; mutations write only to the active workspace; registry switching restores the correct checkpoint; mismatched factory rejected; empty id/URL rejected |
| Sync feed (backend) | `backend/tests/test_sync_integration.py` (5): cursor round-trip plus create/update/delete replay; snapshot rows and continuation cursor; `INVALID_CURSOR`; workspace isolation and foreign-path `404`; exactly the 20-path writable matrix with no `trash` |
| Reporting | `cutoverStatus()` returns `authority: "partial"` with the coverage summary; no "full authority" claim |

### Phase 8.1 WP-6 operational hardening tests

| Area | Evidence |
| --- | --- |
| Rate limiting (E-1) | `tests/test_rate_limit.py` (11): burst returns `429 RATE_LIMITED` with `Retry-After` and rate headers, health/readiness/OpenAPI/exempt paths/preflight bypass the limiter, unauthenticated requests are still bounded, disabled switch, per-key isolation, window reset, invalid store configuration |
| Trusted hosts (E-3) | `tests/test_trusted_host.py` (5): configured host accepted, unknown host `400`, wildcard pattern, empty list disables the check, rejected host still gets security headers |
| Security headers (E-4) | `tests/test_security_headers.py` (6): HSTS, `X-Content-Type-Options`, `X-Frame-Options`, CSP, referrer, permissions, and opener policy on 200/401/404; disable switches; docs UI keeps headers but skips the strict CSP |
| Request timeout (E-5) | `tests/test_request_timeout.py` (3): slow async handler returns `504 GATEWAY_TIMEOUT` problem; fast handler and default timeout unaffected |
| Database pool (E-6) | `tests/test_pool.py` (2) asserts configured size/overflow/recycle/pre-ping; `tests/test_pool_integration.py` (2) proves exhaustion times out and recovers and that overflow is usable |
| Consumer dedupe (E-7/E-8) | `tests/test_consumers_integration.py` (5): replay skipped, consumers independent, workspace scoping, handler failure rolls back the receipt, wrapped handler survives an outbox replay |
| Deployment checks (E-3/E-9) | `tests/test_deployment_checks.py` (7): trusted hosts and retention owner required in production, worker mode accepted, development permissive, app startup fails loud when retention has no owner |
| Audit cascade (E-10) | `tests/test_audit_append_only_integration.py` (5): trigger installed and enabled, update/delete rejected, actor delete succeeds without mutating the ledger, workspace delete is restricted, no user foreign keys remain |
| Retention | `tests/test_retention_integration.py` (+1): expired consumer receipts purged, fresh receipts retained |
| CORS evidence (E-2) | `tests/test_cors.py` (9, from WP-4) passed unchanged in the full run |

### Test files

| File | Tests | Coverage focus |
| --- | ---: | --- |
| `src/features/collaboration.test.ts` | 22 | Sharing roles/invitations/links, review lifecycle, comments/anchors, integrations/API keys/webhooks, import validation/duplicates/overwrite, trash restore/permanent delete/cleanup, member roles/invitations/last-owner |
| `src/features/phase6.test.ts` | 22 | Adapter validation/previews, JSON/ResearchOS parsing, duplicate precedence, import provenance, export formats, backup manifest/checksum, restore rollback/merge/clean, API-key expiry/usage, webhook deliveries/retries, provider connections/links/Drive metadata, palette commands |
| `src/features/phase7-1.test.tsx` | 18 | Quota/serialization/migration failure, project cascade/restore, backup completeness/secret exclusion, restore tamper/forward-version/schema/duplicate/cross-workspace/remap/merge/clean, viewer/editor/commenter permission matrix, workspace isolation, transport contract, skip-link/main landmark |
| `src/features/phase7-2.test.tsx` | 9 | CSV formula guard + round-trip, BibTeX round-trip, command-palette combobox/listbox semantics, reduced-motion class, paginated allow-listed project query, invalid sort rejection, viewer denial, foreign-workspace paper hiding/update rejection |
| `src/services/contracts/list-query.test.ts` | 10 | Defaults, sort/filter/search allow-list rejection, operator rejection, pagination caps, deterministic sort, equality/neq/in/contains operators, stable page metadata, empty result set |
| `src/lib/csv.test.ts` | 5 | Formula prefixes (`= + - @ tab CR`), ordinary text, quote doubling, guard/restore round-trip, CRLF rows |
| `src/features/insights/insights.test.ts` | 10 | Window presets/custom/invalid fallback, metrics/trends, mode balance, zero data, project filtering, current-state milestones, stalled-project rules |
| `src/features/templates/templates.test.ts` | 12 | Seed kinds/uniqueness, CRUD/persistence, system protection, validation, project/notebook derivations, grouping, prefill mappers |
| `src/features/getting-started/getting-started.test.ts` | 5 | Zero/partial/complete states, dismissal, counts from the seeded database |
| `src/components/navigation/shortcuts.test.ts` | 9 | Shortcut groups, editable-target detection, help key, g-prefix routes, duplicate command IDs, Phase 5 commands, permission filtering |
| `src/features/reasoning.test.ts` | 7 | Experiments/runs and frozen parameters, hypothesis status/evidence counts, decision alternatives, snapshot immutability/export, history restore/versioning, diff helpers |
| `src/features/graph/graph.test.tsx` | 28 | Validation, layouts incl. 200 nodes, focus URL state, filters, NodeDetailPanel selection/detail, outline extraction/reorder, task tree rename/re-parent/cycles, file tree roll-ups/moves, graph API payloads, citation filtering |
| `src/features/research-log/research-log.test.ts` | 10 | CRUD, actor/workspace stamping, artifact resolution, activity event, persistence, filters, grouping, summaries, duration formatting, sort order |
| `src/lib/momentum.test.ts` | 8 | Day grid, bucketing, out-of-window entries, streak behavior, calendar weeks, intensity, local day keys |
| `src/features/feed/feed.test.ts` | 6 | Merge/dedupe with activity, newest-first sort, project/member/artifact/category/search filters, effective artifact type, grouping, momentum mapping |
| `src/lib/format.test.ts` | 5 | Date/number/byte/duration formatting |
| `src/features/demo-api.test.ts` | 4 | Local demo API flows and basic persistence |
| `src/services/identity/identity.test.ts` | 4 | Development principal/workspace, actor stamping, role permissions, assert/can behavior |
| `src/services/mock/storage.test.ts` | 9 | v8 seed shape, v1 → … → v8 migration preservation, v7 → v8 ownership/audit backfill and idempotency, reset |
| `src/features/notifications/notifications.test.ts` | 3 | Sort order, review seeds, unread counts, mark one/all |
| `src/features/auth/pages/login-page.test.tsx` | 3 | Login screen, validation, demo-workspace entry |
| `src/features/library/lib.test.ts` | 3 | Library helper behavior |
| `src/app/router.test.tsx` | 2 | Public and protected route behavior |
| `src/services/shadow/canonical.test.ts` | 9 | Identity/remap removal, date equivalence, array ordering, shared-key nested comparison, stable serialization |
| `src/services/shadow/compare.test.ts` | 8 | Content and natural-key pairing, missing/extra rows, field diffs, known exclusions, DATE values, microsecond timestamp keys |
| `src/services/shadow/client.test.ts` | 4 | GET-only surface, workspace header, pagination, stats, non-2xx and malformed payloads |
| `src/services/shadow/runner.test.ts` | 7 | Pass/fail conditions, server-error isolation, logging, budget, iteration dedupe, write-traffic failure, exclusions |
| `src/services/shadow/config.test.ts` | 6 | Flag disabled by default, incomplete configuration, explicit enablement, safe numeric defaults |
| `src/services/shadow/evidence.test.ts` | 1 (gated) | Real-server empty diff across all 20 collections, zero writes, within budget |

### Important assertions

- Edges that reference missing nodes or point at themselves are reported or pruned; duplicate node IDs fail validation.
- Every supported layout returns finite positions for every node; manual layout honours stored coordinates.
- The 200-node stress fixture is structurally valid and lays out all 200 nodes within a generous ceiling.
- `?focus=` is read on direct load, invalid IDs are removed safely with replace, user changes push history, back restores the previous focus, and clearing removes the parameter.
- Type/status/run filters and text search prune nodes and invalid edges.
- `NodeDetailPanel` renders the selected label, type/conclusion, status, metadata, artifact link, and related-node navigation; Escape calls close.
- Task rename persists, re-parent rejects self/descendant/cross-project/second-level parents, and failed re-parents leave the stored task intact.
- Outline extraction uses real headings, nesting by level, section moves preserve inline formatting, and moving a section inside itself is a no-op.
- File-tree folder sizes/counts roll up through descendants, orphans stay visible, and folder moves into self/descendants are rejected without changing storage.
- Graph API payloads from seeds are structurally valid; knowledge graphs use `links` only; citation payloads stay seed-centred.
- A v2 database upgrades to v3 with graph collections added and existing project/task/log records intact.
- New research log entries carry `actorId: "user_maya"` and `workspaceId: "ws_northlight"`.
- The feed shows a logged item once, even though an activity event backs it.
- `markAllRead` leaves zero unread notifications.
- Creating a run clones the experiment parameters, so editing the experiment afterwards does not change the run.
- Experiment and run status transitions reject disallowed moves.
- Hypothesis evidence counts group by supports/contradicts/neutral and evidence links resolve through the artifact resolver.
- Decision alternatives are validated and artifact links are restricted to the decision's project.
- Snapshot manifests are written once; later source edits do not change stored entries; export is real JSON with `schemaVersion: 1`.
- Restoring a version applies the structured snapshot, appends a new version, and leaves every earlier version intact.
- Table diff parsing ignores separator rows and reports added/removed/changed cells.
- Sharing materializes exactly one owner share, rejects duplicate people, and refuses to demote or remove the last owner.
- Pending share invitations reject a duplicate normalized email; cancelling flips status to `cancelled` and removes it from the pending view.
- Link sharing persists enablement, `view`/`comment` access, and expiry; the token is a `demo_share_*` string.
- Review creation rejects self-review and duplicate active requests; every transition follows `open → in_review → approved/changes_requested`; reopen returns to `in_review` and clears `completedAt`.
- Comment anchors require an existing notebook entry, finite non-negative positions, `to > from`, and a non-empty quote; graph-node comments use the node ID and carry no anchor.
- Resolving or reopening a reply is rejected; deleting a root removes its replies; authors cannot edit or delete another actor's comment unless they are the workspace owner.
- Demo integration connections store mock scopes and disconnect cleanly; a scope list cannot be empty.
- A demo API token is returned once, starts with `demo_not_a_real_key`, and the persisted database contains only its prefix and last four characters.
- Webhook creation requires `https://` and at least one event; the simulated test records `success` without a network call.
- Import validation detects duplicates by normalized DOI, then external provider ID, then normalized title + year; duplicate records are skipped unless `overwriteDuplicates` is explicitly true, and overwrite keeps the existing paper ID.
- Imported papers carry provenance (`source`, `sourceFile`, `importedAt`, `importJobId`, plus mapping, original values, and external ID when provided), and history records imported/skipped/failed counts.
- Soft deletion snapshots the artifact plus owned relationships; restore returns the same IDs, and permanent deletion removes only the trash snapshot.
- `cleanupExpired` removes items past `expiresAt` and leaves unexpired items intact.
- Member invitations reject existing active emails and duplicate pending invitations; resend increments a local counter without sending email.
- Member role changes and removals enforce owner-only permissions and last-owner protection; workspace queries exclude foreign members.
- Insights resolve 7/30/90-day windows, accept inclusive custom ranges, and fall back to 30 days with `fellBack: true` for reversed or unparseable dates.
- Research time, completed tasks, runs, and notebook entries count only records inside the window and project filter; previous-period values drive honest trends.
- Zero-data workspaces return `hasData: false`, zero metrics, an empty mode balance, a null run rate, and an all-zero funnel instead of fabricated values.
- Milestone results declare `historical: false` and produce eight weekly current-state points.
- Stalled projects include open projects at ≥14 days, exclude completed projects, ignore task-only churn, and respect the project filter.
- System templates ship for all four kinds with unique IDs and read-only flags; user templates persist, update, and delete.
- Template validation rejects names under 3 characters and descriptions under 10 characters; tags are trimmed and blanks removed.
- Project-derived templates omit collaborators/owner; notebook-derived templates copy entry titles but no note bodies.
- Grouping puts system templates before user templates in every kind; prefill mappers expose editable project/notebook/experiment values.
- Getting started starts at 0%, recalculates from real counts, marks 100% when all five records exist, and preserves dismissal without hiding completion.
- `isEditableTarget` recognises inputs, textareas, selects, and contenteditable elements; `?` only opens help when unmodified.
- Every `g`-prefix route is an in-app `/app` path; the command catalogue has no duplicate IDs, includes every Phase 5 command, and filters create actions by permission.
- v6 migration adds templates and `gettingStartedDismissedAt` without changing project, notebook, or research-log IDs; v5 → v6 and v4 → v5 → v6 both preserve records.
- Provider adapters validate required fields without network access; Zotero previews mark DOI matches as duplicates and label demo metadata.
- GitHub and Drive expose the expected capabilities; JSON wrappers (`data/payload` with `papers/library/items`) parse into records.
- A ResearchOS library export round-trips through `parseResearchOSExport`.
- Backup envelopes declare schema version 8 and a SHA-256 checksum equal to `sha256(JSON.stringify(payload))`; complete backups also include per-collection checksums and redaction metadata.
- Tampering with a backup payload makes `previewRestore` reject it, and the stored database is unchanged.
- Merge restore assigns new IDs and grows the project count; clean restore matches the backup’s exported project count.
- Demo API keys store expiry/usage metadata, return the token once, and the stored record never contains it.
- Simulated usage increments the counter and rejects revoked or expired keys; double revoke is rejected.
- Webhook test/retry append deliveries with typed payload envelopes; disabled webhooks cannot retry, and non-HTTPS edits are rejected.
- Provider connections persist only `secretLastFour`; Zotero import writes papers and a completed simulated sync job; GitHub links are unique and removable; Drive imports set `metadataOnly`.
- v6 → v7 adds integration/export/backup/webhook collections, backfills key metadata, and preserves project IDs.
- v7 → v8 backfills `workspaceId`/`createdBy`/`updatedBy` without changing IDs or existing provenance; re-running it is idempotent, and system templates remain global.
- Every Phase 6 command id is present exactly once and data commands are permission-gated; restore requires `data:restore`.

### Phase 7.1 assertions

- A quota failure throws `StorageQuotaError`, and `localStorage` still holds the previous serialized database.
- A circular database throws `SerializationError`; a v7 → v8 migration write failure throws `MigrationError` and leaves the stored v7 document intact.
- Project deletion moves project-owned experiments, hypotheses, evidence, decisions, snapshots, runs, versions, and reviews into one Trash item; notebooks/papers/files/folders are unlinked; restore re-inserts the owned records and re-links shared artifacts.
- A workspace backup contains exactly the 38 `FULL_BACKUP_COLLECTIONS`, marks `complete: true`, lists `EXCLUDED_COLLECTIONS`, and never contains `user`, `workspace`, `analytics`, or `preferences`.
- Credential-shaped fields are stripped, and the manifest records the excluded field name.
- Tampered payloads, forward schema versions, empty titles, and duplicate IDs are rejected; the stored database is unchanged.
- Foreign-workspace backups are rejected unless `remapWorkspace: true`; remapped restores move records into the active workspace.
- Merge assigns new IDs and remaps nested `projectId`/experiment references; clean restore replaces only backed-up collections and keeps workspace/user/preferences.
- Viewers cannot create projects; commenters can post comments but cannot resolve them; editors can export but cannot restore.
- Foreign-workspace projects/tasks are excluded from scoped reads, search, and dashboard stats, and updates throw `WorkspaceScopeError`.
- `transport` exposes `kind: "local"`, `apiVersion: "v1"`, `/api/v1`, and reads/writes through one contract.
- `AppShell` renders a skip link to `#main` and the routed content is inside the `main` landmark.

### Phase 7.2 assertions

- CSV export prefixes `=`, `+`, `-`, `@`, tab, and carriage-return cells with a single apostrophe; import strips only that guard, so `=cmd|' /C calc'!A0` round-trips to the original title while `O'Brien` is unchanged.
- Ordinary quoted/comma titles round-trip byte-for-byte through CSV; BibTeX preserves title, author, and year.
- The command palette exposes `role="combobox"` with `aria-controls`/`aria-expanded`, a labelled `role="listbox"`, `role="option"` children with `aria-selected`, and an `aria-activedescendant` that follows ArrowDown.
- The reduce-motion preference toggles `document.documentElement.classList` to `reduce-motion`; CSS and the `AppShell` page transition both honour it.
- `projectsApi.listPage` sorts and paginates through the allow-listed contract; an unknown `sortBy` (`createdBy`) throws `ValidationError`.
- A viewer is denied `libraryApi.create` at the service boundary; a foreign-workspace paper is excluded from `listPage` and rejected on update with `WorkspaceScopeError`.
- `list-query` rejects unsupported sort/filter fields, unsupported operators, out-of-range page sizes, and search without searchable fields; sorting is stable and empty results report `totalPages: 0`.

---

## 4. Browser smoke test — Phase 6

Performed against the Vite dev server at `http://127.0.0.1:5173` on December 3, 2026, signed in through **Open demo workspace** (`ws_northlight`, database v7, 656 px embedded width). The browser had already been used for earlier phases; the workspace was not reset.

### Data & exports — `/app/settings/data`

- The page loaded with Export / Backup / Restore / History tabs and the “Local demo · no cloud upload” banner.
- **Export:** “Export JSON” produced a real download named `researchos-workspace-2026-12-03.json` (151,951 bytes) and a toast reporting **173 records**.
- **Backup:** “Create backup” produced `researchos-workspace-2026-12-03.json`, a v7 manifest with **172 records**, and a SHA-256 checksum preview. The manifest appeared under Recent backup manifests.
- **History:** both export jobs appeared with scope, format, byte size, and checksum prefix.
- **Restore:** the tab rendered the checksum explanation and a JSON-only file input. A full UI restore was not performed because the automated suite covers checksum rejection, merge, clean restore, and rollback.

### Integrations — `/app/settings/integrations`

- All five providers rendered with correct demo labels: Zotero/ORCID/Drive/GitHub were “Configuration required”, Slack was “Not connected”, and the page stated that nothing contacts a real provider.
- Configuring Zotero with a demo key, library ID `1234567`, and “User library” produced **Connected (demo)**.
- The stored connection contained `config.libraryId`, `config.libraryType`, `__secretLastFour: "1234"`, and `secretLastFour: "1234"`. The full key string was **not** present anywhere in `localStorage`.
- “Manage & preview” loaded four demo Zotero references and four collections with an explicit “Simulated preview from bundled demo data” note.
- **API key:** created “Browser verified key” with the `papers:read` scope. The one-time reveal showed `demo_not_a_real_key_token_…`; the persisted record contained only prefix/last four, expiry metadata, and usage counters. The full token was absent from storage.
- **Usage:** “Simulate use” incremented `usageCount` to 1 and stamped `lastUsedAt`, with a toast stating no request was made.
- **Webhook:** “Test (simulated)” created a `simulated_success` delivery with `responseStatus: 200` and a typed payload containing `"simulated": true`. The URL was never contacted.

### Command palette and project detail

- `Ctrl+K`, then typing `export`, showed **Data & integrations** with “Export workspace” and the **Data & exports** navigation item.
- Choosing “Export workspace” navigated to `/app/settings/data?tab=export`, confirming deep-link handling.
- Project detail (`/app/projects/proj_cortical`) rendered the new **Linked repositories** card with its empty state and “Manage” link.
- No console errors were recorded on any of the checked Phase 6 surfaces.

### Demo artifacts left by this smoke test

- One Zotero demo connection, one demo API key, two export history rows, one backup manifest, and one simulated webhook delivery. These are local demo records; no seeded or pre-existing record was replaced or reset.

---

## 5. Browser smoke test — Phase 5

Performed against the Vite dev server at `http://127.0.0.1:5173` on December 2, 2026, signed in through **Open demo workspace** (`ws_northlight`, database v6, 656 px embedded width).

### Insights — `/app/insights`

- 30-day default loaded with 28h 35m research time, 5 completed tasks, 13 runs, and 6 notebook entries; every value matched the seeded records.
- `7 days` switched the summary to “Last 7 days”; `90 days` and `Custom` changed the window label.
- Reversed custom dates (`2026-12-20` → `2026-12-01`) showed “The custom dates were invalid, so the last 30 days are shown.” and fell back to 30 days.
- Project filter to “Cortical Dynamics of Working Memory” changed the metrics to 9h 50m, 1 task, 7 runs, and 2 notebook entries.
- Filtering to “Quantum Error Correction Benchmarks” over 7 days showed the exact copy “Not enough data yet for this range.”
- `Reset filters` returned to 30 days and All projects.
- Stalled projects listed `Antimicrobial Resistance Surveillance` with “16 days ago” and 16 days stalled.
- Charts exposed `role="img"` labels (for example, “Mode balance: Reading 3h 35m, …”, “Run success rate. 6 succeeded and 0 failed runs.”).
- No console errors.

### Templates — `/app/templates`

- 11 system templates rendered across four tabs: Projects 3, Notebooks 3, Protocols 3, Experiments 2.
- “Use template” on “Exploratory pilot” opened the existing create-project dialog with “Prefilled from the ‘Exploratory pilot’ template” and editable title/description/objectives/tags.
- Project detail → More actions → Save as template opened the dialog prefilled from the project; saving produced a toast and persisted the user template.
- The user template appeared under Projects with a “Yours” badge and a named delete button; system cards exposed only “Use template”.
- Delete showed a named confirmation; confirming removed the template from both the UI and `localStorage`.
- Notebook editor → More actions → Save as template opened the same dialog prefilled from the notebook.
- No console errors.

### Getting Started and shortcuts

- Dashboard checklist showed 5/5 complete and “Every step is complete.”
- Dismissing showed “Getting started checklist hidden.”; the state survived a reload.
- “Restore checklist” brought the full checklist back.
- `?` opened the sheet, Escape closed it, and focus returned to the “Help and keyboard shortcuts” button.
- `?` and `c` were ignored inside the TipTap contenteditable editor.
- `g` then `i` navigated to `/app/insights`.
- `+`, `-`, and `0` changed the React Flow viewport while the project graph was mounted.
- The sheet exposed Navigation / Create / Editing / Graphs groups and a labelled dialog description.

### Command palette

- `Ctrl K` opened the palette with the existing search input and workspace results.
- Navigating to Templates closed the palette and routed to `/app/templates`.
- “Show keyboard shortcuts” closed the palette and opened the shortcut sheet.
- “Toggle theme” switched the document to dark and closed the palette.
- Create actions remained present for the owner and are filtered by permission in the pure catalogue test.

### Responsive and console

- Dashboard, Insights, Templates, project detail, notebook editor, and Research Log had no page-level horizontal overflow at 656 px.
- No console errors on any of those routes.
- 390/768/1280 px emulation remains unavailable in this harness; responsive layout was verified through the existing breakpoint classes and the 656 px pass.

---

## 6. Browser smoke test — Phase 4

Performed against the Vite dev server at `http://127.0.0.1:5173` on December 2, 2026, signed in through **Open demo workspace** (`ws_northlight`, database v5).

### Sharing

| Check | Result |
| --- | --- |
| People tab | Pass; owner first, role select, pending list |
| Invite by email | Pass; invited a new email, duplicate submission rejected |
| Pending invitation | Pass; appeared with role and age; cancel removed it from pending |
| Role change | Pass; persisted through reload |
| Remove confirmation | Pass; named the person before removal; last owner protected |
| Link tab | Pass; enable/disable, view/comment access, expiry options persisted |
| Copy demo link | Pass; clipboard/fallback path and “Copied” feedback |
| Console | No errors |

### Reviews

| Check | Result |
| --- | --- |
| Tabs | Pass; Assigned / Requested by me / Completed with counts |
| Request review | Pass; modal opened from the notebook editor; reviewer selected; message required |
| Created review | Pass; appeared as `open` for the selected reviewer |
| Start / approve | Pass; `open → in_review → approved`; timestamps and notifications updated |
| Reopen | Pass; approved review returned to `in_review` |
| Side panel | Pass; `?review=<id>`, requester/reviewer, message, preview, discussion |
| Activity/notification | Pass; review events appeared in both surfaces |
| Console | No errors |

### Comments

| Check | Result |
| --- | --- |
| Notebook thread | Pass; root comment created, reply added, resolved, reopened, deleted |
| Delete-own | Pass; author removal also removed replies |
| Graph node comments | Pass; node-scoped sheet showed the seeded node comment and stayed scoped by node ID |
| Review discussion | Pass; comments attached to the review artifact |
| Text-selection action | Service path covered by tests; the floating TipTap action could not be triggered by synthetic browser selection (harness limitation) |
| Console | No errors |

### Import

| Check | Result |
| --- | --- |
| Source step | Pass; BibTeX, CSV, demo Zotero, and folder fallback cards |
| Real BibTeX upload | Pass; local parse reported 2 records, 5 columns, 303 B |
| Mapping | Pass; title/authors/year/journal/DOI auto-mapped; title required |
| Validation | Pass; 2 detected, 2 valid, 0 invalid, 0 duplicates |
| Import | Pass; 2 imported, 0 skipped, 0 failed; summary and provenance written |
| Library | Pass; imported papers appeared in the library |
| History | Pass; job listed as completed with counts and timestamp |
| Console | No errors |

### Trash

| Check | Result |
| --- | --- |
| Seeded item | Pass; 1 item with type, project, deletion date, deleter, and retention |
| Restore | Pass; item returned to the live collection with its original ID |
| Move to Trash | Pass; removing an imported paper from the library created a trash snapshot |
| Permanent delete | Pass; confirmation named the paper, then removed only the trash entry |
| Cleanup | Runs on page load; expired-item path covered by tests |
| Console | No errors |

### Members

| Check | Result |
| --- | --- |
| Roster | Pass; 6 members, 1 owner, roles and joined dates |
| Invite modal | Pass; email + role; created a pending invitation |
| Resend | Pass; `resendCount` incremented with no email |
| Cancel | Pass; confirmation cancelled the invitation and removed it from pending |
| Role change | Pass; persisted through reload |
| Remove confirmation | Pass; named the member and stated artifacts remain |
| Last-owner / self-removal | Protected by the service and reflected in disabled controls |
| Console | No errors |

### Integrations

| Check | Result |
| --- | --- |
| Provider cards | Pass; Zotero, ORCID, Google Drive, GitHub, Slack, Webhooks, API keys |
| Connect (demo) | Pass; confirmation listed purpose, data access, and mock scopes; connection persisted |
| Manage scopes | Pass; save required at least one scope |
| Disconnect | Pass; confirmation removed the demo connection only |
| API key | Pass; token shown once with `demo_not_a_real_key_…`; storage contained only prefix + last four |
| Webhook test | Pass; “Test (simulated)” recorded `success` and a timestamp with no network request |
| Console | No errors |

### Integration surfaces and regression

| Check | Result |
| --- | --- |
| Sidebar | Pass; Manage (Reviews, Import, Trash) and Settings (Members, Integrations) groups |
| Command palette | Pass; Phase 4 navigation entries present |
| Notifications | Pass; share, review, comment, integration, import, member kinds rendered |
| Activity | Pass; Phase 4 categories and events recorded |
| Phase 1–3 routes | Pass; dashboard, projects, notebooks, library, files, feed, graph, reasoning, snapshots, settings loaded without console errors |
| Console errors | None across the five new routes or modified artifact surfaces |

### Responsive and harness limitations

| Check | Result |
| --- | --- |
| Page-level overflow | No horizontal document overflow at the embedded width (656 px, below the 768 px breakpoint) on Reviews, Import, Trash, Members, or Integrations |
| Wide tables | Member and integration tables scroll inside their cards |
| 390 / 768 / 1280 px | Not available: the embedded browser keeps `window.innerWidth` at 656 px regardless of `window.resizeTo` |
| Text-selection comment action | Not triggerable with synthetic ProseMirror selection; anchored-comment validation is covered by `collaboration.test.ts` |

---

## 7. Browser smoke test — Phase 3

Performed against the Vite dev server at `http://localhost:5173` on November 24–25, 2026.

### Experiments and runs

| Check | Result |
| --- | --- |
| Experiments table | Pass; 8 seed rows, search/project/status/sort controls, table/grid toggle |
| Create experiment | Pass; Zod validation blocked empty parameters, then a valid experiment was created |
| Detail tabs | Pass; Overview, Runs (2), Parameters (3), Artifacts (3), Notes |
| Run lifecycle | Pass; allowed-next text and transitions for queued/running/succeeded/failed |
| Immutable parameters | Pass; run detail shows the frozen parameter snapshot |
| Expandable run rows | Pass; logs, parameters, artifacts, timestamps |
| Reproduce dialog | Pass; explicit mock copy: no computation, no worker, no new run |
| Experiment history | Pass; v1/v2, Current badge, +1/−1 diff, Text/Markdown/Table modes |
| Experiment status | Pass; invalid transitions rejected; status changes recorded in activity |

### Hypotheses and evidence

| Check | Result |
| --- | --- |
| Four columns | Pass; Proposed/Testing/Supported/Refuted with counts |
| Drag persistence | Pass; card moved to Testing, stored status `testing`, columns 0/4/5/0 |
| Side panel | Pass; question, statement, project, linked experiment, counts, timestamps |
| Add evidence | Pass; form added a supporting entry and incremented the supporting count |
| Artifact link | Pass; project-scoped artifact selector populated |
| Final promotion | Pass; Promote to Supported opened a confirmation alert naming the consequence |
| Activity/notification integration | Pass; “added supporting evidence”, “marked a hypothesis supported”, “Evidence recorded”, “Hypothesis supported” |

### Decisions

| Check | Result |
| --- | --- |
| Project grouping | Pass; 4 cards across project sections |
| Detail panel | Pass; `?focus=dec_ica_components`, context, decision, alternatives, linked artifacts, owner, timestamps |
| Edit modal | Pass; prefilled fields, dynamic alternative rows, project-scoped artifact suggestions |
| Status controls | Pass; Proposed/Accepted/Superseded available |

### Snapshots

| Check | Result |
| --- | --- |
| Grouping and list | Pass; 3 seeded snapshots under their projects |
| Detail manifest | Pass; 4 entries with type, revision, selected time |
| JSON export | Pass; captured `application/json` blob with schema/version, snapshot, project, manifest, and notice |
| Create snapshot | Pass; 10 selected artifacts, created and persisted |
| Delete confirmation | Pass; alert named the snapshot and manifest count; deleting removed only the snapshot |

### History and diff

| Check | Result |
| --- | --- |
| Notebook history | Pass; v1/v2, Current badge |
| Notebook restore | Pass; v1 restored, v3 created, v1/v2 preserved, editor content updated |
| Project history | Pass; v1/v2, Current badge |
| Compare gating | Pass; Compare enabled at 2 selections, Restore only at 1 historical version |
| Diff modes | Pass; Text/Markdown/Table toggles, +1/−1, removed/added lines |
| Drawer close | Pass; Radix close button and Escape close the drawer |

### Command palette and navigation

| Check | Result |
| --- | --- |
| New experiment | Pass; opened ExperimentModal |
| New hypothesis | Pass; opened hypothesis modal |
| New decision | Pass; opened DecisionModal |
| Create snapshot | Pass; opened SnapshotModal with project candidates |
| Sidebar entries | Pass; Experiments/Hypotheses/Decisions under Workspace, Snapshots under Insights |
| Project DAG node action | Pass; selected experiment node and “Open experiment” navigated to `/app/experiments/exp_cortical_cohort_a` |

### Phase 1/2 regression and console

| Check | Result |
| --- | --- |
| Dashboard, Projects, Project detail | Pass |
| Tasks, Notebooks, Notebook editor | Pass |
| Library, Files | Pass |
| Feed, Activity, Notifications | Pass; feed showed 45 events after reload, including Phase 3 activity |
| Knowledge Graph, Project DAG, Project Tree | Pass; DAG 25 nodes including reasoning records |
| Research Log, Settings | Pass |
| Console errors/warnings | None on Experiments, Experiment detail, Hypotheses, Decisions, or Snapshots |

### Responsive checks

| Width | Result |
| --- | --- |
| 390 px | Zero horizontal overflow on Experiments, Experiment detail, Hypotheses, Decisions, Snapshots after adding `relative` to table wrappers |
| 768 px | Zero horizontal overflow on the same routes |
| 1280 px | Zero horizontal overflow; desktop sidebar visible |

The `relative` fix was required because `sr-only` table captions/actions are absolutely positioned; without a positioned scroll wrapper they escaped the table and expanded the document width.

### Accessibility

| Check | Result |
| --- | --- |
| Lighthouse — Experiments | 0.96 accessibility, 1.0 best practices |
| Lighthouse — Hypotheses | 0.96 accessibility |
| Lighthouse — Decisions | 0.95 accessibility |
| Lighthouse — Snapshots | 0.95 accessibility |
| Remaining findings | Shared muted-text contrast (4.48 vs 4.5), avatar-initial contrast, and accessible-name mismatch on the global search/profile triggers |
| Dialog focus | Experiment modal focused the title input; Escape closed it with a real keydown |
| Keyboard labels | Kanban cards, history checkboxes, run expanders, and diff mode buttons expose labels/pressed state |

---

## 8. Browser smoke test — Phase 2 (historical)

Performed against the Vite dev server at `http://localhost:5173` on November 23, 2026.

### Project DAG — `/app/projects/proj_cortical/graph`

| Check | Result |
| --- | --- |
| Hypothesis → experiment → run DAG renders | Pass; 25 nodes: 1 project, 4 hypotheses, 4 experiments, 7 runs, 1 decision, 1 notebook, 3 papers, 4 datasets |
| All four layouts | Pass; each renders 25 nodes |
| Minimap toggle | Pass |
| Zoom in/out and fit | Pass; wheel zoom reported `scale(1.39474)` |
| Show/hide runs | Pass; 25 → 18 → 25 |
| Reset view | Pass |
| Singular/plural counts | Pass; “1 project / 1 notebook / 1 decision” |
| Type/status filters | Pass (filters popover; Reset restores) |
| Node selection + details panel | Pass |
| Snapshot modal | Pass; opens, closes, Escape restores focus to “Save snapshot” |
| PNG export | Pass; downloaded `cortical-dynamics-of-working-memory-graph.png`, 82 KB, `image/png` |

### Project Tree — `/app/projects/proj_cortical/tree`

| Check | Result |
| --- | --- |
| Project → milestone → task → subtask rows | Pass; three levels visible |
| Expand/collapse | Pass |
| Select task and open details | Pass |
| Mark complete / reopen | Pass; persisted through reload |
| Inline rename | Pass; double-click/pencil, saved and persisted; Escape reverted |
| Drag re-parent between milestones | Pass; “Task moved” and order persisted; reverted to original order |
| Drop task onto project root | Pass; invalid target prevented with no toast or move |
| Rename dialog Escape | Pass; focus restored to pencil trigger |

### Notebook Outline — Notebook Editor right rail

| Check | Result |
| --- | --- |
| Extracts real TipTap headings | Pass; 3 headings initially |
| Nested collapsible tree | Pass |
| Click-to-scroll | Pass; “Parameters” became active and `scrollY` changed |
| Live sync | Pass; heading count updated to 4 after editing |
| Drag reorder | Pass; moved before “Parameters”, formatting preserved, autosave persisted |
| Empty state | Pass; “No headings yet” |
| Collapse/expand rail | Pass |
| Hidden below `lg` | Pass; verified by temporarily forcing display at 656 px then removing the override |

### File Tree — File Manager left rail

| Check | Result |
| --- | --- |
| Folder expand/collapse | Pass |
| Drag file between folders | Pass; moved to Figures and back to root |
| Folder size roll-up | Pass; Figures showed 7 MB |
| Folder rename | Pass; persisted then reverted |
| Create/delete folder | Pass; temporary folder created and removed |
| Move folder to project | Pass; `proj_cortical`, then Unlinked |
| Invalid folder-into-descendant move | Pass; `dropEffect: "none"`, no move |
| Missing parents / empty tree | Pass; tree stays usable |

### Citation Graph — `/app/library?tab=graph`

| Check | Result |
| --- | --- |
| Seed neighbourhood radius 1 | Pass; 3 of 3 papers |
| Seed click opens paper detail | Pass; existing sheet opened with `?paper=paper_3` |
| Radius 2 | Pass; 4 papers incl. one reference-only node |
| “Only in my library” | Pass; 3 of 4 |
| Year range filter | Pass; 2025 → 2019 produces the empty-filter state |
| Reset filters | Pass; returns to 1 hop / 3 of 3 |
| Change seed paper | Pass; re-centred on Theta–gamma (4 of 4) |
| Topic filter | Pass; Oscillations → 2 of 4 |
| Layout selector | Pass; Radial applied |
| Loading state | Present in code and exercised on navigation between tabs; not held open for screenshots |
| Error state | Shared query error path; not forced during this smoke run |

### Knowledge Graph — `/app/knowledge`

| Check | Result |
| --- | --- |
| Graph renders from `links` | Pass; 28 nodes, six types (project, hypothesis, decision, notebook, paper, dataset) |
| Project filter | Pass; Single-Cell Atlas → 5 nodes |
| Node-type filter | Pass; Papers off → 21, back on → 28 |
| Layout selector | Pass; four options, same canvas as project DAG |
| Shared detail panel | Pass; notebook details incl. owner, tags, metrics |
| Direct `?focus=` load | Pass; panel opened for `notebook:nb_gut_inventory` |
| Reload with focus | Pass; selection restored |
| Invalid focus | Pass; `?focus=ghost-node` and an unknown paper ID were cleaned with no error |
| Clear focus | Pass; close removes the parameter |
| Escape/focus restore | Pass; filters popover closed and returned focus to “Filters” |
| Empty-state copy | Verified in code; not reachable with seeded links without deleting data |

### Phase 1 regression

| Check | Result |
| --- | --- |
| Today dashboard | Pass; all sections and counts |
| Research Log | Pass; summary cards, chart, entries |
| Research Feed | Pass; 42 events (26 log + 16 activity), filters and sections |
| Notifications popover | Pass; unread count and items |
| Quick Capture (`C`) | Pass; dialog opens, Escape closes |
| Sync Indicator | Pass; all four simulator states |
| Create menu / command palette | Pass; Phase 2 entries present, Phase 1 entries intact |
| Console errors | None on the exercised routes |

### Responsive checks

The embedded browser’s direct viewport is 656 CSS px (DPR 1.5). Tablet (900 px) and desktop (1280 px) layouts were rendered with same-origin iframes, which evaluate their own media queries.

| Width | Result |
| --- | --- |
| 656 px (mobile) | Sidebar hidden behind nav trigger; zero horizontal overflow on Today, Project DAG, Project Tree, Knowledge Graph, Files, Library citation tab, Notebooks, Feed |
| 900 px (tablet) | Sidebar hidden, nav trigger visible (`flex`); zero horizontal overflow on the same eight routes; outline rail hidden |
| 1280 px (desktop) | Sidebar visible at 260 px, nav trigger hidden (`none`); zero horizontal overflow; Project DAG 25 nodes, Knowledge Graph 28, citation graph 3; notebook outline rail visible |

This is not a device-lab run; dark mode and touch interactions were not re-tested in Phase 2.

### 200-node stress result

`buildStressGraph(200)` (200 nodes, 228 edges) was laid out five times per layout inside the live browser page:

| Layout | Runs (ms) | Result |
| --- | --- | --- |
| `dagre-lr` | 86.9, 82.3, 58.1, 55.7, 49.7 | 200 finite positions |
| `dagre-tb` | 49.1, 48.1, 48.0, 69.4, 57.5 | 200 finite positions |
| `radial` | 1.5, 0.4, 0.4, 0.3, 0.1 | 200 finite positions |

This measures layout computation only. No FPS or render-throughput claim is made.

---

## 9. Manual QA checklist

### Routes

- [x] `/app` (Today)
- [x] `/app/log`
- [x] `/app/feed`
- [x] `/app/notifications`
- [x] `/app/projects/proj_cortical/graph`
- [x] `/app/projects/proj_cortical/tree`
- [x] `/app/knowledge`
- [x] `/app/library?tab=graph`
- [x] `/app/files`
- [x] `/app/notebooks/nb_cortical_analysis`
- [x] `/app/experiments`
- [x] `/app/experiments/exp_cortical_cohort_a`
- [x] `/app/experiments/exp_heat_calibration?tab=runs`
- [x] `/app/hypotheses`
- [x] `/app/decisions?focus=dec_ica_components`
- [x] `/app/snapshots`
- [x] `/app/insights`
- [x] `/app/templates`
- [x] `/app/reviews`
- [x] `/app/import`
- [x] `/app/trash`
- [x] `/app/settings/members`
- [x] `/app/settings/integrations`
- [ ] Re-check every Stage 1 route after final approval: projects list/detail, tasks, notebooks list, library list, activity, settings, onboarding
- [ ] 404 route
- [ ] Direct URL reload on each route in production preview

### Graph canvas and project DAG

- [x] Custom node cards with type icon, label, status
- [x] Hover elevation and visible focus ring
- [x] Focus dims unrelated nodes
- [x] Directional arrows; dashed `cites`
- [x] Hover-only edge labels
- [x] Zoom in/out, fit, reset, minimap toggle
- [x] All four layouts
- [x] Type/status filters and show/hide runs
- [x] Selection updates URL and detail panel
- [x] Invalid `?focus=` cleaned safely; back/forward restores valid focus
- [x] PNG export
- [x] Snapshot placeholder open/close and focus restore
- [x] Experiment/run node actions navigate to real destinations

### Project tree

- [x] Three-level tree and unassigned tasks
- [x] Expand/collapse
- [x] Inline rename (save, Escape)
- [x] Drag re-parent and reload persistence
- [x] Invalid/circular drop prevented
- [x] Status complete/reopen
- [ ] Create/delete task from the tree (not in Phase 2 scope)
- [ ] Keyboard-only drag alternative

### Notebook outline

- [x] Extraction from live document
- [x] Nested tree, collapse/expand
- [x] Click-to-scroll
- [x] Live sync
- [x] Drag reorder + autosave persistence
- [x] Empty state
- [x] Hidden below `lg`

### File tree

- [x] Folder expand/collapse
- [x] Drag file/folder; roll-ups
- [x] Rename, create, delete
- [x] Move to project / unlink
- [x] Invalid descendant move prevented
- [ ] Upload into a specific folder from the tree (existing upload flow unchanged)
- [ ] Multi-select drag

### Citation and knowledge graphs

- [x] Radius 1/2, seed change
- [x] Year range, library-only, topic filters
- [x] Empty-filter state + reset
- [x] Paper sheet opens from a node
- [x] Knowledge project/type filters
- [x] Shared detail panel and artifact link
- [x] URL focus load/reload/invalid/clear
- [ ] Forced API error state
- [ ] Empty knowledge graph with seeded links removed
- [ ] Citation labels on touch devices

### Experiments, runs, hypotheses, decisions, snapshots

- [x] Experiments search/filter/sort and table/grid toggle
- [x] Create/edit experiment with key/value parameters and validation
- [x] Detail tabs and experiment status transitions
- [x] Run lifecycle, frozen parameters, logs, artifacts, expandable rows
- [x] Reproduce dialog states it is a mock operation
- [x] Hypothesis drag persistence and menu movement
- [x] Evidence form with stance and artifact link; counts update
- [x] Final promotion confirmation
- [x] Decision detail/edit, dynamic alternatives, artifact suggestions
- [x] Snapshot create, detail manifest, JSON export, delete confirmation
- [x] Notebook and project history/compare/restore
- [x] Command palette quick actions
- [ ] Delete an experiment/decision from the UI (API supports it; destructive UI is limited)
- [ ] Reorder Kanban columns with a keyboard-only alternative
- [ ] Force a run failure and inspect the failed log path

### Collaboration, import, and trust

- [x] Share dialog People/Link tabs and role changes
- [x] Share invitation duplicate rejection and cancel
- [x] Link sharing access/expiry and demo-link copy
- [x] Last-owner protection on shares
- [x] Review tabs, request modal, lifecycle, reopen, and discussion
- [x] Notebook and graph-node comment threads, resolve/reopen/delete-own
- [x] BibTeX upload, mapping, validation, import, provenance, and history
- [x] Duplicate detection and explicit overwrite confirmation
- [x] Trash restore, bulk selection, permanent delete confirmation, and 30-day copy
- [x] Member invite, resend, cancel, role change, and removal confirmation
- [x] Demo integration connect/manage/disconnect and mock scopes
- [x] API key shown once with prefix/last-four persistence only
- [x] Webhook simulated test with no network request
- [x] Phase 4 activity and notification events
- [ ] Real OAuth, email delivery, or webhook delivery (deferred to backend)
- [ ] Server-side import worker and scheduled trash cleanup (deferred)

### Insights, templates, and productivity

- [x] Insights 7/30/90/custom filters and reset
- [x] Invalid custom dates fall back with a visible message
- [x] Project filter recalculates every metric and chart
- [x] Exact empty copy “Not enough data yet for this range.”
- [x] Four stat cards with real values, trends, and labelled sparklines
- [x] Mode balance, milestone current-state, demo funnel, run success, and stalled table
- [x] Stalled projects require ≥14 days of no research activity
- [x] Templates tabs, counts, system badges, and SVG previews
- [x] Use Template opens the matching create dialog with editable prefill
- [x] Save as Template from project detail and notebook editor
- [x] System templates cannot be edited or deleted; user templates can
- [x] Delete confirmation names the template
- [x] Getting started recalculates from real records; dismiss and restore persist
- [x] `?` opens/closes the shortcut guide outside text entry and restores focus
- [x] `g`-prefix navigation and graph `+`/`-`/`0`
- [x] Command palette Insights, Templates, Shortcuts, Create Snapshot, Today’s Log, Feed, Knowledge Graph, and Toggle Theme
- [x] No duplicate command IDs; create actions are permission-aware
- [ ] 390/768/1280 px emulation (unavailable in this harness)
- [ ] Historical milestone burn-down (requires milestone history; intentionally not claimed)

### Phase 1 flows

- [x] Today sections
- [x] Research Log create via `C`
- [x] Feed filters and day drawer
- [x] Notification tabs and review deep link
- [x] Sync simulator states
- [ ] Edit/delete a research log entry
- [ ] Quick Capture ignored while typing / with modifiers / while a dialog is open
- [ ] Mark one/all notifications read from the inbox

### Accessibility and theme

- [x] Keyboard-reachable graph nodes (`role="button"`, Tab, Enter/Space)
- [x] aria-labels include label/type/status
- [x] Escape closes overlays and restores focus (details, snapshot, rename, filters)
- [x] No color-only meaning (icons + text in legend and status)
- [x] History checkboxes and diff modes expose labels/pressed state
- [x] Modal focus lands on the first field
- [ ] Full keyboard-only pass across every new control
- [ ] Dark mode on all new surfaces
- [ ] Screen-reader pass on graph canvas and Kanban drag

Unchecked items are intentional follow-ups, not known failures.

---

## 10. Test data and isolation

- Automated tests remove `researchos.demo.db.v1` in `beforeEach` for database-sensitive suites.
- `loadDatabase()` seeds a fresh v8 database on first read.
- Storage migration tests construct legacy v1/v2/v3/v4/v5/v6/v7 objects, write them, then assert preservation after reload, including the v4 → v5 → v6, v6 → v7, v7 → v8, and full v1 → v8 additions.
- Tests use an injectable static identity provider for viewer/editor/commenter checks; production still resolves the single owner and the injection entry point is disabled outside the test runner.
- Graph tests create deterministic fixtures for nodes/edges/tasks/folders rather than depending on seed counts.
- Browser smoke mutations were reverted where practical: file/folder moves, folder rename, tree task order/name, and notebook entry content were restored; temporary folders were deleted. Phase 6 smoke artifacts (demo connection, demo key, export/backup manifests, simulated delivery) were intentionally left in the local demo database; no seeded record was replaced.
- Mock latency is disabled in test mode to keep suites fast and deterministic.

---

## 11. Known gaps

1. **No automated E2E suite.** Phase 3–6 interactions are covered by manual browser smoke tests plus unit/integration tests. Playwright is the recommended addition.
2. **No visual regression tests.** Graph cards, Kanban columns, dialogs, and dark-mode rendering are not snapshot-tested.
3. **No device-lab run.** Phase 3 used same-origin iframes for 390/768/1280 px. Phase 4 could not be re-verified at those widths because the embedded browser fixes content at 656 px; page-level overflow was checked at 656 px only.
4. **No FPS measurement.** The 200-node result is layout time only; render throughput is not profiled.
5. **No graph-authoring tests.** There is no write API for graph nodes/edges yet.
6. **Storage-quota simulation is covered at the storage layer.** The quota, serialization, read-back, and migration-failure branches are tested in `phase7-1.test.tsx`; the UI toast path is not forced end-to-end.
7. **No forced API-error UI test.** Graph/reasoning/collaboration query errors use the shared error path but were not forced during the smoke run.
8. **Notification generation is tested indirectly.** Phase 3 and Phase 4 mutations create notifications; the notification helpers themselves remain seed-tested.
9. **Cross-workspace scoping now has dedicated tests.** `phase7-1.test.tsx` creates foreign projects/tasks and verifies scoped reads, search, dashboard stats, and mutation rejection. Other collections are covered by the shared guards but not each with a foreign fixture.
10. **Document restore untested.** The contract accepts `document`, but no document editor exists.
11. **Binary snapshot export untested.** Export is a metadata manifest only.
12. **Phase 4 external behavior is simulated by design.** No email, OAuth exchange, provider sync, webhook delivery, or usable credential exists, so those paths cannot be end-to-end tested yet.
13. **Synthetic text selection is unsupported.** The floating TipTap comment action could not be triggered through the automation harness; anchored-comment validation is covered by `collaboration.test.ts`.
14. **Phase 4 error states are service-tested, not UI-forced.** Expired links, failed import rows, and cleanup edge cases have service coverage but no forced browser scenario.
15. **Insights empty state was forced with a project filter, not a truly empty database.** The pure zero-data test covers the empty calculation; the browser check used a completed project with no activity in the window.
16. **Run success has no failing seed run.** The 100% browser result reflects the seed; the 50% and null cases are covered by unit tests.
17. **Milestone history is not stored.** The chart is current-state by design and cannot be tested as a historical burn-down.
18. **Template editing UI is limited.** User templates can be created and deleted; renaming/replacing definitions is available through the API but has no dedicated edit dialog in Phase 5.
19. **Responsive widths remain harness-limited.** Phase 5–7 repeated the 656 px overflow/console pass; 390/768/1280 px emulation is still unavailable.
20. **Phase 6 provider paths are simulated.** No OAuth, live provider request, real sync, or credential exchange exists, so provider adapters are tested as pure functions and demo previews.
21. **Restore was not completed through the browser.** The UI file input and checksum explanation were verified; merge/clean restore, remapping, and rollback are covered by automated tests rather than a browser upload.
22. **Import UI was not exercised end-to-end in the browser.** Zotero preview was verified; the actual import mutation is covered by automated tests to avoid adding fixture papers to the demo workspace.
23. **Backup encryption/signing is absent.** Checksums detect accidental modification only; there is no key management or authenticated envelope to test.
24. **Webhook delivery is simulated.** No outbound request or retry backoff exists; status/attempt history is deterministic local metadata.
25. **API-key auth is not testable end-to-end.** Tokens are intentionally invalid; only scope/expiry/revocation metadata and simulated usage exist.
26. **P2/P3 remediation is partially covered.** Phase 7.2 added CSV formula escaping, full combobox semantics, global reduced-motion handling, list-query validation, and permission/isolation regressions. Still open: axe/E2E automation (Playwright not installed), full graph table alternative, workspace-scoped query keys, and server-side concurrency/idempotency.

---

## 12. Recommended CI pipeline

```text
install → typecheck → lint → test → build → test:e2e
```

Run on every push once the repository has CI. The browser job needs Chrome, Docker/PostgreSQL on `55432`, and the isolated E2E database prepared by `npm run test:e2e:prepare`. Keep the demo database reset between browser jobs so screenshots and assertions are deterministic.

---

## 13. Phase 7.0 audit verification and gaps

### Verification run on December 3, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Unit/integration | `npm test` | **171 passed / 171**, 19 files |
| Lint | `npm run lint` | Pass |
| Build/typecheck | `npm run build` | Pass; circular chunk and >500 kB warnings only |
| Permission inventory | `Select-String` across `src/features/**/api.ts` | 11 modules enforce; at least 15 do not |
| Tenancy inventory | model + API review | Core models lack `workspaceId`; list APIs are global |
| Contrast | computed WCAG ratios | Sidebar labels 2.25:1; light muted 4.49:1; placeholder 2.71:1 |
| ARIA/keyboard | source review | No skip link/main; palette lacks combobox; two charts lack text alternatives |

### Additional tests executed

No new automated tests were added. The audit deliberately did not modify product code or the test suite. The existing suite was executed as-is; the remaining evidence comes from static inspection and computation.

### Why alternate-role tests are blocked

`src/services/identity/index.ts` exports a singleton `DevelopmentIdentityProvider` that always resolves the seeded owner. Testing a viewer/commenter requires either an injection point or a service override. Both are code changes and are recorded as finding G-09, with a proposed injectable-provider test design in `TEST_COVERAGE_AND_RISK_REGISTER.md`.

### Highest-priority tests to add

1. Permission/tenant matrix with an injectable identity provider.
2. Project delete/restore integrity (no dangling experiments, hypotheses, decisions, snapshots, reviews).
3. Backup completeness and restore rejection (malformed, foreign workspace, nested references).
4. Quota-failure and corrupt/forward-version storage.
5. CSV formula injection.
6. Command palette semantics, skip link/main landmark.
7. Playwright at 390/768/1280 + axe.
8. Browser restore upload (currently service-tested only).

The full list, files, and assertions are in `TEST_COVERAGE_AND_RISK_REGISTER.md` section 6. The audit verdict is **READY WITH CONDITIONS**; backend readiness is **NOT READY**. See `PHASE_7_AUDIT_REPORT.md`.

---

## 14. Phase 7.1 remediation verification

### Verification run on December 4, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Unit/integration | `npm test` | **190 passed / 190**, 20 files |
| Lint | `npm run lint` | Pass |
| Build/typecheck | `npm run build` | Pass; pre-existing chunk-size warnings only |
| Migration | `npm test` | v1 → v8 and v7 → v8 pass; IDs/user records preserved; v7 → v8 idempotent |
| Persistence failures | `phase7-1.test.tsx` | Quota, serialization, and migration-write failures throw and leave stored data intact |
| Authorization | `phase7-1.test.tsx` | Viewer denied create; commenter can comment but not resolve; editor can export but not restore |
| Workspace isolation | `phase7-1.test.tsx` | Foreign projects/tasks hidden from scoped reads/search/dashboard; foreign update rejected |
| Restore integrity | `phase7-1.test.tsx` | Tamper, forward version, malformed title, duplicate ID, and foreign workspace rejected; remap, merge, and clean succeed |
| Accessibility | `phase7-1.test.tsx` | Skip link targets `#main`; routed content is inside the main landmark |

### Scope discipline

Phase 7.1 added tests and product changes only for the 14 P1 findings. No P2/P3 fix, backend, real OAuth/sync/webhook delivery, UI redesign, or destructive data operation was introduced. The pre-existing Phase 1–6 suites still pass unchanged except where schema/permission expectations legitimately advanced to v8 and `data:restore`.

---

## 15. Phase 7.2 verification

### Verification run on December 5, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Unit/integration | `npm test` | **214 passed / 214**, 23 files |
| Lint | `npm run lint` | Pass, no warnings or errors |
| Build/typecheck | `npm run build` | Pass (`tsc -b` + Vite); pre-existing chunk-size warning only |
| CSV safety | `csv.test.ts` + `phase7-2.test.tsx` | Formula prefixes guarded; guard stripped on import; ordinary values unchanged |
| Export round-trip | `phase7-2.test.tsx` | CSV and BibTeX preserve title/author/year |
| Palette a11y | `phase7-2.test.tsx` | combobox/listbox/option + `aria-activedescendant` verified |
| Reduced motion | `phase7-2.test.tsx` | `reduce-motion` class applied from preferences |
| List contract | `list-query.test.ts` + `phase7-2.test.tsx` | Allow-list, operators, pagination, stable sort verified |
| Permission/isolation | `phase7-2.test.tsx` | Viewer denied create; foreign paper hidden and update rejected |
| Transport boundary | grep over non-test source | Only `src/services/transport/index.ts` imports `@/services/mock/client` |

### New coverage

- `src/services/contracts/list-query.test.ts` (10 tests)
- `src/lib/csv.test.ts` (5 tests)
- `src/features/phase7-2.test.tsx` (9 tests)

### Blocked gates (reported, not silently skipped)

- **E2E (Playwright) and axe** are not installed. Installing them adds heavy dependencies and browser downloads, which Phase 7.2 explicitly avoided without approval. The accessibility fixes are covered by DOM assertions (roles, labels, classes) instead. The E2E/axe gate remains a documented blocker for Phase 8.
- **390/768/1280 px viewport matrix** remains unavailable in this harness; it is tracked with the E2E blocker.
- **Graph table alternative** (D-07 remainder) is not implemented; arrow-key sibling focus, Escape, and `nodesFocusable` are.

### Scope discipline

Phase 7.2 changed documentation, the transport/domain seams, CSV safety, accessibility semantics, reduced motion, the list-query contract, and tests. It did not add FastAPI/PostgreSQL/ORM/object storage/auth, did not reset or reseed data, did not change the storage key or schema history, and did not perform major dependency upgrades.

## 16. Phase 8 WP-1 backend verification

### Verification run on December 7, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend unit tests | `cd backend && .venv/Scripts/pytest.exe -q` | **38 passed / 1 skipped**; the skip is the live-PostgreSQL integration test because `RESEARCHOS_TEST_DATABASE_URL` was unset |
| Backend integration | `pytest -m integration -q` with `RESEARCHOS_TEST_DATABASE_URL` | **1 passed** against PostgreSQL 16 on host port 55432 |
| Ruff lint | `ruff check .` | Pass |
| Ruff format | `ruff format --check .` | Pass (33 files formatted) |
| Type checking | `mypy app` | Pass, strict mode, 23 source files |
| Alembic | `alembic upgrade head` / `alembic current` | Exit 0; no revisions exist yet by design |
| Live API | `uvicorn app.main:app` | Health 200, readiness 200, OpenAPI 200, docs 200, `X-Request-Id` present |
| Container API | `docker compose --profile api up -d` | Image built; container healthy; host `:8000` health and readiness 200 |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |
| npm audit gate | `node scripts/audit-gate.mjs` | Pass; 12 known advisories, no new advisory |
| Python audit | `pip-audit -r requirements.txt` | No known vulnerabilities |
| Compose config | `docker compose config --quiet` | Pass |
| CI YAML parse | Python YAML load | Pass; jobs `frontend`, `dependency-audit`, `backend`, `backend-database` |

### Backend test inventory

- `tests/test_config.py`: secure defaults, production safeguards, prefix/database/log validation, environment overrides, settings cache.
- `tests/test_health.py`: liveness contract, readiness success/failure, custom prefix, versioned OpenAPI, method handling.
- `tests/test_request_id.py`: generation, uniqueness, valid echo, invalid replacement, error-response correlation.
- `tests/test_errors.py`: 404, validation, `AppError` headers, hidden 500 internals, 405, no leaked HTTP 500 detail.
- `tests/test_logging.py`: JSON fields, recursive redaction, credential/bearer stripping, idempotent configuration.
- `tests/test_db_integration.py`: live PostgreSQL readiness; skipped without `RESEARCHOS_TEST_DATABASE_URL`.

### Not run / not claimed

- **No GitHub Actions run.** The workflow was parsed locally; it has not executed on GitHub.
- **No E2E, Playwright, axe, device, or 390/768/1280 px viewport verification.** Those dependencies remain uninstalled pending explicit approval. No E2E or axe result is claimed.
- **No domain API tests** because WP-1 adds no domain endpoints or tables.

### Scope discipline

WP-1 added backend infrastructure, tests, CI, Docker Compose, and documentation. It did not change frontend source, tests, schema v8, the storage key, user data, or the local adapter, and it did not add domain CRUD, real authentication, tenancy/RLS, audit/outbox, jobs, ETL, shadow mode, or cutover.

## 17. Phase 8 WP-2 schema and RLS verification

### Verification run on December 7, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend unit tests | `pytest -q` without a test database | **39 passed / 45 skipped**; the skips are live-PostgreSQL tests |
| Backend integration | `pytest -m integration -q` with `RESEARCHOS_TEST_DATABASE_URL` | **46 passed** (45 schema/RLS tests + readiness) |
| Ruff lint | `ruff check .` | Pass |
| Ruff format | `ruff format --check .` | Pass, 46 files |
| Type checking | `mypy app tests` | Pass, 44 source files |
| Migration apply | `alembic upgrade head` | Pass; `2d5f833c0997` then `8f1c2b7a4d90` |
| Migration reverse | `alembic downgrade base` | Pass; all application tables removed |
| Migration re-apply | `alembic upgrade head` | Pass; `8f1c2b7a4d90 (head)` |
| Migration drift | `alembic check` | Pass; no new upgrade operations |
| Table count | PostgreSQL `information_schema` | 44 application tables (plus `alembic_version`) |
| RLS state | PostgreSQL `pg_class` | 40 tables with RLS enabled and forced |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### Schema test inventory

- Every tenant table has the mandatory columns (39 parametrized checks).
- `templates` has the global-system exception columns.
- Every tenant table and `templates` has RLS enabled, forced, and exactly one `tenant_isolation` policy.
- A non-superuser role sees only its own workspace, cannot insert or update another workspace, cannot delete another workspace row, and cannot insert a global template.
- System templates are readable from a tenant workspace.
- Foreign keys reject a project with a missing workspace and a task with a missing project.
- `version`, `created_at`, `updated_at`, and `deleted_at` database defaults are correct.

### Not run / not claimed

- **No GitHub Actions run.** The workflow is parsed locally; it has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No ETL or domain API tests** because WP-2 adds neither.

### Scope discipline

WP-2 changed backend models, migrations, tests, CI, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. No domain CRUD, authentication, tenancy middleware, audit/outbox, jobs, ETL, shadow mode, or cutover was added.

## 18. Phase 8 WP-3 identity and tenancy verification

### Verification run on December 7, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend unit tests | `pytest -q` without a test database | **80 passed / 47 skipped**; the skips are live-PostgreSQL tests |
| Backend integration | `pytest -m integration -q` with `RESEARCHOS_TEST_DATABASE_URL` | **48 passed** |
| Ruff format | `ruff format --check app tests` | Pass, 57 files |
| Ruff lint | `ruff check app tests` | Pass |
| Type checking | `mypy app tests` | Pass, 57 source files |
| Migration drift | `alembic check` | Pass; no new upgrade operations |
| Migration head | `alembic current` | `8f1c2b7a4d90 (head)`; WP-3 added no revision |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### Authentication and tenancy test inventory

- `GET /api/v1/me` returns the development principal and a request id.
- Protected requests return 401 `UNAUTHENTICATED` with `WWW-Authenticate: Bearer`, `application/problem+json`, and a matching `requestId` when the development principal is disabled.
- A valid inbound `X-Request-Id` is echoed on a 401 response.
- `X-Workspace-Id` selects a configured workspace; a foreign workspace returns 404; a malformed value returns 400; a blank value falls back to the default.
- Health, readiness, and the OpenAPI document stay public; an unknown protected path returns 401; non-API paths are not authentication-protected.
- Authentication follows a custom API prefix.
- Production rejects protected requests while the development principal is unavailable.
- `require_workspace` accepts a matching path workspace, returns 404 for a foreign one, and returns 422 for a malformed UUID.
- `StrictRequestModel` rejects every server-owned field, including a field a DTO declares, and rejects unknown fields.
- Request-scoped integration tests prove `app.workspace_id` is set inside the route and cleared after both success and a 500 error.

### Live HTTP smoke test

The API was started locally with `uvicorn` against PostgreSQL and exercised with `curl`:

| Scenario | Result |
| --- | --- |
| `GET /api/v1/me` with the development principal | `200` with `authMode: "dev"` |
| `GET /api/v1/me` with a foreign `X-Workspace-Id` | `404 NOT_FOUND` problem document |
| `GET /api/v1/me` with the development principal disabled | `401 UNAUTHENTICATED`, `WWW-Authenticate: Bearer`, `application/problem+json`, `X-Request-Id` |
| `GET /api/v1/health` | `200` while unauthenticated |

### Not run / not claimed

- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No domain CRUD, permissions, or RLS policy-change tests** because WP-3 adds none.

### Scope discipline

WP-3 changed backend identity modules, configuration, request-scoped session setup, tests, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. No migration, domain CRUD, real auth provider, permissions, audit/outbox, jobs, ETL, shadow mode, or cutover was added.
## 19. Phase 8 WP-4 core CRUD verification

### Verification run on December 8, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend unit tests | `pytest -q` without a test database | **122 passed / 55 skipped**; skips are live-PostgreSQL tests |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **177 passed** |
| Backend integration | `pytest -m integration -q` with `RESEARCHOS_TEST_DATABASE_URL` | **56 passed** |
| Ruff format | `ruff format --check app tests` | Pass, 64 files |
| Ruff lint | `ruff check app tests` | Pass |
| Type checking | `mypy app tests` | Pass, 64 source files |
| Migration drift | `alembic check` | Pass; no new upgrade operations |
| Migration head | `alembic current` | `8f1c2b7a4d90 (head)`; WP-4 added no revision |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### WP-4 test inventory

- `tests/test_list_query.py`: defaults, integer parsing, page/pageSize bounds, pageSize maximum, sort allow-list, sort order, JSON and `filter.<field>`/`filter[<field>]` filters, filter override precedence, unknown fields, malformed JSON, non-object JSON, supported/unsupported operators, operator value types, empty operators, search allow-list, trimming, and pagination metadata including the empty collection.
- `tests/test_resource_schemas.py`: camelCase response aliases, `read`/`system` renames, trash shape, server-owned and unknown field rejection, date-order validation, graph self-loop rejection, camelCase create payloads, and `PaginatedResponse` alias output.
- `tests/test_resources_integration.py`: full project create/read/update/delete/trash lifecycle, ETag/version progression, server-owned and unknown field rejection, payload validation, pagination/sorting/filtering and query errors, foreign-workspace and missing-record 404s, cross-workspace record isolation, minimal create payloads for all 20 writable collections plus trash listing, and immutable system templates.
- The application lifespan provisions the development user, workspace(s), and membership for integration tests; unit tests set `dev_identity_autoprovision=false` and never require PostgreSQL.

### Live smoke test

An in-process client ran against PostgreSQL 16 on the Compose host port:

| Scenario | Result |
| --- | --- |
| `POST /projects` | `201`, `ETag: "1"`, camelCase body, server-owned audit fields |
| `GET /projects?search=...&sortBy=title&filter[status]=active` | `200`, correct `PaginatedResponse` |
| `GET /projects/{id}` | `200`, `ETag: "1"` |
| `PATCH /projects/{id}` | `200`, `ETag: "2"`, incremented version |
| `DELETE /projects/{id}` then `GET` | `200` then `404` |
| `GET /trash?filter[artifactType]=projects` | `200`, serialized artifact and `deletedBy` |
| Unknown `sortBy` | `422 VALIDATION_ERROR` problem document |

### Not run / not claimed

- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No HTTP adapter on the frontend.** The local adapter remains authoritative; WP-4 endpoints are exercised by backend tests and a local smoke test only.
- **No concurrency, idempotency, audit/outbox, collaboration, data-job, integration, ETL, shadow, or cutover tests** because those work packages are not implemented.

### Scope discipline

WP-4 changed backend API, schema, database bootstrap, tests, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. No migration was added.

## 20. Phase 8 WP-5 concurrency and idempotency verification

### Verification run on December 8, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend unit tests | `pytest -q` without a test database | **141 passed / 64 skipped**; skips are live-PostgreSQL tests |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **205 passed** |
| Integration-marked | `pytest -m integration -q` with `RESEARCHOS_TEST_DATABASE_URL` | **65 passed** (64 require PostgreSQL) |
| Ruff format | `ruff format --check .` | Pass, 70 files |
| Ruff lint | `ruff check .` | Pass |
| Type checking | `mypy app tests` | Pass, 68 source files |
| Migration upgrade | `alembic upgrade head` | `8f1c2b7a4d90 -> 5c7d9e1a3b42` |
| Migration head | `alembic current` | `5c7d9e1a3b42 (head)` |
| Migration drift | `alembic check` | Pass; no new upgrade operations |
| Frontend regression | `npm test -- --run` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### WP-5 test inventory

- `tests/test_concurrency.py` (19 unit tests): quoted, bare, weak, and padded `If-Match` values; missing/blank preconditions; `*`, non-integer, zero, negative, and decimal rejection; `require_version` conflict payload and `ETag`; stable canonical request hashes across key order; hash sensitivity to body, method, and path; 24-hour TTL; immutable replay record.
- `tests/test_concurrency_integration.py` (8 database tests): two writers where the loser receives `409 VERSION_CONFLICT` with the winner's current entity; missing and malformed `If-Match`; stale `DELETE` rejected then current `DELETE` succeeds; duplicate `POST` replays the original response with `Idempotency-Replayed: true` and one stored row; same key with a different body returns `409 IDEMPOTENCY_KEY_REUSED`; POSTs without a key remain independent; blank keys return 400; replay after a soft delete returns the stored response without restoring the row.
- `tests/test_schema.py`: tenant-table count updated from 39 to 40 so `idempotency_keys` participates in the required-column, FK, and forced-RLS parametrisation.
- `tests/test_resources_integration.py`: WP-4 PATCH/DELETE calls now send the current `ETag`; system-template `404` expectations are unchanged.

### Live behaviour confirmed by the integration suite

| Scenario | Result |
| --- | --- |
| Two concurrent writers, same version | First `200`/version 2; second `409 VERSION_CONFLICT` with `current.version=2` |
| `PATCH`/`DELETE` without `If-Match` | `428 PRECONDITION_REQUIRED` |
| Malformed `If-Match` | `400 BAD_REQUEST` |
| Replayed `POST` | `201`, identical body/ETag, `Idempotency-Replayed: true` |
| Same key, different body | `409 IDEMPOTENCY_KEY_REUSED` |
| Replay after soft delete | Stored `201` returned; row stays deleted |
| RLS policy on `idempotency_keys` | Enabled, forced, tenant-isolated |

### Not run / not claimed

- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No frontend HTTP adapter.** The local adapter remains authoritative; WP-5 endpoints are exercised by backend tests only.
- **No audit/outbox, retention purge, collaboration, data-job, integration, ETL, shadow, or cutover tests** because those work packages are not implemented.

### Scope discipline

WP-5 changed backend models, one migration, API handlers, errors, tests, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. No test was weakened or skipped, and no dependency gate was removed.

## 21. Phase 8 WP-6 audit, outbox, and retention verification

### Verification run on December 8-9, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend unit tests | `pytest -q` without a test database | **148 passed / 90 skipped**; skips are live-PostgreSQL tests |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **238 passed** |
| Integration-marked | `pytest -m integration -q` with `RESEARCHOS_TEST_DATABASE_URL` | **91 passed** (147 deselected) |
| Ruff format | `ruff format --check .` | Pass, 80 files |
| Ruff lint | `ruff check .` | Pass |
| Type checking | `mypy app tests` | Pass, 78 source files |
| Migration upgrade | `alembic upgrade head` | `5c7d9e1a3b42 -> 7f3a1c9e2b60` |
| Migration head | `alembic current` | `7f3a1c9e2b60 (head)` |
| Migration drift | `alembic check` | Pass; no new upgrade operations |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### WP-6 test inventory

- `tests/test_audit_units.py` (7 unit tests): canonical JSON key-order independence, stable SHA-256 hashes, hash sensitivity, create/update/delete diff sets, sensitive-key detection, recursive metadata redaction through nested dicts/lists, and the reserved system actor ID.
- `tests/test_audit_integration.py` (5 database tests): exactly one event per create/update/delete with matching before/after hash chaining and changed fields; rejected writes emit no event; `UPDATE`/`DELETE` on `audit_events` are rejected by the trigger; secret metadata is redacted before storage; a failing audit insert rolls back the domain write.
- `tests/test_outbox_integration.py` (9 database tests): per-key enqueue dedupe, independent dedupe across workspaces, payload redaction, successful delivery marked once, replay after delivery does nothing, retry with backoff and not-yet-due skip, dead-letter after maximum attempts, missing-handler retry/dead-letter, database-error recovery through the savepoint, and workspace-scoped dispatch isolation.
- `tests/test_retention_integration.py` (10 database tests): expired vs fresh trash/notifications, exports/backups, webhook deliveries, idempotency keys, and delivered outbox rows; one audited `retention.purge` event per category with system actor and cutoff; cross-workspace isolation; idempotent second run with no new audit; a failing category contained by its savepoint and recovered on retry; `run_retention_for_all_workspaces` per tenant; and `run_jobs_once` dispatching outbox and running retention together.
- `tests/test_schema.py`: tenant-table count updated from 40 to 42 so `audit_events` and `outbox_messages` participate in the required-column, FK, and forced-RLS parametrisation.

### Live behaviour confirmed by the integration suite

| Scenario | Result |
| --- | --- |
| Create, update, delete a project | Three events with chained hashes and expected `changed_fields` |
| Rejected update | No audit row written |
| `UPDATE`/`DELETE` an audit event | Database trigger raises and the row is unchanged |
| Audit metadata containing `apiKey`/`accessToken` | Stored as `[REDACTED]`; plaintext absent |
| Audit insert failure | Domain write rolled back; request fails |
| Duplicate enqueue | One outbox row returned |
| Handler failure | Row stays `pending`, `attempts` increments, `available_at` backs off |
| Maximum attempts exceeded | Row becomes `dead` with `last_error` |
| Workspace-scoped dispatch | Only the requested workspace's message is delivered |
| Expired vs fresh retention rows | Expired removed, fresh retained |
| Repeat purge | Deletes 0 and writes no audit event |
| Forced category failure | Other categories still purge; failed category recovers next run |
| Audit/outbox RLS | Enabled, forced, tenant-isolated |

### Not run / not claimed

- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No frontend HTTP adapter.** The local adapter remains authoritative; WP-6 behaviour is exercised by backend tests only.
- **No audit or outbox HTTP endpoint tests** because WP-6 intentionally exposes none.
- **No collaboration, data-job, integration, ETL, shadow, or cutover tests** because those work packages are not implemented.

### Scope discipline

WP-6 changed backend models, one migration, audit/outbox/retention modules, generated write handlers, configuration, tests, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. No test was weakened or skipped, and no dependency gate was removed.

## 22. Phase 8 WP-7 collaboration verification

### Verification run on December 9, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **379 passed** |
| WP-7 collaboration suite | `pytest -q tests/test_collaboration_integration.py` | **134 passed** |
| WP-7 permission units | `pytest -q tests/test_permissions_units.py` | **7 passed** |
| Ruff format | `ruff format --check .` | Pass, 85 files |
| Ruff lint | `ruff check app tests` | Pass |
| Type checking | `mypy app tests` | Pass, 83 source files |
| Migration upgrade | `alembic upgrade head` | `7f3a1c9e2b60 -> 9b1e4c7d2a63` |
| Migration head | `alembic current` | `9b1e4c7d2a63 (head)` |
| Migration drift | `alembic check` | Pass; no new upgrade operations |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### WP-7 test inventory

- `tests/test_permissions_units.py` (7 unit tests): the workspace matrix matches the frontend, the effective permission is the exact role intersection (neither side widens the other), share roles and artifact families, the review lifecycle transitions, the full workspace-role × share-role intersection sweep, camelCase request DTOs that reject server-owned fields and invalid enum values, and comment anchor/response alias round-tripping.
- `tests/test_collaboration_integration.py` (134 database tests):
  - The deny matrix covers **5 workspace roles × 5 share states (4 roles + no share) × 4 artifact types = 100 cases**. Each case creates an artifact owned by another user, optionally grants the dev user a share, and asserts the effective read and comment-write result.
  - A share-management matrix covers **5 workspace roles × 5 share states = 25 cases** and asserts that only an owner/admin/editor workspace role combined with an owner/editor share can upsert a link.
  - Nine lifecycle and invariant tests: owner-share materialization and read-only listing, share CRUD with duplicate rejection, last-owner protection, physical delete and re-add, invitation creation/duplicate/cancel/re-invite, share-link rotation and token redaction, comment reply/flatten/edit/delete/resolve/reopen and anchor validation, review creation/self-review/duplicate/approve-from-open/transitions/preview/delete cascade, explicit review-actor rules, workspace isolation, and audit shape for collaboration writes versus the derived owner share.

### Live behaviour confirmed by the integration suite

| Scenario | Result |
| --- | --- |
| Create a project/notebook/experiment/decision | Exactly one owner share is materialized. |
| Delete the owner share, then list shares | `403`; no row is invented on read. |
| Duplicate share grant | `409`; re-adding after a physical delete succeeds. |
| Downgrade or delete the last owner | `409`; promotion first allows the downgrade. |
| Share `PATCH`/`DELETE` without or with a stale `If-Match` | `428` / `409`. |
| Invitation duplicate, invalid email, cancel twice | `409` / `422` / `409`. |
| Share-link upsert twice | Same link ID, rotated token, reads show `token: null`. |
| Reply to a reply | Flattens to the root comment. |
| Resolve a reply directly | `409`; resolve the root instead. |
| Anchor on a project, missing entry, or empty range | `422`. |
| Approve a review from `open` | `409`. |
| Unrelated editor transitions a review | `403`. |
| Delete a review | Cascades soft-delete to its discussion comments. |
| Foreign workspace path or header | `404`. |
| Derived owner share | No audit event. |
| Explicit share create | Exactly one `share.create` event with `before_hash: null`. |

### Deny matrix summary

| Workspace role | No share | `viewer` | `commenter` | `editor` | `owner` |
| --- | --- | --- | --- | --- | --- |
| `owner`/`admin` | deny | read | read + comment | read + comment + write/share | full |
| `editor` | deny | read | read + comment | read + comment + write/share | read + comment + write/share |
| `commenter` | deny | read | read + comment | read + comment | read + comment |
| `viewer` | deny | read | read | read | read |

The table is the behavioural summary; the 100-case parametrized suite asserts the concrete HTTP status for read and comment-write on every artifact type.

### Not run / not claimed

- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No frontend HTTP adapter.** The local adapter remains authoritative; WP-7 behaviour is exercised by backend tests only.
- **No public share-link redemption tests** because WP-7 stores demo links without a redemption endpoint.
- **No data-job, integration, ETL, shadow, or cutover tests** because those work packages are not implemented.

### Scope discipline

WP-7 added backend permission modules, collaboration schemas and routes, one data-only migration, owner-share materialization in the resource create path, tests, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. No test was weakened or skipped, and no dependency gate was removed.

## 23. Phase 8 WP-8 data jobs verification

### Verification run on December 9, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **404 passed** |
| WP-8 data-job units | `pytest -q tests/test_data_jobs_units.py` | **13 passed** |
| WP-8 data-job integration | `pytest -q tests/test_data_jobs_integration.py` | **11 passed** |
| Ruff format | `ruff format --check app tests` | Pass, 93 files |
| Ruff lint | `ruff check app tests` | Pass |
| Type checking | `mypy app` | Pass |
| Migration upgrade | `alembic upgrade head` | `9b1e4c7d2a63 -> c4e8a1f6b920` |
| Migration reverse/re-apply | `alembic downgrade -1` then `upgrade head` | Pass; back at `c4e8a1f6b920` |
| Migration head | `alembic current` | `c4e8a1f6b920 (head)` |
| Migration drift | `alembic check` | Pass; no new upgrade operations |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### WP-8 test inventory

- `tests/test_data_jobs_units.py` (13 unit tests): canonical JSON stability, checksum/signature tamper detection and required values, envelope kind/schema/collection rejection, CSV formula guarding, DOI/list/author normalization, mapping coercion, server-side revalidation that ignores client `status`/`mapped`, DOI/external/title duplicate detection, dependency-ordered registry with explicit exclusions, and signing-key validation.
- `tests/test_data_jobs_integration.py` (11 database tests): import validation rederivation, server-validated idempotent execution, cancellation persistence across reloads, CSV formula guarding in exports, backup preview verification and tamper rejection, failed-restore atomicity with the workspace unchanged, clean replacement of selected collections, `data.restore` audit emission, retention purge of expired exports/backups, export/restore permissions, and workspace isolation.

### Live behaviour confirmed by the integration suite

| Scenario | Result |
| --- | --- |
| Client sends `status: valid` for an empty title | Server returns `invalid` and ignores `mapped`. |
| Execute an import job twice | First run imports once; second run is idempotent. |
| Cancel, reload, then execute | Status stays `cancelled`; nothing imports. |
| Export a title beginning with `=` | CSV cell is prefixed with an apostrophe. |
| Tamper with a payload or clear the signature | Preview returns `422` / `422`. |
| Restore a payload that violates NOT NULL | `422`; the workspace row is unchanged. |
| Restore a complete backup with `clean` | Selected collections are replaced. |
| Successful restore | Exactly one `data.restore` audit event. |
| Purge after 90 days | Expired export and backup rows are deleted. |
| Viewer creates an export/import | `403`. |
| Editor attempts restore | `403`. |
| Foreign workspace access | `404`. |

### Not run / not claimed

- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No frontend HTTP adapter.** The local adapter remains authoritative; WP-8 behaviour is exercised by backend tests only.
- **No integration, ETL, shadow, or cutover tests** because those work packages are not implemented.

### Scope discipline

WP-8 added backend data modules, schemas, routes, two model changes, one migration, tests, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. No test was weakened or skipped, and no dependency gate was removed.



## 24. Phase 8 WP-9 integrations verification

### Verification run on December 9, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **438 passed** |
| WP-9 units | `pytest -q tests/test_integrations_units.py` | **24 passed** |
| WP-9 integration | `pytest -q tests/test_integrations_integration.py` | **10 passed** |
| Ruff format | `ruff format --check app alembic tests` | Pass, 101 files |
| Ruff lint | `ruff check app alembic tests` | Pass |
| Type checking | `mypy app` | Pass, 73 source files |
| Migration upgrade | `alembic upgrade head` | `c4e8a1f6b920 -> e9b2d7c4a110` |
| Migration reverse/re-apply | `alembic downgrade -1` then `upgrade head` | Pass; back at `e9b2d7c4a110` |
| Migration head | `alembic current` | `e9b2d7c4a110 (head)` |
| Migration drift | `alembic check` | Pass; no new upgrade operations |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### WP-9 test inventory

- `tests/test_integrations_units.py` (24 unit tests, no database): provider catalogue completeness and absence of demo-only literals; account labels derived from user configuration; secret fields stripped from public configuration; required-field and provider-specific validation; deterministic previews; duplicate detection by DOI/title/external id; selection and repository filters; empty preview for providers without sync capability; webhook URL acceptance and rejection; vault round-trip, workspace isolation, and per-connection deletion.
- `tests/test_integrations_integration.py` (10 database tests, fresh workspace per test): connection secrets live only in the vault and audit metadata; validation, unknown-provider, and editor/viewer permission denial; API-key creation, hash-only storage, one-time token, usage, revocation, and non-disclosure; Zotero sync provenance and idempotency; ORCID and Google Drive sync idempotency; unknown-project and unsupported-provider rejection; webhook lifecycle and idempotent retry; workspace isolation and write permissions; disconnect removes secrets and records; overview reports explicit simulation metadata.

### Live behaviour confirmed by the integration suite

| Scenario | Result |
| --- | --- |
| Connect Zotero with an API key | The secret is in the vault; the row and response hold only the last four characters. |
| Read audit metadata for connect | The secret never appears in the audit blob. |
| Create an API key | Response includes the token once; the database stores only its SHA-256 hash. |
| List API keys | No token, hash, or `key_hash` field is present. |
| Run the same Zotero selection twice | Second run creates 0 and skips 2; paper and record counts stay stable. |
| Run ORCID twice | First links 5 external records; second skips 5. |
| Run Google Drive twice | First creates 4 metadata-only files; second skips 5. |
| Retry a delivery with the same `Idempotency-Key` | The original delivery is returned and only one retry audit event exists. |
| Retry with the webhook disabled | `409`. |
| Delete a webhook | Its deliveries are removed. |
| Connect from an editor or viewer | `403`. |
| Read the provider catalogue as a viewer | `200`. |
| Access a foreign workspace | `404`. |
| Overview after a simulated sync | `simulated: true` and `environment: "demo"` are present; no demo account literals. |

### Not run / not claimed

- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No frontend HTTP adapter.** The local adapter remains authoritative; WP-9 behaviour is exercised by backend tests only.
- **No ETL, shadow, dual-run, or cutover tests** because WP-10 is not implemented.

### Scope discipline

WP-9 added backend integration modules, schemas, routes, two model changes, one migration, tests, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. No test was weakened or skipped, and no dependency gate was removed.

---

## 25. Phase 8 WP-10 ETL dry-run verification

### Verification run on December 10, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **490 passed** |
| WP-10 units | `pytest -q tests/test_etl_units.py` | **45 passed** |
| WP-10 integration | `pytest -q tests/test_etl_integration.py` | **7 passed** |
| Ruff format | `ruff format --check .` | Pass, 113 files |
| Ruff lint | `ruff check .` | Pass |
| Type checking | `mypy app` | Pass, 82 source files |
| Migration drift | `alembic check` | Pass; no new upgrade operations at `e9b2d7c4a110` |
| Real-fixture dry-run | `python -m app.etl.cli --backup tests/fixtures/v8_workspace_backup.json --report ...` | Exit `0`; signed report written |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

### WP-10 test inventory

- `tests/test_etl_units.py` (45 unit tests, no database): JavaScript-compatible number, boolean, null, string, key-order, and exponent serialization; SHA-256 of the JavaScript encoding; non-JSON rejection; 38-collection accounting and the one payload exclusion; mapping uniqueness, insert order, real target columns, no double-mapped fields, and declared required references; scalar/array/date coercion and rejection; person-directory resolution by id, by identity, alias caching, unresolved snapshots, and ambiguous identity; audit-user fallback; two-pass validation for missing/duplicate ids, missing required references, rejected parents, unknown artifact types, and warning severity for graph edges and citations; system-template globality; share-token hashing and regeneration; trash fallback without a dangling foreign key; person snapshot preservation; self-reference clearing; unknown-field accounting; artifact and metadata rewriting; report signing, verification, tamper detection, malformed signatures, body exclusion, and digest change; source verification, tampered checksum rejection, incomplete backup rejection, wrong kind/schema rejection, and manifest-count mismatch; fixture completeness and round-trip sanity.
- `tests/test_etl_integration.py` (7 database tests): dry-run full reconciliation and rollback; committed persistence and reconciliation including staging plan, system/workspace template split, and signed report identity; cleanup of workspace, ETL-created system templates, and `id_map`, with member users retained; repeated committed import refusal until cleanup; tampered file rejection; duplicate-source-id quarantine plus committed-run refusal and dry-run accounting; CLI dry-run with a signed report.

### Real-fixture dry-run evidence

Source: `tests/fixtures/v8_workspace_backup.json` (2,847,740 bytes), `kind=researchos.backup`, `schemaVersion=8`, `manifest.complete=true`, 38 collections, source workspace `ws_northlight` (`Northlight Cognition Lab`).

| Metric | Result |
| --- | --- |
| Source payload checksum | `b75233d1ec44298e98df5b3c6c8e55596088c1cba50d2bdc3e84c3a570fa2b2d` verified |
| Reconciliation checks | 12 / 12 true |
| Failures / field mismatches | 0 / 0 |
| Critical quarantines | 0 |
| Warning quarantines | 42 (36 `graphEdges`, 6 `citations`) |
| Graph edges | 67 source: 31 accepted, 36 unresolvable (23 one endpoint, 13 both endpoints) |
| Citations | 17 source: 11 accepted, 6 missing endpoints |
| Users | 6 target users, 0 reused |
| Person snapshots | 138: 137 by id, 1 by identity, 0 unresolved, 1 alias (`person_maya`) |
| Nested references | projectMembers 16, notebookEntries 8, documents 0 |
| Report signature | `de0e107cf8fc2b94ddda42d6480b25961a5557f5161986e3b5193f514878e156` |
| Report digest | `6f2414dca490b14c37cc73361b732e0530d7df95fd5edd85c18b7dc18186ebe2` |

Committed-run evidence (separate run, cleaned afterwards): mode `commit`, `passed=true`, all 12 checks true, 6 project rows and 6 project `id_map` rows, source checksum `b75233d1...`, signature verified, workspace plan `etl-staging`. Cleanup confirmed workspace removed, project rows 0, project `id_map` rows 0, staging workspaces 0, and all `id_map` rows 0.

### Live behaviour confirmed by the integration suite

| Scenario | Result |
| --- | --- |
| Dry-run a real v8 backup | Full load and reconciliation pass, then the transaction rolls back; no workspace or aliases remain. |
| Commit the same backup | Staging workspace persists with new UUIDv7 ids; `id_map` links every legacy id. |
| Read the staging workspace | Plan is `etl-staging`; slug preserves the source identity with a random suffix. |
| Inspect templates | System templates have `workspace_id IS NULL`; workspace templates belong to staging. |
| Repeat a committed import | Refused with a cleanup instruction; the half-created workspace is rolled back. |
| Run cleanup | Removes the staging workspace, its ETL-created system templates, and its `id_map` rows. |
| Tamper with the payload | Source verification rejects the file on checksum mismatch. |
| Duplicate a source id | Quarantined as a structural error; a committed run refuses and a dry-run reports failure. |
| Inspect person data | Snapshots are byte-for-byte preserved; the `person_maya` alias resolves to the member user. |
| Inspect graph edges and citations | Unresolvable rows are warning-quarantined with ids and reasons; no dangling foreign key is written. |
| Run the CLI | Dry-run is the default; `--commit` is opt-in; the signed report is written and verified. |

### Not run / not claimed

- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Those dependencies remain uninstalled pending approval.
- **No frontend HTTP adapter.** The local adapter remains authoritative; WP-10 behaviour is exercised by backend tests and the CLI only.
- **No dual-run shadow or cutover** because WP-11 and WP-12 are not implemented.
- **No production migration.** The committed staging path is an operator tool; it does not switch the application to PostgreSQL.

### Scope discipline

WP-10 added `backend/app/etl/*`, a real v8 fixture, two test files, and documentation. It did not change frontend source or tests, schema v8 local storage, the storage key, IDs, relationships, the local adapter, or user data. It added no database migration and no public HTTP route. No test was weakened or skipped, and no dependency gate was removed.


---

## 26. Phase 8 WP-11 dual-run shadow verification

### Verification run on December 10, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Shadow unit tests | `npx vitest run src/services/shadow` | **34 passed, 1 skipped** (evidence test skipped without env) |
| Real-server evidence | `npx vitest run src/services/shadow/evidence.test.ts` with `RESEARCHOS_SHADOW_*` | **1 passed** |
| Backend hydration tests | `pytest -q tests/test_resources_integration.py -k hydrate` | **2 passed** |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **492 passed** |
| TypeScript | `npx tsc -b --noEmit` | Pass |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size/circular-chunk warnings only |
| Ruff lint | `ruff check .` | Pass |
| Ruff format | `ruff format --check .` | Pass, 113 files |
| Type checking | `mypy app tests` | Pass, 111 source files |
| Migration drift | `alembic check` | Pass; no new operations at `e9b2d7c4a110` |
| Frontend regression | `npm test` | **248 passed, 1 skipped**, 29 files |

### WP-11 test inventory

- `src/services/shadow/canonical.test.ts` (9): recursive removal of `id`, `workspaceId`, `createdBy`, `updatedBy`, `version`, and `*Id`/`*Ids`; content identifiers such as `doi` and `runNumber` retained; DATE versus same-day timestamp; epoch equality across offsets; strict date parsing; order-insensitive object arrays versus ordered scalar arrays; shared-key nested equality; readable field paths; stable serialization.
- `src/services/shadow/compare.test.ts` (8): identical payloads after audit removal; natural-key pairing with different ids/order; missing and extra rows; field-level diff; known ETL exclusions; server DATE versus local timestamp; stable natural keys; microsecond versus millisecond timestamp keys.
- `src/services/shadow/client.test.ts` (4): GET method, `X-Workspace-Id`, pagination, request counters, no request body; enumerable surface is exactly `kind`, `list`, `stats`; non-2xx becomes `ShadowHttpError`; malformed payload rejected.
- `src/services/shadow/runner.test.ts` (7): pass on equal content; server failure becomes an `error` without blocking local; mismatch logging; budget overrun fails; iterations deduplicate differences; nonzero write traffic fails; known exclusions reduce the diff to zero.
- `src/services/shadow/config.test.ts` (6): off by default; off with partial configuration; on only with explicit flag plus URL and workspace; numeric fallbacks; no window when disabled or incomplete.
- `src/services/shadow/evidence.test.ts` (1, gated): real v8 fixture against a live v1 server; asserts 20 collections, positive server records, 0 errors, 0 writes, 0 differences, within budget, `passed`.

### Controlled real-server evidence

Setup: local uvicorn on `127.0.0.1:8011` (development principal), PostgreSQL 16, committed WP-10 staging workspace `01a25e4e-5ec7-77a0-b44b-dc9ca3d785d3`, fixture `backend/tests/fixtures/v8_workspace_backup.json`, ETL warning ids as known exclusions (36 graph edges + 6 citations), 2 iterations, 15,000 ms budget.

| Metric | Result |
| --- | --- |
| Collections compared | 20 / 20 |
| Local records | 584 across 2 iterations (292 per pass) |
| Server records | 512 across 2 iterations (256 per pass) |
| Records compared | 512 |
| Known ETL exclusions | 72 (36 per pass) |
| Differences | **0** |
| Errors | 0 |
| Requests | 40, all `GET` |
| Server write requests | **0** |
| Duration / budget | 1,074 ms / 15,000 ms |
| Within budget | `true` |
| `passed` | `true` |

Every collection reported `status=ok`, `differences=0`; `graphEdges` compared 62 rows per pass with 36 known exclusions per pass. The machine-readable report is `PHASE_8_WP11_SHADOW_EVIDENCE.json`.

### Bugs found and fixed by the shadow

| Symptom | Cause | Fix |
| --- | --- | --- |
| `projects.members` always `[]` on list/get | `ProjectResponse.members` is an embedded DTO list with no ORM relationship | `ResourceSpec.hydrate` loads `project_members` ordered by allocated id; wired for projects |
| `notebooks.entries` always `[]` on list/get | `NotebookResponse.entries` is an embedded DTO list with no ORM relationship | Hydration loads `notebook_entries` ordered by `position`, then id; wired for notebooks |
| `researchLog` natural-key mismatch only | Server microseconds (`...990000Z`) versus fixture milliseconds (`...990Z`) | Natural-key timestamp parts compare by epoch |

### Live behaviour confirmed

| Scenario | Result |
| --- | --- |
| Flag absent or false | No window starts; zero network requests; local behaviour unchanged. |
| Flag true with missing URL/workspace | Still disabled; no window. |
| Flag true with full configuration | One window per page load; 20 collections compared. |
| Server unavailable | Error entry per failed collection; local reads continue; `passed=false`. |
| Difference present | Field/missing/extra diff logged and counted; `passed=false`. |
| Repeated iterations | Identical differences counted once; request count still reflects every pass. |
| Write attempt | Impossible: the client has no write method and `writeRequests` is always 0. |
| Budget exceeded | `withinBudget=false`, `passed=false`. |
| Rollback | Remove the flag; the probe returns `null` and issues no request. |

### Not run / not claimed

- **No real-user shadow window.** Evidence is a controlled dual-run against one v8 fixture.
- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Dependencies remain uninstalled pending approval.
- **No dedicated-route shadowing.** Collaboration, data-job, and integration routes and the nested `notebook-entries` list are outside the 20-collection matrix.
- **No cutover or server writes.** WP-12 is not implemented.

### Scope discipline

WP-11 added `src/services/shadow/*`, `src/app/shadow-read-probe.tsx`, six test files, the provider mount, a backend hydration hook with two integration tests, and documentation. It did not change the storage key `researchos.demo.db.v1`, schema v8, IDs, relationships, the local adapter, or user data, and added no database migration. It did not weaken or skip a test or remove a dependency gate. Local remains authoritative and the backend remains NOT READY for production.

## 27. Phase 8 WP-12 cutover verification

### Verification run on December 10, 2026

| Gate | Command | Result |
| --- | --- | --- |
| Cutover unit tests | `npx vitest run src/services/cutover` | **35 passed**, 6 files |
| Real-server rehearsal | `npx vitest run src/services/cutover/evidence.test.ts` with `RESEARCHOS_CUTOVER_*` | **1 passed** |
| Frontend full run | `npm test` | **283 passed, 2 skipped**, 36 files (34 passed / 2 skipped) |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **492 passed** |
| TypeScript | `npx tsc -b --noEmit` | Pass |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size/circular-chunk warnings only |
| Ruff lint | `ruff check .` | Pass |
| Ruff format | `ruff format --check .` | Pass, 113 files |
| Type checking | `mypy app tests` | Pass, 111 source files |
| Migration drift | `alembic check` | Pass; no new operations at `e9b2d7c4a110` |

### WP-12 test inventory

- `src/services/cutover/config.test.ts` (5): off by default; off with a missing base URL or workspace; on only with flag + URL + workspace; `VITE_CUTOVER_WRITE` and shared API variables; falsey values stay off.
- `src/services/cutover/scope.test.ts` (5): 20 writable + read-only trash; unique names/orders; synthetic notebook entries; reference closure; local-only collections excluded.
- `src/services/cutover/diff.test.ts` (7): stable key-order serialization; soft-delete detection; parent-first creates; audit-only suppression; create/update/delete planning; restore detection; changed-field extraction.
- `src/services/cutover/client.test.ts` (5): POST headers and `Idempotency-Key`; PATCH/DELETE `If-Match`; pagination; 409 conflict counting; status-0 network error.
- `src/services/cutover/idmap.test.ts` (4): natural-key pairing; notebook-entry reverse mapping; ambiguity reporting; system-template exclusion.
- `src/services/cutover/transport.test.ts` (9): incomplete config rejected; create ordering and id mapping; changed-field PATCH with version; soft delete → DELETE and map removal; mirror untouched on server failure; missing identity aborts before any request; restore rejection; date truncation and FK remap; local reads without server traffic.
- `src/services/cutover/evidence.test.ts` (1, gated): real staging workspace; create/update/soft-delete/rollback/mirror/cleanup; asserts 0 conflicts, 0 errors, and the expected write counts.

### Controlled real-server rehearsal

Setup: local uvicorn on `127.0.0.1:8011` (development principal), PostgreSQL 16, fresh committed WP-10 staging workspace `01a25e76-a0a7-76a2-8dfa-97f8e042f256`, fixture `backend/tests/fixtures/v8_workspace_backup.json`.

| Metric | Result |
| --- | --- |
| Steps | create, update, soft-delete, rollback, mirror, cleanup — all `ok` |
| Requests / writes | 50 / 11 |
| Creates / updates / deletes | 4 / 3 / 4 |
| Conflicts | **0** |
| Errors | **0** |
| Skipped | 0 |
| Total client duration | 977 ms |
| Rollback | server counts and request count unchanged; local mirror retained all writes |
| Cleanup removed / errors | 3 / 0 |
| `passed` | `true` |

Server access log: `201` on creates, `200` on updates and the soft delete, no `409`/`428`/`5xx`. The artifacts are `wp12_cutover_report.json` and `wp12_cutover_mirror.json`.

### Live behaviour confirmed

| Scenario | Result |
| --- | --- |
| Flag absent or incomplete | Local adapter selected; no request; unchanged behaviour. |
| Flag fully configured | Writes go to the server first, then the local mirror. |
| Create parent + child | Parent created first; child FK remapped to the server id. |
| Update | Only changed fields sent with `If-Match`; version bumped. |
| Soft delete | `DELETE` sent; local row keeps `deletedAt`; mapping dropped. |
| Server failure | Mutation throws; local mirror unchanged. |
| Missing identity | Abort before any write request. |
| Restore soft-deleted | Rejected with `CutoverUnsupportedError`. |
| Rollback | Flag flip; no server request; local mirror intact. |

### Not run / not claimed

- **No real-user cutover window.** Evidence is one controlled rehearsal against a single v8 staging workspace.
- **No S13 decommission.** Local mode remains behind the flag.
- **No server-authoritative reads.** Reads stay local.
- **No GitHub Actions run.** The workflow has not executed on GitHub.
- **No E2E, Playwright, axe, device, or viewport verification.** Dependencies remain uninstalled pending approval.
- **No dedicated-route cutover** for collaboration, versions, data jobs, or integrations.
- **No soft-delete restore and no long-duration soak.**

### Scope discipline

WP-12 added `src/services/cutover/*`, the lazy transport seam in `src/services/transport/index.ts`, the shadow `start.ts` import deferral, seven test files, the runbook, the report, and documentation. It did not change the storage key `researchos.demo.db.v1`, schema v8, IDs, relationships, the local adapter, or user data, and added no database migration. It did not weaken or skip a test or remove a dependency gate. Reads remain local; the backend remains NOT READY for production.
