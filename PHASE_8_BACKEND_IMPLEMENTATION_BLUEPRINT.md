# ResearchOS - Phase 8 Backend Implementation Blueprint

Phase 7.2 deliverable | December 5, 2026
Status: **design only. No FastAPI service, PostgreSQL instance, ORM, migration, object store, or authentication was created. The local demo remains the active runtime.**
Scope: everything a Phase 8 implementation needs to build the backend without re-deriving the domain, contracts, concurrency, audit, or security model from UI code.

Companion documents:

- `DOMAIN_MODEL_AND_DATABASE_MAPPING.md` - collection-to-table map and ETL order
- `SERVICE_CONTRACTS.md` - frontend service boundary and list-query contract
- `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md` - optimistic concurrency, idempotency keys, retries
- `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md` - append-only audit model
- `DATA_MIGRATION_STRATEGY.md` - local-to-relational ETL strategy
- `PHASE_8_MIGRATION_ROADMAP.md` - staged gates, dual-run, cutover, rollback
- `BACKEND_API_CONTRACT_PROPOSAL.md` - endpoint-level contract
- `TEST_COVERAGE_AND_RISK_REGISTER.md` - canonical finding register
- `DEPENDENCY_AND_SECURITY_REVIEW.md` - audit/outdated results and upgrade priorities

---

## 1. Purpose

Phase 7.1 closed every P1 finding. Phase 7.2 made the frontend portable and safer without a backend. Phase 8 is the first phase that may introduce a server. This blueprint defines what "done" means so implementation does not sprawl into unrelated rewrites.

It answers four questions:

1. **What must be built** (services, tables, endpoints, jobs).
2. **What must be preserved** (behaviour, IDs, storage key, schema history).
3. **What is explicitly deferred** (auth, object storage, real integrations).
4. **How each remaining P2/P3 finding is triaged** so nothing is silently dropped.

---

## 2. Current seam (what Phase 8 plugs into)

```
page / hook
  -> feature service (src/features/<feature>/api.ts)
    -> @/services/transport  (WorkspaceTransport: read/mutate)
      -> src/services/mock/client.ts -> storage.ts -> localStorage["researchos.demo.db.v1"] (v8)
```

- Only `src/services/transport/index.ts` imports the mock client (verified across non-test source).
- Domain helpers live in `@/services/domain/events` and `@/services/domain/directory`.
- Validation is centralized in `@/services/validation` (Zod).
- Errors are centralized in `@/lib/errors` (`AppError` + `ErrorCode`).
- List queries are validated by `@/services/contracts/list-query` with allow-listed sort/filter/search fields.

Phase 8 replaces the transport with a typed HTTP request layer per service. Because `read`/`mutate` take closures, the server cannot receive them literally; the list-query contract and per-service DTOs are the bridge (see `SERVICE_CONTRACTS.md` section 9).

---

## 3. Target service decomposition

A single deployable API is enough for Phase 8. Internal modules, not microservices:

| Module | Responsibility | Owns tables |
| --- | --- | --- |
| Identity | principal resolution, membership, permissions | `users`, `workspaces`, `workspace_members`, `sessions` |
| Projects | projects, milestones, tasks, folders | `projects`, `milestones`, `tasks`, `folders` |
| Knowledge | notebooks, papers, files, citations | `notebooks`, `notebook_entries`, `papers`, `files`, `citations` |
| Reasoning | experiments, runs, hypotheses, evidence, decisions, snapshots, versions | `experiments`, `experiment_runs`, `hypotheses`, `hypothesis_evidence`, `decisions`, `snapshots`, `artifact_versions` |
| Graph | graph nodes/edges | `graph_nodes`, `graph_edges` |
| Collaboration | shares, links, invitations, comments, reviews | `shares`, `share_links`, `share_invitations`, `comments`, `reviews` |
| Activity | activity feed, research log, notifications | `activity_events`, `research_log_entries`, `notifications` |
| Integrations | connections, sync jobs, external records, keys, webhooks | `integrations`, `integration_sync_jobs`, `integration_external_records`, `api_keys`, `webhooks`, `webhook_deliveries` |
| Data | export, backup, restore, import jobs | `export_jobs`, `backup_manifests`, `import_jobs` |
| Templates | system + user templates | `templates` |
| Trash | soft-delete buffer | `trash_items` |
| Audit | append-only event log | `audit_events` |

