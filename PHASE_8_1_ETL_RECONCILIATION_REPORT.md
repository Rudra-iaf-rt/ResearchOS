# Phase 8.1 ETL reconciliation

| Dataset | Source | Loaded | Quarantined | Checks |
| --- | ---: | ---: | ---: | ---: |
| Synthetic Alpha | 348 | 306 | 42 | 12/12 |
| Synthetic Beta | 349 | 306 | 43 | 12/12 |

The source totals reconcile. Shared legacy project identifiers map to distinct target IDs. Task relationships and tombstone provenance stayed within each workspace. Repeat dry-runs, committed checkpoint refusal, workspace cleanup and rollback after injected reconciliation failure were verified in WP-8.

Of the 42 historical quarantines, 36 graph edges were classified valid and recoverable after endpoint review. Six citations remain unsupported because the fixture lacks the target paper records required by the relational model. Beta adds one invalid graph reference. A separate ambiguous member-alias fixture was refused. The original records were retained, and the proposed repairs were not applied.

The source fixture and synthetic variants establish behavior for the represented shapes. Production data, files and volume remain outside this result. [WP-8 report](PHASE_8_1_WP8_REPORT.md) · [Signed run evidence](PHASE_8_1_WP8_EVIDENCE.json) · [Reconciliation runbook](ETL_RECONCILIATION_RUNBOOK.md)
