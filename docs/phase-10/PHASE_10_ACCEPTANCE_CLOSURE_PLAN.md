# Phase 10 Ask ResearchOS acceptance closure plan

Date: 2026-12-17

This plan follows repository inspection of the Phase 10 final report, WP-10.1–10.10 reports, assistant API/service/http provider/models/tests, the Phase 10 migration, Phase 9 retrieval and document-intelligence code, configuration, the assistant frontend page, RLS/runtime-role and retention tests, and existing Trash/resource behavior. Existing Phase 9 retrieval and working Phase 10 features are preserved; changes are additive and scoped to the gaps below.

## Inspection findings

| Area | Existing implementation | Gap to close |
| --- | --- | --- |
| Provider | `local` extractive provider returns exact source quotations; `http` adapter posts a quote-selection request with opt-in disclosure and no redirects. | Common generative provider contract with structured output, OpenAI-compatible chat/completions, streaming, async cancellation, timeouts, retries/rate limits, token usage, failure typing and safe configuration. Keep local extractive as deterministic fallback/test provider. |
| Cancellation | Browser aborts the fetch only; server transaction continues to completion. No in-flight operation registry or cancel endpoint. | Track active generations by request/conversation/workspace/owner; cancel provider task and stop retrieval/generation; persist `cancelled` terminal status; handle client disconnect; isolate users; test races and repeated cancel. |
| Streaming | SSE emits `accepted`, then one `completed` or `error` event after synchronous completion. | Incremental `delta` events with explicit `unverified: true`, status phases, validation before persistence/completion, provider interruption and retry handling, exact idempotent replay, no duplicate messages. |
| Citations / truthfulness | Exact quote selections validated against retrieved passages; fabricated IDs/quotes rejected. | Validate generative citations and inline references against current bounded retrieval set; reject fabricated references; identify/exclude unsupported claims; distinguish supported facts, interpretations, conflicts and absent evidence. |
| Contradictions | None. | Deterministic evidence comparison across documents plus validated structured provider conflicts; preserve source/page/excerpts; classify contradiction vs methodology/population/measurement/condition/definition differences; show both sides; never invent resolution. |
| Follow-ups | Regex on a few words appends the last user question. | Resolve ordinal/previous-answer references, another source, compare cited findings, original passage, author limitations, and same question for another selected document; revalidate permissions/scope/source visibility; never treat prior assistant prose as evidence; ask clarification when ambiguous. |
| Topic linkage | No dedicated `Topic` model. Existing knowledge organization uses `Project` (with tags), `Paper.tags`, and graph topic filtering by tag. Saved answers have free-form tags but no topic/project association. | Reuse existing `Project` entity as the research topic/container association (`project_id` on saved answers), validate workspace visibility, allow link/unlink/change, preserve citations/provenance, never write AI output into verified knowledge. No duplicate topic system. |
| Saved-answer lifecycle | Save, edit title/notes/tags, soft-delete; conversation soft-delete hides saves; no archive, topic, restore or retention-gated permanent delete. | Add archive, project/topic linkage, Trash item creation, restore consistent with existing Trash listing, retention-gated permanent deletion, deleted conversation/document handling, consistent export, no accessible orphan citations. |
| Evaluation corpus | No representative corpus. | Repeatable synthetic multi-paper/topic/page/workspace corpus with similar/conflicting findings, methodology differences, missing info, metadata gaps and prompt injection; deterministic retrieval/validation metrics separated from model-dependent metrics; actual measured report. |
| Auth/retention qualification | Workspace/owner checks, soft-delete, RLS rollout and runtime role verification exist; drills are incomplete for assistant cross-user and retention. | Disposable DB tests for cross-user/cross-workspace/ownership/citations/deleted sources/conversations/saves, soft-delete, retention cleanup, restricted runtime role and forced RLS. |
| Provider qualification | Unit checks only; live HTTP provider never exercised. | Safe procedure and deterministic mock-server qualification for valid/invalid credentials, timeout, unavailable, malformed, rate limit, interrupted stream, cancellation, citation validation and disclosure boundary using synthetic docs. Live external qualification documented pending unless approved endpoint/credentials exist. |
| Performance/accessibility | Basic UI, no measurements or systematic accessibility/responsive tests. | Measure retrieval/first-delta/full latency, DB queries, context assembly, provider failures and cancellation latency across collection sizes/concurrency/slow provider/interruption; frontend responsive/keyboard/label/focus/live-region/citation panel/error accessibility with tests. |
| Frontend | Shows conversations, streaming final result, citations, basic saved editing. | Provider status + model badge, generative/extractive/fallback distinction, streaming unverified state, server cancel, retry, provider errors, conflicts panel, saved lifecycle/topic controls, accessibility and responsive hardening. |

