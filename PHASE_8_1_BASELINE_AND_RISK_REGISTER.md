# Phase 8.1 — Reliability Baseline and Risk Register (WP-0)

| Field | Value |
| --- | --- |
| Work package | WP-0 — Reliability Baseline and Risk Verification |
| Date | 2026-12-11 |
| Baseline commit | `83538d04 Backend preface` (all Phase 3–12 work uncommitted) |
| Branch | `main` |
| Method | Static code inspection, read-only SQL against the running PostgreSQL 16 instance, non-destructive test/lint/type/build gates, and review of the existing Phase 8 verification artifacts |
| Source changes | **None** |
| Schema / migration changes | **None** |
| Dependency changes | **None** |
| User-data changes | **None** (no writes, no deletes, no resets; `researchos.demo.db.v1` untouched) |
| Destructive tests run | **None** |

This document establishes the *actual* implementation status of every limitation listed in the Phase 8.1 master prompt. It is a baseline and remediation plan, not a completion claim. Remediation is deferred to WP-1 and later.

---

## 1. Environment and preservation check

| Item | Observed |
| --- | --- |
| Node / npm | `v22.19.0` / `11.12.1` |
| Python | `3.12.0` (backend `.venv`) |
| API container | `researchos-api` up ~35 h, healthy, `0.0.0.0:8000->8000` |
| DB container | `researchos-db` (postgres:16-alpine) up ~35 h, healthy, host port `55432` |
| Alembic head | `e9b2d7c4a110` (`alembic current` = head) |
| Local DB key | `researchos.demo.db.v1`, schema v8 — **not touched** |
| Workspaces in shared DB | 102 (leftover dev/staging workspaces preserved) |
| `id_map` rows | 0 (WP-12 staging cleaned) |

**Preservation statement:** WP-0 performed no source, schema, dependency, or user-data mutation. The only write performed was creation of this report file. All SQL was `SELECT`/introspection.

---

## 2. Non-destructive gate results (exact)

Run from repo root unless noted. Backend commands from `backend/` with
`RESEARCHOS_TEST_DATABASE_URL=postgresql+psycopg://researchos:researchos@localhost:55432/researchos` for pytest and
`RESEARCHOS_DATABASE_URL` set for Alembic. pytest processes were run serially.

| Gate | Command | Result |
| --- | --- | --- |
| Frontend typecheck | `npx tsc -b --noEmit` | **PASS** (exit 0) |
| Frontend lint | `npm run lint` | **PASS** (exit 0) |
| Frontend unit tests | `npm test` | **PASS** — 34 files passed, 2 skipped; **283 tests passed, 2 skipped** (285) |
| Frontend build | `npm run build` | **PASS** (exit 0; warnings: circular `charts↔vendor` chunk, mixed static/dynamic import of transport, chunk >500 kB) |
| Backend lint | `ruff check .` | **PASS** — "All checks passed!" |
| Backend format | `ruff format --check .` | **PASS** — 113 files already formatted |
| Backend types | `mypy app tests` | **PASS** — no issues in 111 source files |
| Backend tests | `pytest -q` | **PASS** — **492 passed** in 46.62 s |
| Migration head | `alembic current` | `e9b2d7c4a110 (head)` |
| Migration drift | `alembic check` | **PASS** — "No new upgrade operations detected" (exit 0) |
| npm advisories | `node scripts/audit-gate.mjs` | **PASS** — 12 advisories (2 low, 4 moderate, 3 high, 3 critical) all match reviewed baseline |
| Python advisories | `pip_audit -r requirements.txt` | **PASS** — "No known vulnerabilities found" |
| GitHub Actions | (not run) | **NOT RUN** — no workflow execution evidence exists |
| Playwright / axe | (deps absent) | **NOT RUN** — packages not installed |

The two skipped frontend tests are the env-gated real-server harnesses
`src/services/cutover/evidence.test.ts` and `src/services/shadow/evidence.test.ts`.
They are skipped by design when `RESEARCHOS_CUTOVER_BASE_URL` /
`RESEARCHOS_CUTOVER_WORKSPACE_ID` (or shadow equivalents) are unset.

---

## 3. Status legend

- **Verified** — defect or gap demonstrated directly in code, runtime introspection, or executed evidence.
- **Partially verified** — code path shows the risk but the exact failure was not injected under a real network/process fault.
- **Not reproduced** — reviewed but not demonstrated.
- **Already resolved** — no longer present in current code.
- **Accepted risk** — consciously retained for this phase.
- **Deferred** — out of Phase 8.1 scope (e.g. Phase 9).

---

## 4. Risk register

### A. Cutover and integration limitations

**A-1 — Rehearsal runs under Vitest/Node, not a browser**
- Severity: Critical · Status: **Verified**
- Evidence: `src/services/cutover/evidence.test.ts:1-4` imports `node:fs`, `vitest`; test is `describe.skipIf(!configured)` under Vitest. No browser/Playwright dependency in `package.json`.
- Reproduction: `npm test` lists `src/services/cutover/evidence.test.ts` as skipped; grep for `playwright|axe|puppeteer` returns none.
- Data impact: Browser-mediated persistence is unproven. Security impact: CORS/auth in a real browser unproven.
- Existing mitigation: Node rehearsal exercises transport + real API.
- Proposed fix: WP-4 Playwright against real frontend + backend.
- Dependencies: WP-4 harness; running dev server + API.
- Acceptance: A real browser interaction creates a backend write and survives reload.
- Status note: "cutover works" must read "Transport-level Node rehearsal passed; browser-to-API end-to-end cutover remains unverified."

