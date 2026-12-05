# ResearchOS - Phase 7.0 Audit Report

**Audit:** evidence-based review after Phases 1-6
**Date:** December 3, 2026
**Repository:** `C:\Users\G Rudra\OneDrive\Desktop\ResearchOS`
**Database schema:** v7, key `researchos.demo.db.v1`
**Audit type:** read-only assessment. No product feature, schema, migration, seed, permission, or test was changed.

Companion deliverables:

- `BACKEND_API_CONTRACT_PROPOSAL.md`
- `DATA_MIGRATION_STRATEGY.md`
- `SECURITY_AND_PERMISSION_AUDIT.md`
- `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md`
- `TEST_COVERAGE_AND_RISK_REGISTER.md` (canonical finding IDs and counts)

---

## 1. Executive summary

### Verdict

| Question | Verdict |
| --- | --- |
| **Phase 7.0 audit gate** | **READY WITH CONDITIONS** |
| **Backend implementation readiness** | **NOT READY** |
| **Public/multi-user deployment readiness** | **NOT READY** |

The local demo is intact, honest about being a demo, and passes its quality gates: **171/171 tests**, lint clean, production build successful. Phases 1-6 behaviour is preserved by the existing suite and by source inspection.

The audit does **not** certify the system for a backend. It found **65 findings: 0 P0, 14 P1, 41 P2, 10 P3**. The P1 issues are concentrated in four themes:

1. **Silent data loss** - persistence failures are swallowed; corrupt/forward-version storage is reseeded; project deletion orphans scientific history.
2. **Unsafe backup/restore** - the workspace backup is incomplete; restore does not validate records or remap workspaces; nested references are not remapped.
3. **No tenant or permission boundary** - core CRUD has no service-layer authorization; core models lack `workspaceId`; a viewer can write comments.
4. **No safety net** - there are no permission-denial, isolation, restore-integrity, quota, E2E, or accessibility tests.

These are fixable without redesigning the product. The recommended path is: close the P1 data and authorization findings, add the contract and test matrix, then migrate. Do not replace `readDb`/`mutateDb` with HTTP calls mechanically; that would reproduce the gaps server-side.

### What "READY WITH CONDITIONS" means

The audit itself is complete and the demo may continue to be used and demonstrated. Phase 8 implementation may begin **only after explicit approval** and with the P1 remediation sequence agreed. This report does **not** approve remediation or Phase 8; it stops here.

---

## 2. Objective and scope

### Objective

Independently verify the Phase 1-6 completion claims and assess readiness for a backend, using evidence from source, tests, and executed commands. Produce six audit documents and update five existing documents only where the audit changes their claims.

### In scope

- Phase 1-6 functionality and limitations.
- Data integrity, provenance, and portability.
- Workspace isolation and permissions.
- Accessibility and responsive behaviour.
- Service/API contract readiness for `/api/v1`.
- localStorage-to-backend migration readiness.
- Test coverage and production risks.

### Out of scope / explicitly not done

- No feature development.
- No backend, database, object storage, authentication provider, or deployment.
- No PostgreSQL, FastAPI, Clerk, MinIO, S3, OAuth, or real provider integration.
- No change to `researchos.demo.db.v1`, migration history, seed data, or user data.
- No weakening of validation, permissions, or tests.
- No remediation, no Phase 8 work.

### Constraints encountered

- The development identity provider always returns the owner. Alternate viewer/editor/commenter identities cannot be exercised at the service boundary without changing the provider injection point. This is recorded as G-09; no code was changed.
- The embedded browser content width is fixed at ~656 px. 390/768/1280 px and screen-reader behaviour are **Probable/Unknown**, not Verified.
- No destructive restore/import was performed against the real demo database.

---

## 3. Repository state

| Item | State |
| --- | --- |
| Git repository | Yes |
| Working tree | Phases 3-6 changes and five documentation updates present; audit adds six new Markdown files |
| Build output | `dist/` present |
| Dependencies | Installed (`node_modules` present) |
| CI | None at repository root (`.github` absent) |
| Test runner | Vitest 2, jsdom, Testing Library |
| Database | localStorage v7; single user; single workspace |

The audit did not commit, reset, or clean the working tree.

