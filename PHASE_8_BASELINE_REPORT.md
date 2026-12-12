# ResearchOS — Phase 8 Baseline Report (WP-0)

**Work package:** WP-0 — Repository Baseline and Architecture Verification
**Date:** December 7, 2026
**Branch:** `main`
**Baseline commit:** `83538d04 Backend preface`
**Status:** Baseline captured. No source, schema, dependency, or user-data changes were made.

---

## 1. Purpose and scope

This report records the reproducible pre-Phase-8 baseline required before any backend work begins. It covers:

- Repository structure and Git state.
- The 19 authoritative documents (presence and conflicts).
- The existing frontend service/transport boundary.
- The schema v8 local database contract.
- Baseline test, lint, typecheck, and production-build results.
- Dependency advisories and uncommitted work.
- Architecture conflicts discovered during inspection.

WP-0 is inspection only. No FastAPI app, PostgreSQL schema, Alembic migration, Docker service, or dependency was added. No existing file was modified.

---

## 2. Environment

| Tool | Version / state |
| --- | --- |
| Node.js | v22.19.0 |
| npm | 11.12.1 |
| Python | 3.12.0 (`py -3.12`); default `python` is 3.13.7 |
| Docker | 29.4.0 (build 9d7ad9f) |
| Docker Compose | v5.1.1 |
| `psql` | **Not installed** |
| `backend/` directory | **Absent** |
| `pyproject.toml` / `alembic.ini` | **Absent** |
| `.github/` CI workflow | **Absent** |
| Playwright / axe | **Not installed** (no dependency entries) |
| package-lock | `lockfileVersion` 3; 50 runtime deps, 22 dev deps |

Consequences for later work packages:

- WP-1 must supply PostgreSQL via Docker Compose (no host `psql`).
- WP-1 must create the first CI workflow; none exists today.
- Playwright/axe remain gated on explicit dependency approval (Section 10 of the master prompt).

---

## 3. Repository and Git baseline

### 3.1 Tracked changes (uncommitted, pre-existing)

```
 M ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md
 M API_DOCUMENTATION.md
 M ARCHITECTURE.md
 M DATA_MIGRATION_STRATEGY.md
 M DEVELOPMENT_LOG.md
 M IMPLEMENTATION_STATUS.md
 M TESTING.md
 M src/components/layout/sidebar.tsx
```

### 3.2 Untracked files (pre-existing)

```
?? PHASE_7_REMAINING_FINDINGS_TRIAGE.md
?? PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md
?? PHASE_8_MIGRATION_ROADMAP.md
```

### 3.3 Interpretation

- All Phase 3–7.2 documentation and remediation work is uncommitted.
- `src/components/layout/sidebar.tsx` is a pre-existing Phase 7.2 contrast change, unrelated to WP-0 and untouched.
- No Phase 8 source or backend artifact exists yet.
- Phase 8 must not commit, discard, or overwrite this user work as a side effect of backend work. Commit strategy is a separate decision.

---

## 4. Authoritative documentation audit

### 4.1 Presence

All 19 required documents are present at repository root with substantive content:

| # | Document | Bytes |
| --- | --- | --- |
| 1 | `PHASE_7_AUDIT_REPORT.md` | 24,735 |
| 2 | `TEST_COVERAGE_AND_RISK_REGISTER.md` | 46,831 |
| 3 | `PHASE_7_REMAINING_FINDINGS_TRIAGE.md` | 33,146 |
| 4 | `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md` | 22,699 |
| 5 | `PHASE_8_MIGRATION_ROADMAP.md` | 13,877 |
| 6 | `DOMAIN_MODEL_AND_DATABASE_MAPPING.md` | 11,322 |
| 7 | `SERVICE_CONTRACTS.md` | 9,007 |
| 8 | `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md` | 7,272 |
| 9 | `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md` | 6,209 |
| 10 | `DATA_MIGRATION_STRATEGY.md` | 25,936 |
| 11 | `BACKEND_API_CONTRACT_PROPOSAL.md` | 27,223 |
| 12 | `SECURITY_AND_PERMISSION_AUDIT.md` | 25,801 |
| 13 | `ACCESSIBILITY_AND_RESPONSIVE_AUDIT.md` | 20,561 |
| 14 | `DEPENDENCY_AND_SECURITY_REVIEW.md` | 7,428 |
| 15 | `TESTING.md` | 59,597 |
| 16 | `ARCHITECTURE.md` | 61,331 |
| 17 | `IMPLEMENTATION_STATUS.md` | 34,000 |
| 18 | `API_DOCUMENTATION.md` | 73,323 |
| 19 | `DEVELOPMENT_LOG.md` | 60,044 |