**A-2 — Rehearsal directly constructs the transport**
- Severity: High · Status: **Verified**
- Evidence: `evidence.test.ts:11` imports `createCutoverTransport`; `transport.ts:180` factory used directly.
- Reproduction: read test imports; no import of `@/services/transport` selector.
- Data impact: Selector wiring bugs escape rehearsal. Security impact: none direct.
- Existing mitigation: `config.test.ts` unit-tests `readCutoverConfig`.
- Proposed fix: WP-4 test through `src/services/transport/index.ts`.
- Dependencies: WP-4.
- Acceptance: Test imports the real selector, not the factory.

**A-3 — Rehearsal does not load the actual application**
- Severity: Critical · Status: **Verified**
- Evidence: `evidence.test.ts` builds `makeDatabase()` in-memory; no DOM render, no router, no providers.
- Reproduction: inspect test body; no React Testing Library/browser render.
- Data impact: UI persistence path unverified. Security impact: none.
- Existing mitigation: component/unit tests cover UI locally.
- Proposed fix: WP-4.
- Dependencies: WP-4.
- Acceptance: Real page → interaction → API → UI → reload.

**A-4 — Real transport selector not exercised end-to-end**
- Severity: High · Status: **Verified**
- Evidence: `src/services/transport/index.ts:30-68` chooses `cutoverTransportFacade` at module load based on `import.meta.env`. No test imports this module with cutover env and drives a mutation.
- Reproduction: grep tests for `services/transport`; only config unit tests exist.
- Data impact: Misconfiguration could select wrong transport. Security impact: none.
- Existing mitigation: `cutover/config.test.ts` covers flag parsing.
- Proposed fix: WP-4 runtime-config test.
- Dependencies: WP-4.
- Acceptance: Invalid/missing config keeps local; valid config routes through cutover.

**A-5 — CORS unverified**
- Severity: Critical · Status: **Verified**
- Evidence: `app/main.py:142-149` adds only `AuthMiddleware` and `RequestContextMiddleware`; grep for `CORSMiddleware|allow_origins` returns none.
- Reproduction: grep backend for CORS; read middleware wiring.
- Data impact: none. Security impact: browser clients on a different origin are blocked; enablement is untested.
- Existing mitigation: Node rehearsal ignores browser origin policy.
- Proposed fix: WP-4 explicit environment-based CORS + preflight tests.
- Dependencies: WP-4.
- Acceptance: Preflight and credentialed-origin policy tested; no wildcard with credentials.

**A-6 — No proof a user interaction creates a backend write**
- Severity: Critical · Status: **Verified**
- Evidence: same as A-1/A-3; no browser interaction test.
- Reproduction: inventory tests for Playwright/user-event against API.
- Data impact: End-to-end persistence unproven. Security impact: none.
- Existing mitigation: Node transport test.
- Proposed fix: WP-4.
- Dependencies: WP-4.
- Acceptance: Real click persists to PostgreSQL.

**A-7 — Only 20 writable collections + read-only Trash cut over**
- Severity: High · Status: **Verified**
- Evidence: `src/services/cutover/scope.ts:24-335`; `WRITABLE_CUTOVER_SPECS = CUTOVER_SPECS.filter(writable)` excludes `trash` (line 330 `writable: false`). 20 writable specs + 1 read-only.
- Reproduction: count specs; read filter.
- Data impact: Other collections remain local. Security impact: none.
- Existing mitigation: documented matrix.
- Proposed fix: WP-5 collection coverage matrix; defer others explicitly.
- Dependencies: WP-5.
- Acceptance: Every collection classified; no "full authority" claim.

**A-8 — Collaboration, versions, citations, data jobs, integrations remain local**
- Severity: High · Status: **Verified**
- Evidence: `scope.ts:346-365` `LOCAL_ONLY_COLLECTIONS` lists versions, shares, reviews, comments, members, integrations, citations, jobs, etc.
- Reproduction: read list; grep for corresponding cutover specs.
- Data impact: Only 20 collections persist server-side. Security impact: collaboration remains client-only.
- Existing mitigation: documented.
- Proposed fix: WP-5; else explicit deferral.
- Dependencies: WP-5.
- Acceptance: Documented and tested classification.

**A-9 — Reads remain local; no server→local sync**
- Severity: Critical · Status: **Verified**
- Evidence: `transport.ts:282-285` `read` calls `options.read()` (local mirror); only writes go to the client in `execute`.
- Reproduction: read transport read/write paths.
- Data impact: Second device never sees another client's writes. Security impact: none direct.
- Existing mitigation: none.
- Proposed fix: WP-5 cursor-based sync contract.
- Dependencies: WP-5.
- Acceptance: Defined cursor, checkpoint, resync; tested two sessions.

**A-10 — Client is single-workspace**
- Severity: High · Status: **Verified**
- Evidence: `config.ts:53-64` single `workspaceId`; `transport.ts:219` idempotency key embeds one workspace.
- Reproduction: read config.
- Data impact: Multi-tenant cutover requires a separate build. Security impact: risk of wrong-workspace writes if misconfigured (mitigated by explicit workspace in every URL).
- Existing mitigation: URL includes workspace; missing config → local.
- Proposed fix: WP-5 workspace-scoped transport context.
- Dependencies: WP-5.
- Acceptance: Workspace switch without cache leakage.

**A-11 — No Authorization header sent**
- Severity: Critical · Status: **Verified**
- Evidence: `client.ts:99-103` headers are `Accept`, `X-Workspace-Id`, plus caller headers; no `Authorization`.
- Reproduction: read `request()` header construction.
- Data impact: none. Security impact: relies on dev principal; production requires auth wiring.
- Existing mitigation: server default-deny; dev resolver.
- Proposed fix: WP-7 prepare secure interface; full auth Phase 9.
- Dependencies: Phase 9 for real provider.
- Acceptance: Contract documented; no production claim.

