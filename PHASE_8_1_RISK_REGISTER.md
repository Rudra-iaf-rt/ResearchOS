# Phase 8.1 risk register

| Risk | Disposition | Evidence or release gate |
| --- | --- | --- |
| Production identity and binary storage | Blocked for production | Verify real identity, authorization and durable object storage in Phase 9. |
| Separate legacy and scoped mirror stores | Blocked for write resumption without reconciliation | Follow the rollback runbook. Compare snapshots and receipts before resuming writes. |
| Live workspace switching and cross-device convergence | Deferred | Two browser configurations and scoped stores were exercised. Add and verify the dedicated flows before enabling them. |
| Historical graph and citation quarantine | Blocked for migration of those records | Review graph endpoint repairs and resolve absent paper references. Preserve the original records. |
| Production migration and restore readiness | Blocked for production | Run representative migration, actual-site backup and PITR drill, and verify recovery objectives. The local archive matched 49 tables. |
| Dependency advisories and simulated credentials | Blocked for production security sign-off | Review WP-10's 12-entry npm baseline and provision production secret storage. |
| Capacity and alert routing | Deferred for production | Rehearse deployment-specific load, monitoring delivery, escalation and recovery. |
| Release qualification | Blocked for production | Run hosted gates at the approved release revision. Exercise compiled artifacts in Chrome and manual accessibility where required. |
