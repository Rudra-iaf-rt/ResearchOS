# ETL reconciliation runbook

1. Preserve the original backup envelope, checksums, report, and staging
   checkpoint. Record the source workspace, expected collection counts, and
   approved exclusions. Confirm the database URL belongs to isolated staging.
2. Run the default dry-run with an operator-assigned checkpoint UUID. Keep the
   report in a restricted directory and record its digest and signature status.

   ```bash
   python -m app.etl.cli --backup source.json --staging-id "$STAGING_ID" --report etl-report.json
   ```

   Run this command from `backend` with the authorized staging database and
   signing key in the environment.
3. Verify the report with `app.etl.report.verify_report` and the configured
   signing key before using its results. Check per collection that source count
   equals the accepted, quarantined and explicitly excluded counts, as
   applicable. Compare accepted counts to target counts, then review target
   checksums, ID mappings, nested references, tombstones and attribution.
4. Inspect each quarantine entry using its original collection, source ID,
   index and endpoints. Derived graph endpoint proposals need operator review.
   Preserve reference-only citations until the model can represent them.
   Record the evidence for each decision. Preserve ambiguous records for a
   human decision and keep the original backup.
5. Repeat the dry-run after approved corrections to a copied source envelope.
   Recompute that copy's manifests. Stage a commit only after authorization
   and a passing reconciliation. A failed reconciliation rolls back. A
   committed checkpoint refuses duplicate writes. An interrupted uncommitted
   load restarts from the workspace transaction boundary.
6. Point `RESEARCHOS_OPERATIONS_ETL_REPORT_PATH` at the reviewed signed report
   using a restricted read-only path for the API. The operations view exposes
   aggregate discrepancy count and report age. Replacing the report updates
   that view. Quarantine evidence remains in its separate restricted artifact.

See [WP-8 evidence](PHASE_8_1_WP8_EVIDENCE.json) for the two-workspace synthetic
reconciliation and historical classification.
