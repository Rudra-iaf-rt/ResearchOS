# ResearchOS - Dependency and Security Review

Phase 7.2 deliverable | December 4, 2026
Method: `npm audit --json`, `npm outdated --json`, lockfile and import review
Status: **review only. No dependency was upgraded, removed, or added in Phase 7.2.**

Related findings: A-02, A-03, A-07, E-10, G-07, G-10.

---

## 1. Executive summary

- `npm audit` reports **11 vulnerabilities**: 3 critical, 3 high, 4 moderate, 1 low.
- Most fixes are **semver-major** upgrades. They were not applied because the phase explicitly forbids uncontrolled major upgrades and the demo is not publicly deployed.
- Seven findings are in the **development/build/test toolchain** (Vite, Vitest, esbuild, tinypool, cross-spawn, `@vitest/mocker`, `vite-node`) and do not ship in the production bundle.
- Four findings touch **runtime or shared code** (`react-router`/`react-router-dom`, `zod`, `diff`).
- The highest-priority runtime items are `react-router`/`react-router-dom` and `zod`.
- Recommended action: controlled upgrade branch in Phase 8, CI audit gate, and transitive overrides where compatible.

---

## 2. Audit results

Command: `npm audit --json` on December 4, 2026.

| Package | Severity | Direct | Vulnerable range | Notes |
| --- | --- | --- | --- | --- |
| `cross-spawn` | critical | no | 7.0.0 - 7.0.6 | transitive command-injection class advisory; patch 7.0.7+ |
| `tinypool` | critical | no | <=2.1.1 | transitive via Vitest worker pool |
| `vitest` | critical | yes | <=4.1.10 | test runner; fix is major 4.1.11+/5.x |
| `react-router` | high | no | 6.0.0 - 7.18.2 | runtime routing; fix 7.18.3+ (major) |
| `vite` | high | yes | <=6.4.3 | dev server/build; fix 6.4.4+/7+ (major) |
| `zod` | high | yes | <4.6.6 | runtime validation; fix 4.6.6+ (major) |
| `@vitest/mocker` | moderate | no | <=4.1.11 | test mocking; fix 4.1.12+/5 |
| `esbuild` | moderate | no | <=0.24.2 | transitive via Vite; dev server |
| `react-router-dom` | moderate | yes | 6.0.0-alpha.0 - 7.17.0 | runtime routing; fix 7.17.1+ |
| `vite-node` | moderate | no | <=2.2.0-beta.2 | transitive via Vitest |
| `diff` | low | yes | 6.0.0 - 8.0.2 | version diff viewer; fix 8.0.3+/9 |

Totals: **1 low, 4 moderate, 3 high, 3 critical = 11**.

---

## 3. Current versions versus latest majors

Command: `npm outdated --json`. Only representative direct dependencies are shown.

| Package | Current | Wanted | Latest | Upgrade class |
| --- | --- | --- | --- | --- |
| `vite` | 5.4.21 | 5.4.21 | 8.4.1 | major (3 majors) |
| `vitest` | 2.1.9 | 2.1.9 | 5.1.2 | major (3 majors) |
| `react` / `react-dom` | 18.3.1 | 18.3.1 | 19.3.1 | major |
| `typescript` | 5.6.3 | 5.6.3 | 7.0.2 | major |
| `zod` | 3.25.76 | 3.25.76 | 4.6.7 | major |
| `tailwindcss` | 3.4.19 | 3.4.19 | 4.3.5 | major |
| `react-router-dom` | 6.30.6 | 6.30.6 | 7.18.7 | major |
| `diff` | 7.0.0 | 7.0.0 | 9.0.0 | major |
| `@tanstack/react-query` | 5.108.0 | 5.108.4 | 5.108.4 | patch |
| `eslint` | 9.39.5 | 9.39.5 | 10.16.0 | major |
| `@vitejs/plugin-react` | 4.7.0 | 4.7.0 | 6.3.1 | major |

The repository is intentionally on a stable, mutually compatible set. Jumping Vite 5 -> 8, Vitest 2 -> 5, React 18 -> 19, TypeScript 5 -> 7, Tailwind 3 -> 4, and Zod 3 -> 4 at once would be a large, risky change unrelated to Phase 8 data work.