**A-12 — Production authentication deferred**
- Severity: Critical · Status: **Deferred** (Phase 9)
- Evidence: `app/identity/resolver.py:27-33` `DevPrincipalResolver`; config rejects in production (`config.py:164-170`).
- Reproduction: read resolver/config.
- Data impact: none. Security impact: production protected requests rejected without a real provider.
- Existing mitigation: fail-safe default-deny.
- Proposed fix: Phase 9 identity provider.
- Dependencies: Phase 9.
- Acceptance: Real provider + wired client.

**A-13 — No production object storage**
- Severity: High · Status: **Verified** (deferred)
- Evidence: no `boto3|s3|minio` refs in backend; `ResearchFile` stores metadata (`models/knowledge.py`).
- Reproduction: grep backend for object-storage clients.
- Data impact: File bytes not stored/migrated. Security impact: none.
- Existing mitigation: metadata-only files documented.
- Proposed fix: Phase 9 storage; WP-8 documents bytes excluded.
- Dependencies: Phase 9.
- Acceptance: Documented blocker; no false claim.

**A-14 — Integrations are simulated**
- Severity: High · Status: **Verified**
- Evidence: `app/integrations/service.py` simulated providers; `vault.py:1-11` explicitly simulated.
- Reproduction: read integrations service/vault.
- Data impact: No real provider sync. Security impact: no real external credentials.
- Existing mitigation: honest "simulated" labeling.
- Proposed fix: out of 8.1; Phase 9.
- Dependencies: Phase 9.
- Acceptance: Simulated status documented.

---

### B. Mutation and data integrity limitations

**B-1 — Multi-record changes sent one request at a time**
- Severity: Critical · Status: **Verified**
- Evidence: `transport.ts:212-275` `for (const change of plan.changes)` awaits `client.create/update/remove` sequentially.
- Reproduction: read `execute`.
- Data impact: Partial commits possible. Security impact: none.
- Existing mitigation: pre-flight `validatePlan` (transport.ts:126-170).
- Proposed fix: WP-1 server-side batch endpoint in one transaction.
- Dependencies: WP-1 schema/API.
- Acceptance: All-or-nothing batch, or explicit journaled recovery.

**B-2 — Partial server success possible**
- Severity: Critical · Status: **Verified**
- Evidence: each iteration commits independently server-side (`resources.py:536`, `578`, `617`).
- Reproduction: read per-verb commits.
- Data impact: Server diverges from local mirror. Security impact: none.
- Existing mitigation: none.
- Proposed fix: WP-1.
- Dependencies: WP-1.
- Acceptance: Failure injected at first/middle/last change leaves no partial state or a recoverable record.

**B-3 — Later failure leaves earlier commits**
- Severity: Critical · Status: **Verified**
- Evidence: `transport.ts:306` `await execute(plan)` throws mid-loop; no rollback.
- Reproduction: code path; no compensating logic.
- Data impact: Silent divergence. Security impact: none.
- Existing mitigation: manual `reconcile()`.
- Proposed fix: WP-1 compensating/journaled recovery.
- Dependencies: WP-1.
- Acceptance: Explicit recoverable outcome.

**B-4 — Local mirror not committed on later failure**
- Severity: Critical · Status: **Verified**
- Evidence: `transport.ts:306-308`; `options.write(working)` runs only after `execute` returns.
- Reproduction: read `mutate`.
- Data impact: Server holds writes local UI never shows. Security impact: none.
- Existing mitigation: none.
- Proposed fix: WP-1 durable journal/receipt.
- Dependencies: WP-1.
- Acceptance: No silent divergence; repair path tested.

**B-5 — No automatic compensating rollback**
- Severity: Critical · Status: **Verified**
- Evidence: no rollback calls in `transport.ts`; soft-delete has no undelete (`diff.ts` restores list).
- Reproduction: grep cutover for rollback/compensate.
- Data impact: Partial state persists. Security impact: none.
- Existing mitigation: manual reconcile.
- Proposed fix: WP-1.
- Dependencies: WP-1.
- Acceptance: Documented compensation or explicit unrecoverable status.

**B-6 — Recovery relies on manual reconciliation**
- Severity: High · Status: **Verified**
- Evidence: `transport.ts:320-325` `reconcile()` re-derives the id map; not automatic.
- Reproduction: read reconcile.
- Data impact: Operator must intervene. Security impact: none.
- Existing mitigation: reconcile command.
- Proposed fix: WP-1/WP-3 automatic safe recovery.
- Dependencies: WP-1, WP-3.
- Acceptance: Automated repair with report.

**B-7 — Server execution before local commit**
- Severity: Critical · Status: **Verified**
- Evidence: `transport.ts:306` execute, `transport.ts:308` write.
- Reproduction: read ordering.
- Data impact: Divergence window. Security impact: none.
- Existing mitigation: none.
- Proposed fix: WP-1 reorder/journal.
- Dependencies: WP-1.
- Acceptance: Verifiable receipt before local commit.

**B-8 — Local storage can fail after server success**
- Severity: Critical · Status: **Verified**
- Evidence: `transport.ts:308` `options.write(working)` unguarded; `mock/storage.ts` `saveDatabase` throws `StorageQuotaError`/`PersistenceError` after server writes.
- Reproduction: inspect storage save + mutate ordering.
- Data impact: Server writes with no local mirror. Security impact: none.
- Existing mitigation: structured storage errors thrown.
- Proposed fix: WP-1 durable journal + server refetch.
- Dependencies: WP-1.
- Acceptance: Quota failure after success is recoverable and surfaced.

**B-9 — Lost response can diverge**
- Severity: Critical · Status: **Partially verified**
- Evidence: `client.ts:106-121` fetch throw → `CutoverHttpError`; `mutate` aborts before local write. Create is idempotent server-side (`concurrency.py`), but client does not retry.
- Reproduction: code path reviewed; no real lost-response injection executed in WP-0.
- Data impact: Server commit invisible locally. Security impact: none.
- Existing mitigation: idempotency key on create.
- Proposed fix: WP-2 retry classification + WP-1 receipt.
- Dependencies: WP-1, WP-2.
- Acceptance: Lost-response test yields safe state or resync.