---

## 4. Commands executed and results

| Command | Purpose | Result |
| --- | --- | --- |
| `npm test` | Full automated suite | **171 passed / 171**, 19 files |
| `npm run lint` | ESLint | **Pass**, no output |
| `npm run build` | `tsc -b && vite build` | **Pass**, 3683 modules transformed |
| `Get-ChildItem` / `Select-String` / `grep` | Inventory, permission checks, ARIA, tenants, tests | Used throughout; findings cite files and lines |
| Computed WCAG contrast | Theme/sidebar tokens | Values recorded in the accessibility audit |

### Build warnings (non-failing)

- Circular chunk: `charts -> vendor -> charts`.
- Chunks over 500 kB: `vendor` 718.77 kB, `charts` 391.84 kB, `editor` 354.48 kB.

### Test result detail

```
Test Files  19 passed (19)
Tests       171 passed (171)
```

The suite covers graph (28), collaboration (22), Phase 6 (22), templates (12), insights (10), research log (10), shortcuts (9), reasoning (7), feed (6), formatting (5), getting started (5), demo API (4), identity (4), login (3), notifications (3), storage (8), momentum (8), router (1+), library helpers (4).

### What was not run

- No E2E suite exists.
- No coverage threshold or report exists.
- No axe/accessibility automation exists.
- `npm run typecheck` was not treated as a gate; `npm run build` performs the real typecheck (`tsc -b`).

---

## 5. Verification of Phase 1-6 claims

The audit did not trust the completion documents. It checked source and tests.

| Phase | Claim | Evidence | Audit assessment |
| --- | --- | --- | --- |
| Stage 1 | Core workspace: auth shell, onboarding, dashboard, projects, tasks, milestones, notebooks, library, files, activity, settings | Routes in `src/app/router.tsx`; feature modules; tests | **Verified present**; CRUD auth gaps noted |
| Phase 1 | Today dashboard, research log, feed, notifications, quick capture, sync indicator, identity abstraction | `research-log.test.ts` (10), `feed.test.ts` (6), `notifications.test.ts` (3), identity provider | **Verified**; sync indicator is a simulator |
| Phase 2 | Shared graph canvas, project DAG, project tree, notebook outline, file tree, citation graph, knowledge graph | `graph.test.tsx` (28), graph API/lib/components | **Verified**; graph validation has gaps (cycles, duplicate edges, enums, cross-project) |
| Phase 3 | Experiments, runs, hypotheses/evidence, decisions, snapshots, versions/diff/restore | `reasoning.test.ts` (7), reasoning seed, APIs | **Verified**; project deletion and restore integrity gaps |
| Phase 4 | Sharing, reviews, comments, integrations, import, trash, members | `collaboration.test.ts` (22), APIs | **Verified functionally**; authorization and isolation gaps |
| Phase 5 | Insights, templates, getting started, shortcuts, command palette | `insights.test.ts` (10), `templates.test.ts` (12), `getting-started.test.ts` (5), `shortcuts.test.ts` (9) | **Verified**; templates are not workspace-scoped; command palette ARIA gap |
| Phase 6 | Adapter/registry, providers, import, export/backup/restore, API keys, webhooks, activity | `phase6.test.ts` (22), storage v7 tests, integrations/data APIs | **Verified functionally**; backup completeness and restore validation gaps |

**Conclusion:** Phases 1-6 are materially implemented and tested for the single-user demo. The completion claims are accurate about *features*; they are too strong about *security, data safety, and backend readiness*.

---

## 6. Findings summary

### Counts by severity

| Severity | Count | Meaning |
| --- | ---: | --- |
| P0 | **0** | No active remote compromise or unrecoverable seeded-data loss confirmed |
| P1 | **14** | Must fix before backend implementation |
| P2 | **41** | Fix before production |
| P3 | **10** | Hygiene/polish |
| **Total** | **65** | |

### Counts by area

