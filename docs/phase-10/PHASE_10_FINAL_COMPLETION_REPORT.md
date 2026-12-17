# Phase 10 Ask ResearchOS final completion report

Date: 2026-12-17

**GENERATIVE PROVIDER IMPLEMENTED — LIVE QUALIFICATION PENDING.**

## Status

The Phase 10 Ask ResearchOS acceptance gaps (WP-10.A through WP-10.K) are
implemented and locally verified against the existing Phase 9 retrieval path.
The deterministic local extractive provider and the OpenAI-compatible
generative adapter are in place. No approved live provider endpoint or
credentials were present, so no external provider was called. Production
deployment, live model quality, live latency and full capacity certification
remain pending.

This report records actual results from the repository and the disposable test
environment. It does not replace production qualification.

## Delivered closure work

| Work package | Delivered | Actual evidence |
| --- | --- | --- |
| WP-10.A server cancellation | Lock-serialized operation registry keyed by conversation, request and owner; cancel endpoint; provider task cancellation; disconnect cleanup; terminal cancellation persistence; cancelled turns cannot become completed | Benchmark: HTTP 200 `cancelled`, cancel latency 36.096 ms, provider task cancelled, 2 persisted messages. Component test uses the accepted `requestId`; closure integration covers repeated/racing cancel and disconnect. |
| WP-10.B verified streaming | SSE `accepted`, `status`, `delta` (`unverified: true`), `completed`, `cancelled` and `error`; provisional draft UI; citation/claim validation before completion; exact terminal-event replay; same-key retry without duplicate messages | Benchmark interruption persisted 0 messages; same-key retry completed with 2 messages and identical replay. Component tests cover draft, cancel, error/retry and idempotency-key reuse. |
| WP-10.C contradiction-aware evidence | Deterministic conflict analysis across documents; direct contradiction versus methodology, population, measurement, condition and definition differences; both sides preserve document, page, section, excerpt and reference; explicit no-resolution wording; insufficient evidence is explicit | Evaluation: 4/4 conflict checks, 6/6 sides, 2/2 insufficient. Browser E2E shows 7 MHz and 41 MHz sides, both inspect buttons and the no-resolution note. |
| WP-10.D follow-ups | Fresh retrieval and permission revalidation for explain-point, another-source, compare-citations, original-passage, author-limitation and another-document questions; previous assistant text is not authoritative evidence; ambiguous requests request clarification | Evaluation: 1/1 follow-up case. Unit/integration tests cover intent routing, clarification and evidence isolation. |
| WP-10.E/F saved answers | Additive project linkage without a duplicate topic model; edit, archive/unarchive, topic set/change/unlink, soft delete, restore, retention-gated permanent delete and JSON export; deleted conversation/source handling; no accessible orphan citations | Browser E2E covers save, topic selection, title/notes update, archive, soft delete, 409 retention gate, restore and JSON download. Component tests cover the same lifecycle plus export. Backend creates a `TrashItem` with `saved_answer` retention. |
| WP-10.G evaluation corpus | Repeatable synthetic corpus with conflicts, qualifier differences, insufficient evidence, follow-ups, prompt injection and cross-workspace isolation | `PHASE_10_EVAL_REPORT.md`: 10/10 turns, 13/13 citations, 12/12 required documents, 4/4 conflict checks, 6/6 sides, 2/2 insufficient, 1/1 follow-up, 1/1 injection, 2/2 isolation, 0 leaks, 0 unsupported claims. |
| WP-10.H isolation and retention | Cross-user, cross-workspace, ownership, RLS, runtime-role and retention checks on disposable databases; deleted sources/conversations are not exposed as evidence | The final assistant regression includes these closure tests. The restricted runtime-role test passed. Migration and retention behavior were rechecked on disposable PostgreSQL. |
| WP-10.I provider qualification | Deterministic loopback OpenAI-compatible qualification (13 checks), explicit live gate, endpoint policy, disclosure gate and secret redaction | Qualification script summary `qualified`; pytest **4 passed, 1 skipped in 8.95 s**. Live probe returned `pending_approval`, `externalCallsMade: false`, exit 2. |
| WP-10.J performance and accessibility | Loopback benchmark, frontend component tests, real-browser assistant flows, axe scan and responsive checks | Benchmark 9/9 checks passed; 3 Playwright tests passed; axe found no serious/critical WCAG 2.0/2.1 A/AA violations at 390, 768 and 1280 px. See `PHASE_10_PERFORMANCE_ACCESSIBILITY_REPORT.md`. |
| WP-10.K generative provider | Common provider protocol with structured output, local deterministic fallback and OpenAI-compatible `/chat/completions` adapter; SSE streaming, timeouts, bounded responses, typed failures, retries and cancellation; backend-only secret; disclosure gate; frontend provider/stream/cancel/retry/fallback indicators | Deterministic provider qualification and closure tests pass. The adapter never followed redirects, disabled `trust_env`, and rejected non-loopback HTTP without disclosure. No live provider was configured. |