**B-10 — Client retries absent**
- Severity: High · Status: **Verified**
- Evidence: `client.ts` has no retry/backoff; single `fetch`.
- Reproduction: read client.
- Data impact: Transient failures become user errors. Security impact: none.
- Existing mitigation: none.
- Proposed fix: WP-2.
- Dependencies: WP-2.
- Acceptance: Safe retries only for idempotent/retryable cases.

**B-11 — Stale-version 409 after divergence**
- Severity: High · Status: **Partially verified**
- Evidence: `transport.ts:252-257` sends stored `entry.version`; server `require_version` raises `VERSION_CONFLICT` on mismatch (`concurrency.py`).
- Reproduction: code path; not fault-injected in WP-0.
- Data impact: Subsequent updates/deletes fail. Security impact: none.
- Existing mitigation: conflict response includes current body.
- Proposed fix: WP-2 conflict UX + WP-1 version recovery.
- Dependencies: WP-1, WP-2.
- Acceptance: Conflict flow tested; no silent overwrite.

**B-12 — Soft-deleted restore unsupported**
- Severity: Medium · Status: **Verified**
- Evidence: `transport.ts:293-298` throws `CutoverUnsupportedError` when `plan.restores.length > 0`; `diff.ts:11-13` documents server has no undelete.
- Reproduction: unit test `transport.test.ts` covers this.
- Data impact: User cannot undelete during cutover. Security impact: none.
- Existing mitigation: explicit error.
- Proposed fix: WP-1 define safe alternative or document accepted limitation.
- Dependencies: WP-1.
- Acceptance: Documented behavior + test.

**B-13 — Pagination loop can spin**
- Severity: High · Status: **Verified**
- Evidence: `client.ts:147-164` `do {...} while (hasNextPage || page <= totalPages)`; `totalPages` clamped to ≥1; `hasNextPage` truthy keeps looping.
- Reproduction: read loop; `client.test.ts` covers normal paging only.
- Data impact: Hung sync/read. Security impact: potential client-side DoS.
- Existing mitigation: none.
- Proposed fix: WP-2 max-page guard + validated metadata + duplicate detection.
- Dependencies: WP-2.
- Acceptance: Inconsistent metadata raises explicit error; no infinite loop.

---

### C. Network reliability limitations

**C-1 — No bounded request timeout** · Severity: Critical · Status: **Verified**
- Evidence: `client.ts:107-111` `fetch` has no `signal`/timeout.
- Reproduction: read fetch options. Data impact: hung mutation blocks UI. Security impact: client resource exhaustion.
- Mitigation: none. Fix: WP-2 configurable timeout + AbortController. Acceptance: timeout test.

**C-2 — No AbortController cancellation** · Severity: High · Status: **Verified**
- Evidence: no `AbortController`/`signal` in `client.ts`. Reproduction: grep. Data impact: cannot cancel in-flight writes. Security: none. Mitigation: none. Fix: WP-2. Acceptance: cancellation test.

**C-3 — No safe retry/backoff policy** · Severity: Critical · Status: **Verified**
- Evidence: `client.ts` single attempt. Reproduction: read. Data impact: transient errors surface as failures. Security: none. Mitigation: none. Fix: WP-2. Acceptance: retry budget + no blind mutation retry.

**C-4 — No circuit breaker** · Severity: High · Status: **Verified**
- Evidence: no breaker in `client.ts`/`transport.ts`. Reproduction: grep. Data impact: repeated failing calls. Security: none. Mitigation: none. Fix: WP-2. Acceptance: open/half-open tests.

**C-5 — No offline write queue** · Severity: High · Status: **Verified**
- Evidence: writes require live server; failure throws (`transport.ts:306`). Reproduction: read. Data impact: offline edits lost. Security: none. Mitigation: flag back to local requires rebuild. Fix: WP-2/WP-5. Acceptance: documented queue or explicit no-offline.

**C-6 — No conflict-resolution UX** · Severity: High · Status: **Verified**
- Evidence: `client.ts:123-137` 409 → thrown `CutoverHttpError`; UI has no merge dialog. Reproduction: grep for conflict handling in features. Data impact: user cannot reconcile. Security: none. Mitigation: server returns current body. Fix: WP-2. Acceptance: detect→fetch→preserve→show→resolve→no overwrite.

**C-7 — No graceful transient-failure recovery** · Severity: High · Status: **Partially verified**
- Evidence: only recovery is rebuilding with flag off (`config.ts` build-time). Reproduction: code review. Data impact: outage stops writes. Security: none. Mitigation: local remains durable mirror. Fix: WP-2. Acceptance: degradation path tested.

---

### D. Idempotency and identity mapping

**D-1 — Key uses workspace+collection+localId** · Severity: Critical · Status: **Verified**
- Evidence: `transport.ts:219` `` `${workspaceId}:${collection}:${localId}` ``
- Reproduction: read. Data impact: coarse operation identity. Security: none. Mitigation: server request-hash check. Fix: WP-3. Acceptance: operation-specific unique mutation ID.

**D-2 — Reused ID within 24 h can replay** · Severity: High · Status: **Verified**
- Evidence: `concurrency.py:30` `IDEMPOTENCY_TTL = timedelta(hours=24)`; replay returns stored response (`_replay_response`).
- Reproduction: read. Data impact: stale response replay. Security: none. Mitigation: same-payload replays only. Fix: WP-3. Acceptance: delete→recreate does not replay old create.