No document is missing. No content was invented or replaced.

### 4.2 Scope alignment

- `PHASE_7_REMAINING_FINDINGS_TRIAGE.md` §7 confirms exactly **4 Phase 9 deferrals**: A-02, A-04, F-04, F-07.
- §7.1 confirms **A-05 and E-10 moved to Phase 8** as whole findings (P3, no split, no double count).
- The Phase 8 finding set is therefore 32 findings, matching the master prompt: A-01, A-03, A-05, A-06, A-07; B-04, B-06, B-07, B-08, B-09, B-10, B-12, B-13; C-04, C-05, C-06, C-08; D-08; E-04, E-06, E-08, E-09, E-10; F-03, F-05, F-06, F-08; G-03, G-04, G-05, G-07, G-11.
- `DOMAIN_MODEL_AND_DATABASE_MAPPING.md` defines the backup surface as **38 collections** and marks `analytics` as derived/non-persisted (`not persisted`, recomputed), consistent with the code.

### 4.3 Documentation defects found

1. **Duplicate section number in `API_DOCUMENTATION.md`.**
   - `## 15. Client-side state APIs` (line 1199)
   - `## 15. Phase 7.2 service boundary and list queries` (line 1335)
   - This is a numbering defect, not a design conflict. Recommended fix: renumber the later section (e.g. to `## 18`) when `API_DOCUMENTATION.md` is next updated for Phase 8. **No fix made in WP-0.**

2. **Dependency advisory count drift.**
   - `DEPENDENCY_AND_SECURITY_REVIEW.md` (December 4, 2026) records **11 advisories**: 1 low, 4 moderate, 3 high, 3 critical.
   - Current `npm audit` reports **12 advisories**: 2 low, 4 moderate, 3 high, 3 critical.
   - The delta is one new **low** advisory for `minimatch` (`GHSA-3924-r96c-gp9w`), discovered by an updated advisory database since the Phase 7.2 review. This is advisory-database drift, not a regression introduced by WP-0 and not a conflict between approved designs.

No substantive conflict was found among the approved backend designs (domain mapping, API contract, service contracts, concurrency, audit, migration roadmap). The two items above are bookkeeping defects.

---

## 5. Frontend architecture inspection

### 5.1 Service inventory

- **33** feature `api.ts` files under `src/features/**`.
- **33** exported `*Api` service objects.
- **33 / 33** feature services import `@/services/transport`. None import persistence directly.

### 5.2 Transport boundary

`src/services/transport/index.ts` (single adapter file) currently:

```ts
export const transport: WorkspaceTransport = {
  kind: "local",
  apiVersion: "v1",
  read: readDb,
  mutate: mutateDb,
};
```

- `WorkspaceTransport` is `read(selector) => Promise<T>` / `mutate(updater) => Promise<T>` (closure-based).
- The only non-test importer of `@/services/mock/client` is the transport adapter — verified by grep.
- No feature module imports `localStorage` directly; the only matches are the mock storage adapter, two display strings, and the test setup.

**Known Phase 8 consequence (already documented in the blueprint):** the closure-based `read`/`mutate` contract cannot cross HTTP. WP-4 must introduce typed request/response DTOs rather than serializing closures.

### 5.3 Architecture conflict discovered — factory reset bypasses the transport

`src/features/settings/api.ts:8`:

```ts
import { resetDatabase } from "@/services/mock/storage";
```

and at `resetDemoData` (~line 126):

```ts
resetDemoData: async () => {
  const { identity } = await getCollaborationContext();
  assertPermissionFor(identity, "workspace:manage");
  resetDatabase();
  return { ok: true };
},
```

Why this is a conflict:

- `SERVICE_CONTRACTS.md` states only the transport adapter may depend on mock persistence, and the master prompt states the same.
- `WorkspaceTransport` exposes only `read` and `mutate`; it has **no `reset` primitive**.
- Therefore the factory-reset flow cannot be preserved by swapping in `HttpTransport`. It is an undocumented transport gap, not merely a style issue.

Impact: no immediate runtime regression, but WP-4 must define an explicit reset/restore contract (or route reset through an authorized server endpoint) before the HTTP adapter can be complete. **Not fixed in WP-0** — reported for approval.

### 5.4 Other boundary observations

