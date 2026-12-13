# Phase 8.1 WP-9 Observability and Operational Recovery

## A. Work package

WP-9 implemented and verified local metrics, trace correlation, alert
evaluation, the operations dashboard, and recovery runbooks.

## B. Findings verified

ResearchOS already assigned request IDs and produced structured logs. It lacked
operational counters, latency distribution, trace context, alert thresholds,
and an operator dashboard. Integration tests now demonstrate recovery-visible
signals for a real pool timeout, failed audit insert, HTTP conflict, idempotency
replay and workspace sync pull.

## C. Changes

Added the operations endpoints, a bounded process-local metrics collector,
trace context, a Prometheus alert-rule example, backend tests, a desktop
Chrome test using a 390 px viewport, and the four runbooks. Updated HTTP
middleware, database error observation, readiness, worker and sync signals,
and operator documentation. No schema changes or dependency upgrades.

## D. Implementation

- Opt-in owner-only `/api/v1/operations/dashboard`, `/status` and `/metrics`
  expose a responsive HTML view, JSON snapshot and Prometheus text.
- Metrics cover request counts, status totals, latency histogram, recent
  4xx/5xx ratios, pool use and timeout, database transaction failures,
  idempotency replays, conflicts, outbox backlog and delivery failure,
  failed job attempts and outstanding failures, retention failures,
  rejected audit inserts, ETL discrepancies and observed sync lag.
- Valid W3C version 00 trace context keeps the upstream trace ID and assigns
  a local span ID. Structured logs correlate request IDs and traces. The
  workflow discards incoming baggage and trace state, and exports no spans.
- The dashboard evaluates eight alert conditions. Automated tests exercise
  triggering and expiry. The supplied Prometheus recipe adds a duration
  before notifying downstream and a separate outbox growth condition.

## E. Data safety and recovery evidence

All write and restore verification used synthetic data in disposable
PostgreSQL databases. A custom-format archive of `researchos_wp9_test`
was restored into a new database using `pg_restore --exit-on-error
--single-transaction`. The restored Alembic revision was `e6f2c8a4d901`.
Source and restore matched on 156 projects, 248 audit events, 21 outbox
messages, 31 workspaces and zero ID mappings. Four representative tables
retained forced RLS, and the audit append-only trigger was present.
This drill verified logical restore, not WAL or point-in-time recovery.
The archived test backup and disposable restore target were preserved.

## F. Security

Operations routes are disabled by default and require an authenticated owner
when enabled. Database job metrics use the selected workspace's explicit
filter and transaction-local RLS context. HTTP counters are process-wide.
Scrapes include no workspace IDs, user IDs, route parameters, headers, tokens
or query strings. The ETL view publishes only counts and report age after
signature verification. The dashboard has a strict content security policy
and no client-side script.

## G. Testing

| Command or check | Result |
| --- | --- |
| `python -m pytest -q tests/test_operations.py tests/test_operations_integration.py` | 6 passed, including live PostgreSQL and local alert evaluation. |
| `python -m pytest -q` | 638 passed, 3 skipped. Skips require the opt-in WP-3 migration and WP-7 runtime-role URLs. |
| `npx playwright test` | 3 passed, including the live operations dashboard at 390 px and both existing browser regressions. |
| `python -m ruff check .` | Passed after fixing line-length and import formatting findings. |
| `python -m mypy app` | Passed, 94 files. |
| `python -m alembic check` | Passed. No schema drift. |
| `npm run typecheck` and focused ESLint | Passed after replacing test-only DOM globals with Playwright assertions. |
| Alert rule YAML parse | Two rule definitions parsed. Local alert behavior covered by automated tests. |
| PostgreSQL logical dump, inventory, single-transaction restore and comparison | Passed on two disposable databases. |
| `git -c core.whitespace=cr-at-eol diff --check` | Passed. |

Hosted CI, Alertmanager delivery, Prometheus rule loading, trace export,
PITR and production cutover were not run.

## H. Regression

The existing Chrome write/CORS/reload test and two-workspace browser sync
test passed alongside the new dashboard test. The backend suite also ran
the existing transaction, retention, authentication and ETL regressions.

## I. Runbooks

- [Backend incident runbook](BACKEND_INCIDENT_RUNBOOK.md)
- [Database recovery runbook](DATABASE_RECOVERY_RUNBOOK.md)
- [Cutover rollback runbook](CUTOVER_ROLLBACK_RUNBOOK.md)
- [ETL reconciliation runbook](ETL_RECONCILIATION_RUNBOOK.md)

Operator configuration and threshold definitions are documented in
[the backend README](backend/README.md).

## J. Remaining limitations

Metrics and alert windows reset on restart and are scoped to one API process.
Sync lag is sampled on pulls, and the ETL signal represents the most recent
signed report selected by the operator. The initial thresholds have local
regression evidence and still need calibration against representative traffic.
An external metrics collector and notification receiver must be configured
before alerts can be delivered outside the dashboard or scrape response.

## K. Acceptance

Passed for the documented local observability interface, correlation,
alert evaluation, responsive dashboard, and runbooks. A disposable logical
restore drill passed. Production monitoring and WAL recovery remain unverified.

## L. Next approval

WP-10, CI, E2E, Accessibility and Quality Gates. Begin only after approval.