**D-3 — Retry after expiry can duplicate** · Severity: High · Status: **Verified**
- Evidence: TTL expiry + retention purge (`retention.py:64`); after purge, same key creates anew.
- Reproduction: read retention + idempotency. Data impact: duplicates. Security: none. Mitigation: request hash. Fix: WP-3. Acceptance: expiry behavior documented and safe.

**D-4 — Idempotency semantics need strengthening** · Severity: High · Status: **Verified**
- Evidence: key lacks operation type/principal scope (`transport.ts:219`). Reproduction: read. Data impact: cross-operation collisions. Security: principal not in key. Mitigation: per-workspace table + hash. Fix: WP-3. Acceptance: same key+payload replays; different payload conflicts; concurrent safe.

**D-5 — `id_map` globally scoped** · Severity: Critical · Status: **Verified**
- Evidence: `models/identity.py:149-166` `IdMap` has no `workspace_id`.
- Reproduction: read model; `\d id_map` shows no workspace column.
- Data impact: cross-workspace collision. Security: cross-tenant mapping risk.
- Mitigation: ETL writes one workspace at a time. Fix: WP-3 workspace-scoped model + migration.
- Acceptance: two workspaces with identical legacy IDs migrate independently.

**D-6 — Not tenant-scoped** · Severity: Critical · Status: **Verified**
- Evidence: same as D-5; `id_map` also has no RLS (`relrowsecurity=false`).
- Reproduction: SQL `select relrowsecurity from pg_class where relname='id_map'` → false.
- Data impact: mapping leak/collision. Security: tenant boundary not enforced on mappings.
- Mitigation: application-level filtering. Fix: WP-3 add `workspace_id` + RLS.
- Acceptance: cross-tenant mapping impossible.

**D-7 — Same legacy IDs collide** · Severity: Critical · Status: **Verified**
- Evidence: `identity.py:153` `UniqueConstraint("collection","legacy_id")`.
- Reproduction: read constraint. Data impact: second workspace import fails/collides. Security: none. Mitigation: staging cleanup between runs. Fix: WP-3. Acceptance: uniqueness `(workspace, collection, legacy)`.

**D-8 — Cleanup can delete globally** · Severity: High · Status: **Verified**
- Evidence: no workspace column → cleanup is `delete from id_map` scoped only by legacy keys; WP-12 runbook performs staging-wide cleanup.
- Reproduction: read model + runbook. Data impact: another workspace's mappings can be removed. Security: none direct. Mitigation: operator discipline. Fix: WP-3. Acceptance: workspace-scoped cleanup only.

**D-9 — Natural-key matching can be ambiguous** · Severity: High · Status: **Verified**
- Evidence: `idmap.ts:193-206` logs `cutover_idmap_ambiguous` and leaves entries unresolved; `reconcile()` re-runs. Reproduction: read. Data impact: records may stay unmapped. Security: none. Mitigation: warning + manual reconcile. Fix: WP-3 deterministic pairing. Acceptance: ambiguity detected, never auto-merged.

**D-10 — Browser id map not shared across devices** · Severity: Medium · Status: **Verified**
- Evidence: `idmap.ts:23,57-85` localStorage key `researchos.cutover.idmap.v1:<ws>`. Reproduction: read. Data impact: new device reconstructs via reconcile only. Security: localStorage not authoritative. Mitigation: server can be re-queried. Fix: WP-3 make server authoritative; localStorage cache only. Acceptance: map reconstructible.

---

### E. Backend operational limitations

**E-1 — No effective rate limiting** · Severity: Critical · Status: **Verified**
- Evidence: `core/errors.py:41,60,79,96` define `RATE_LIMITED`/429; grep finds no `rate_limit` enforcement. Reproduction: grep. Data impact: none. Security: abuse/DoS unmitigated. Mitigation: none. Fix: WP-6. Acceptance: consistent 429 + Retry-After; topology-appropriate store.

**E-2 — No CORS middleware** · Severity: Critical · Status: **Verified**
- Evidence: `main.py:142-149`. Reproduction: grep. Data impact: none. Security: browser origin policy unanswered. Mitigation: none. Fix: WP-4/WP-6. Acceptance: explicit origins tested.

**E-3 — No TrustedHost configuration** · Severity: High · Status: **Verified**
- Evidence: no `TrustedHostMiddleware`. Reproduction: grep. Data impact: none. Security: host-header attacks. Mitigation: none. Fix: WP-6. Acceptance: configured hosts; bad host rejected.

**E-4 — No security-header middleware** · Severity: High · Status: **Verified**
- Evidence: no HSTS/X-Content-Type-Options/frame/CSP middleware. Reproduction: grep. Data impact: none. Security: missing browser hardening. Mitigation: none. Fix: WP-6. Acceptance: headers asserted in tests.

**E-5 — No application-level request timeout** · Severity: High · Status: **Verified**
- Evidence: only DB pool/connect timeouts (`config.py:65-66`, `session.py:41-42`). Reproduction: read config. Data impact: slow handler ties worker. Security: resource exhaustion. Mitigation: DB timeouts. Fix: WP-6. Acceptance: slow handler bounded.

**E-6 — Sync SQLAlchemy + small pool** · Severity: High · Status: **Verified**
- Evidence: `session.py:34-43` sync `create_engine`, `database_pool_size=5` (`config.py:64`). Reproduction: read. Data impact: throughput bound. Security: none. Mitigation: pre-ping. Fix: WP-6 configurable pool/overflow/recycle + exhaustion tests. Acceptance: exhaustion recovery tested.

**E-7 — Outbox at-least-once** · Severity: Medium · Status: **Verified**
- Evidence: `jobs/outbox.py:1-8,142-211`; `FOR UPDATE SKIP LOCKED`, per-message commit. Reproduction: read. Data impact: duplicate delivery possible. Security: none. Mitigation: `dedupe_key`. Fix: WP-6 consumer dedupe contract. Acceptance: duplicate-safe handler test.