Cross-cutting middleware: authentication, workspace scoping, permission checks, request IDs, idempotency, optimistic concurrency, structured errors, rate limiting, and audit emission.

---

## 4. Data model and tenancy

Authoritative mapping: `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`.

Non-negotiables:

1. Every tenant table has `id`, `workspace_id` (NOT NULL), `created_at`, `created_by`, `updated_at`, `updated_by`, `version`, `deleted_at`.
2. `workspace_id` is derived from the authenticated principal, never trusted from the request body.
3. PostgreSQL row-level security is enabled on every tenant table as defence in depth; application checks are still required.
4. Embedded JSON (`notebook.entries[].content`, experiment parameters, decision alternatives, snapshot manifests, integration config, comment anchors, webhook events) stays `jsonb` with a `schema_version` and a typed validator.
5. System templates are the only global records (`workspace_id IS NULL`, `is_system = true`).
6. Legacy IDs are preserved as `legacy_id` aliases with an `id_map(collection, legacy_id, new_id)` table so links survive dual-run.
7. `analytics` is derived and never migrated. `user`/`workspace`/`preferences` migrate from the identity provider and account store, not from the workspace backup.

---

## 5. API surface

The endpoint contract is in `BACKEND_API_CONTRACT_PROPOSAL.md`. Phase 8 must implement at least:

- `GET/POST /api/v1/workspaces/{workspaceId}/{collection}` with the allow-listed `ListQuery` contract.
- `GET/PATCH/DELETE /api/v1/workspaces/{workspaceId}/{collection}/{id}` with `If-Match` on writes.
- Artifact-scoped children: `/api/v1/{artifactType}/{id}/comments|shares|versions|reviews`.
- Async resources: `/api/v1/imports/{id}/execute|cancel`, `/api/v1/backups/{id}/restore`, `/api/v1/exports`, `/api/v1/integrations/{id}/sync`.
- Health/readiness and an OpenAPI document generated from the same schemas.

Response envelope and errors:

- Success: the entity or `PaginatedResponse<T>` exactly as defined in `SERVICE_CONTRACTS.md`.
- Errors: RFC 7807-style problem details with a stable `code` matching `ErrorCode`.
- Every response carries `X-Request-Id`; writes carry `ETag`.

Compatibility rule: v1 field names equal the current TypeScript models. Add fields; never rename or remove within v1.

---

## 6. Security model

| Control | Phase 8 requirement |
| --- | --- |
| Authentication | Real identity provider (e.g. Clerk/OIDC). No demo login in production. Deferred to Phase 9 if the provider is not ready; Phase 8 may run behind a dev-only principal on a non-public host. |
| Authorization | Server-side permission checks on every route; UI affordances are hints only. |
| Tenancy | `workspace_id` from principal + RLS; foreign records return 404, not 403, to avoid existence leaks. |
| Artifact shares | Effective permission = workspace role ∩ share role (closes C-04). |
| Restore | `data:restore` (owner/admin only) + explicit confirmation token + audit event (closes C-07). |
| Import | Server revalidates records and derives status; never trusts client `status`/`mapped` (closes B-09). |
| Templates | Filter by workspace; system templates explicit global (closes C-06). |
| Read-only reads | `listShares` becomes read-only; owner shares materialized at creation/migration (closes C-05). |
| Reviews | Transition permissions explicit; reviewer holds `review:submit` or owner override (closes C-08). |
| Secrets | Integration secrets in a vault/KMS, never in the database or logs; store hashes/suffixes for API keys. |
| Backups | Signed/authenticated envelope; checksums detect corruption, signatures detect tampering. |
| CSV export | Keep the Phase 7.2 formula-injection guard. |
| Rate limiting | Per-principal and per-workspace limits on writes and job creation. |
| Dependency audit | CI gate `npm audit --audit-level=high` (see `DEPENDENCY_AND_SECURITY_REVIEW.md`). |

