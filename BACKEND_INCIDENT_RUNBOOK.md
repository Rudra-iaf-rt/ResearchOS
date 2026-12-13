# Backend incident runbook

For a blank page after a frontend release, reproduce against the compiled
artifact and capture the browser's first JavaScript error. Verify both the
current and rollback bundles on an isolated origin before selecting an artifact.
See [cutover rollback](CUTOVER_ROLLBACK_RUNBOOK.md).

## Observe and contain

1. Record the incident start time in UTC, deployed revision, affected workspace
   and first observed error. Record the request ID and trace ID from a
   representative failure. Keep request bodies, tokens, database URLs, and user
   research out of the incident record.
2. Compare `GET /api/v1/health` and `GET /api/v1/readiness`. A healthy process
   with failed readiness points to a dependency or pool problem. Use the
   owner-only `/api/v1/operations/dashboard` and `/operations/status` under the
   configured API prefix. Record unavailable signals explicitly.
3. If failed writes, unexplained reconciliation differences, or audit failures
   put data integrity at risk, pause new writes through the existing approved
   maintenance procedure. Preserve the affected browser journals, checkpoints,
   database state, and logs. Record the last known successful operation.
4. Filter structured logs by `requestId` or `traceId`. The request completion
   entry includes the route template, HTTP status and duration. Follow the
   associated incident category below.

## Diagnose and recover

| Signal | First checks | Recovery evidence |
| --- | --- | --- |
| High 5xx ratio | Check readiness, latest deployment and database statement failures. Confirm the exact route and whether it performs writes. | Readiness stays healthy and the recent 5xx ratio returns below 5% during normal traffic. |
| Elevated conflicts | Look for stale ETags, overlapping edits and recent sync lag. Preserve unsaved input and inspect the current server record. | The conflict UI can reload and resolve a known stale record without overwriting concurrent edits. |
| Pool exhaustion | Compare checked-out connections to capacity, then inspect long queries and blocking transactions using approved read-only PostgreSQL access. Review checkout and transaction lifetimes. | Checkout succeeds, readiness recovers, and new pool timeouts cease. |
| Growing or overdue outbox | Separate pending, due and dead items. Review worker startup, registered handler, next retry and receipt for the original dedupe key. | Backlog declines and a verified consumer handles an authorized replay once. |
| Failed background jobs or retention | Identify the failing workspace, job type or retention category from structured logs. Check database constraints and the configured worker owner. | A subsequent authorized run succeeds and any purge audit count agrees with actual deletions. |
| Audit write failure | Pause writes in scope. Check the SQLSTATE, role grants, transaction rollback and current schema revision. | A disposable mutation writes its audit event in the same transaction before normal writes resume. |
| ETL discrepancy | Validate the selected report signature and timestamp. Follow the ETL runbook. | Approved reconciliation passes with every source record accounted for. |

A write that returns 504 may still commit. Recover through the original
idempotency identity and batch receipt before retrying. For a cutover issue
use [Cutover rollback](CUTOVER_ROLLBACK_RUNBOOK.md). For database damage or
missing data use [Database recovery](DATABASE_RECOVERY_RUNBOOK.md).

## Close

Record the tested recovery evidence, residual gaps, follow-up owner, and time
writes resumed. Confirm that elevated signals clear after their observation
window, and preserve the evidence under the incident's access controls.