**E-8 — Duplicate event processing possible** · Severity: Medium · Status: **Verified**
- Evidence: `outbox.py:1-8`; `scheduler.py:33` `DEFAULT_HANDLERS = {}` (no real consumers yet). Reproduction: read. Data impact: duplicates when consumers land. Security: none. Mitigation: dedupe key. Fix: WP-6. Acceptance: idempotent consumers.

**E-9 — Retention disabled unless enabled** · Severity: High · Status: **Verified**
- Evidence: `config.py:77-80` `background_jobs_enabled=False`; `scheduler.py:3-5` opt-in. Reproduction: read. Data impact: trash/notifications/idempotency not purged by default. Security: data retention policy drift. Mitigation: explicit opt-in. Fix: WP-6 fail-loud deployment check. Acceptance: intended deployments cannot silently leave retention off.

**E-10 — Append-only trigger complicates cascade delete** · Severity: High · Status: **Verified**
- Evidence: migration `7f3a1c9e2b60:231-247` creates `audit_events_append_only` BEFORE UPDATE OR DELETE → raises. `pg_trigger` confirms it exists. Reproduction: SQL trigger query. Data impact: workspace cascade delete blocked. Security: none. Mitigation: one-transaction disable/re-enable workaround. Fix: WP-6 redesign deletion/retention. Acceptance: no routine trigger disable.

**E-11 — No production metrics/tracing** · Severity: High · Status: **Verified**
- Evidence: only structured logging (`core/logging.py`) + request id. Reproduction: grep for prometheus/otel. Data impact: none. Security: poor detection. Mitigation: logs. Fix: WP-9. Acceptance: metrics + trace propagation.

**E-12 — No dashboards/alerting** · Severity: High · Status: **Verified**
- Evidence: no dashboard/alert config. Reproduction: grep. Data impact: none. Security: delayed incident response. Mitigation: manual log review. Fix: WP-9. Acceptance: documented thresholds + local verification.

**E-13 — No tested PITR/WAL recovery** · Severity: Critical · Status: **Verified**
- Evidence: compose `postgres:16-alpine`; no WAL archive/PITR config. Reproduction: read compose. Data impact: backup is logical JSON, not DB recovery. Security: none. Mitigation: logical backups. Fix: WP-9 runbook. Acceptance: documented recovery path; no false PITR claim.

**E-14 — No representative large restore test** · Severity: High · Status: **Verified**
- Evidence: one fixture (`v8_workspace_backup.json`). Reproduction: inventory fixtures. Data impact: scale risk. Security: none. Mitigation: fixture checks. Fix: WP-8/WP-11. Acceptance: representative dataset restore verified.

**E-15 — No load/soak/stress/chaos testing** · Severity: Critical · Status: **Verified**
- Evidence: only 11-write ~1 s rehearsal (`wp12_cutover_report.json`: requests 50, writes 11, duration 977 ms). Reproduction: read artifact. Data impact: capacity unknown. Security: none. Mitigation: none. Fix: WP-11. Acceptance: reproducible load/soak report.

---

### F. Security limitations

**F-1 — Only a development principal** · Severity: Critical · Status: **Verified**
- Evidence: `identity/resolver.py:27-33`. Reproduction: read. Data impact: none. Security: no production identity. Mitigation: default-deny. Fix: Phase 9. Acceptance: real provider.

**F-2 — Production identity deferred** · Severity: Critical · Status: **Deferred** (Phase 9)
- Evidence: `resolver.py:1-5` docstring. Reproduction: read. Security: production auth absent. Mitigation: production rejects dev principal (`config.py:164-170`). Fix: Phase 9. Acceptance: Phase 9.

**F-3 — API key hashing uses SHA-256** · Severity: High · Status: **Verified**
- Evidence: `integrations/service.py` `_hash_token` → `hashlib.sha256(...)`; share token `collaboration.py:158` same. Reproduction: grep. Data impact: none. Security: high-entropy tokens are reasonable under SHA-256, but no slow KDF/keyed design; threat model must be documented. Mitigation: tokens are random and high entropy. Fix: WP-7 evaluate keyed/slow hashing based on threat model. Acceptance: documented decision + tests.

**F-4 — Secret storage is process-local** · Severity: High · Status: **Verified**
- Evidence: `integrations/vault.py:36-68` `InMemorySecretVault`. Reproduction: read. Data impact: secrets lost on restart. Security: no KMS. Mitigation: nothing persisted → no backup leak. Fix: WP-7 dev persistence; Phase 9 KMS. Acceptance: documented persistence strategy; never log secrets.

**F-5 — Secrets lost after restart** · Severity: High · Status: **Verified**
- Evidence: same as F-4. Reproduction: read. Data impact: integrations need re-entry. Security: none. Mitigation: simulated integrations. Fix: WP-7. Acceptance: restart behavior documented/tested.

**F-6 — Compose DB user is superuser** · Severity: Critical · Status: **Verified**
- Evidence: SQL `select rolname, rolsuper, rolbypassrls ...` → `researchos | t | t`; only one non-system role. Reproduction: SQL. Data impact: none. Security: app connection bypasses RLS. Mitigation: explicit workspace filters. Fix: WP-7 create non-superuser app role + separate migration role. Acceptance: runtime role cannot bypass RLS.

**F-7 — RLS not demonstrated against app connection** · Severity: Critical · Status: **Verified**
- Evidence: RLS forced on tenant tables (`8f1c2b7a4d90`), but current connection is superuser/BYPASSRLS. Reproduction: SQL role + `relforcerowsecurity`. Data impact: cross-tenant reads possible if a filter is missed. Security: tenancy depends on app filters. Mitigation: `app.workspace_id` setting + explicit filters. Fix: WP-7. Acceptance: cross-workspace query fails under runtime role.