## Work package plan

### WP-10.A — In-flight cancellation

1. Add an operation registry (`app/assistant/operations.py`) keyed by request ID with workspace, conversation, owner, state, cancel event and provider task reference; thread-safe transitions `running -> cancelling -> cancelled/completed/failed`.
2. Add `POST /workspaces/{workspace_id}/assistant/conversations/{conversation_id}/messages/{request_id}/cancel` with conversation ownership/workspace validation, idempotent repeated cancellation, and terminal state lookup from persisted messages.
3. Run streaming generation as an async task; cancellation sets the event, cancels the provider streaming task (closing the HTTP connection), checks before validation/persistence, persists `cancelled` with fresh session, and emits `cancelled` event. Handle client disconnect in generator cleanup.
4. Tests: cancellation during slow provider, retrieval/cancel race, completion/cancel race, repeated cancel, cross-user/cross-workspace cancel denial, disconnect cleanup, cancellation latency.

### WP-10.B — Incremental verified streaming

1. SSE events: `accepted` (request ID, provider info, verification pending), `status` (retrieving/generating/validating), `delta` (`text`, `unverified: true`), `completed` (validated persisted message), `cancelled`, `error`.
2. Persist user + assistant messages and citations only after final citation/claim validation; provisional text is never stored as a validated answer or citation.
3. Validate citation IDs/quotes/inline markers against bounded retrieved passages; reject fabricated references; record/exclude unsupported claims; store structured details (`conflicts`, `unsupportedClaims`, generation metadata, usage, rejection count).
4. Idempotency reservation committed before streaming; failures release the reservation for safe retry; completed/cancelled replay returns the same stored result and event stream without duplicate messages.
5. Tests: event order, provisional unverified deltas vs validated completion, fabricated citation rejection, interruption (no completed persistence, retry works), replay exactness/no duplicates.

### WP-10.C — Contradiction-aware evidence

1. Add deterministic conflict analysis (`app/assistant/evidence.py`) comparing retrieved passages across documents: numeric/unit conflicts, polarity/negation, methodology/population/measurement/condition/definition cue differences.
2. Validate provider-reported conflicts against retrieved passages; keep only valid sides; never invent a resolution; label unresolved/insufficient when evidence cannot decide.
3. Expose `conflicts` with both sides, source/page, verified excerpt and classification in message payload and export; display in frontend with excerpt inspection.
4. Tests: conflicting values, opposite findings, methodology/population/definition differences, confirmation that resolution is not invented, insufficient evidence explanation, prompt-injection resistance, source/page preservation.

### WP-10.D — Follow-up questions

1. Add follow-up intent resolution (`app/assistant/followup.py`) using previous user/assistant messages, stored points and verified citations; never pass prior assistant prose as evidence.
2. Support: explain previous answer's Nth point, another source for this claim, compare cited findings, show original passage, author-stated limitation, same question for another document.
3. Revalidate workspace permission, conversation ownership, current scope and source visibility; retrieve fresh evidence; ask clarification for ambiguous ordinal/antecedent/document reference.
4. Tests: each supported follow-up, fresh retrieval, scope preservation, excluded prior passages for "another source", ambiguous clarification, deleted source/citation handling, previous assistant answer not used as authority.

### WP-10.E — Research topic linkage

1. Reuse existing `Project` research entity (the existing knowledge topic/project container) via additive `saved_research_answers.project_id` FK (`ON DELETE SET NULL`) with indexed lookup; no new topic model/table.
2. Validate project exists, belongs to workspace and is not deleted; support set/change/unlink through create/patch using explicit field-set semantics; include in saved/export payloads.
3. Tests: link/change/unlink, cross-workspace/unknown/deleted project rejection, citation/provenance unchanged, no writes to papers/notebooks/knowledge, RLS still enforced.

### WP-10.F — Saved-answer lifecycle

1. Add additive `archived` flag; support list filter, archive/unarchive, restore, soft-delete creating a `TrashItem` (30-day retention matching existing Trash), permanent delete only when soft-deleted and retention elapsed.
2. Handle deleted conversation (saved inaccessible; restore denied), deleted sources (citations unavailable, `source_unavailable`), export consistency and no accessible orphan evidence/citations.
3. Tests: full lifecycle, archive listing/filter, restore, permanent delete blocked before retention and allowed after, Trash visibility/retention purge, conversation deletion, source deletion, export consistency.

