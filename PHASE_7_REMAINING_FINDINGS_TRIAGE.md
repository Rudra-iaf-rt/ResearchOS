# ResearchOS - Phase 7 Remaining Findings Triage

Documentation deliverable | December 5, 2026
Scope: reconstruct and verify the complete P2/P3 triage matrix from the Phase 7.0 audit and Phase 7.1/7.2 remediation records.
Status: **documentation only. No application source, schema, storage key, dependency, or backend was changed.**

Canonical source: `TEST_COVERAGE_AND_RISK_REGISTER.md` (65 findings: 14 P1, 41 P2, 10 P3).
Companion: `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md` section 8, `PHASE_8_MIGRATION_ROADMAP.md`, `PHASE_7_AUDIT_REPORT.md`.

---

## 1. Provenance and verification method

The matrix was reconstructed from these sources:

| Source | Role |
| --- | --- |
| `TEST_COVERAGE_AND_RISK_REGISTER.md` | Authoritative finding register (ID, severity, description, evidence, impact, remediation, original target phase) |
| `PHASE_7_AUDIT_REPORT.md` | Audit narrative and severity summary |
| `SECURITY_AND_PERMISSION_AUDIT.md` | Security/permission findings |
| `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md` | Accessibility findings and Phase 7.2 remediation record |
| `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md` | Phase 7.2 disposition matrix |
| `PHASE_8_MIGRATION_ROADMAP.md` | Phase 8 gates and Phase 9 deferrals |
| `DEVELOPMENT_LOG.md` | Phase 7.1/7.2 implementation evidence |
| `IMPLEMENTATION_STATUS.md` | Phase 7.1/7.2 result summaries |

Verification performed:

- Extracted every `| <ID> |` row from the register and counted severities: **14 P1, 41 P2, 10 P3**.
- Confirmed the P2+P3 total is **51**.
- Confirmed no finding ID appears in `PHASE_7_AUDIT_REPORT.md`, `SECURITY_AND_PERMISSION_AUDIT.md`, or `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md` that is absent from the register.
- Programmatically counted the blueprint matrix rows per disposition and reconciled to 51 (see section 3).

The register's "Phase" column records the **original audit target**, not the final disposition. Where Phase 7.1/7.2 remediated a finding earlier than its original target - or where the final Phase 7.2 clarification moved A-05 and E-10 from Phase 9 to Phase 8 - the change is documented in section 5 and section 7.1 with evidence. No other disposition was changed.

---

## 2. Disposition vocabulary

| Disposition | Meaning |
| --- | --- |
| Closed 7.1 | Fully remediated during Phase 7.1 |
| Closed 7.2 | Fully remediated during Phase 7.2 |
| Partial 7.1 | Meaningful Phase 7.1 progress; remainder tracked for Phase 8 |
| Partial 7.2 | Meaningful Phase 7.2 progress; remainder tracked for Phase 8 |
| Deferred Phase 8 | Not yet addressed; required for backend readiness |
| Deferred Phase 9 | Requires real auth, object storage, or account migration; not a Phase 8 blocker |
| Accepted | Documented limitation with a rationale; no code change |

"Target phase" is where the **remaining** work happens. Closed items show "None (closed)".

---

## 3. Reconciliation summary

| Disposition | Count | Finding IDs |
| --- | ---: | --- |
| Closed 7.1 | 2 | C-07, G-09 |
| Closed 7.2 | 6 | D-02, D-03, D-04, D-05, D-06, G-06 |
| Partial 7.1 | 4 | B-11, E-05, E-07, G-08 |
| Partial 7.2 | 2 | D-07, E-03 |
| Deferred Phase 8 | 32 | A-01, A-03, A-05, A-06, A-07, B-04, B-06, B-07, B-08, B-09, B-10, B-12, B-13, C-04, C-05, C-06, C-08, D-08, E-04, E-06, E-08, E-09, E-10, F-03, F-05, F-06, F-08, G-03, G-04, G-05, G-07, G-11 |
| Deferred Phase 9 | 4 | A-02, A-04, F-04, F-07 |
| Accepted | 1 | G-10 |
| **Total** | **51** | |

Reconciliation check: 2 + 6 + 4 + 2 + 32 + 4 + 1 = **51**. Every finding is accounted for exactly once.

