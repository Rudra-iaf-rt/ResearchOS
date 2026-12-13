# ResearchOS - Phase 8 Migration Roadmap

Phase 7.2 deliverable | December 5, 2026
Status: **planning only. No backend, PostgreSQL, object store, or data cutover was executed. The local demo is the active runtime.**
Companion: `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md`, `DATA_MIGRATION_STRATEGY.md`, `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`, `PHASE_7_REMAINING_FINDINGS_TRIAGE.md`.

---

## 1. Principles

1. **No data loss.** Existing v8 records, IDs, storage key (`researchos.demo.db.v1`), and schema history are preserved until a rehearsed cutover.
2. **Reversible at every stage.** Each stage has a rollback that returns to the last known-good state.
3. **Local stays authoritative until parity is proven.** The server runs in shadow/dry-run before it accepts writes.
4. **Gates, not dates.** A stage advances only when its exit criteria pass; the dates below are targets, not commitments.
5. **No silent behaviour change.** UI-facing contracts keep v1 field names; the transport swap is the only client change.

---

## 2. Stage overview

```
S0 Baseline freeze
  -> S1 Contracts + CI
    -> S2 Database schema + RLS
      -> S3 Identity + tenancy
        -> S4 Core CRUD + list contract
          -> S5 Concurrency + idempotency
            -> S6 Audit + outbox
              -> S7 Collaboration
                -> S8 Data jobs (import/export/backup/restore)
                  -> S9 Integrations (simulated, vaulted secrets)
                    -> S10 ETL dry-run
                      -> S11 Dual-run shadow
                        -> S12 Cutover
                          -> S13 Decommission local mode
```

Stages S0-S9 build the server while the local app remains authoritative. S10-S12 move data and traffic. S13 removes the fallback after a stability window.

---

## 3. Stage detail

### S0 - Baseline freeze

| Item | Detail |
| --- | --- |
| Goal | Freeze the current v8 demo as the migration source of truth. |
| Actions | Record test count, build hash, storage key, schema version; export a full v8 backup and store its checksum; tag the commit. |
| Exit criteria | `npm test`, `npm run lint`, `npm run build` green; backup checksum recorded; no uncommitted source drift. |
| Rollback | None needed (read-only). |

### S1 - Contracts and CI

| Item | Detail |
| --- | --- |
| Goal | Make the contract and quality gates enforceable before code lands. |
| Actions | Add CI (install → build → lint → test → coverage → `npm audit`); pin Node; add coverage thresholds for `src/features` and `src/services`; commit OpenAPI skeleton from `SERVICE_CONTRACTS.md`. |
| Exit criteria | CI green on the unchanged suite; coverage reported; audit gate configured at `--audit-level=high`. |
| Rollback | Revert CI config; no runtime impact. |

### S2 - Database schema and RLS

| Item | Detail |
| --- | --- |
| Goal | Create the relational schema and tenant isolation. |
| Actions | Implement tables from `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`; add `version`, audit columns, `deleted_at`, `id_map`; enable RLS on tenant tables; write up/down migrations. |
| Exit criteria | Migrations apply cleanly both ways; RLS test proves a foreign workspace cannot read/write; FK constraints reject dangling references. |
| Rollback | Drop the schema (no production data yet). |

### S3 - Identity and tenancy

| Item | Detail |
| --- | --- |
| Goal | Derive principal and workspace server-side. |
| Actions | Add auth middleware (dev principal behind a flag until Phase 9); derive `workspace_id` from the principal; reject body-supplied workspace IDs; add request IDs. |
| Exit criteria | Unauthenticated requests rejected; body workspace ignored; cross-workspace access returns 404; request ID present on every response. |
| Rollback | Disable the server; local app unaffected. |

### S4 - Core CRUD and list contract

| Item | Detail |
| --- | --- |
| Goal | Implement Projects, Knowledge, Reasoning, Graph, Activity, Templates, Trash. |
| Actions | Per-service typed DTOs; implement the allow-listed `ListQuery` (`normalizeListQuery`, `filterAndSort`, `paginate`) server-side; mirror current service tests as contract tests. |
| Exit criteria | Every current `features/*/api.ts` read has an endpoint; pagination/filter/sort reject unknown fields; response shapes match `PaginatedResponse<T>`. |
| Rollback | Local app continues to serve all reads/writes. |

### S5 - Concurrency and idempotency

| Item | Detail |
| --- | --- |
| Goal | Make writes safe under retries and concurrent users. |
| Actions | `version` + `ETag`; `If-Match` on PATCH/DELETE; `Idempotency-Key` table + request hash; 409 with current entity; retry policy. |
| Exit criteria | Two-writer test: one wins, loser gets 409, data intact; duplicate POST replays the original response; same key + different body returns 409. |
| Rollback | Local app unaffected; server feature flag off. |