---

## 7. Reliability model

- One aggregate write per transaction; cross-aggregate operations use savepoints.
- Optimistic concurrency via `version` + `If-Match`; stale writes return 409 with the current entity.
- Idempotency via `Idempotency-Key` + a request-hash table; replays return the stored response.
- Audit event written in the same transaction as the domain change.
- Outbox pattern for notifications and webhook delivery.
- Durable jobs for import/export/backup/restore with status, progress, cursor, and cancellation.
- Restore validates fully, then applies atomically; a failed restore leaves the workspace unchanged.
- Retention/purge jobs for trash, notifications, deliveries, and exports.

Details: `CONCURRENCY_AND_IDEMPOTENCY_DESIGN.md`, `AUDIT_LOGGING_AND_PROVENANCE_DESIGN.md`.

---

## 8. P2/P3 triage matrix

All 51 remaining P2/P3 findings from `TEST_COVERAGE_AND_RISK_REGISTER.md` are listed. "Category" uses the Phase 7.2 triage lens: **backend readiness**, **portability**, **accessibility**, **security**, **reliability**, **maintainability**.

The full standalone matrix - with provenance, per-finding reason, required action, acceptance criteria, completed-vs-remaining detail for partial findings, disposition deviations, and the four Phase 9 deferrals - is in [`PHASE_7_REMAINING_FINDINGS_TRIAGE.md`](./PHASE_7_REMAINING_FINDINGS_TRIAGE.md). This section is the condensed view; that document is authoritative for reconciliation evidence.

Disposition values:

- **Closed 7.1** - resolved before Phase 7.2.
- **Closed 7.2** - resolved in this phase.
- **Partial 7.2** - meaningful progress; remainder tracked.
- **Phase 8** - required for the backend.
- **Phase 9** - requires real auth/object storage/integrations; not a Phase 8 blocker.
- **Accepted** - documented demo limitation with a rationale; no code change.

### 8.1 P2 findings (41)