---

## 4. Complete triage matrix

| Finding ID | Severity | Finding | Phase 7.2 disposition | Target phase | Reason | Required action | Acceptance criteria |
| --- | --- | --- | --- | --- | --- | --- | --- |
| A-01 | P2 | Single-browser localStorage; whole-DB read/write with no tab lock, revision check, or merge. | Deferred | Phase 8 | Needs row-level server writes and optimistic concurrency; local demo is single-user by design. | Row-level writes + optimistic concurrency; optionally BroadcastChannel/storage-event notice. | Concurrent two-tab write: one wins, the other gets a conflict notice; no silent overwrite. |
| A-02 | P2 | Demo auth accepts any valid email and 6+ char password; client-side Zustand session with no token. | Deferred | Phase 9 | Requires a real identity provider and token; a local gate cannot be made secure. | Replace with Clerk/OIDC provider; keep the demo banner until then. | Unauthenticated access denied; session backed by a real token. |
| A-03 | P2 | Zotero, ORCID, GitHub, Drive, API keys, webhooks are deterministic simulations. | Deferred | Phase 8 | Simulated flags exist but must be enforced consistently in exports/activity. | Preserve simulation status (as explicit provider/env metadata, per E-10); add one demo-status component; enforce the label everywhere. | Every simulated connection/delivery/export carries a visible demo label. |
| A-04 | P3 | Files are metadata only; no binary content, hash, MIME type, or object storage. | Deferred | Phase 9 | Requires object storage and hashing, which is a Phase 9 infrastructure concern. | Add object storage and content hashes; keep the metadata contract stable. | File bytes, hash, and object key are stored and restorable. |
| A-05 | P3 | Activity capped at 120, notifications at 80; trash has 30-day expiry but no scheduled purge. | Deferred | Phase 8 | The original finding is missing server-side retention/purge functionality. Phase 8 already owns durable jobs (blueprint §7) and the audit design makes retention/purge tests a Phase 8 acceptance criterion; no Phase 9 infrastructure is required. | Implement durable, workspace-scoped retention jobs: trash 30-day expiry and permanent purge; activity/notification projections; export/backup retention (90 days); webhook-delivery retention (30 days); configurable periods; audit each destructive purge; document the caps in the UI. | Eligibility, scheduling, retry, failure-recovery, workspace-isolation, and purge-audit tests pass; expired trash is permanently deleted; retained records survive; caps documented. |
| A-06 | P2 | Every read parses and materialises the whole DB; dashboard/graph/search recompute each call. | Deferred | Phase 8 | Needs server pagination, indexes, and query planning. | Add pagination, indexes, and server queries; measure with a large fixture. | Read cost is bounded; 10k-record fixture meets the performance budget. |
| A-07 | P3 | Build emits a circular chunk warning and three chunks over 500 kB. | Deferred | Phase 8 | Build/vendor-splitting concern, not a data-safety blocker. | Split chart/editor vendors; remove the charts→vendor→charts cycle. | No circular chunk warning; chunks under 500 kB. |
| B-04 | P2 | Merge restore remaps only top-level refs, not nested arrays or comment anchors. | Deferred | Phase 8 | Needs a typed reference map covering every nested reference field. | Walk every known reference field including nested arrays; add round-trip tests. | Nested refs (decision.artifacts, snapshot.manifest, experiment.artifactRefs, review.artifactId, anchors) remap correctly. |
| B-06 | P2 | `loadDatabase` reseeds/overwrites on corrupt JSON, missing version, or forward version. | Deferred | Phase 8 | Needs quarantine and recovery UX instead of automatic reseed. | Preserve raw value under a quarantine key; recovery screen; never auto-overwrite; forward-version refusal with export. | Corrupt/forward DB is never overwritten; recovery path restores or exports. |
| B-07 | P2 | Clean restore replaces only present collections, mixing generations. | Deferred | Phase 8 | Needs explicit collection selection + diff or full replacement semantics. | Require explicit collection selection and show a diff, or treat clean as full replacement plus seed defaults. | No mixed-generation workspace after a clean restore. |
| B-08 | P2 | Import overwrite mutates a paper in place without a version or preserved prior record. | Deferred | Phase 8 | Needs versioning before overwrite and an undo path. | Record a paper version before overwrite; add undo; require per-row confirmation. | An accidental overwrite is recoverable from history. |
| B-09 | P2 | `executeImport` trusts client `status`/`mapped` values; no revalidation. | Deferred | Phase 8 | Server must revalidate and derive status; a crafted job is an injection path. | Revalidate on the server at execution; derive status server-side; never accept client status/mapped. | Crafted job cannot mark invalid rows valid or bypass duplicate detection. |
| B-10 | P2 | `previewRestore` casts payloads without validation; malformed entries throw TypeError. | Deferred | Phase 8 | Needs shape validation before preview and structured errors. | Validate shape before preview; return structured `RestoreValidationError` with row/field detail. | Malformed entries produce a clear row/field error, not a raw TypeError. |
| B-11 | P2 | Core records lack `createdBy`, `updatedBy`, `deletedAt`, and provenance. | Partial 7.1 | Phase 8 | Schema v8 backfilled `workspaceId`/`createdBy`/`updatedBy`; `deletedAt`/provenance/mutation log remain. | Add audit columns and a mutation log at the service boundary; backfill where possible. | Every core record answers who created/updated/deleted it. |
| B-12 | P2 | No referential-integrity check on load, restore, delete, or import. | Deferred | Phase 8 | Needs FK constraints and an integrity report. | Add integrity validation (nullable refs only where modelled) and a repair report. | Dangling IDs are rejected or reported; no silent broken links. |
| B-13 | P3 | Import cancellation is a module-level in-memory Set; lost on reload, invisible to other tabs. | Deferred | Phase 8 | Needs durable job state owned by the worker/server. | Persist cancellation on the job; make the worker/server own cancellation. | Cancellation survives reload and works across tabs. |
| C-04 | P2 | Artifact `ShareRole` is persisted/displayed but never consulted; access uses workspace role only. | Deferred | Phase 8 | Needs effective permission = workspace role ∩ share role. | Resolve effective permission as the intersection; add deny tests. | A share viewer cannot exceed the workspace role; deny matrix passes. |
| C-05 | P2 | `sharingApi.listShares` is a read-looking method that writes an owner share. | Deferred | Phase 8 | A read must not mutate; owner shares should be materialized at creation/migration. | Materialize owner shares at artifact creation/migration; make list read-only. | `listShares` has no write side effects and cannot race. |
| C-06 | P2 | `templatesApi.list`/`get` return all templates without workspace filtering. | Deferred | Phase 8 | Templates carry `workspaceId` but are returned globally. | Filter list/get by current workspace; make system templates explicit global records. | Foreign-workspace templates are not returned. |
| C-07 | P2 | Restore was gated by `data:export` instead of a destructive/admin permission. | Closed 7.1 | None (closed) | Phase 7.1 added `data:restore` and gated restore with it (see `DEVELOPMENT_LOG.md`, `IMPLEMENTATION_STATUS.md`). | None. | Restore requires `data:restore`; an editor with export cannot restore (covered by `phase7-1.test.tsx`). |
| C-08 | P2 | Review transitions assert reviewer/owner but not `review:submit`; create does. | Deferred | Phase 8 | Transition permissions are inconsistent and easy to misread. | Define transition permissions explicitly (reviewer must hold `review:submit`; owner override) and test. | A non-`review:submit` reviewer cannot approve; owner override is tested. |
| D-02 | P2 | Sidebar labels 2.25:1; light muted 4.49:1; placeholder 2.71:1. | Closed 7.2 | None (closed) | Phase 7.2 darkened light muted to `215 18% 43%`, raised placeholders, raised sidebar labels to `text-white/60`. | None. | Muted/background ≈5.24:1; sidebar labels ≥6.4:1; placeholders raised. |
| D-03 | P2 | Avatars have no accessible name; group/overflow undescribed. | Closed 7.2 | None (closed) | Phase 7.2 added `role="img"` + `aria-label`, labelled group, overflow label. | None. | Avatar announces the person name; group describes overflow. |
| D-04 | P2 | Command palette lacks combobox/listbox/option semantics and `aria-activedescendant`. | Closed 7.2 | None (closed) | Phase 7.2 implemented the ARIA combobox pattern with Home/End and active-option ids. | None. | `phase7-2.test.tsx` passes; active option is announced. |
| D-05 | P2 | Dashboard and research-log charts have no `role="img"`/text alternative. | Closed 7.2 | None (closed) | Phase 7.2 wrapped both charts with `role="img"` and summary labels. | None. | Both charts expose a summary label. |
| D-06 | P2 | `preferences.reduceMotion` stored but not applied globally. | Closed 7.2 | None (closed) | Phase 7.2 added `MotionSync`, CSS, and a JS opt-out. | None. | `reduce-motion` class applied; transitions collapse. |
| D-07 | P2 | Graph not fully keyboard operable; no table alternative. | Partial 7.2 | Phase 8 | Phase 7.2 added arrow-key sibling focus, Escape, `nodesFocusable`, instructions; roving tabindex/list view/pan-zoom/table remain. | Add roving tabindex/list view, keyboard pan/zoom, edge descriptions, and a table alternative. | Keyboard user can traverse all nodes and read edges via a table. |
| D-08 | P2 | Responsive behaviour only checked at 656 px; 390/768/1280 unverified. | Deferred | Phase 8 | Needs a Playwright viewport matrix (currently not installed). | Add Playwright viewport tests; confirm no page-level overflow; card/list fallbacks for wide tables. | Viewport tests pass at 390/768/1280. |
| E-03 | P2 | List methods return whole arrays; no pagination/filter/sort contract. | Partial 7.2 | Phase 8 | Phase 7.2 added the allow-listed `ListQuery` contract and `listPage` for library/projects; remaining services and server cursor pagination outstanding. | Adopt the contract across all growing collections; add server cursor pagination. | Every growing collection paginates via allow-listed fields. |
| E-04 | P2 | Query keys are global with no workspace/filter/page dimension. | Deferred | Phase 8 | Needs workspace- and query-scoped cache keys. | Key by workspace and normalized query params; use `placeholderData` for paging. | No cross-workspace cache collision; paging shows stable data. |
| E-05 | P2 | Error handling string-based and inconsistent; return shapes vary. | Partial 7.1 | Phase 8 | Phase 7.1 added typed `AppError`/`ErrorCode`; response envelopes and per-endpoint error docs remain. | Define response envelopes and error codes; document per endpoint. | Every endpoint returns a stable envelope and error code. |
| E-06 | P2 | Mutations have no idempotency key, ETag/If-Match, row version, or conflict response. | Deferred | Phase 8 | Needs server concurrency primitives. | Add `version`, `If-Match`, `Idempotency-Key` for POSTs, and 409 conflicts. | Retry creates one row; concurrent edit returns 409 with current entity. |
| E-07 | P2 | Actor/workspace stamping is inconsistent across collections. | Partial 7.1 | Phase 8 | Schema v8 backfilled core records; standardized columns and a single stamping boundary remain. | Standardize audit columns on every table and stamp at one boundary. | Every table has consistent audit columns. |
| E-08 | P2 | Import is an in-memory async loop; no job resource, status, or resumable cursor. | Deferred | Phase 8 | Needs durable job resources. | Model imports as durable jobs with status, progress, cursor, and cancellation. | A job survives reload and resumes from its cursor. |
| E-09 | P2 | Dates use client-local `new Date()`; no timezone/locale contract. | Deferred | Phase 8 | Needs a UTC/date contract. | Store UTC timestamps, date-only fields as `DATE`, and send timezone/locale where needed. | Day boundaries are consistent across timezones. |
| E-10 | P3 | Demo markers (`simulated`, `demo_not_a_real_key_`, "not configured") embedded in records/DTOs. | Deferred | Phase 8 | This is a DTO/domain-separation issue that Phase 8 resolves while defining the v1 contract; `BACKEND_API_CONTRACT_PROPOSAL.md` already lists it as a v1 compatibility rule. No real OAuth or provider sync is needed. | Keep demo-only literals out of shared/persisted DTOs; represent simulation through explicit provider capability/environment metadata (response `meta` or adapter metadata); preserve simulated adapters; add contract tests for development and production shapes. | Production response/export DTOs contain no demo-only literal; simulation status is explicit metadata; simulated adapters still work; contract tests pass; no real provider introduced. |
| F-03 | P2 | Nested JSON (notebook HTML, parameters, alternatives, manifest, config, events, anchors) lacks schemas. | Deferred | Phase 8 | Blind JSONB blocks querying, validation, and safe rendering. | Define JSONB schemas with version fields; sanitize HTML at render; index searchable fields. | Nested structures validate on read/write; HTML is sanitized. |
| F-04 | P2 | No file bytes, hashes, or object keys to migrate. | Deferred | Phase 9 | Requires object storage. | Add object storage in Phase 9; mark metadata-only files explicitly. | File content is stored and restorable. |
| F-05 | P2 | No row version or optimistic concurrency; last write wins. | Deferred | Phase 8 | Needs version columns and conflict handling. | Add `version` and `If-Match`; return 409 with the current entity. | Stale write is rejected with the current entity. |
| F-06 | P3 | IDs are client-generated with `Math.random()`/`Date.now()`; seeds generated at runtime. | Deferred | Phase 8 | Server should be authoritative for IDs. | Let the server issue UUIDv7/ULID; keep client IDs only as import aliases. | Server-issued IDs; legacy aliases mapped. |
| F-07 | P3 | User/workspace/preferences/profile are not exported; account migration undefined. | Deferred | Phase 9 | Requires identity-provider/account migration. | Add a separate account/profile export or migrate from the identity provider. | Account and preferences migrate. |
| F-08 | P3 | Backup schema is a single integer with no per-collection versioning. | Deferred | Phase 8 | Needs per-collection versions and migration functions. | Add per-collection schema versions and migration functions. | Older payloads migrate field-by-field. |
| G-03 | P2 | No E2E runner or real viewport matrix. | Deferred | Phase 8 | Blocked on Playwright approval/install. | Add Playwright with 390/768/1280 projects, seeded storage, and smoke flows. | E2E smoke passes across the viewport matrix. |
| G-04 | P2 | No axe or visual regression checks. | Deferred | Phase 8 | Blocked on `@axe-core/playwright` approval/install. | Add `@axe-core/playwright` and screenshot snapshots for key screens. | Zero serious/critical axe issues on main routes. |
| G-05 | P2 | No performance/load test; only a 200-node layout unit test. | Deferred | Phase 8 | Needs large fixtures and budgets. | Add 1k/10k fixtures; measure TTI, query time, and bundle size. | Performance budgets defined and met. |
| G-06 | P2 | No CSV formula-injection protection or test. | Closed 7.2 | None (closed) | Phase 7.2 added `src/lib/csv.ts` guard/restore and tests. | None. | Formula prefixes guarded; import round-trips; `csv.test.ts` passes. |
| G-07 | P2 | No CI configuration; gates run manually. | Deferred | Phase 8 | Needs a CI workflow. | Add install → build → lint → test → audit → E2E. | CI is green on every push. |
| G-08 | P2 | Storage tests miss corrupt JSON, missing/forward version, and some fault branches. | Partial 7.1 | Phase 8 | Phase 7.1 added quota/serialization/migration-failure tests; corrupt/forward-version branches remain. | Add localStorage fault-injection tests for the remaining branches. | Every data-loss branch has a test. |
| G-09 | P2 | Development identity provider hard-wired; alternate-role tests blocked. | Closed 7.1 | None (closed) | Phase 7.1 added `setIdentityProvider`/`resetIdentityProvider` and a static test provider, used by Phase 7.1/7.2 tests. | None. | Viewer/editor/commenter roles are injectable in tests. |
| G-10 | P3 | `npm run typecheck` (`tsc -b --noEmit`) can pass without a full check. | Accepted | None (accepted) | `npm run build` (`tsc -b`) is the real type gate and is documented in `TESTING.md`; no product risk. | None required; optionally use `tsc -b --force`. | Documentation states build is the type gate; developers run build. |
| G-11 | P3 | No coverage collection or threshold. | Deferred | Phase 8 | Needs coverage tooling and thresholds. | Enable v8 coverage with thresholds for `src/features` and `src/services`. | Coverage is reported; thresholds are enforced. |

