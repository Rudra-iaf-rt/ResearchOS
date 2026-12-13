# Cutover rollback runbook

Rollback is **configuration-based and requires a controlled rebuild and
redeployment**. This runbook governs the current cutover behavior.

1. Suspend new cutover writes in the affected workspace through the approved
   maintenance procedure. Capture the deployed frontend artifact and Vite
   settings, the active workspace, relevant request and trace IDs, API receipts,
   pending browser journals, and last saved sync checkpoint.
2. Preserve a verified copy of the local and server data before changing the
   deployment. Keep the workspace-scoped browser mirror and
   `researchos.demo.db.v1` intact. Confirm which writes committed by using their
   original idempotency identities. Record unresolved outcomes.
3. Set `VITE_SERVER_AUTHORITATIVE=false` in the previous frontend release's
   build environment. Verify the legacy alias `VITE_CUTOVER_WRITE` is disabled
   or overridden. Run the normal release build and redeploy the local-mode
   artifact after approval. Reload the application from the new artifact.
4. Open the compiled artifact in a browser and confirm that it boots before
   promoting it. Verify the app selects local mode, an approved synthetic interaction makes
   no server mutation, and the expected local data remains accessible. The
   preserved local adapter reads the demo store. Server-side changes may need
   explicit export and reconciliation before those records appear in local mode.
5. Keep server data, journals, and receipts available for comparison. Reconcile
   changes and obtain approval before resuming writes or re-enabling cutover.
   Escalate unresolved record differences using
   [ETL reconciliation](ETL_RECONCILIATION_RUNBOOK.md).

The Phase 8.1 cutover scope is partial. Verify the affected collection's
coverage before making claims about the restored state.
