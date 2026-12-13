# Phase 8.1 browser verification

## Recorded checks

- WP-10 hosted Chromium passed 11 scenarios with PostgreSQL, including real CORS write-through, reload, recovery, scoped browser sessions, backup and merge restore, CSV import, research logging, comments and operations.
- WP-10 exercised 16 axe scans on covered pages and forms and responsive widths of 390, 768 and 1280 px. The final scans reported no serious or critical findings.
- WP-11 reran two local Chrome tests covering stale-write and connection recovery, and two isolated browser sessions across reloads.
- WP-12 exercised compiled bundles at a single loopback origin with a fresh Chrome context. The final compiled-artifact run exercised local creation, server commit and rollback to local mode. The original and new local projects remained visible across reloads, and Chrome made zero post-rollback API requests. The server row remained on the backend and was absent from the legacy local view. The original build blanked at startup until the circular chunk dependency was removed.

The browser evidence is limited to supported routes and tested flows. In-app workspace switching, cross-device sync, mobile hardware and manual assistive-technology testing remain outside this evidence.

[WP-10 hosted run](https://github.com/Rudra-iaf-rt/ResearchOS/actions/runs/49115955211) Â· [WP-10 report](PHASE_8_1_WP10_REPORT.md) Â· [WP-11 report](PHASE_8_1_PERFORMANCE_REPORT.md)
