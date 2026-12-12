# npm Advisory Baseline (Phase 8 WP-1)

The repository has **12 known npm advisories** at the Phase 8 baseline:

| Severity | Count |
| --- | --- |
| Critical | 3 |
| High | 3 |
| Moderate | 4 |
| Low | 2 |

The approved blueprint/roadmap asks CI to gate dependencies at
`npm audit --audit-level=high`. That gate cannot pass at this baseline without
semver-major upgrades:

- Vite 5 → 8 (`esbuild`, `vite`, `vite-node`)
- Vitest 2 → 5 (`vitest`, `@vitest/mocker`, `tinypool`)
- Zod 3 → 4 (`zod`)
- React Router 6 → 7 (`react-router`, `react-router-dom`)
- `diff` 7 → 9

Those upgrades are out of scope for WP-1 and require an isolated, approved
dependency work item. Deleting the audit gate to make CI green would weaken the
control, so WP-1 uses a **baseline-aware gate** instead:

- `scripts/audit-gate.mjs` runs `npm audit --json`.
- `scripts/audit-baseline.json` records every advisory accepted today by
  package and advisory URL (GHSA).
- CI **fails** when a new vulnerable package appears, a new advisory appears for
  a known package, or a severity increases.
- Resolved advisories are reported but do not fail.

## Refresh procedure

Only refresh the baseline after a reviewed dependency decision:

1. Run `npm audit` and inspect every new advisory.
2. Classify runtime versus development-only exposure.
3. Fix or explicitly accept each advisory and record the rationale.
4. Regenerate the baseline and commit it with the dependency change.
5. Re-run `npm test`, `npm run lint`, and `npm run build`.

Local command:

```bash
node scripts/audit-gate.mjs
```

## Known advisories (all pre-existing)

| Package | Severity | Direct | Exposure |
| --- | --- | --- | --- |
| `cross-spawn` | critical | no | build/test toolchain |
| `tinypool` | critical | no | Vitest worker pool |
| `vitest` | critical | yes | test runner |
| `react-router` | high | no | runtime bundle |
| `vite` | high | yes | dev server/build |
| `zod` | high | yes | runtime validation |
| `@vitest/mocker` | moderate | no | test mocking |
| `esbuild` | moderate | no | dev server/build |
| `react-router-dom` | moderate | yes | runtime bundle |
| `vite-node` | moderate | no | Vitest |
| `diff` | low | yes | version diff viewer |
| `minimatch` | low | no | TypeScript ESLint tooling |

No advisory was introduced by WP-1; `minimatch` appeared after the Phase 7.2
dependency review due to an advisory-database update.
