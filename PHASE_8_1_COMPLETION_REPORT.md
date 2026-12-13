# Phase 8.1 completion and cutover readiness report

## A. Work package

WP-12 Final Reliability Review and Cutover Readiness Assessment. Assessed December 13, 2026 (IST). The recommendation is **continue controlled synthetic rehearsal and hold production cutover**. Phase 8.1 handover is ready for review, with the limitations and unresolved gates below.

## B. Work-package evidence

| Package | Verified scope |
| --- | --- |
| WP-0 | Baseline and risk review. [Report](PHASE_8_1_BASELINE_AND_RISK_REGISTER.md) |
| WP-1 | Atomic batch and workspace-scoped idempotency. [Report](PHASE_8_1_WP1_ATOMICITY_REPORT.md) |
| WP-2 | Transport deadlines, retry and bounded pagination. [Report](PHASE_8_1_WP2_RELIABILITY_REPORT.md) |
| WP-3 | Workspace-scoped mapping, migration and integrity. [Report](PHASE_8_1_WP3_REPORT.md) |
| WP-4 | Chrome-to-API writes, reload and credentialed CORS. [Report](PHASE_8_1_WP4_REPORT.md) |
| WP-5 | Scoped mirror, journal and cursor; concurrent-commit and two-browser checks supersede the initial WP-5 limitations on those paths. [Initial report](PHASE_8_1_WP5_REPORT.md) · [Current checks](PHASE_8_1_PERFORMANCE_REPORT.md) |
| WP-6 | Rate limit, request safeguards, pool settings, worker and operational checks. [Report](PHASE_8_1_WP6_REPORT.md) |
| WP-7 | Direct runtime-role RLS, secret handling and simulated credentials. [Report](PHASE_8_1_WP7_REPORT.md) |
| WP-8 | Multi-workspace synthetic ETL, classified quarantine and rollback on reconciliation failure. [Report](PHASE_8_1_ETL_RECONCILIATION_REPORT.md) |
| WP-9 | Metrics, traces, alerts, dashboard and recovery runbooks. [Report](PHASE_8_1_WP9_REPORT.md) |
| WP-10 | Hosted quality gates, Chromium, axe and three responsive widths. [Report](PHASE_8_1_WP10_REPORT.md) |
| WP-11 | Load, approved soak, restart and other fault recovery. [Report](PHASE_8_1_PERFORMANCE_REPORT.md) |

## C. Changes

Produced the six missing WP-12 handover reports and retained the performance report and three recovery runbooks. Corrected historical Phase 8 claims in the status, roadmap and cutover report. Updated the incident, database recovery, and cutover rollback runbooks. Updated Vite chunking to avoid a circular dependency that blanked compiled artifacts in Chrome. No files were removed.

## D. Implementation and rollback

The supported cutover remains partial. Vite resolves the primary cutover flag at build time and gives it precedence over the legacy alias. Configuration-based rollback requiring a controlled rebuild and redeployment remains the operating procedure. Chrome started on the local artifact, wrote a synthetic local record, switched to the server-enabled artifact on the same origin and committed a project, then returned to the rebuilt local artifact. The original local record stayed visible. A new local project survived reload, and Chrome issued zero API requests after rollback. Direct queries confirmed that the local-only write was absent on the server and the previously committed server row survived. The server-origin row was absent from the legacy local view. This confirms the need to reconcile before reopening writes.

## E. Data safety

The PostgreSQL logical archive restored into a new synthetic database. All 49 public-table counts and ordered-row SHA-256 checksums matched before the post-restore write drill. Both sides used Alembic revision `e6f2c8a4d901`. After restore the restricted runtime role passed readiness, a batch write and identical replay, workspace isolation, and snapshot cursor issuance. The archive included two workspaces, two projects, two audit rows and two idempotency rows. Outbox and ID-map rows were absent in this archive; separate WP-8 and WP-11 evidence covers their behavior. The rehearsal accessed synthetic data only. Production cutover, production migrations, and WAL/PITR were not run.

## F. Security

The rehearsal preserved restricted runtime-role enforcement and exercised cross-workspace denial on the restored database. WP-6 and WP-7 cover rate limiting, security middleware and current secret handling. The documented dependency advisories and production identity and secret-storage requirements remain open.