**F-8 — Explicit workspace filters remain important** · Severity: High · Status: **Verified**
- Evidence: `resources.py` `_get_record`/`apply_list_query` filter by `workspace_id`. Reproduction: read. Data impact: defense-in-depth. Security: relies on developer discipline. Mitigation: forced RLS once runtime role exists. Fix: WP-7. Acceptance: tests with two tenants.

**F-9 — Read auditing absent** · Severity: Medium · Status: **Verified**
- Evidence: only write verbs call `_audit_write` (`resources.py:337-362`). Reproduction: grep audit actions. Data impact: none. Security: no read-access trail. Mitigation: write audit. Fix: WP-7 evaluate policy (avoid volume explosion). Acceptance: documented decision.

**F-10 — Non-root app DB role not proven** · Severity: Critical · Status: **Verified**
- Evidence: same as F-6. Reproduction: SQL. Data impact: none. Security: least privilege unproven. Mitigation: none. Fix: WP-7. Acceptance: runtime role least privilege verified.

---

### G. ETL limitations

**G-1 — Evidence based on one fixture** · Severity: High · Status: **Verified**
- Evidence: `backend/tests/fixtures/v8_workspace_backup.json` (284,740 bytes); WP-10 report references it. Reproduction: inventory. Data impact: representativeness unknown. Security: none. Mitigation: checksum + reconciliation. Fix: WP-8 synthetic multi-workspace datasets. Acceptance: representative corpus.

**G-2 — One staging workspace used** · Severity: High · Status: **Verified**
- Evidence: `wp12_etl_report.json` workspace `01a25e76-...`; `id_map=0` after cleanup. Reproduction: read artifact. Data impact: multi-tenant behavior unproven. Security: none. Mitigation: isolated staging. Fix: WP-8. Acceptance: two+ workspaces.

**G-3 — 12/12 checks, 42 warnings** · Severity: Medium · Status: **Verified**
- Evidence: `wp12_etl_report.json` reconciliation `passed=true`, 12 checks true, `warningCount=42`. Reproduction: read. Data impact: known gaps documented. Security: none. Mitigation: warnings inventoried. Fix: WP-8 classify each. Acceptance: all discrepancies classified.

**G-4 — 36 graph edges quarantined** · Severity: High · Status: **Verified**
- Evidence: report `graphEdges sourceCount 67, accepted 31, quarantined 36`; reasons cite missing `paper:paper_N` node refs. Reproduction: read artifact. Data impact: edges excluded, not lost silently. Security: none. Mitigation: warning report. Fix: WP-8 classify + exportable quarantine report. Acceptance: zero unexplained loss.

**G-5 — 6 citations quarantined** · Severity: High · Status: **Verified**
- Evidence: report `citations sourceCount 17, accepted 11, quarantined 6`; reasons cite missing external paper refs. Reproduction: read. Data impact: citations excluded. Security: none. Mitigation: warning report. Fix: WP-8. Acceptance: classified + remediation path.

**G-6 — No representative multi-workspace migration** · Severity: Critical · Status: **Verified**
- Evidence: one workspace; global `id_map` (D-5) prevents safe multi-workspace. Reproduction: read model + report. Data impact: collision risk. Security: cross-tenant risk. Mitigation: one-at-a-time staging. Fix: WP-3 + WP-8. Acceptance: identical legacy IDs migrate independently.

**G-7 — No production data migration** · Severity: High · Status: **Verified**
- Evidence: local remains source of truth; no production cutover. Reproduction: read status docs. Data impact: none. Security: none. Mitigation: local durable. Fix: out of 8.1. Acceptance: documented; no claim.

**G-8 — File bytes not migrated** · Severity: High · Status: **Verified**
- Evidence: `ResearchFile` metadata only; no object storage (A-13). Reproduction: read model. Data impact: binaries absent. Security: none. Mitigation: documented. Fix: Phase 9. Acceptance: documented blocker.

---

### H. Verification limitations

**H-1 — CI workflow never executed** · Severity: Critical · Status: **Verified**
- Evidence: `.github/workflows/ci.yml` present (frontend lint/test/build, npm audit, backend ruff/mypy/pytest --cov, pip-audit, migrations + PG integration); no run evidence. Reproduction: read workflow; no GitHub run artifacts. Data impact: none. Security: gates unproven. Mitigation: local gates pass. Fix: WP-10 execute in intended CI. Acceptance: a real CI run passes.

**H-2 — No coverage threshold** · Severity: High · Status: **Verified**
- Evidence: `pyproject.toml` has `[tool.coverage.report]` but no `fail_under`; CI runs `--cov=app` only. Reproduction: read config. Data impact: none. Security: none. Mitigation: none. Fix: WP-10 justified threshold. Acceptance: threshold enforced.

**H-3 — Mypy checks only app in CI** · Severity: Medium · Status: **Verified**
- Evidence: `.github/workflows/ci.yml` `mypy app`; local `mypy app tests` passes. Reproduction: read workflow. Data impact: none. Security: none. Mitigation: local stricter run. Fix: WP-10 `mypy app tests` with documented exceptions. Acceptance: CI covers tests.

**H-4 — No E2E browser tests** · Severity: Critical · Status: **Verified**
- Evidence: no Playwright/Cypress deps or specs. Reproduction: `package.json` inventory. Data impact: integration unproven. Security: none. Mitigation: component tests. Fix: WP-4/WP-10. Acceptance: E2E suite executed.

**H-5 — No axe verification** · Severity: High · Status: **Verified**
- Evidence: no `axe`/`jest-axe` dep. Reproduction: inventory. Data impact: none. Security: none. Mitigation: manual audit docs. Fix: WP-10. Acceptance: axe run, violations triaged.