## Backend architecture and API

The workspace assistant API remains under
`/api/v1/workspaces/{workspace_id}/assistant` and reuses Phase 9 retrieval,
stored passages, processing runs and file binaries. No retrieval replacement or
new topic system was introduced.

| Resource | Operations |
| --- | --- |
| `/provider` | Safe provider status: provider identity, mode, model, streaming, cancellation, disclosure, fallback and error state |
| `/documents` | Find processed documents eligible for conversation scope |
| `/conversations` and `/conversations/{id}` | Create, list, read, rename, archive and soft-delete |
| `/conversations/{id}/messages` | Ask with an operation-scoped idempotency key and list messages |
| `/conversations/{id}/messages/stream` | Incremental accepted/status/delta events and one terminal completed, cancelled or error event |
| `/conversations/{id}/messages/{requestId}/cancel` | Server-side cancellation; 200 when terminal, 202 while still running, with persisted fallback lookup |
| `/answers/{id}/evidence` and `/citations/{id}` | Revalidate and read stored source evidence |
| `/saved-answers` and `/saved-answers/{id}` | Save, list, read, update, archive, soft-delete and restore |
| `/saved-answers/{id}?permanent=true` | Retention-gated permanent delete |
| `/saved-answers/{id}/export` | JSON attachment export |

Streaming output is provisional and marked unverified until citation and claim
validation completes. The terminal event and raw stream events are stored so an
idempotent replay returns the same terminal result. Provider or validation
failures release the idempotency row so the same key can recover safely.

## Data and migrations

Additive revision `f4a1c9e2b7d3` follows `e28f0b16d453`:

- `research_messages.response_mode`, `request_id` (indexed) and `details`.
- `saved_research_answers.project_id` with a foreign key to existing projects
  and `ON DELETE SET NULL`, plus an index.
- `saved_research_answers.archived`.

No new research-topic model was created. Existing `Project` remains the topic
association. The revision is additive and preserves the Phase 9 schema and RLS
and owner-scoping rules.

A fresh disposable PostgreSQL database was upgraded to head, downgraded to
`e28f0b16d453`, and upgraded to head again. Alembic exited 0 at every step. The
shared database was not reset. Backend retention tests and the saved-answer
browser flow confirm that a soft-deleted conversation or source does not expose
accessible orphan evidence or citations.

Saved answers use a server `TrashItem` with a 30-day expiry. The existing local
demo Trash page is not server-backed and does not enumerate assistant saves;
restore and retention-gated permanent delete are exposed in the Ask ResearchOS
saved-answer panel and enforced by the server.

## Provider, privacy and disclosure

Provider modes are `disabled`, `local` and `http`. The local extractive provider
is the deterministic fallback and test provider. The HTTP provider targets an
OpenAI-compatible chat-completions endpoint and supports structured output,
streaming deltas, retries, timeouts, bounded response bytes and cancellation.

Relevant environment settings use the `RESEARCHOS_` prefix:

| Setting | Purpose |
| --- | --- |
| `RESEARCHOS_ASSISTANT_PROVIDER` | `disabled`, `local` or `http` |
| `RESEARCHOS_ASSISTANT_BASE_URL` | HTTPS, or explicit loopback HTTP; no credentials, query or fragment |
| `RESEARCHOS_ASSISTANT_MODEL` | Provider model identifier |
| `RESEARCHOS_ASSISTANT_API_KEY` | Backend-only secret; never serialized to the browser or reports |
| `RESEARCHOS_ASSISTANT_EXTERNAL_EVIDENCE_ALLOWED` | Explicit disclosure gate |
| `RESEARCHOS_ASSISTANT_TIMEOUT_SECONDS` | Per-request timeout |
| `RESEARCHOS_ASSISTANT_MAX_OUTPUT_TOKENS` | Output token cap |
| `RESEARCHOS_ASSISTANT_RETRIES` | Retry count for retryable pre-delta failures |
| `RESEARCHOS_ASSISTANT_RETRY_BACKOFF_SECONDS` | Exponential backoff base |
| `RESEARCHOS_ASSISTANT_MAX_RESPONSE_BYTES` | Bounded provider response/stream size |
| `RESEARCHOS_ASSISTANT_CONTEXT_CHARS` | Bounded representative evidence |
| `RESEARCHOS_ASSISTANT_STREAMING_ENABLED` | Enables incremental streaming |
| `RESEARCHOS_ASSISTANT_FALLBACK_TO_LOCAL` | Opt-in local extractive fallback when the configured provider is unavailable |