| ID | Summary | Category | Disposition | Target |
| --- | --- | --- | --- | --- |
| A-01 | Whole-document last-write-wins; no tab lock/merge | Reliability, Backend readiness | Phase 8 | Optimistic concurrency + row writes |
| A-02 | Demo auth accepts any email/password; no token | Security | Phase 9 | Real identity provider |
| A-03 | Integrations are deterministic simulations | Portability, Reliability | Phase 8 (keep flags) | Preserve simulation status via explicit provider/env metadata (E-10); single demo-status surface |
| A-06 | Every read materialises the whole DB | Reliability, Backend readiness | Phase 8 | Pagination, indexes, server queries |
| B-04 | Merge restore remaps only top-level refs | Reliability, Portability | Phase 8 | Typed reference map + round-trip tests |
| B-06 | Corrupt/forward DB auto-reseeds and overwrites | Reliability, Portability | Phase 8 | Quarantine raw value, recovery screen, no auto-overwrite |
| B-07 | Clean restore mixes generations | Reliability, Portability | Phase 8 | Full-replacement transaction or explicit collection selection |
| B-08 | Import overwrite mutates without a version | Reliability, Audit | Phase 8 | Record version before overwrite; undo path |
| B-09 | Import trusts client status/mapped values | Security, Reliability | Phase 8 | Server revalidation; derive status |
| B-10 | `previewRestore` casts payload without validation | Reliability | Phase 8 | Validate shape; structured `RestoreValidationError` |
| B-11 | Core records lack audit fields | Backend readiness, Audit | Partial 7.1 | v8 backfilled; Phase 8 adds `version`/`deleted_at` |
| B-12 | No referential-integrity check | Reliability | Phase 8 | FK constraints + integrity report |
| C-04 | Artifact share role never enforced | Security | Phase 8 | Workspace role ∩ share role + deny tests |
| C-05 | `listShares` writes on read | Maintainability, Reliability | Phase 8 | Materialize owner shares; read-only list |
| C-06 | Templates not workspace-filtered | Security, Portability | Phase 8 | Filter by workspace; explicit global system templates |
| C-07 | Restore gated by `data:export` | Security | Closed 7.1 | `data:restore` introduced |
| C-08 | Review transitions permission inconsistent | Security | Phase 8 | Explicit transition permissions + tests |
| D-02 | Sidebar/muted/placeholder contrast failures | Accessibility | Closed 7.2 | Light muted darkened, placeholders raised, sidebar labels raised to `text-white/60` |
| D-03 | Avatars have no accessible name | Accessibility | Closed 7.2 | `role="img"` + `aria-label` + group/overflow labels |
| D-04 | Command palette lacks combobox semantics | Accessibility | Closed 7.2 | combobox/listbox/option + `aria-activedescendant` |
| D-05 | Two charts lack text alternative | Accessibility | Closed 7.2 | `role="img"` + summary labels |
| D-06 | Reduced motion stored but not applied | Accessibility | Closed 7.2 | `MotionSync` + CSS + JS opt-out |
| D-07 | Graph not fully keyboard operable | Accessibility | Partial 7.2 | Arrow-key sibling focus, Escape, `nodesFocusable`; table alternative remains |
| D-08 | Responsive widths unverified | Accessibility | Phase 8 | Playwright 390/768/1280 (blocked: not installed) |
| E-03 | List methods return whole arrays | Backend readiness, Portability | Partial 7.2 | Contract + `listPage` for library/projects; remaining services Phase 8 |
| E-04 | Query keys global | Maintainability, Backend readiness | Phase 8 | Key by workspace + normalized query |
| E-05 | Error/return shapes inconsistent | Maintainability, Portability | Partial 7.1 | Typed `AppError`/`ErrorCode`; per-endpoint envelopes Phase 8 |
| E-06 | No idempotency/version/conflict | Backend readiness, Reliability | Phase 8 | `version`, `If-Match`, `Idempotency-Key`, 409 |
| E-07 | Actor/workspace stamping inconsistent | Backend readiness, Audit | Partial 7.1 | v8 backfill; Phase 8 stamps at one boundary |
| E-08 | Import is an in-memory loop | Backend readiness | Phase 8 | Durable job resource with status/cursor |
| E-09 | Dates are client-local, no timezone contract | Portability | Phase 8 | UTC `timestamptz`, `DATE` for date-only |
| F-03 | Nested JSON lacks explicit schemas | Backend readiness | Phase 8 | JSONB + `schema_version` + typed validators |
| F-04 | No file bytes/hashes/object keys | Portability | Phase 9 | Object storage |
| F-05 | No row version; last write wins | Backend readiness | Phase 8 | `version` + `If-Match` + 409 |
| G-03 | No E2E runner or viewport matrix | Reliability, Maintainability | Phase 8 | Playwright (blocked: not installed) |
| G-04 | No axe or visual regression | Accessibility | Phase 8 | `@axe-core/playwright` (blocked: not installed) |
| G-05 | No performance/load test | Reliability | Phase 8 | 1k/10k fixtures; measure TTI/query/bundle |
| G-06 | No CSV formula-injection test/protection | Security | Closed 7.2 | `src/lib/csv.ts` guard/restore + tests |
| G-07 | No CI configuration | Maintainability | Phase 8 | install → build → lint → test → audit → E2E |
| G-08 | Storage fault branches not fully tested | Reliability | Partial 7.1 | Quota/serialization/migration covered; corrupt/forward Phase 8 |
| G-09 | Identity provider not injectable | Maintainability, Testing | Closed 7.1 | `setIdentityProvider` + static test provider |

### 8.2 P3 findings (10)

