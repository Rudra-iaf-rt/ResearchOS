# Phase 8.1 WP-8 ETL, Quarantine and Multi-Workspace Reconciliation

## A. Work package

WP-8 verified migration and reconciliation against the historical v8 demo
backup and two synthetic workspace variants. All activity used the disposable
PostgreSQL database `researchos_wp8_test`. No production data was migrated.

## B. Findings verified

The 42 historical quarantine entries comprise 36 graph edges and six
citations. The graph endpoints are recoverable from exact artifact IDs or
existing graph nodes. The citations reference external graph nodes whose
paper records are absent from the backup. The current relational citation
model requires paper records at both endpoints.

A requested staged commit previously could persist a workspace even when
reconciliation reported a failure. An injected failure now proves the
workspace and its changes roll back.

## C. Changes

Added `backend/app/etl/quarantine.py` and
`PHASE_8_1_WP8_EVIDENCE.json`. Updated the ETL CLI, loader, transform tests and
backend documentation. No files were removed and no new schema revision was
added.

## D. Implementation

The signed ETL report now includes one review entry per quarantine record.
Each entry preserves its source collection, ID, array index, reason and
severity. Graph and citation entries include their original endpoints and,
where applicable, a proposed graph repair. The original backup is preserved.

The optional `--staging-id` UUID scopes deterministic tenant record IDs and
serves as a transaction-level checkpoint. Reuse it for repeat dry-runs and
the staged commit. A completed checkpoint returns an explicit refusal to
write duplicates. An interrupted, uncommitted load restarts at the beginning.
The loader now preserves top-level soft-delete timestamps and mapped actors
and rejects ambiguously repeated member aliases before staging.

## E. Data safety

Each rehearsal performed a dry-run, confirmed rollback, then staged the
same records under the same checkpoint. Both staged workspaces coexisted,
and their matching legacy project IDs pointed to different target IDs.
Task references stayed in their own workspace. Each workspace preserved the
synthetic deleted task, its deletion timestamp and actor.

The test cleaned its disposable staging rows. A separate post-test query
found zero matching workspace rows, ID mappings or projects for the two
checkpoint IDs. Historical quarantines were retained and no repairs were applied.

## F. Security

The loader is operator-only. This verification used the disposable test
database and generated synthetic member emails under `example.invalid`.
The reconciliation package includes the per-run signed reports and the
historical quarantine review. Signatures were verified with the development
test key and serve as local test evidence.

## G. Testing

| Check | Result |
| --- | --- |
| `python backend/scripts/prepare_e2e_database.py` | Passed with the disposable DB as `RESEARCHOS_E2E_DATABASE_URL`. |
| `python -m pytest -q` from `backend` | **632 passed, 3 skipped.** The skips need the separate WP-3 migration and WP-7 runtime-role URLs. |
| `python -m ruff check .` | Passed. |
| `python -m mypy app` | Passed, 91 source files. |
| `python -m alembic check` | Passed. No schema drift. |
| `git -c core.whitespace=cr-at-eol diff --check` | Passed. |

The initial focused run had a missing CLI argument definition and a failure
fixture that tried to assign a read-only property. Both were corrected before
the final suite. Production migration, binary transfer, and load testing
were not run.

## H. Reconciliation and regression

| Workspace | Source records | Loaded | Quarantined | Reconciliation |
| --- | ---: | ---: | ---: | --- |
| Synthetic Alpha | 348 | 306 | 42 | 12 of 12 checks passed |
| Synthetic Beta | 349 | 306 | 43 | 12 of 12 checks passed |

The two 38-collection envelopes were derived from the existing demo fixture.
They use separate workspace IDs, synthetic member emails and project titles
while keeping shared legacy IDs. Beta adds one malformed graph endpoint;
a separate synthetic variant with an ambiguous member alias was refused.
Per-collection counts, checksums and both signatures are included in the
[JSON evidence](PHASE_8_1_WP8_EVIDENCE.json).

All source records were accounted for and there were no reconciliation
failures. The fixture's explicitly excluded collections contributed zero
source records to these two totals.

## I. Quarantine classifications

| Historical records | Classification | Disposition |
| --- | --- | --- |
| 36 graph edges | Valid and recoverable | Review 47 endpoint references to derived artifact nodes and two aliases to existing external graph nodes. Counts are endpoint occurrences. |
| 6 citations | Unsupported by the current target representation | Preserve the original external citations pending a reference-only paper representation or authoritative paper records. |

The historical set contained no confirmed duplicate records, ambiguous targets
or truly corrupt rows. The synthetic malformed endpoint was classified as
an invalid reference and left in quarantine.

## J. Remaining limitations

The variants exercise the existing fixture's relationships. They provide
no evidence of representative production volume or binary-file migration.
Checkpoints resume at the workspace transaction boundary. The graph repairs
are review proposals. Reference-only citations remain quarantined.

## K. Acceptance

Passed for synthetic multi-workspace reconciliation, deterministic tenant IDs
per checkpoint, duplicate staging prevention, soft-delete preservation,
source accounting, and per-record quarantine classification. No production
migration occurred.

## L. Next approval

WP-9, Observability and Operational Recovery. Begin only after approval.