Provider redirects are not followed, `trust_env` is disabled, and the secret is
redacted from provider representations and status. The disclosure gate must be
explicitly enabled before evidence leaves the backend. At the time of this
report no approved endpoint, model or key was configured, and every
qualification or benchmark run reported `externalCallsMade: false`.

## Verification results

### Backend

- Final assistant regression: **81 passed in 117.64 s** across closure unit,
  service, integration, closure integration, evaluation and benchmark tests.
- Qualification: **4 passed, 1 skipped in 8.95 s**. The skipped test is the
  explicitly gated live-provider probe.
- `ruff check app scripts tests`: **All checks passed**.
- Runtime-role test: **1 passed**.
- Migration rehearsal: upgrade head, downgrade to `e28f0b16d453`, upgrade head;
  all Alembic exits **0** on a fresh disposable database.
- Evaluation: 10/10 turns, 13/13 citations, 12/12 required documents, 4/4
  conflict checks, 6/6 sides, 2/2 insufficient, 1/1 follow-up, 1/1 injection,
  2/2 isolation, 0 leaks, 0 unsupported claims; ask latency mean 57.67 ms,
  p95 119.38 ms.
- Benchmark: 9/9 checks passed. Full metrics are in
  `PHASE_10_BENCHMARK_RESULTS.json`; the loopback run took 68.25 s including
  62.759 s of seeding. This is a regression measurement, not production latency.

### Frontend

- Full `npm run test`: **385 tests passed, 2 skipped** across 42 passed files
  and 2 skipped files.
- Assistant component suite: **5 tests passed**, covering provider status,
  unverified streaming, server cancel, verified citations, conflicts,
  unsupported claims, source focus/Escape, fallback/error/retry with the same
  idempotency key, clarification/insufficient/source-unavailable/cancelled
  states, and the saved-answer lifecycle.
- `npm run lint`, `npm run typecheck` and `npm run build` passed.
- Playwright assistant suite: **3 passed in 1.1 min** against the real backend
  and system Chrome, including conflict sides, saved-answer lifecycle and JSON
  export.
- Axe: zero serious/critical WCAG 2.0/2.1 A/AA violations at 390, 768 and
  1280 px; no horizontal overflow in the main assistant content at those
  widths.

## Remaining acceptance and limitations

- **Live generative provider qualification is pending.** No approved endpoint,
  credentials or disclosure approval were supplied. The deterministic loopback
  qualification validates the adapter contract, failure typing, safety gates
  and validation pipeline, but not live model answer quality, provider-specific
  token accounting, rate limits or latency.
- No production deployment, production network measurement, sustained load,
  soak or failover test was performed. Benchmark numbers are loopback
  regression values.
- Browser coverage used the installed system Chrome only. Automated axe checks
  do not replace manual screen-reader, keyboard-only, zoom/reflow or
  forced-colors review.
- The local demo Trash page is not server-backed. Server assistant Trash records
  are enforced and restored through the saved-answer API and UI; they are not
  enumerated in that local demo page.
- Phase 9 retrieval behavior is unchanged. Any Phase 9 qualification gaps
  remain relevant to a production deployment.

## Setup and operation

Apply migrations with the migration owner before starting the API, then grant
the restricted runtime role its existing access. The assistant defaults to
disabled; use `RESEARCHOS_ASSISTANT_PROVIDER=local` for deterministic exact
excerpts in tests and demonstrations. Configure `http` only with an approved
HTTPS endpoint, a backend-only key, and explicit
`RESEARCHOS_ASSISTANT_EXTERNAL_EVIDENCE_ALLOWED=true`.

Run the local verification commands from the repository:

```powershell
npm run test
npm run lint
npm run typecheck
npm run build

cd backend
.\.venv\Scripts\python.exe -m pytest tests\test_assistant_qualification.py -q
.\.venv\Scripts\python.exe scripts\qualify_assistant_provider.py
```

The live probe is separately gated and must not be run without approval:

```powershell
.\.venv\Scripts\python.exe scripts\qualify_assistant_provider.py --live
```

## Evidence index

- `docs/phase-10/PHASE_10_EVAL_REPORT.md`
- `docs/phase-10/PHASE_10_PROVIDER_QUALIFICATION.md`
- `docs/phase-10/PHASE_10_PERFORMANCE_ACCESSIBILITY_REPORT.md`
- `docs/phase-10/PHASE_10_BENCHMARK_RESULTS.json`
- `backend/tests/test_assistant_closure_unit.py`
- `backend/tests/test_assistant_closure_integration.py`
- `backend/tests/test_assistant_eval.py`
- `backend/tests/test_assistant_benchmark.py`
- `backend/tests/test_assistant_qualification.py`
- `src/features/assistant/assistant-page.test.tsx`
- `e2e/assistant.spec.ts`