| Area | P1 | P2 | P3 | Total |
| --- | ---: | ---: | ---: | ---: |
| A. Phase 1-6 limitations | 0 | 4 | 3 | 7 |
| B. Data integrity/provenance/portability | 4 | 8 | 1 | 13 |
| C. Workspace isolation/permissions | 3 | 5 | 0 | 8 |
| D. Accessibility/responsive | 1 | 7 | 0 | 8 |
| E. Service/API contract | 2 | 7 | 1 | 10 |
| F. localStorage to backend | 2 | 3 | 3 | 8 |
| G. Testing/production risk | 2 | 7 | 2 | 11 |
| **Total** | **14** | **41** | **10** | **65** |

### Confirmed P1 defects

| ID | Confirmed defect |
| --- | --- |
| B-01 | Project soft-delete leaves experiments, runs, hypotheses, evidence, decisions, snapshots, and reviews with a dangling `projectId`; the trash snapshot does not capture them, so restore cannot restore them. |
| B-02 | Workspace export/backup includes only 16 collections and omits graph, versions, folders, templates, collaboration, integrations, keys, webhooks, import jobs, trash, notifications, preferences, user/workspace, and Phase 6 job/delivery records. |
| B-03 | Clean restore replaces records verbatim with no schema validation, `workspaceId` remap, ID regeneration, or foreign-key checks. |
| B-05 | `saveDatabase` swallows quota/write errors; `mutateDb` returns success, so the UI and restore report a write that did not persist. |
| C-01 | Core CRUD APIs (projects, tasks, milestones, notebooks, experiments, runs, hypotheses, evidence, decisions, snapshots, history, library, files, graph, activity, notifications, artifacts, search, dashboard, feed, workspace, insights) have no service-layer permission checks; remove paths call `softDeleteArtifact` without `artifact:delete`. |
| C-02 | One workspace and one user; core models lack `workspaceId`; list APIs return every record; `assertWorkspace` only checks records that carry the field. |
| C-03 | Comment create/reply/resolve/reopen require only `artifact:read`; a viewer can mutate comment state. |
| D-01 | No skip link and no `<main>` landmark; keyboard users must traverse navigation on every route. |
| E-01 | No versioned transport boundary; feature APIs call localStorage directly and return UI-shaped objects. |
| E-02 | No runtime request/response validation; errors are unstructured `Error` strings. |
| F-01 | No ETL mapping or normalisation plan for the 36-key database. |
| F-02 | Missing tenancy/audit fields on core entities. |
| G-01 | No permission-denial or workspace-isolation tests. |
| G-02 | No backup/restore integrity tests for malformed, foreign, nested, or quota-failing payloads. |

### Notable P2 defects

- B-04 nested references not remapped on merge restore.
- B-06 corrupt/forward-version localStorage is silently reseeded and overwritten.
- B-07 clean restore leaves mixed-generation state.
- B-08 import overwrite has no version history.
- B-09 import trusts client-supplied records/status.
- B-10 `previewRestore` crashes on malformed paper entries.
- C-04 share roles are not enforced for content access.
- C-05 `listShares` writes during a read.
- C-06 templates are not workspace-scoped.
- C-07 restore uses `data:export` instead of an admin permission.
- D-02 contrast failures (2.25:1 sidebar labels, 4.49:1 light muted).
- D-04 command palette lacks combobox/listbox semantics.
- E-03/E-04 no pagination and global query keys.
- G-06 CSV formula injection.

### P3 examples

- Metadata-only files; activity/notification caps; build chunk warnings; import cancellation in memory; client-generated IDs; user/preferences not exported; integer-only backup version; typecheck script is effectively a no-op; no coverage threshold.

---

## 7. Area assessments

### A. Phase 1-6 limitations

**Assessment: FUNCTIONALLY COMPLETE, DEMO-HONEST, LOCAL-ONLY.**

The app is a coherent single-user local product. It does not pretend to have a server, real auth, real providers, or binary files. The limitations are documented in `IMPLEMENTATION_STATUS.md` and `ARCHITECTURE.md`.

Risks: whole-database reads, last-write-wins across tabs, capped activity/notifications, and simulated integrations (A-01 to A-07). None is a surprise; all must be replaced for production.

### B. Data integrity, provenance, portability

**Assessment: WEAK. NOT READY FOR BACKEND MIGRATION.**

