# Phase 8.1 test evidence

| Check | Result and scope |
| --- | --- |
| WP-10 hosted CI | Five jobs and 11 Chromium cases passed for commit `7e214885671a6e6c6e0939bc80c77985479418e5`. This run predates the final WP-11 and WP-12 changes. [Run](https://github.com/Rudra-iaf-rt/ResearchOS/actions/runs/49115955211) |
| WP-11 backend | `python -m pytest -q --tb=short` from backend with disposable integration, runtime-role and migration URLs. 643 passed. Ruff lint, format and Mypy passed. |
| WP-11 client and Chrome | 49 cutover unit tests and two Chrome tests passed. [Commands and details](PHASE_8_1_PERFORMANCE_REPORT.md) |
| WP-11 load and faults | 9,481 mixed requests, zero errors, p95 165.39 ms. API and PostgreSQL restart, retry, rollback, storage and workspace evidence are in the performance report. |
| WP-12 archive | `pg_dump -Fc`, `pg_restore --list`, then `pg_restore --exit-on-error --single-transaction` against a new disposable database. 49 tables matched row counts and ordered-row SHA-256 hashes at revision `e6f2c8a4d901`. Restricted-role readiness, batch write, replay, cross-workspace denial and snapshot passed after restore. |
| WP-12 compiled-artifact browser | Both flag variants built. The first Chrome bootstrap failed due to a circular bundle dependency. The final Chrome rerun passed the same-origin artifact swap, local persistence, server preservation and zero API calls in rollback mode. The smoke script required a valid synthetic project description. |

Production migration, production cutover, live deliveries, PITR, long-duration load and manual accessibility testing were not run. Historical skips are retained in the original work-package reports.
