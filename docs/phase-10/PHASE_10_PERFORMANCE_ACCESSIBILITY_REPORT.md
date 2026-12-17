# Phase 10 Ask ResearchOS performance and accessibility report

Date: 2026-12-17

This report records actual measurements from the Phase 10 closure work. The
backend benchmark is an in-process loopback regression on a disposable
PostgreSQL database, not a production latency or capacity certification. The
browser checks used the real loopback API and the installed system Chrome. No
external generative provider was called.

## Backend benchmark

Raw output: `docs/phase-10/PHASE_10_BENCHMARK_RESULTS.json`
Harness: `backend/scripts/benchmark_assistant.py`
Test: `backend/tests/test_assistant_benchmark.py` (3 passed)

Environment: uvicorn on `127.0.0.1` with `httpx.AsyncClient`, deterministic
local extractive provider, synthetic documents only, disposable PostgreSQL at
`127.0.0.1:55432`. All 9 benchmark checks passed; the complete run took
**68.25 s**, including **62.759 s** of synthetic document seeding (4 small and
24 large documents).

| Measurement | Actual result |
| --- | --- |
| Small-corpus retrieval (4 evidence items) | mean **12.138 ms**, p95 **22.030 ms**; context 780 chars / 1,520 bytes |
| Large-corpus retrieval (18 evidence items) | mean **14.178 ms**, p95 **15.034 ms**; context 3,537 chars / 6,875 bytes |
| Context assembly | mean **0.063 ms** (small), **0.159 ms** (large) |
| Full HTTP ask, 5 samples | 5/5 completed, 4 citations each; mean **108.310 ms**, p95 **275.346 ms**, min 64.137 ms |
| Counted database work for one ask | **23 SQL statements**, **21.296 ms** query time, 72.180 ms request time |
| Streaming, 5 samples | 12 deltas each; first delta mean **63.593 ms**, p95 **74.499 ms**; completion mean **93.779 ms**, p95 **105.291 ms** |
| Long conversation | 12 prior turns, 26 history messages; final turn **77.346 ms**, 26 queries, 27.901 ms query time |
| Concurrency | 4 concurrent workers, 8 requests, **0 failures**, 0.842 s wall, 9.5 requests/s, mean **268.388 ms**, p95 **442.647 ms** |
| Server cancellation | HTTP **200**, state `cancelled`, cancel latency **36.096 ms**, first delta 71.385 ms, provider task cancelled, 2 persisted messages (question + cancelled turn) |
| Provider failure | 3 attempts, all classified **503**, **0 persisted messages**, mean **52.325 ms** |
| Interruption and same-key retry | Interrupted stream persisted **0** messages; retry completed with 2 messages; identical replay returned the same 2 messages |

Benchmark checks also verified bounded evidence, grounded citations, incremental
unverified deltas before verified completion, long-history persistence,
classified provider failures without persistence, and idempotent replay.

### Benchmark limitations

- Timings are single-machine loopback measurements and exclude production
  network, reverse proxies, TLS termination and multi-tenant contention.
- The deterministic local extractive provider was measured. Live generative
  model latency, rate limits and provider token accounting remain unmeasured
  until an approved live endpoint is supplied.
- Seeding dominates the wall time and is not request latency.
- No sustained load, soak, memory-growth or failover test was performed.

## Frontend component tests

File: `src/features/assistant/assistant-page.test.tsx` (5 tests)

The component suite uses mocked fetch/SSE streams and verifies:

1. Provider status rendering and an `Unverified draft` streamed response, then
   server-side cancellation using the accepted `requestId`.
2. Verified citations, both sides of a conflict, excluded unsupported claims,
   source-panel focus, Escape close and focus restoration, and saving an answer.
3. Fallback status, error reporting, `Retry question`, and reuse of the same
   `Idempotency-Key` on retry.
4. Clarification, insufficient-evidence, source-unavailable and cancelled
   message states.
5. Saved-answer edit, research-topic (`projectId`) linkage, archive, soft
   delete, restore, retention-gated permanent-delete error, and JSON export.

Full frontend regression: **385 tests passed, 2 skipped** across **42 passed
files and 2 skipped files** (`npm run test`, 42.16 s). `npm run lint`,
`npm run typecheck` and `npm run build` passed. The build retained an existing
warning about a vendor chunk larger than 500 kB.

## Browser end-to-end checks

File: `e2e/assistant.spec.ts` (3 tests)

The suite ran against the real FastAPI backend, Vite dev server, system Chrome
(`channel: "chrome"`) and a freshly migrated disposable E2E database. Actual
result: **3 passed in 1.1 min** (test durations 29.7 s, 8.7 s, 7.4 s).

| Test | Evidence |
| --- | --- |
| Selected-document answer | Provider status (`Extractive`, `local-extractive`, `Streaming`, `Server cancellation`), exact answer, citation, source panel content, Escape close, save and notes update |
| Conflict and saved lifecycle | Direct contradiction with 7 MHz and 41 MHz sides, both side-inspection buttons, no-resolution note, save, topic selection, title/notes update, archive, soft delete, 409 retention gate, restore, and JSON download |
| Accessibility and responsive layout | WCAG 2.0/2.1 A and AA axe tags at 390, 768 and 1280 px; zero serious or critical violations; main content stays inside the viewport with no horizontal overflow |

The accessibility run covers the loaded assistant page with a completed answer.
Streaming, cancellation, conflict-panel and saved-editor states were exercised
by component tests and the functional E2E flows, but were not all re-scanned by
axe.

### Accessibility implementation evidence

- Provider status is a named region with visible mode, provider, model,
  streaming, cancellation and fallback indicators.
- The provisional stream is a named `Unverified draft` article with
  `aria-busy`, a polite live status phase, visible provisional wording and
  explicit cancel/retry controls.
- Conflicts are a named region that shows both sides, classification labels,
  inspect buttons and an explicit no-resolution statement.
- Excluded unsupported claims are a named region and are never presented as
  part of the verified answer.
- The source panel is a named region that receives focus, closes on Escape and
  restores focus. Citation buttons retain an accessible `[n] Title, page N`
  name.
- Saved-answer controls use native labelled inputs/selects and live status
  messages for update, archive, restore, delete and export outcomes.
- Layout switches from a two-column desktop grid to a single column on narrow
  viewports; the responsive browser check found no overflow at 390, 768 or
  1280 px.

### Browser and accessibility limitations

- Only the installed system Chrome was exercised; Firefox, WebKit and other
  Chrome versions were not run.
- Axe is automated and cannot replace manual screen-reader, keyboard-only,
  zoom/reflow, forced-colors or cognitive-load review.
- The responsive check used three fixed widths; intermediate widths, browser
  zoom levels and very long translated labels were not exhaustively tested.
- No production network, live generative model, high-concurrency or soak
  measurement was performed.