---

## 4. Risk assessment

| Risk | Packages | Exposure | Priority |
| --- | --- | --- | --- |
| Runtime request routing | `react-router`, `react-router-dom` | shipped in the client bundle; the app uses client-side routing | **High** |
| Runtime input validation | `zod` | every service boundary | **High** |
| Dev server / build | `vite`, `esbuild` | developer machines and CI only; no production runtime | Medium |
| Test tooling | `vitest`, `vite-node`, `tinypool`, `@vitest/mocker` | CI and developer machines; runs project code | Medium |
| Command execution | `cross-spawn` | transitive; reachable only if a tool executes untrusted commands | Medium |
| Diff rendering | `diff` | low severity; local content only | Low |

Why the critical rating does not equal a critical product risk here:

- The app is a local demo with no public deployment, no server, and no real credentials.
- The critical advisories are in the test/build toolchain, not in the shipped bundle.
- Exploitation requires running the toolchain against hostile input or exposing the dev server.

This lowers urgency but does not remove the need to upgrade before any public or shared deployment.

---

## 5. Recommendations (no blind upgrades)

1. **Do not major-upgrade in Phase 7.2.** Keep the green baseline.
2. **Add a CI audit gate** (`npm audit --audit-level=high`) and review failures. This is a Phase 8 CI task (G-07).
3. **Use `npm ci` with the committed lockfile** in CI and release builds.
4. **Evaluate transitive overrides** for `cross-spawn >=7.0.7`, `tinypool`, and `esbuild` within the current Vite/Vitest majors. Test the full suite after any override.
5. **Upgrade runtime packages first** in a dedicated branch:
   - `react-router-dom` within 6.x to the patched 6.x if available, then plan 7.x with route tests.
   - `zod` 3 -> 4 with schema tests; the service layer already centralises `parseInput`.
6. **Then upgrade the toolchain** in a separate branch: Vite 5 -> latest 5.x/6.x compatible, then Vitest, esbuild, and plugins together.
7. **Defer React 19, TypeScript 7, and Tailwind 4** until the Phase 8 backend contract is stable; they are unrelated to data safety.
8. **Re-run `npm audit` after every upgrade** and record the delta in this document.
9. **Keep demo-only markers out of shared DTOs** (E-10) and never commit real secrets; the app has none today.
10. **Do not expose the Vite dev server or preview server publicly.**

---

## 6. Supply-chain and secret handling

- The lockfile is committed (`package-lock.json`), enabling reproducible installs.
- No `.env`, token, or credential file is required to run the demo.
- Integration API keys and webhooks are simulated; stored values are demo markers and a suffix only.
- Backup redaction removes `apiKey`, `apiSecret`, `clientSecret`, `secret`, `password`, `accessToken`, `refreshToken`, and similar fields.
- No telemetry, analytics SDK, or external network call exists in the application code.
- CI should pin action versions and use least-privilege tokens when it is added.

---

## 7. Security review checklist

| Control | Status |
| --- | --- |
| No real authentication in the demo | Accepted, documented; Phase 9 |
| Service-layer authorization | Implemented for core mutations (Phase 7.1) |
| Workspace isolation | Implemented for core records (Phase 7.1) |
| Runtime validation | Zod at service boundaries |
| Structured errors without secrets | Implemented |
| Backup secret redaction | Implemented |
| Restore validation and atomicity | Implemented |
| CSV formula-injection protection | Implemented (Phase 7.2) |
| Dependency audit gate | Missing; Phase 8 CI |
| E2E/axe automation | Missing; documented blocker |
| Public deployment | Explicitly out of scope and unsafe until Phase 9 |

---

## 8. Upgrade log

| Date | Action | Result |
| --- | --- | --- |
| December 4, 2026 | Ran `npm audit --json` and `npm outdated --json` | 11 vulnerabilities recorded; no upgrade performed |
| December 4, 2026 | Reviewed direct/transitive and runtime/dev split | Priorities assigned above |

Future entries must record the command, before/after versions, test result, and any advisory delta.