## G. Testing

- Passed `pg_dump -Fc`, `pg_restore --list`, and `pg_restore --exit-on-error --single-transaction` on disposable databases, followed by table and runtime-role checks.
- Passed both `node node_modules/vite/bin/vite.js build --outDir <scratch-directory>` builds after removing the charts/vendor split. They used `VITE_SERVER_AUTHORITATIVE=true` and `false` respectively, with the local build deliberately setting `VITE_CUTOVER_WRITE=true`.
- The first compiled-artifact Chrome check failed at bootstrap. After the bundle correction, the smoke script needed the required project description field. With a valid synthetic project form, the final Chrome rerun passed the complete same-origin artifact swap. The drill used Chrome via Playwright from a Node script and switched the static document root between the two temporary build directories.
- Passed `npm.cmd run lint` and `npm.cmd run typecheck`. Passed 93 cutover and selector tests with `npm.cmd test -- src/services/cutover src/services/transport/index.test.ts`. One opt-in historical transport rehearsal was skipped.
- The hosted WP-10 workflow passed on its tested commit. The hosted workflow was not rerun on final WP-12 workspace changes. [Full test evidence](PHASE_8_1_TEST_EVIDENCE.md)

## H. Regression and browser verification

Current backend regression evidence is 643 passing WP-11 checks with database opt-ins enabled. WP-10 hosted Chromium passed 11 cases, and WP-11 passed two local Chrome cases. WP-10 axe and 390 px, 768 px and 1280 px responsive results apply to the tested pages and forms. [Browser verification](PHASE_8_1_BROWSER_VERIFICATION.md)

## I. Handover

[Limitations](PHASE_8_1_LIMITATIONS.md) · [Risk register](PHASE_8_1_RISK_REGISTER.md) · [ETL reconciliation](PHASE_8_1_ETL_RECONCILIATION_REPORT.md) · [Performance](PHASE_8_1_PERFORMANCE_REPORT.md)

[Backend incidents](BACKEND_INCIDENT_RUNBOOK.md) · [Database recovery](DATABASE_RECOVERY_RUNBOOK.md) · [Cutover rollback](CUTOVER_ROLLBACK_RUNBOOK.md)

## J. Remaining limitations and blockers

Production launch is blocked by production identity, object storage, data migration approval, unresolved quarantines where in scope, and release-environment recovery and security qualification. Live integration delivery, billing, onboarding, and public deployment remain Phase 9. The local synthetic soak establishes neither production capacity nor a production recovery objective.

## K. Acceptance assessment

| Master criterion | Disposition |
| --- | --- |
| 1–7 Atomic/recoverable writes, lost responses, mirror recovery, deadlines, retries, conflict flow and pagination | Verified on supported paths by WP-1, WP-2, WP-10 and WP-11. |
| 8–11 Tenant-scoped idempotency and ID mapping, browser E2E and CORS | Verified on covered paths in WP-3, WP-4, WP-7 and WP-10. |
| 12 Workspace switching without leakage | Scoped context and isolated browser sessions verified. In-app switching deferred and unavailable as an end-to-end check. |
| 13 Supported synchronization | Verified for explicit pull and snapshot resync. Continuous and cross-device synchronization deferred. |
| 14–17 Rate limit, middleware, runtime role and secret handling | Verified for tested deployment settings. Production secret and identity handling remains deferred. |
| 18–20 Multi-workspace ETL, quarantine and observability | Verified with representative synthetic fixtures. Production migration approval remains blocked. |
| 21–23 Hosted CI, E2E, axe and responsive widths | Verified at the WP-10 tested commit. Final-revision hosted CI remains unverified. |
| 24–25 Load, soak and recovery | Verified for the local scenario and approved thresholds. Release-environment qualification deferred. |
| 26–28 Accurate docs, data preservation and Phase 9 boundary | Updated documentation, matched disposable restore evidence, and preserved the Phase 9 boundary. |

## L. Next approval

Approve WP-12 and the Phase 8.1 handover before beginning Phase 9. Production cutover requires its own approval and qualification.