### S6 - Audit and outbox

| Item | Detail |
| --- | --- |
| Goal | Produce an append-only audit trail and reliable side effects. |
| Actions | `audit_events` written in the same transaction; `before_hash`/`after_hash`/`changed_fields`; outbox for notifications/webhooks; durable retention/purge jobs for trash (30 days), notifications (90 days), exports/backups (90 days), and webhook deliveries (30 days); each purge audited. |
| Exit criteria | One audit event per write; events immutable; no secrets in payloads; outbox delivers at least once with dedupe; retention/purge eligibility, scheduling, retry, failure-recovery, and workspace-isolation tests pass. |
| Rollback | Local app unaffected. |

### S7 - Collaboration

| Item | Detail |
| --- | --- |
| Goal | Shares, links, invitations, comments, reviews with effective permission. |
| Actions | Effective permission = workspace role ∩ share role; materialize owner shares at creation; read-only `listShares`; explicit review transition permissions. |
| Exit criteria | Deny tests for every role/artifact combination; last-owner protection; comment/review lifecycle matches current tests. |
| Rollback | Local app unaffected. |

### S8 - Data jobs

| Item | Detail |
| --- | --- |
| Goal | Durable import/export/backup/restore. |
| Actions | Job resources with status/progress/cursor/cancel; server-side import revalidation; validate-first atomic restore; signed backup envelope; expired export/backup artifacts purged by the retention job. |
| Exit criteria | Failed restore leaves workspace unchanged; import ignores client status; cancellation persists across reloads; restore emits `data.restore` audit event. |
| Rollback | Local data untouched until S12. |

### S9 - Integrations

| Item | Detail |
| --- | --- |
| Goal | Simulated integrations with secrets handled safely. |
| Actions | Connections, sync jobs, external records, API keys (hash/suffix only), webhooks + deliveries; secrets in a vault/KMS; simulation status as explicit provider capability/environment metadata; keep demo-only literals out of production DTOs (E-10). |
| Exit criteria | No secret in DB or logs (tested); delivery retries are idempotent; API keys never returned after creation; production DTOs contain no demo-only literal and simulated adapters still work. |
| Rollback | Local app unaffected. |

### S10 - ETL dry-run

| Item | Detail |
| --- | --- |
| Goal | Prove the v8 backup migrates losslessly into the server schema. |
| Actions | Import a real exported v8 backup into a staging database; populate `id_map`; reconcile per-collection counts and checksums; verify nested references and person snapshots. |
| Exit criteria | Zero ID loss; counts and checksums reconcile; no dangling FKs; report signed off. |
| Rollback | Discard the staging database. |

### S11 - Dual-run shadow

| Item | Detail |
| --- | --- |
| Goal | Compare server reads against local reads without writing to the server. |
| Actions | Client reads local (authoritative) and also queries the server in shadow; diff normalized payloads; log mismatches; run for a defined window across real usage. |
| Exit criteria | Diff report empty for all read paths across the window; performance within budget; no server write traffic. |
| Rollback | Disable shadow reads; local unaffected. |

### S12 - Cutover

| Item | Detail |
| --- | --- |
| Goal | Make the server authoritative behind a flag. |
| Actions | Enable server writes behind a feature flag; keep local mirroring on; monitor errors, 409s, and audit volume; provide configuration-based rollback requiring a controlled rebuild and redeployment. |
| Exit criteria | A single-client write rehearsal lasting approximately one second, with divergence recorded; rollback rehearsed and on-call runbook published. |
| Rollback | Flip the flag to local mode; restore from the last mirrored local snapshot if needed. |

### S13 - Decommission local mode

| Item | Detail |
| --- | --- |
| Goal | Remove the fallback after a stability window. |
| Actions | Freeze local writes; export a final archive; remove the flag and dead code; update docs. |
| Exit criteria | Stability window passed; archive stored; tests no longer depend on the local adapter for production paths. |
| Rollback | Re-enable the archived local mode from the frozen snapshot (documented, time-boxed). |

---

## 4. Gate summary

| Gate | Blocks | Pass condition |
| --- | --- | --- |
| G0 | S1 | Baseline green + backup checksum |
| G1 | S2 | CI green, coverage, audit gate |
| G2 | S3 | Schema up/down + RLS denial |
| G3 | S4 | Principal-derived tenancy + 404 isolation |
| G4 | S5 | CRUD + list contract parity |
| G5 | S6 | 409 + idempotent replay |
| G6 | S7 | One audit event/write, no secrets, retention/purge tests |
| G7 | S8 | Effective-permission deny matrix |
| G8 | S9 | Atomic restore + server-validated import + export retention |
| G9 | S10 | Secret-free integrations + no demo-only DTO literals |
| G10 | S11 | Lossless ETL reconciliation |
| G11 | S12 | Empty shadow diff |
| G12 | S13 | Stable cutover + rehearsed rollback |