### WP-10.G — Evaluation corpus

1. Add synthetic corpus fixture under `backend/tests/fixtures/` with multiple papers/topics/pages/workspaces, similar/conflicting findings, methodology differences, missing info, metadata gaps and prompt injection text.
2. Add evaluation harness/tests computing deterministic retrieval relevance, citation validity/coverage, evidence support, unsupported claim rate, insufficient-evidence behavior, contradiction handling, follow-up consistency, isolation and latency; keep model-dependent quality separate.
3. Produce a report from actual measured results; no fabricated numbers; document local extractive limitations and pending live-model evaluation.

### WP-10.H — Authorization and retention qualification

1. Integration tests with disposable PostgreSQL and synthetic docs: cross-user same workspace, cross-workspace, conversation/saved/citation ownership, deleted source/conversation visibility, soft delete/restore/retention trash cleanup.
2. Runtime role/forced RLS test against disposable runtime database/role verifying zero-row default visibility, workspace-scoped visibility and denied cross-tenant writes/schema access for assistant tables.
3. Document actual DB/role setup and results; no production data touched.

### WP-10.I — External provider qualification

1. Add qualification script/procedure (`backend/scripts/qualify_assistant_provider.py` + docs) using synthetic research texts, explicit disclosure flag, loopback-only defaults for local mock and explicit environment gating for external endpoints.
2. Deterministic mock OpenAI-compatible server tests for valid request, invalid credentials, timeout, unavailable, malformed response, rate limit, interrupted stream, cancellation, post-generation citation validation, and disclosure boundaries (`external_evidence_allowed=false` prevents network calls).
3. Check for approved live endpoint/credentials without printing secrets; if unavailable, do not call external providers and document live qualification pending, including required final wording.

### WP-10.J — Performance and accessibility

1. Add benchmark script/tests measuring retrieval latency, context assembly, first-delta latency, full latency, DB query counts/timing, provider failure rate, cancellation latency; scenarios small/larger collection, long conversation, concurrent requests, slow provider, network interruption.
2. Frontend: provider status, streaming/cancel/retry UI, conflict display, saved lifecycle/topic controls, responsive layout, keyboard/Escape/focus management for source panel, accessible names, `role=status`/`aria-live` streaming announcements and error alerts.
3. Run backend/frontend unit/integration tests, build, lint, typecheck, Playwright/accessibility checks where Chrome is available; record actual results and environmental limitations.

### WP-10.K — Full generative provider integration

1. Add configurable OpenAI-compatible generative provider under `backend/app/assistant/` with isolated provider logic: base URL validation, backend-only `SecretStr` API key, model, timeouts, max tokens, retries/backoff for 429/5xx, streaming SSE parsing, cancellation, bounded response size, token usage, typed errors and no redirects.
2. Extend config with streaming, fallback-to-local, provider timeout/retry and disclosure controls; document all environment variables; never expose API key to browser; keep external disclosure disabled unless explicitly authorized.
3. Full pipeline: scope resolution -> Phase 9 retrieval -> hybrid rank -> bounded evidence assembly -> conflict pre-analysis -> provider generation -> server citation/claim/conflict validation -> safe persistence -> clickable citations; keep local extractive provider as deterministic mode/fallback.
4. Add provider status endpoint with model/provider/mode/streaming/cancellation/disclosure safe metadata; frontend labels generative vs extractive vs fallback; provider unavailable/error/retry/cancel behavior.
5. Tests: unit provider contract/validation, streaming, cancellation, failures, fallback, disclosure, multi-document synthesis, conflicts, insufficient evidence, malformed output, prompt injection; separate live-provider qualification test guarded by explicit env and synthetic data only.
6. Run final regression/migration/RLS/build/e2e where feasible; update `docs/phase-10/PHASE_10_FINAL_COMPLETION_REPORT.md` with actual evidence and final status (`IMPLEMENTATION COMPLETE — QUALIFICATION PENDING.` unless live provider qualification passes, plus the required `GENERATIVE PROVIDER IMPLEMENTED — LIVE QUALIFICATION PENDING.` wording if applicable).

## Baseline environment note

- Disposable local PostgreSQL 18 cluster on `127.0.0.1:55432` (created under the temp workspace; existing system PostgreSQL data untouched), migrated to `e28f0b16d453` (head).
- Existing assistant unit tests pass; integration/Runtime-role/RLS tests will be exercised against the disposable cluster and separate disposable runtime database/role.
- No approved live generative provider endpoint/credentials are assumed; check environment safely during WP-10.I/K and document pending live qualification if absent.