---

## 5. Dispositions that differ from the register's original target

The register's "Phase" column is the original audit target. Phase 7.1/7.2 remediated several findings earlier, and the final Phase 7.2 clarification moved A-05 and E-10 from Phase 9 to Phase 8. Each change is documented here with evidence; no other approved disposition was reversed.

| Finding | Register target | Final disposition | Evidence and reason |
| --- | --- | --- | --- |
| C-07 | Phase 8 | Closed 7.1 | Phase 7.1 added `data:restore` and gated restore with it. Evidence: `DEVELOPMENT_LOG.md` (Dec 4, 2026), `IMPLEMENTATION_STATUS.md` §10, `phase7-1.test.tsx` ("editor can export but cannot restore"). |
| D-02 | Phase 8 | Closed 7.2 | `src/styles/index.css` light muted `215 18% 43%`; placeholders raised; `sidebar.tsx` `text-white/60`. Evidence: `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md` §12. |
| D-03 | Phase 8 | Closed 7.2 | `src/components/shared/avatar-group.tsx` `role="img"`/`aria-label`. |
| D-04 | Phase 8 | Closed 7.2 | `src/components/navigation/command-palette.tsx` combobox/listbox/option; `phase7-2.test.tsx`. |
| D-05 | Phase 8 | Closed 7.2 | `dashboard-page.tsx` and `research-log-page.tsx` `role="img"` wrappers. |
| D-06 | Phase 8 | Closed 7.2 | `use-reduced-motion.ts`, `providers.tsx`, `index.css`, `app-shell.tsx`; `phase7-2.test.tsx`. |
| G-06 | Phase 8 | Closed 7.2 | `src/lib/csv.ts` + `src/lib/csv.test.ts`; `phase7-2.test.tsx` round-trip. |
| G-09 | Phase 8 | Closed 7.1 | `setIdentityProvider`/`resetIdentityProvider` + `test-provider.ts`; used by `phase7-1.test.tsx` and `phase7-2.test.tsx`. |
| G-10 | Phase 8 | Accepted | `npm run build` is the documented type gate; no product risk. Evidence: `TESTING.md` command section. |
| A-05 | Phase 9 | Phase 8 | Reclassified during the Phase 7.2 final triage clarification. The register remediation is "Server-side retention jobs"; blueprint §7 already requires retention/purge jobs for trash, notifications, deliveries, and exports; `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md` §4 defines the retention periods and §8 makes "Retention and purge jobs are tested" a Phase 8 acceptance criterion. No genuine Phase 9 dependency. |
| E-10 | Phase 9 | Phase 8 | Reclassified during the Phase 7.2 final triage clarification. The finding is a DTO/domain separation that Phase 8 must define with the v1 contract; `BACKEND_API_CONTRACT_PROPOSAL.md` §12 already lists "Keep the existing `simulated` metadata out of production DTOs (E-10)" as a v1 compatibility rule. No real OAuth/provider sync required. |
| B-11 | Phase 8 | Partial 7.1 | v8 backfilled `workspaceId`/`createdBy`/`updatedBy`; `deletedAt`/provenance/mutation log remain. |
| E-05 | Phase 8 | Partial 7.1 | `src/lib/errors.ts` typed `AppError`/`ErrorCode`; envelopes remain. |
| E-07 | Phase 8 | Partial 7.1 | v8 backfill; single stamping boundary remains. |
| G-08 | Phase 8 | Partial 7.1 | Quota/serialization/migration tests added; corrupt/forward-version branches remain. |
| D-07 | Phase 8 | Partial 7.2 | Arrow-key focus/Escape/nodesFocusable added; table alternative remains. |
| E-03 | Phase 8 | Partial 7.2 | `ListQuery` + `listPage` for library/projects; other services remain. |