This is the most serious area. The demo writes are not durable under quota failure (B-05), the backup is not a complete backup (B-02), restore trusts its input (B-03/B-04/B-10), and project deletion destroys relationships (B-01). Provenance exists for imports (good) but not for manually created core artifacts (B-11). There is no referential-integrity check (B-12).

The current tests prove the happy path, including restore rollback/merge/clean. They do not prove that a failed write is visible, that a foreign/malformed backup is rejected, or that nested references survive a merge.

### C. Workspace isolation and permissions

**Assessment: NOT READY. NO ENFORCEABLE TENANT BOUNDARY.**

The permission vocabulary and role matrix are good. Enforcement is not. Only 11 feature modules check permissions; at least 15 do not. Comments use `artifact:read` for writes. Artifact share roles are decorative. There is one workspace and one user, so the gaps are latent today, but a backend built on this contract would leak data.

The "viewer can comment" bug is a concrete contradiction of the role name and should be fixed regardless of backend timing.

### D. Accessibility and responsive

**Assessment: PARTIAL. NOT AA READY.**

Confirmed: no skip link/main landmark (P1), sidebar labels at 2.25:1, light muted text at 4.49:1, avatars without names, palette without combobox semantics, two charts without text alternatives, reduced-motion preference unused, graph keyboard limits.

Positive: Radix focus management, `aria-current`, labelled icon buttons, semantic tables, accessible insights charts, focus restoration in the shortcuts sheet.

Responsive code is thoughtful (mobile sheet, responsive grids, scroll containers, `max-h` dialogs), but only 656 px was tested. 390/768/1280 remains unverified.

### E. Service/API contract readiness

**Assessment: NOT READY. REQUIRES A TRANSPORT LAYER AND SCHEMAS.**

Feature APIs are UI-shaped and storage-coupled. There is no `/api/v1`, no pagination, no ETag/idempotency, no error codes, and no runtime validation. `BACKEND_API_CONTRACT_PROPOSAL.md` provides the target contract and a mechanical migration path via a `ResearchClient` interface.

The good news: the feature boundaries are already clean enough to insert a client. The bad news: doing so without fixing authorization and tenancy would preserve the defects.

### F. localStorage-to-backend migration readiness

**Assessment: NOT READY. NO ETL, NO TENANCY, NO BINARY PLAN.**

The v7 schema is well understood and the migration chain is additive and tested. But the database is denormalised, core records lack tenant/audit fields, nested structures need schemas, file bytes do not exist, and the current export is incomplete. `DATA_MIGRATION_STRATEGY.md` defines a phased ETL with reconciliation, rollback, and a cutover checklist.

### G. Testing and production risk

**Assessment: GOOD HAPPY-PATH COVERAGE, DANGEROUS BLIND SPOTS.**

171 tests are a real asset. They prove Phase 1-6 behaviour, graph layout, import/export, restore happy paths, and identity basics. They do not prove authorization denial, tenant isolation, restore rejection, quota failure, corrupted storage recovery, accessibility, or responsive behaviour.

The most valuable next test investment is an injectable identity provider plus a role/tenant matrix and restore fault injection. Then Playwright + axe.

---

## 8. Top 10 risks

| Rank | Risk | Findings | Why it matters |
| ---: | --- | --- | --- |
| 1 | Silent data loss on write/quota | B-05, A-01, B-06 | User sees success; change disappears on reload; no recovery UI. |
| 2 | "Backup" is not a backup | B-02, B-03, B-07, G-02 | Users may rely on an incomplete archive and lose collaboration/graph/history. |
| 3 | No tenant boundary | C-02, C-01, F-02, G-01 | A backend built on this model leaks across workspaces. |
| 4 | Restore injects invalid/foreign data | B-03, B-04, B-10 | Crafted/stale backups corrupt the workspace and crash pages. |
| 5 | Core writes are unauthorized | C-01, C-03, C-04 | Viewer/commenter roles are not enforced; UI hiding is the only control. |
| 6 | Project deletion destroys provenance | B-01 | Scientific history becomes unreachable and unrestorable. |
| 7 | Import trusts the client | B-09 | Server-side import would accept forged statuses/records. |
| 8 | Accessibility Level A blockers | D-01, D-02, D-04 | Keyboard/screen-reader users cannot reliably use the app. |
| 9 | No contract or validation | E-01, E-02, E-05 | Backend integration is a rewrite, not a swap; errors are untyped. |
| 10 | Testing blind spots | G-01, G-02, G-03, G-08 | The riskiest paths have no tests. |

