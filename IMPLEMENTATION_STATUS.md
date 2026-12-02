# ResearchOS — Implementation Status

Last updated: **December 2, 2026**

Current phase: **Phase 5 — Insights, Templates & Productivity: complete, awaiting approval**

Phases 1–4 are preserved and regression-tested. Phase 5 adds a real-data insights surface, reusable project/notebook/protocol/experiment templates, a derived getting-started checklist, a keyboard-shortcut guide, and expanded command-palette coverage on top of the existing local demo architecture. No backend, authentication, AI analytics/templates, billing, realtime, publication API, or redesign has been started; authentication remains deferred to Phase 9.

---

## 1. Phase overview

| Phase | Scope | Status |
| --- | --- | --- |
| Stage 1 | Core research workspace: auth shell, onboarding, dashboard, projects, tasks, milestones, notebooks, library, files, activity, settings, local demo data | Complete (baseline preserved) |
| Phase 1 | Daily Research Experience: Today dashboard, Research Log, Research Feed, Notifications, Quick Capture, Sync Indicator, development identity abstraction | Complete (approved) |
| Phase 2 | Research Knowledge Graph: shared graph canvas, project DAG, project tree, notebook outline, file tree, citation graph, knowledge graph | Complete (approved) |
| Phase 3 | Scientific Reasoning Engine: experiments, runs, hypotheses/evidence, decisions, snapshots, version history/diff/restore, Phase 1/2 integration | Complete (approved) |
| Phase 4 | Collaboration & Trust: sharing, reviews, comments, integrations, import, trash/recovery, workspace members | Complete (approved) |
| Phase 5 | Insights, Templates & Productivity: insights, templates, getting started, shortcuts guide, command palette expansion | **Complete, awaiting approval** |
| Phases 6–8 | Defined by the Stage 2+ specification | Not started |
| Phase 9 | Authentication (Clerk or equivalent) behind the identity provider | Not started (by design) |

---

## 2. Quality-gate results

Run from the repository root on December 2, 2026.

| Gate | Command | Result |
| --- | --- | --- |
| TypeScript | `npm run build` (`tsc -b`) | Pass, no diagnostics |
| Lint | `npm run lint` | Pass, no warnings or errors |
| Automated tests | `npm test` | Pass, **148 tests in 18 files** (21 Phase 5 tests) |
| Production build | `npm run build` | Pass, **3,669 modules transformed**; pre-existing chunk-size/circular-chunk warnings only |
| Console errors | Browser smoke test | None on Insights, Templates, dashboard, project detail, notebook editor, or Research Log |
| Persistence | Browser smoke test | Template create/delete and getting-started dismiss/restore survived reloads; v6 migration preserved records |
| Responsive | Browser smoke test | No page-level horizontal overflow at the embedded browser width (656 px, below the 768 px breakpoint). 390/768/1280 px emulation is unavailable in this harness (see Limitations) |
| Accessibility | Manual + shared-component review | Charts expose `role="img"` labels, the shortcut sheet is a labelled dialog that restores focus on close, `?` is ignored in inputs/textareas/selects/contenteditable, and the progress ring exposes `role="progressbar"` |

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

## 4. Database and persistence

- Database version **6** in `researchos.demo.db.v1`; v1 → v2 → v3 → v4 → v5 → v6 migration is additive and never resets user data.
- New in v6: `templates` and `preferences.gettingStartedDismissedAt`.
- Migration paths tested: v4 → v5 → v6 and v5 → v6; project, notebook, and research-log IDs are preserved.
- Phase 5 seed counts: **11 system templates** (3 project, 3 notebook, 3 protocol, 2 experiment) and a null dismissal timestamp.
- `log_19` was moved to `daysAgo(18)` so the seeded `proj_amr` project has no research activity for 16 days and appears in the stalled-projects table.
- All writes go through `mutateDb`; reads go through `readDb`; no page imports seed arrays.
- System templates are seeded idempotently; user templates are stored alongside them and never replace system records.

---

## 5. Phase 1–4 preservation

- Dashboard, Projects, Project detail, Tasks, Notebooks, Notebook editor, Library, Files, Feed, Activity, Notifications, Knowledge Graph, Project DAG, Project Tree, Research Log, Experiments, Hypotheses, Decisions, Snapshots, Reviews, Import, Trash, Members, Integrations, and Settings all loaded without console errors in the regression pass.
- Existing routes, design tokens, shared components, and mock APIs keep their behavior.
- The v5 → v6 migration appends templates and the dismissal preference without replacing any Stage 1 or Phase 1–4 record.
- The identity provider remains the single permission boundary; the demo identity is the workspace owner.
- Existing create dialogs gained an optional template prefill; creating without a template behaves exactly as before.

---

## 6. Known limitations

1. **Local browser only.** All records live in `localStorage`; there is no server, multi-device sync, or realtime collaboration.
2. **Insights are descriptive, not predictive.** Metrics, trends, and sparklines are calculated from local records. There is no AI analysis, forecasting, or anomaly detection.
3. **Milestone chart is current-state.** ResearchOS does not store milestone history, so the chart is explicitly not a historical burn-down.
4. **Publication funnel is a demo mapping.** It maps library reading status to funnel stages and keeps `Published` at 0; there is no publication pipeline or journal API.
5. **Run success is seed-dependent.** The demo seed has no failed terminal runs, so the rate shows 100% where terminal runs exist. The calculation handles failures and “no terminal runs” correctly.
6. **Templates are local records.** They are not shared across devices, and system templates are read-only by design.
7. **Derived notebook templates omit private bodies.** Only entry titles are copied, intentionally avoiding private note content.
8. **Responsive verification is harness-limited.** The embedded browser has a fixed 656 px content width; 390/768/1280 emulation is unavailable. Page-level overflow was checked at 656 px.
9. **Accessibility findings are shared.** Remaining contrast/accessible-name findings come from shared muted text and global header controls, not the new Phase 5 forms.
10. **Development identity and simulated sync.** The signed-in user is the demo workspace owner; the sync indicator performs no network I/O.
11. **Caps.** Activity is capped at 120 events and notifications at 80.

---

## 7. Deferred placeholders (justified)

1. **Historical milestone analytics.** Requires an event-history store for milestone status changes; the current model keeps only current status.
2. **Real publication tracking.** Requires a publication pipeline or journal API; the funnel is explicitly a demo mapping.
3. **AI-generated insights or templates.** Out of scope by the Phase 5 brief; all insights are deterministic calculations over local records.
4. **Shared/team template library.** Requires the Phase 9 backend; templates are workspace-local records today.

---

## 8. Exact next task

**Wait for explicit user approval of Phase 5.** After approval, begin Phase 6 exactly as defined in the Stage 2+ specification, without starting any later phase.