---

## 6. Partially addressed findings - completed vs remaining

| Finding | Completed portion | Remaining work |
| --- | --- | --- |
| B-11 | v8 `workspaceId`/`createdBy`/`updatedBy` backfill on core records. | `version`, `deletedAt`, mutation log, provenance on all core records. |
| E-05 | Typed `AppError`/`ErrorCode` and structured service errors. | Response envelopes and per-endpoint error documentation. |
| E-07 | v8 actor/workspace backfill. | Standardized audit columns and a single stamping boundary. |
| G-08 | Quota, serialization, and migration-write failure tests. | Corrupt JSON, missing version, forward version, and remaining fault injection. |
| D-07 | Arrow-key sibling focus, Escape blur, `nodesFocusable`, instructions. | Roving tabindex/list view, keyboard pan/zoom, edge descriptions, table alternative. |
| E-03 | Allow-listed `ListQuery` + `listPage` for library and projects. | Contract adoption for all growing collections; server cursor pagination. |

---

## 7. Phase 9 deferrals (4)

These require infrastructure that Phase 8 deliberately does not build: real authentication, object storage, or account migration. They are **not** Phase 8 blockers, but they must be completed before a public/shared deployment.

| Finding | Severity | Why Phase 9 (not Phase 8) | Evidence in source |
| --- | --- | --- | --- |
| A-02 | P2 | Demo authentication must be replaced by a real identity provider (Clerk/OIDC) with tokens. Building the API with a fake principal would create a false sense of security. The audit explicitly says "replace with Clerk/identity provider in Phase 9; never deploy publicly before that." | Register A-02 remediation and target phase; `SECURITY_AND_PERMISSION_AUDIT.md`; `PHASE_8_MIGRATION_ROADMAP.md` S3/blockers. |
| A-04 | P3 | File bytes, hashes, and object keys require object storage (S3/MinIO) and a storage service, which is a Phase 9 infrastructure decision. | Register A-04 remediation ("Add object storage and content hashes"); blueprint §11 non-goals. |
| F-04 | P2 | No file bytes exist to migrate; object storage and content hashes are Phase 9. | Register F-04 remediation ("Add object storage in Phase 9"); `DATA_MIGRATION_STRATEGY.md` file-bytes gap. |
| F-07 | P3 | Account/profile migration depends on the identity provider; a separate account export is a Phase 9 concern. | Register F-07 remediation ("migrate from the identity provider"); blueprint §4 (user/workspace/preferences not in workspace backup). |