| ID | Summary | Category | Disposition | Target |
| --- | --- | --- | --- | --- |
| A-04 | Files are metadata only | Portability | Phase 9 | Object storage + hashes |
| A-05 | Activity/notification caps; trash not purged | Reliability, Audit | Phase 8 | Durable retention/purge jobs; workspace isolation; audit purges; document caps |
| A-07 | Circular chunk + >500 kB chunks | Maintainability | Phase 8 | Split chart/editor vendors; remove cycle |
| B-13 | Import cancellation is in-memory | Reliability | Phase 8 | Persist cancellation on the job |
| E-10 | Demo markers embedded in records/DTOs | Security, Maintainability | Phase 8 | Keep demo-only literals out of shared DTOs; simulation via explicit provider/env metadata |
| F-06 | Client-generated IDs | Portability | Phase 8 | Server UUIDv7/ULID; client IDs as aliases |
| F-07 | Account/profile not exported | Portability | Phase 9 | Separate account export or identity-provider migration |
| F-08 | Single backup schema integer | Maintainability, Portability | Phase 8 | Per-collection schema versions + migration functions |
| G-10 | `npm run typecheck` unreliable | Maintainability | Accepted | `npm run build` (`tsc -b`) is the real gate; documented |
| G-11 | No coverage collection/threshold | Maintainability | Phase 8 | v8 coverage with thresholds for `src/features` and `src/services` |

### 8.3 Triage totals

Row-level dispositions reconcile to all 51 remaining findings (41 P2, 10 P3).

| Disposition | Count | Findings |
| --- | ---: | --- |
| Closed 7.1 | 2 | C-07, G-09 |
| Closed 7.2 | 6 | D-02, D-03, D-04, D-05, D-06, G-06 |
| Partial 7.1 | 4 | B-11, E-05, E-07, G-08 |
| Partial 7.2 | 2 | D-07, E-03 |
| Phase 8 | 32 | A-01, A-03, A-05, A-06, A-07, B-04, B-06, B-07, B-08, B-09, B-10, B-12, B-13, C-04, C-05, C-06, C-08, D-08, E-04, E-06, E-08, E-09, E-10, F-03, F-05, F-06, F-08, G-03, G-04, G-05, G-07, G-11 |
| Phase 9 | 4 | A-02, A-04, F-04, F-07 |
| Accepted | 1 | G-10 |

Sum: 2 + 6 + 4 + 2 + 32 + 4 + 1 = **51**. No finding is silently dropped. A-05 and E-10 were reclassified from Phase 9 to Phase 8 during the final triage clarification (see `PHASE_7_REMAINING_FINDINGS_TRIAGE.md` §7.1); each is counted once.

---

## 9. Phase 8 work packages

Sequenced so each package has a testable gate. The roadmap in `PHASE_8_MIGRATION_ROADMAP.md` maps these to stages.

| # | Work package | Depends on | Gate |
| --- | --- | --- | --- |
| WP-1 | Repo/CI: pin Node, add workflow (build, lint, test, audit), coverage thresholds | - | CI green on the current suite |
| WP-2 | Schema: PostgreSQL tables from the mapping, RLS, `version`, audit columns, `id_map` | WP-1 | Migration up/down; RLS test proves cross-workspace denial |
| WP-3 | Identity + tenancy middleware; dev-only principal behind a flag | WP-2 | Unauthenticated requests rejected; foreign workspace 404 |
| WP-4 | Projects/Knowledge/Reasoning CRUD + list contract; typed shared DTOs (no demo-only literals) | WP-3 | Contract tests mirror current service tests; DTO shape check |
| WP-5 | Concurrency + idempotency middleware | WP-4 | Two-writer 409; duplicate POST replays |
| WP-6 | Audit + outbox + retention/purge jobs | WP-4 | One audit event per write; no secrets; retention/purge tests pass |
| WP-7 | Collaboration (shares/comments/reviews) with effective permission | WP-4 | Workspace∩share deny tests |
| WP-8 | Data: export/backup/restore/import jobs + export/backup retention | WP-4, WP-6 | Restore atomic; import server-validated; expired exports purged |
| WP-9 | Integrations (simulated, secrets vaulted, demo status as provider/env metadata) | WP-4 | Secrets absent from DB/logs; no demo-only literal in production DTOs |
| WP-10 | ETL dry-run from a real exported v8 backup | WP-4..WP-9 | Record counts and checksums reconcile; no ID loss |
| WP-11 | Dual-run: local read/write vs server read-only shadow | WP-10 | Diff report is empty for read paths |
| WP-12 | Cutover: server authoritative behind a flag; rollback rehearsed | WP-11 | Rollback restores local mode with no data loss |

