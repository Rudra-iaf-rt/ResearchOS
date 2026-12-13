# Phase 8.1 WP-10 CI, E2E, Accessibility and Quality Gates

## A. Work package

WP-10 expanded the CI workflow and exercised the application through the
browser, PostgreSQL, dependency audits and static quality checks.

## B. Findings verified

The previous hosted workflow failed in the backend dependency installation.
The hash lock omitted pip and setuptools, which isolated Python environments
can need transitively. Browser verification found unnamed progress bars,
insufficient avatar and dashboard badge contrast, mismatches between visible
and accessible labels, and a nested interactive hypothesis card. The stale
edit test also found that rematching by title at submit time could lose the
synced mapping or replace its original record version.

## C. Changes

Updated `.github/workflows/ci.yml`, the development lockfile, Playwright
configuration, browser tests, and the affected frontend components and
transport. Added the pinned axe Playwright package. Fixed Ruff formatting
and strict Mypy issues in the existing backend tests. No migration revision
or production deployment changed.

## D. Quality gates

GitHub Actions runs frontend lint, type checking, unit tests and build,
the existing npm advisory gate, backend Ruff and Mypy across application
and tests, Python coverage and dependency audit, a PostgreSQL migration
round trip and drift check, runtime-role tests, and Chromium with axe.
The isolated backend unit suite measured about 57% line-and-branch
coverage on the prepared baseline. The 55% gate gives two points of
headroom and prevents a material drop while the PostgreSQL suite remains a
separate required gate.

## E. Data safety

Browser server-mode writes and migration tests ran against disposable
PostgreSQL databases. Local browser flows used fresh browser contexts and
synthetic fixtures. The two-workspace test exercised independent workspace
configurations and isolated browser state. It did not exercise in-app workspace
switching. No production data was migrated. The hosted workflow ran on a
dedicated branch. Local main and the user's staging area were preserved.

## F. Security and dependencies

The npm audit gate matched the existing 12-entry baseline, which includes
three critical, three high, four moderate and two low package findings.
The critical baseline entries involve test or toolchain packages.
Production-bundled routing and validation dependencies still have known
findings. The app's current client-side render avoids the SSR-only path
in the router advisory, while client navigation and untrusted-input
validation remain relevant. The gate does not waive newly reported findings.
The locked Python runtime audit reported no known vulnerabilities. No broad
dependency upgrade was applied.

## G. Test results

| Evidence | Result |
| --- | --- |
| [GitHub Actions run 49115955211](https://github.com/Rudra-iaf-rt/ResearchOS/actions/runs/49115955211) | **All five jobs passed** for commit `7e214885671a6e6c6e0939bc80c77985479418e5` on `codex/wp10-quality-gates`. |
| Hosted Chromium E2E | Passed all 11 tests, including browser writes, the 409 and connection recovery, backup download and verified merge restore, CSV import, local research logging, notebook comment, workspace isolation and the operations dashboard. |
| Local Chrome | Ten cases passed in the full run. The 390 px case initially measured the dialog during its transition. The revised assertion passed on a focused run and in final CI. |
| Disposable PostgreSQL round trip and runtime-role checks | Passed in hosted CI. The earlier local replay reproduced an audit test helper error that the final job resolved. |
| Local npm and Python dependency audits | npm matched the prior baseline. The locked Python runtime audit reported no known vulnerabilities. |
| Local static checks | Frontend lint and types, backend Ruff format and lint, and Mypy across app and tests passed. |

## H. Regression

The project's conflict path keeps the mapping and version that correspond
to the synced mirror. The browser exercises a real 409, checks the unsaved
form draft, compares the server record, reloads, and reapplies the edit.
A simulated connection failure exercises recovery of the pending change.
Existing browser checks cover a server write, CORS, reload, workspace
isolation, and the operations dashboard.

## I. Documentation and evidence

The browser test job is configured to upload failure artifacts. The final
successful run had no failure artifacts. The dedicated local JSON run recorded
16 axe scans across the three viewport widths and ten primary pages. Responsive cases exercise 390, 768 and 1280 px,
navigation, the project form, experiment table containment and graph
controls. Axe evaluates the covered pages and project forms using WCAG
2.0 and 2.1 A and AA tags. The final scans had no serious or critical findings.
Axe returned no violations under the selected tags.

## J. Remaining limitations

Chrome and Chromium viewport coverage provides desktop-browser evidence.
Physical device and assistive-technology verification remain open.
Some feature screens and collaboration dialogs are covered at the render
or interaction level, while every mutation and role combination has
not been tested in a browser. Existing dependency advisories remain open.

## K. Acceptance

Passed for the hosted workflow and the browser, axe and responsive scope above.

## L. Next approval

WP-11, Performance, Load, Soak and Failure Testing. Begin only after approval.