Cross-check: the register's original target-phase column marks six findings as Phase 9 (A-02, A-04, A-05, E-10, F-04, F-07). The final Phase 7.2 clarification reclassified A-05 and E-10 to Phase 8 (see section 7.1), leaving exactly four Phase 9 deferrals. No other P2/P3 finding targets Phase 9.

### 7.1 Final clarification: A-05 and E-10 moved to Phase 8

**Decision:** both findings move to Phase 8 as whole findings - no split, no double count. Each remains one row under "Deferred Phase 8" in section 3.

| Finding | Old disposition | New disposition | Phase 8 deliverable | Phase 9 deliverable | Evidence |
| --- | --- | --- | --- | --- | --- |
| A-05 | Deferred Phase 9 | Deferred Phase 8 | Durable retention/purge jobs, default periods, workspace isolation, audit events, tests | None for the original finding. A later plan/compliance-specific retention *value* would be configuration, not a dependency of A-05 | Register A-05; blueprint §7; `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md` §4 and §8; `DOMAIN_MODEL_AND_DATABASE_MAPPING.md` §10 |
| E-10 | Deferred Phase 9 | Deferred Phase 8 | v1 DTO separation; simulation status as explicit provider/environment metadata; simulated adapters preserved; contract tests | None. Production uses the same explicit metadata; no real provider integration is needed | Register E-10; `src/types/index.ts` (`IntegrationSyncJob.simulated`, `WebhookDelivery.simulated`, `WebhookDeliveryStatus`, `DemoApiKey`, `IntegrationDefinition.demoAccount`/`demoNote`); `BACKEND_API_CONTRACT_PROPOSAL.md` §12 |