**H-6 — No device-lab verification** · Severity: Medium · Status: **Verified**
- Evidence: no device farm config. Reproduction: inventory. Data impact: none. Security: none. Mitigation: none. Fix: WP-10 (or accepted risk). Acceptance: documented.

**H-7 — Responsive verification incomplete** · Severity: Medium · Status: **Verified**
- Evidence: prior review notes ~656 px only. Reproduction: read accessibility audit. Data impact: none. Security: none. Mitigation: one width reviewed. Fix: WP-10 390/768/1280. Acceptance: matrix executed.

**H-8 — No representative user cutover window** · Severity: Critical · Status: **Verified**
- Evidence: single-client ~1 s rehearsal. Reproduction: read `wp12_cutover_report.json`. Data impact: real-user behavior unknown. Security: none. Mitigation: none. Fix: WP-11 (approved window). Acceptance: representative window.

**H-9 — No soak test** · Severity: Critical · Status: **Verified**
- Evidence: no soak harness/config. Reproduction: repo search. Data impact: endurance unknown. Security: none. Mitigation: none. Fix: WP-11. Acceptance: defined-duration soak report.

**H-10 — No rollback drill under load** · Severity: Critical · Status: **Verified**
- Evidence: rollback is flag flip + rebuild (`config.ts` build-time); no load test. Reproduction: read config. Data impact: rollback under load unproven. Security: none. Mitigation: documented runbook. Fix: WP-11. Acceptance: drill evidence.

**H-11 — ~1 s / 11 writes is not a stability window** · Severity: High · Status: **Verified**
- Evidence: report `totalDurationMs=977`, `writes=11`. Reproduction: read artifact. Data impact: stability claim overstated. Security: none. Mitigation: none. Fix: WP-11; correct wording now. Acceptance: corrected docs.

---

## 5. Documentation vs implementation discrepancies

| Document | Claim | Reality |
| --- | --- | --- |
| `PHASE_8_LIMITATIONS.md` | Listed as an authoritative input | **File does not exist.** |
| `PHASE_8_WP12_CUTOVER_REPORT.md:12,18,276` | "stable write window", "one-click revert" | 11 writes / 977 ms single-client; rollback is flag + rebuild + redeploy. |
| `IMPLEMENTATION_STATUS.md:36` | "one-click rollback" | Same as above. |
| `PHASE_8_WP12_CUTOVER_RUNBOOK.md` | Implies operational cutover readiness | Node/transport rehearsal only; no browser E2E. |
| `IMPLEMENTATION_STATUS.md` WP-4 | "21 collections" | 20 writable + Trash read-only = 21 routed; collaboration/etc. remain local. |

WP-12 formally corrects these phrases; WP-0 records them so they are not re-introduced.

---

## 6. Cross-cutting root causes

1. **No server-side batch boundary.** Every mutation is N independent HTTP calls; atomicity cannot exist until WP-1 adds a single-transaction batch endpoint.
2. **Build-time configuration.** Cutover selection and rollback are compiled into the bundle, so "rollback" is a deployment, not a runtime switch.
3. **Local-first read model.** Writes are mirrored to the server, but reads never hydrate from it; this is the structural reason multi-device sync is impossible (WP-5).
4. **Single superuser DB role.** RLS is configured but unenforced against the application connection until WP-7.
5. **Verification is Node/unit-level.** No browser, no CI execution, no load/soak; the honesty gap is primarily an evidence gap.

---

## 7. Proposed remediation ordering (for WP-1+)

| Order | WP | Highest-severity findings addressed |
| --- | --- | --- |
| 1 | WP-1 | B-1…B-12 (atomic/recoverable mutations, local-mirror consistency) |
| 2 | WP-2 | C-1…C-7, B-9…B-13 (timeouts, retry, conflicts, pagination) |
| 3 | WP-3 | D-1…D-10 (operation-specific idempotency, tenant-scoped `id_map`) |
| 4 | WP-4 | A-1…A-6, E-2 (browser E2E, CORS, real selector) |
| 5 | WP-5 | A-7…A-10 (workspace scope, sync contract, collection matrix) |
| 6 | WP-6 | E-1…E-10 (middleware, rate limit, pool, jobs, audit cleanup) |
| 7 | WP-7 | F-1…F-10 (least privilege, RLS proof, secret handling) |
| 8 | WP-8 | G-1…G-8 (multi-workspace ETL, quarantine classification) |
| 9 | WP-9 | E-11…E-14 (metrics, tracing, alerts, runbooks) |
| 10 | WP-10 | H-1…H-7 (CI execution, E2E, axe, viewports) |
| 11 | WP-11 | E-15, H-8…H-11 (load, soak, failure injection) |
| 12 | WP-12 | Final review, corrected claims, readiness assessment |

No work package may be skipped or combined. No remediation begins until this document is approved.

---

## 8. WP-0 acceptance criteria

| Criterion | Result |
| --- | --- |
| Git status and existing Phase 8 code inspected | Passed |
| All listed authoritative documents read / presence checked | Passed (`PHASE_8_LIMITATIONS.md` missing, recorded) |
| Existing Node cutover rehearsal reproduced/inspected | Passed (artifact + skipped-by-default harness) |
| Real transport selector traced | Passed |
| Mutation execution and local-commit sequence traced | Passed |
| ID mapping, pagination, middleware, roles/RLS traced | Passed |
| Job scheduling / retention / outbox inspected | Passed |
| CI workflow and dependency advisories inspected | Passed |
| ETL fixture and quarantine records inspected | Passed |
| Existing tests/lint/typecheck/build run | Passed (see §2) |
| Every finding classified with mandated statuses | Passed |
| No source/schema/dependency/user-data changes | Passed |
| Deliverable produced | Passed (`PHASE_8_1_BASELINE_AND_RISK_REGISTER.md`) |

**WP-0 gate: awaiting explicit human approval before WP-1.**
