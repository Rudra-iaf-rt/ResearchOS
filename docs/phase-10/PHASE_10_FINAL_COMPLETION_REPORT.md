# Phase 10 Ask ResearchOS implementation report

**A locally usable evidence workflow is implemented. Final Phase 10 acceptance remains open.** Researchers can create workspace or document-scoped conversations, find exact source excerpts, inspect stable citations and save an answer without copying it into verified research knowledge. The local provider is intentionally extractive. Phase 11 readiness is pending.

## Architecture and data

The FastAPI assistant reuses Phase 9 lexical retrieval, the optional local hash rank, and the stored passages, processing runs and file binaries. It publishes only server-verified exact quotations. Source text is input data. Conversation history contributes a bounded prior question for simple follow-ups. Previous answers do not become evidence.

Additive Alembic revision `e28f0b16d453` follows `d7b0a248fe13`. It adds four tenant tables for conversations, messages, citations and saves. Forced RLS, composite workspace foreign keys for assistant parents, and authenticated owner checks apply. Deleted sources disappear from evidence reads and replies. A soft-deleted conversation makes its answers and saves inaccessible. Production data and deployment were outside the rehearsal.

## API and browser

The workspace API root is `/api/v1/workspaces/{workspace_id}/assistant`.

| Resource | Operations |
| --- | --- |
| `/documents` | List or find processed documents eligible for scope selection. |
| `/conversations` and `/conversations/{id}` | Create, list, read, rename, archive and soft-delete. |
| `/conversations/{id}/messages` and `/messages/{messageId}` | Ask with an operation-scoped idempotency key, list messages, or read one message. |
| `/conversations/{id}/messages/stream` | Accepted and validated completion events, with an error event for domain failures. |
| `/answers/{id}/evidence` and `/citations/{id}` | Revalidate and read stored source evidence. |
| `/saved-answers`, `/saved-answers/{id}` and `/saved-answers/{id}/export` | Save, list, read, update, soft-delete or export an answer and its visible citations. |

`/app/assistant` uses the configured workspace origin, existing app navigation and a workspace-keyed query cache. It includes document selection, conversations, question submission, citations and saved answers. The original-PDF link uses a checksum-verified download and a browser page fragment. The PDF viewer behavior remains unverified.

## Verification

- Full backend regression passed **702 tests** with the restricted runtime and disposable migration databases. After the later adapter, export and matching updates, the targeted PostgreSQL, assistant and Phase 9 document suite passed 90 tests.
- Frontend regression passed **380 tests** with two opt-in cases skipped. Frontend lint and production build passed.
- Chrome passed the selected-document question, cited excerpt, evidence panel, saved answer, and notes edit over the loopback API.
- The additive migration upgraded, downgraded to the Phase 9 head and reapplied on an empty disposable database. Alembic reported no schema drift.

Initial targeted checks found the new migration used the wrong policy name for the repository convention and export serialized equivalent UTC timestamps differently from the read API. Both were corrected. Initial source-visibility and idempotency tests use created synthetic documents. No load or soak certification was performed. Local test durations establish only the observed test-run time.

## Setup and privacy

Apply migrations first with the migration owner and grant access to the restricted API role. Run the backend and browser with the existing development server-authoritative settings in an isolated workspace. Set `RESEARCHOS_ASSISTANT_PROVIDER=local` for deterministic exact excerpts. Default configuration is disabled.

The optional `http` provider uses an OpenAI-compatible chat completion endpoint for selection. Set backend model, base URL and credentials, and explicitly authorize evidence disclosure with `RESEARCHOS_ASSISTANT_EXTERNAL_EVIDENCE_ALLOWED=true` only for an approved destination. It sends the question and bounded source excerpts. It does not send original file bytes or provider credentials to the browser. Live provider calls were not used in verification.

## Remaining acceptance

Server-side cancellation of in-flight provider calls, incremental verified output, contradiction analysis, richer follow-ups, research topic linkage and complete saved-answer deletion controls remain open. Deployment qualification also requires a representative research evaluation corpus, cross-user authorization and retention drills, load measurements, live provider and outage checks, and responsive and accessibility evidence. The Phase 9 qualification gaps remain relevant.

## Work package reports

- [WP-10.1](reports/WP-10.1-COMPLETION-REPORT.md)
- [WP-10.2](reports/WP-10.2-COMPLETION-REPORT.md)
- [WP-10.3](reports/WP-10.3-COMPLETION-REPORT.md)
- [WP-10.4](reports/WP-10.4-COMPLETION-REPORT.md)
- [WP-10.5](reports/WP-10.5-COMPLETION-REPORT.md)
- [WP-10.6](reports/WP-10.6-COMPLETION-REPORT.md)
- [WP-10.7](reports/WP-10.7-COMPLETION-REPORT.md)
- [WP-10.8](reports/WP-10.8-COMPLETION-REPORT.md)
- [WP-10.9](reports/WP-10.9-COMPLETION-REPORT.md)
- [WP-10.10](reports/WP-10.10-COMPLETION-REPORT.md)