**Why A-05 is not split.** The register finding is "no scheduled purge" plus silent caps. The Phase 8 reliability model already requires retention/purge jobs, and the audit design's Phase 8 acceptance criteria require them to be tested. Default periods are already documented (trash 30 days, notifications 90 days, exports/backups 90 days, webhook deliveries 30 days, audit 2 years configurable per plan). Workspace isolation, destructive-purge audit events, and failure/retry tests are backend responsibilities. A Phase 9 policy-value decision would not change the finding's substance and is not a blocker. Counting A-05 once under Phase 8 is correct.

**Why E-10 is not split.** The marker leak is in shared/persisted TypeScript models and DTOs (`IntegrationSyncJob.simulated`, `WebhookDelivery.simulated`, `WebhookDeliveryStatus` values, `DemoApiKey`, `IntegrationDefinition.demoAccount`/`demoNote`, the `demo_not_a_real_key_` token prefix). Phase 8 is where the v1 DTOs and simulated adapters are defined; the API contract proposal already treats E-10 as a v1 compatibility rule. Representing simulation through explicit provider capability/environment metadata satisfies A-03 (preserve demo status) without embedding demo-only literals in production DTOs. No OAuth or provider sync is required, so no Phase 9 remainder exists. Counting E-10 once under Phase 8 is correct.