---

## 10. Definition of done for Phase 8

Phase 8 is done only when all of the following hold:

1. The server is the authority for all 38 workspace collections; the local adapter is a fallback behind a flag.
2. Every tenant table has RLS and the tenancy/concurrency/audit columns.
3. Every mutating endpoint enforces permission, tenancy, `If-Match`, and idempotency.
4. Every write emits exactly one audit event in the same transaction.
5. List endpoints implement the allow-listed `ListQuery` contract with pagination.
6. Import, export, backup, and restore are durable jobs with status and cancellation.
7. A v8 backup migrates with zero ID loss and reconciles counts/checksums.
8. The existing Vitest suite still passes unchanged, plus new contract/integration tests.
9. CI enforces build, lint, tests, coverage threshold, and dependency audit.
10. Rollback from server mode to local mode is rehearsed and documented.
11. E2E/axe gates exist or are explicitly waived with a dated remediation plan (current blocker: Playwright/axe not installed).
12. Retention/purge jobs are durable and workspace-scoped; trash, notifications, exports/backups, and webhook deliveries follow their documented periods; every destructive purge is audited and tested.
13. Production response/export DTOs contain no demo-only literals; simulation status is explicit provider/environment metadata, and simulated adapters still pass contract tests.

---

## 11. Explicit non-goals for Phase 8

- Real OAuth/provider sync (Phase 9).
- Binary object storage (Phase 9).
- Billing, analytics product, or admin console.
- Graph layout or UI redesign.
- Major dependency upgrades that are not required for security (React 19, TypeScript 7, Tailwind 4, Vite 8, Vitest 5). See `DEPENDENCY_AND_SECURITY_REVIEW.md`.
- Changing the storage key or resetting user data before cutover.

---

## 12. Risks and mitigations

| Risk | Impact | Mitigation |
| --- | --- | --- |
| Closure-based transport cannot cross HTTP | Rework of every service | Introduce typed per-service DTOs first (WP-4); list-query is the template |
| ETL loses IDs or nested references | Broken links, duplicate records | `id_map` + reconciliation gate (WP-10) |
| Silent overwrite after cutover | Data loss | `version` + `If-Match` + 409 (WP-5) |
| Restore partially applies | Corrupt workspace | Validate-first, atomic transaction, rehearsal (WP-8) |
| Cross-workspace leak | Security incident | Principal-derived `workspace_id` + RLS + deny tests (WP-2/3) |
| E2E/axe still blocked | Regressions undetected | Track as dated blocker; do not claim coverage |
| Dependency advisories in runtime packages | Known exposure | Runtime-first upgrade branch; CI audit gate |

---

## 13. Handoff checklist

- [x] Domain model and table mapping documented
- [x] Service contracts and list-query contract documented
- [x] Concurrency/idempotency design documented
- [x] Audit/provenance design documented
- [x] Dependency/security review recorded
- [x] P2/P3 triage matrix complete (51 findings); A-05 and E-10 reclassified to Phase 8 in the final clarification
- [x] Migration roadmap with gates and rollback
- [ ] Backend implementation (Phase 8; not started)
- [ ] Real authentication (Phase 9)
- [ ] Object storage (Phase 9)
- [ ] E2E/axe automation (blocked on dependency approval)