---

## 5. Rollback matrix

| Failure point | Immediate action | Data impact | Recovery |
| --- | --- | --- | --- |
| Schema migration | Roll back migration | None (staging) | Fix migration, re-apply |
| RLS/tenancy bug | Disable server feature flag | None | Local mode continues |
| Contract mismatch | Revert endpoint change | None | Re-run shadow |
| Concurrency bug | Disable writes | No new server writes | Fix, replay from outbox |
| Restore corruption | Abort transaction | None (atomic) | Restore from backup |
| ETL ID loss | Discard staging | None | Fix mapping, re-run |
| Shadow diff non-empty | Stop cutover | None | Investigate diffs |
| Cutover divergence | Flip to local mode | Writes after cutover may need reconciliation | Replay from audit + local snapshot |
| Decommission mistake | Restore frozen local archive | Bounded to post-freeze window | Documented, time-boxed |

---

## 6. Data preservation guarantees

- Storage key `researchos.demo.db.v1` is not renamed before S13.
- Schema v8 and the v1 → … → v8 migration history are untouched.
- No reset/reseed; existing IDs are preserved as `legacy_id` and mapped in `id_map`.
- `analytics` is regenerated, not migrated.
- `user`, `workspace`, and `preferences` come from the identity/account store, not the workspace backup.
- A full v8 backup + checksum is captured at S0 and re-verified at S10 and S12.

---

## 7. Test and evidence plan per stage

| Stage | Automated evidence | Manual evidence |
| --- | --- | --- |
| S0 | Existing Vitest suite | Backup checksum recorded |
| S1 | CI run, coverage report, audit output | - |
| S2 | Migration up/down, RLS test | - |
| S3 | Auth/tenancy integration tests | - |
| S4 | Contract tests mirroring feature tests | Spot-check UI against server |
| S5 | Two-writer, duplicate-POST tests | - |
| S6 | Audit/outbox/retention tests | Audit sample review |
| S7 | Permission deny matrix | - |
| S8 | Restore atomicity, import revalidation, export retention | Restore rehearsal |
| S9 | Secret-scanning and DTO-shape tests | - |
| S10 | ETL reconciliation report | Sign-off |
| S11 | Shadow diff report | Dashboard review |
| S12 | Cutover smoke | Runbook rehearsal |
| S13 | Post-decommission suite | Final archive check |

---

## 8. Blockers and dependencies

| Blocker | Impact | Owner action |
| --- | --- | --- |
| Playwright/axe not installed | G3/G4 accessibility and E2E gates cannot run | Approve dependencies + browser install, or waive with dated plan |
| Major dependency advisories | Runtime security exposure if deployed | Runtime-first upgrade branch (see `DEPENDENCY_AND_SECURITY_REVIEW.md`) |
| Real identity provider not chosen | S3 production auth blocked | Select provider (Phase 9); dev principal allowed behind a non-public host |
| Object storage not chosen | File bytes cannot migrate | Phase 9; metadata-only remains explicit |
| No CI host configured | S1 gate manual | Add repository CI |

---

## 9. Timeline (target, not commitment)

| Stage | Target |
| --- | --- |
| S0-S1 | Week 1 |
| S2-S4 | Weeks 2-3 |
| S5-S7 | Weeks 4-5 |
| S8-S9 | Weeks 6-7 |
| S10-S11 | Week 8 |
| S12-S13 | Week 9 + stability window |

Dates depend on approval, CI availability, and whether Playwright/axe and the identity provider are approved.

---

## 10. Approval gate

Phase 7.2 stops here. Phase 8 may begin only after explicit approval of:

1. The service decomposition and work packages in `PHASE_8_BACKEND_IMPLEMENTATION_BLUEPRINT.md`.
2. The schema/tenancy/concurrency/audit designs.
3. The P2/P3 triage dispositions (no finding silently dropped), as reconciled in [`PHASE_7_REMAINING_FINDINGS_TRIAGE.md`](./PHASE_7_REMAINING_FINDINGS_TRIAGE.md).
4. The decision to keep authentication, object storage, and account migration in Phase 9 (A-02, A-04, F-04, F-07). Retention/purge (A-05) and demo-marker separation (E-10) are Phase 8 deliverables.
5. The E2E/axe dependency decision (approve or formally waive).

No backend code, database, or cutover may start before that approval.