- `src/services/domain/events.ts` and `src/services/domain/directory.ts` are the sanctioned domain helpers; feature services use them.
- No second API client exists. No `fetch` wrapper exists yet. WP-4 must add exactly one shared HTTP client.

---

## 6. Schema v8 local database baseline

| Fact | Value |
| --- | --- |
| Storage key | `researchos.demo.db.v1` |
| `CURRENT_VERSION` | `8` |
| Migrations present | v1→2, 2→3, 3→4, 4→5, 5→6, 6→7, 7→8 |
| Seed version | `createSeedDatabase()` returns `version: 7`, upgraded to 8 on load |
| Workspace-owned collections | **38** |
| Required collections | **39** (38 + `analytics`) |
| Full-backup collections | **38** |
| `analytics` | Derived/non-persisted; not workspace-owned in the backup path; recomputed |
| `templates` | Workspace-owned in v8; system templates remain global |

Preservation rules confirmed for ETL planning:

- Do not reset, reseed, rename, or downgrade the storage key or schema.
- Do not migrate `analytics`, `user`, `workspace`, or `preferences` through the workspace backup path.
- `analytics` is never a migration input.

Collection-count reconciliation (important for later reporting):

- **38** workspace-owned collections (backup/ETL surface).
- **38** full-backup collections (same set, ordered differently).
- **39** required collections = 38 + derived `analytics`.
- Reports must state which definition they use to avoid a false 38-vs-39 discrepancy.

---

## 7. Quality baseline

All commands were run from the repository root on Windows PowerShell.

### 7.1 Tests

```
npm test
```

Result: **PASS**

```
Test Files  23 passed (23)
Tests       214 passed (214)
Duration    ~21s
```

- 23 test files, 214 tests, 0 failed, 0 skipped.
- Only observed console noise: React Router future-flag warnings (pre-existing, non-failing).
- Test files span router, navigation, auth, feed, graph, insights, library, notifications, research log, templates, collaboration, demo API, Phase 6, Phase 7.1, Phase 7.2, reasoning, and lib/storage/identity units.

### 7.2 Lint

```
npm run lint   # eslint .
```

Result: **PASS** — no warnings or errors.

### 7.3 Type gate

```
npm run build  # tsc -b && vite build
```

Result: **PASS** — `tsc -b` completes, Vite build succeeds.

```
npm run typecheck   # tsc -b --noEmit
```

Result observed in this environment: **exit 0**.

Note: `tsc -b --noEmit` is not a reliable standalone gate across environments (G-10, Accepted). The authoritative type gate remains `tsc -b` inside `npm run build`. Phase 8 CI should run `npm run build` rather than rely solely on `npm run typecheck`.

### 7.4 Production build

```
npm run build
```

Result: **PASS**, built in ~15.8s.

Pre-existing warning (only warning):

```
(!) Some chunks are larger than 500 kB after minification.
```

Largest chunks:

| Chunk | Size | Gzip |
| --- | --- | --- |
| `vendor` | 719.61 kB | 219.93 kB |
| `index` | 407.25 kB | 102.70 kB |
| `charts` | 391.84 kB | 101.26 kB |
| `editor` | 354.48 kB | 107.62 kB |
| `react-vendor` | 205.36 kB | 65.23 kB |
| `radix` | 113.79 kB | 33.99 kB |
| `motion` | 109.88 kB | 36.22 kB |

No circular-chunk warning was observed. Chunk-size tuning is out of scope for Phase 8 and must not be used to mask regressions.

---

## 8. Dependency advisories

`npm audit` (current):

| Severity | Count |
| --- | --- |
| Critical | 3 |
| High | 3 |
| Moderate | 4 |
| Low | 2 |
| **Total** | **12** |

| Package | Severity | Direct | Fix |
| --- | --- | --- | --- |
| `cross-spawn` | critical | no | available (`true`) — non-major |
| `tinypool` | critical | no | `vitest@5.1.2` (major) |
| `vitest` | critical | yes | `vitest@5.1.2` (major) |
| `react-router` | high | no | `react-router-dom@7.18.7` (major) |
| `vite` | high | yes | `vite@8.4.1` (major) |
| `zod` | high | yes | `zod@4.6.7` (major) |
| `@vitest/mocker` | moderate | no | `vitest@5.1.2` (major) |
| `esbuild` | moderate | no | `vite@8.4.1` (major) |
| `react-router-dom` | moderate | yes | `react-router-dom@7.18.7` (major) |
| `vite-node` | moderate | no | `vitest@5.1.2` (major) |
| `diff` | low | yes | `diff@9.0.0` (major) |
| `minimatch` | low | no | available (`true`) — non-major |