**Acceptance criteria (both).**

- **A-05:** trash expires after 30 days and is permanently purged by a durable job; notifications, exports/backups, and webhook deliveries follow their documented periods; jobs are workspace-scoped and idempotent; each destructive purge emits an audit event; tests cover eligibility, scheduling, retries, failure recovery, and cross-workspace isolation; the local caps are documented in the UI.
- **E-10:** production response/export DTOs contain no `simulated: true` literal, `demo_not_a_real_key_` prefix, or "not configured" placeholder; simulation status is explicit provider/environment metadata; simulated adapters still function; contract tests assert development and production shapes; no real provider integration is introduced.

**Preserved IDs and severity:** A-05 remains P3 and E-10 remains P3; the original descriptions are unchanged. Only the target phase changed.

**Relationship to A-03 (unchanged disposition).** A-03 remains a Phase 8 finding: every simulated connection/delivery/export must carry a visible demo label. That requirement is satisfied by preserving simulation *status* as explicit provider/environment metadata; it does not require keeping the literal `simulated: true` field inside production domain records or DTOs. The A-03 required action was worded to cross-reference E-10 for consistency; its disposition, ID, and severity are unchanged.

---

## 8. Unverified or contradictory findings

- **None are `UNVERIFIED`.** Every P2/P3 finding has a row-level description, evidence, remediation, and target phase in the register.
- **D-08 status is "Probable"** (not "Verified") in the register, because 390/768/1280 px was not exercised. Its disposition (Deferred Phase 8) is consistent with that uncertainty; closure requires the Playwright viewport matrix.
- **B-06 evidence** references `storage.ts:153-177`; the Phase 7.1 record states unreadable/forward-version data is not overwritten, while the register (audit-era) says it is. This is not a contradiction in disposition: the register describes the audit-era behaviour, and Phase 7.1 changed the write path. B-06 remains deferred because quarantine/recovery UX is still absent. This is recorded so the two statements are not read as conflicting.
- **F-08** says "backup schema version is a single integer (7)" (audit-era); the current schema is v8. The finding's substance (no per-collection versioning) still holds, so it remains Deferred Phase 8.
- **A-05 and E-10** were originally targeted Phase 9 by the register and were reclassified to Phase 8 during the final Phase 7.2 clarification. The decision, evidence, and Phase 8 acceptance criteria are recorded in section 7.1; this is a documented deviation, not an unverified finding.

No finding ID, description, or disposition was invented. Where the register and later records differ, the later record is cited.

---

## 9. Verification commands

```text
# severity counts
Select-String TEST_COVERAGE_AND_RISK_REGISTER.md -Pattern '^\| [A-G]-\d+ \|'  # 14 P1 / 41 P2 / 10 P3
# blueprint reconciliation
count rows in PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md §8 by disposition  # 51 total: 32 Phase 8, 4 Phase 9
# no orphan IDs
compare IDs in PHASE_7_AUDIT_REPORT.md / SECURITY_AND_PERMISSION_AUDIT.md / ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md against the register  # zero orphans
```

Result: **51 / 51 reconciled, zero orphan IDs, zero unverified findings.** Phase 8 = 32, Phase 9 = 4; A-05 and E-10 are counted once each under Phase 8.

---

## 10. Related documents

- `TEST_COVERAGE_AND_RISK_REGISTER.md` - canonical register
- `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md` §8 - triage matrix (summary)
- `PHASE_8_MIGRATION_ROADMAP.md` - Phase 8 gates and Phase 9 deferrals
- `PHASE_7_AUDIT_REPORT.md` - audit narrative
- `SECURITY_AND_PERMISSION_AUDIT.md`, `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md` - domain audits