---

## 9. Remediation sequence

This is a recommendation, not an executed plan. Nothing below was implemented.

### Stage 0 - Safety (before anything else)

1. **B-05** make persistence failure observable; add a quota test.
2. **B-06** quarantine corrupt/forward-version data; never auto-overwrite.
3. **B-02** make the export complete or relabel it as partial.
4. **B-01** define project deletion policy; capture all children in trash.

### Stage 1 - Restore integrity

5. **B-03/B-04/B-07/B-10** schema validation, workspace remap, nested reference map, explicit collection selection, admin-only `data:restore`.
6. **G-02** restore fault-injection tests.

### Stage 2 - Authorization and tenancy

7. **C-01/C-03/C-04/C-05/C-06/C-08** enforce every mutation; dedicated comment permissions; read-only `listShares`; scoped templates; aligned review transitions.
8. **C-02/F-02** add `workspaceId` + audit/version fields; scope every query; plan RLS.
9. **G-01/G-09** injectable identity and the role/tenant matrix.

### Stage 3 - Contract

10. **E-01/E-02** `ResearchClient` + `/api/v1` + Zod + error codes.
11. **E-03..E-09** pagination, query keys, concurrency, dates, async jobs.
12. **F-01..F-08** execute the migration plan in dry-run mode.

### Stage 4 - Accessibility and responsive

13. **D-01/D-02/D-04** skip link/main, contrast, palette semantics.
14. **D-03/D-05/D-06/D-07/D-08** avatars, charts, motion, graph, viewport tests.

### Stage 5 - Operations

15. **G-03..G-08** Playwright, axe, CI, performance, export-injection tests.
16. **A-07/E-10/F-06..F-08/G-10/G-11** bundle splitting, demo-flag stripping, server IDs, per-collection schema versions, typecheck/coverage hygiene.

---

## 10. Files inspected

### Configuration and docs

- `package.json`, `tsconfig*.json`, `vite.config.ts`, `vitest.config.ts`, `tailwind.config.ts`, `eslint.config.js`
- `IMPLEMENTATION_STATUS.md`, `ARCHITECTURE.md`, `API_DOCUMENTATION.md`, `TESTING.md`, `DEVELOPMENT_LOG.md`

### Persistence, identity, types

- `src/services/mock/storage.ts`, `client.ts`, `seed.ts`, `collaboration-seed.ts`, `reasoning-seed.ts`, `directory.ts`, `template-seed.ts`, `storage.test.ts`
- `src/services/identity/types.ts`, `development-provider.ts`, `index.ts`, `use-identity.ts`, `identity.test.ts`
- `src/types/index.ts`, `src/lib/query-keys.ts`, `src/lib/format.ts`, `src/lib/checksum.ts`
- `src/store/auth-store.ts`, `sync-store.ts`, `ui-store.ts`

### Feature APIs and logic

- `src/features/projects/api.ts`, `experiments/api.ts`, `runs/api.ts`, `notebooks/api.ts`, `library/api.ts`, `files/api.ts`, `tasks/api.ts`, `milestones/api.ts`, `hypotheses/api.ts`, `evidence/api.ts`, `decisions/api.ts`, `snapshots/api.ts`, `history/api.ts`, `insights/api.ts`, `search/api.ts`, `dashboard/api.ts`, `feed/api.ts`, `workspace/api.ts`, `auth/api.ts`
- `src/features/collaboration/access.ts`, `sharing/api.ts`, `comments/api.ts`, `reviews/api.ts`, `members/api.ts`, `templates/api.ts`, `trash/api.ts`, `import/api.ts`, `import/lib/*`, `integrations/api.ts`, `integrations/registry.ts`, `integrations/lib.ts`, `integrations/adapters/*`, `settings/data-api.ts`, `graph/api.ts`, `graph/lib/validation.ts`, `graph/lib/outline.ts`, `graph/hooks/use-graph-focus.ts`
- `src/features/graph/components/*` (canvas, node card, citation tab, filters, detail panel)
- `src/components/layout/*`, `src/components/navigation/*`, `src/components/shared/*`, `src/components/ui/dialog.tsx`, `sheet.tsx`
- `src/app/router.tsx`, `router.test.tsx`