Classification:

- **Build/test-only toolchain:** `cross-spawn`, `tinypool`, `vitest`, `@vitest/mocker`, `esbuild`, `vite`, `vite-node`, `minimatch` — not shipped in the production bundle.
- **Runtime/shared:** `react-router`, `react-router-dom`, `zod`, `diff`.

Baseline position: **no dependency upgrades were performed.** Most fixes require semver-major jumps (Vite 5→8, Vitest 2→5, Zod 3→4, React Router 6→7). Per the dependency policy, upgrades require an isolated branch, full test/build/lint, and explicit approval. CI's audit threshold is a WP-1 decision (G-07).

---

## 9. Baseline metrics summary

| Metric | Baseline |
| --- | --- |
| Test files | 23 |
| Tests passing | 214 / 214 |
| Tests failing / skipped | 0 / 0 |
| Lint | Clean |
| Build | Pass |
| Typecheck (`tsc -b --noEmit`) | Exit 0 (build is the real gate) |
| Build warnings | 1 chunk-size warning only |
| Advisories | 12 (2 low, 4 moderate, 3 high, 3 critical) |
| Feature services | 33 |
| Workspace-owned collections | 38 |
| Required collections | 39 (38 + derived `analytics`) |
| Full-backup collections | 38 |
| Schema version | 8 |
| Storage key | `researchos.demo.db.v1` |
| Backend present | No |
| CI workflow present | No |

---

## 10. Conflicts and ambiguities requiring acknowledgment

| # | Item | Type | Impact | WP-0 action |
| --- | --- | --- | --- | --- |
| 1 | `settings/api.ts` imports `resetDatabase` from `@/services/mock/storage`; transport has no reset primitive | Architecture gap | HTTP transport cannot preserve factory reset without a new contract | Reported, not fixed |
| 2 | `API_DOCUMENTATION.md` has two `## 15` sections | Documentation defect | Confusing cross-references | Reported, not fixed |
| 3 | Dependency review records 11 advisories; current audit is 12 | Advisory drift | CI baseline must use current count | Reported; no upgrade |
| 4 | `npm run typecheck` (`tsc -b --noEmit`) is environment-sensitive | Tooling limitation | Must rely on `tsc -b` in build/CI | Documented |

No destructive migration, ambiguous schema mapping, permission conflict, data-loss risk, or disagreement between approved designs was found in the baseline.

---

## 11. Preservation constraints carried into Phase 8

The following are treated as hard constraints for all later work packages:

1. Keep `researchos.demo.db.v1` and schema v8 intact; never reset or reseed user data.
2. Keep the local adapter usable until cutover approval.
3. Preserve all 33 feature services and existing UI behavior.
4. Preserve the 38-collection backup/ETL surface; treat `analytics` as derived only.
5. Preserve IDs via an explicit `id_map`; never remap silently.
6. Preserve relationships, timestamps, provenance, and soft-deleted records.
7. Do not trust browser-supplied workspace/user/role values.
8. Do not ship the development principal to a public network.
9. Do not weaken or skip the 214 existing tests; do not bypass the audit gate.
10. Do not treat "FastAPI + PostgreSQL running" as production readiness.

---

## 12. Reproduction commands

```powershell
# Environment
node -v
npm -v
py -3.12 --version
docker --version
docker compose version

# Repository state
git status --short
git log -1 --oneline

# Quality baseline
npm test
npm run lint
npm run build
npm run typecheck

# Dependencies
npm audit
npm audit --json
```

---

## 13. WP-0 gate assessment

- Baseline is **captured, reproducible, and free of regressions**.
- All 19 authoritative documents are present and internally usable.
- The one material architecture issue (factory reset bypassing the transport) is documented and does not block WP-1, which creates infrastructure only and performs no domain CRUD.
- The only blocking environment gap is the absence of `psql`, resolved by WP-1's Docker Compose PostgreSQL service.

**WP-0 status: COMPLETE.** No implementation work has begun. Awaiting explicit approval for WP-1.

---

## 14. No-change attestation

WP-0 created only this report. It did not:

- add or modify application source, tests, schema, storage, or migrations;
- add dependencies or change `package.json` / lockfile;
- create `backend/`, Python files, Alembic files, Docker files, or CI workflows;
- alter local browser data, the storage key, or seeded records;
- commit, revert, or discard the user's uncommitted work.
