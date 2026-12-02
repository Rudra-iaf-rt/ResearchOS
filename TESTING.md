# ResearchOS — Testing

Last updated: **December 2, 2026**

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

No end-to-end runner is configured yet. Phase 1, Phase 2, Phase 3, and Phase 4 browser verification was performed manually through the in-app browser.

---

## 2. Commands

```bash
npm run typecheck   # tsc -b --noEmit
npm run lint        # eslint .
npm test            # vitest run
npm run test:watch  # vitest
npm run build       # tsc -b && vite build
```

---

## 3. Latest results

Recorded December 2, 2026.

| Gate | Result |
| --- | --- |
| Typecheck | Pass (`tsc -b` inside `npm run build`) |
| Lint | Pass, no warnings or errors |
| Tests | **148 passed / 148**, 18 files (21 Phase 5 tests) |
| Build | Pass, 3,669 modules transformed; pre-existing chunk warnings only |

### Test files

| File | Tests | Coverage focus |
| --- | ---: | --- |
| `src/features/collaboration.test.ts` | 22 | Sharing roles/invitations/links, review lifecycle, comments/anchors, integrations/API keys/webhooks, import validation/duplicates/overwrite, trash restore/permanent delete/cleanup, member roles/invitations/last-owner |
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
| `src/services/mock/storage.test.ts` | 7 | v6 seed shape, v1 → v2 → v3 → v4 → v5 → v6 migration preservation, v4 → v5 → v6 and v5 → v6 additions, reset |
| `src/features/notifications/notifications.test.ts` | 3 | Sort order, review seeds, unread counts, mark one/all |
| `src/features/auth/pages/login-page.test.tsx` | 3 | Login screen, validation, demo-workspace entry |
| `src/features/library/lib.test.ts` | 3 | Library helper behavior |
| `src/app/router.test.tsx` | 2 | Public and protected route behavior |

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
- Import validation detects duplicates by normalized DOI before normalized title; duplicate records are skipped unless `overwriteDuplicates` is explicitly true, and overwrite keeps the existing paper ID.
- Imported papers carry provenance (`source`, `sourceFile`, `importedAt`, `importJobId`), and history records imported/skipped/failed counts.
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

---

## 4. Browser smoke test — Phase 5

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

## 5. Browser smoke test — Phase 4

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

## 6. Browser smoke test — Phase 3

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

## 7. Browser smoke test — Phase 2 (historical)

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

## 8. Manual QA checklist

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

## 9. Test data and isolation

- Automated tests remove `researchos.demo.db.v1` in `beforeEach` for database-sensitive suites.
- `loadDatabase()` seeds a fresh v6 database on first read.
- Storage migration tests construct legacy v1/v2/v3/v4/v5 objects, write them, then assert preservation after reload, including the v4 → v5 → v6 and v5 → v6 additions.
- Graph tests create deterministic fixtures for nodes/edges/tasks/folders rather than depending on seed counts.
- Browser smoke mutations were reverted where practical: file/folder moves, folder rename, tree task order/name, and notebook entry content were restored; temporary folders were deleted.
- Mock latency is disabled in test mode to keep suites fast and deterministic.

---

## 10. Known gaps

1. **No automated E2E suite.** Phase 3 and Phase 4 interactions are covered by manual browser smoke tests plus unit/integration tests. Playwright is the recommended addition.
2. **No visual regression tests.** Graph cards, Kanban columns, dialogs, and dark-mode rendering are not snapshot-tested.
3. **No device-lab run.** Phase 3 used same-origin iframes for 390/768/1280 px. Phase 4 could not be re-verified at those widths because the embedded browser fixes content at 656 px; page-level overflow was checked at 656 px only.
4. **No FPS measurement.** The 200-node result is layout time only; render throughput is not profiled.
5. **No graph-authoring tests.** There is no write API for graph nodes/edges yet.
6. **No storage-quota simulation.** The save path swallows quota errors; that branch is not tested.
7. **No forced API-error UI test.** Graph/reasoning/collaboration query errors use the shared error path but were not forced during the smoke run.
8. **Notification generation is tested indirectly.** Phase 3 and Phase 4 mutations create notifications; the notification helpers themselves remain seed-tested.
9. **Cross-workspace scoping is partially tested.** Members have a dedicated foreign-workspace test; other Phase 4 collections filter by `workspace.id` in code but lack a dedicated foreign-record test.
10. **Document restore untested.** The contract accepts `document`, but no document editor exists.
11. **Binary snapshot export untested.** Export is a metadata manifest only.
12. **Phase 4 external behavior is simulated by design.** No email, OAuth exchange, provider sync, webhook delivery, or usable credential exists, so those paths cannot be end-to-end tested yet.
13. **Synthetic text selection is unsupported.** The floating TipTap comment action could not be triggered through the automation harness; anchored-comment validation is covered by `collaboration.test.ts`.
14. **Phase 4 error states are service-tested, not UI-forced.** Expired links, failed import rows, and cleanup edge cases have service coverage but no forced browser scenario.
15. **Insights empty state was forced with a project filter, not a truly empty database.** The pure zero-data test covers the empty calculation; the browser check used a completed project with no activity in the window.
16. **Run success has no failing seed run.** The 100% browser result reflects the seed; the 50% and null cases are covered by unit tests.
17. **Milestone history is not stored.** The chart is current-state by design and cannot be tested as a historical burn-down.
18. **Template editing UI is limited.** User templates can be created and deleted; renaming/replacing definitions is available through the API but has no dedicated edit dialog in Phase 5.
19. **Responsive widths remain harness-limited.** Phase 5 repeated the 656 px overflow/console pass; 390/768/1280 px emulation is still unavailable.

---

## 11. Recommended CI pipeline

```text
install → typecheck → lint → test → build
```

Run on every push once the repository has CI. Add a Playwright job before Phase 6 grows the productivity workflows further. Keep the demo database reset between browser jobs so screenshots and assertions are deterministic.