### Tests

- `src/features/graph/graph.test.tsx`, `collaboration.test.ts`, `phase6.test.ts`, `templates/templates.test.ts`, `insights/insights.test.ts`, `research-log/research-log.test.ts`, `reasoning.test.ts`, `feed/feed.test.ts`, `getting-started/getting-started.test.ts`, `demo-api.test.ts`, `notifications/notifications.test.ts`, `library/lib.test.ts`
- `src/components/navigation/shortcuts.test.ts`
- `src/services/identity/identity.test.ts`, `src/services/mock/storage.test.ts`
- `src/lib/format.test.ts`, `momentum.test.ts`
- `src/features/auth/pages/login-page.test.tsx`, `src/app/router.test.tsx`

### Styles

- `src/styles/index.css`, `src/components/layout/sidebar.tsx`, `src/components/shared/avatar-group.tsx`, `src/components/shared/search-input.tsx`
- Chart files: `src/features/dashboard/pages/dashboard-page.tsx`, `src/features/insights/components/insights-charts.tsx`, `src/features/research-log/pages/research-log-page.tsx`

---

## 11. Additional audit tests

### Executed

- Full test suite (171 tests).
- Lint and production build.
- Permission-call inventory across all feature modules.
- Workspace-ID inventory across models and APIs.
- ARIA/landmark/keyboard inventory.
- Computed WCAG contrast for theme and sidebar tokens.

### Proposed but not implemented

The audit did not add tests that would require modifying product code. The following are specified in `TEST_COVERAGE_AND_RISK_REGISTER.md` section 6:

1. Role/tenant matrix with an injectable identity provider.
2. Two-workspace isolation tests.
3. Comment viewer/commenter write tests.
4. Project delete/restore integrity tests.
5. Backup completeness test.
6. Restore schema/foreign-workspace/nested-reference rejection tests.
7. Quota-failure and corrupt-storage tests.
8. CSV injection test.
9. Command palette ARIA component test.
10. Skip link/main landmark test.
11. Axe scan and 390/768/1280 Playwright matrix.
12. Browser restore upload test.

Adding tests 1-3 requires an identity injection point; adding test 8 requires a code change to fix injection. Both are proposed, not done.

---

## 12. Audit limitations

1. **Single identity.** The development provider always returns the owner, so viewer/editor/commenter enforcement could not be exercised end-to-end. Findings are code-verified but not runtime-verified for those roles.
2. **Viewport.** The embedded browser fixes content at ~656 px. 390/768/1280 and 200% zoom are untested; responsive findings are Probable.
3. **No screen reader or axe.** Accessibility findings are based on source and contrast math; several checklist rows are Unknown.
4. **No destructive actions.** No restore, import overwrite, project delete, permanent delete, reset, or reseed was performed against the real database.
5. **No live providers.** OAuth, sync, API keys, and webhooks are simulations; security is assessed as a contract, not a live integration.
6. **No CI history or coverage report.** Gate results are from this session's commands.
7. **Static analysis only for some paths.** TypeScript and ESLint pass, but they cannot prove authorization or data integrity.
8. **Documentation drift.** Some docs contain legacy mojibake in shell-rendered output; the UTF-8 file content is authoritative. The audit used exact source anchors.

---

## 13. Conclusion and next step

Phases 1-6 delivered a broad, coherent, well-tested local research workspace. The demo is honest about its limits and the code is organized enough to evolve. The audit found no P0 issue and no evidence that the demo is currently broken for its intended single-user use.

However, the system is **not backend-ready**. Fourteen P1 findings must be addressed first, and the two most urgent are not glamorous: make failed writes visible, and make backup/restore safe. After that, add tenant/audit fields, enforce authorization in the service layer, define the `/api/v1` contract, and build the test matrix.

**Formal verdict: READY WITH CONDITIONS.**
**Backend readiness: NOT READY.**

No remediation was performed. No Phase 8 work was started. The audit stops here and awaits explicit approval of the findings and the remediation sequence.
