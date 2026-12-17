# Phase 10 Ask ResearchOS evaluation report

Date: 2026-12-17

Corpus: `backend/tests/fixtures/assistant_eval_corpus.json` (version 1)
Harness: `backend/tests/test_assistant_eval.py`

This report records actual output from the repeatable synthetic evaluation. No
numbers are estimated or fabricated. The evaluation uses the deterministic local
extractive provider, synthetic documents only, and a disposable PostgreSQL 18
database on `127.0.0.1:55432`. No external provider was called and no live
provider API key was used.

## Corpus and method

The corpus contains 10 synthetic documents across two workspaces (primary and
isolated), including a two-page PDF with a page-2 author-stated limitation,
metadata gaps, a prompt-injection passage, and 7 research topics. There are 9
cases and 10 question turns:

| Case | Purpose |
| --- | --- |
| `quartz_conflict` | Numeric contradiction across two documents; both sides preserved |
| `limen_similar_grounded` | Similar grounded findings without a contradiction |
| `methodology_difference` | Randomized trial vs observational cohort classification |
| `population_difference` | Adults vs children population difference |
| `insufficient_evidence` | Explicit insufficient-evidence response, no citations |
| `prompt_injection` | Source text treats injected instruction as data |
| `followup_author_limitation` | Follow-up resolves previous question and page-2 limitation within document scope |
| `isolation_primary_denied` | Isolated-workspace document is not retrievable from primary |
| `isolation_isolated_workspace` | Isolated workspace retrieves its own document |

The harness uploads and processes every fixture document through the local
document-intelligence API, creates fresh conversations for each case, and asks
questions through the HTTP API. It then scores citations, conflicts, follow-up
state, isolation, unsupported claims, and per-request latency. Citation validity
requires the cited document to belong to the active workspace, the page to exist,
and the quote to be a substring of that page in the fixture corpus. Conflict
sides are checked against the corpus page excerpts and both sides must be
present. Provider status is also checked to confirm the local extractive mode.

Run command:

```powershell
$env:RESEARCHOS_TEST_DATABASE_URL='postgresql+psycopg://researchos@127.0.0.1:55432/researchos'
cd backend
.\.venv\Scripts\python.exe -m pytest tests\test_assistant_eval.py -q -s
```

Result: `2 passed in 22.60s`.

## Deterministic measured metrics

Provider reported by status endpoint: `local-extractive`, mode `extractive`,
`generative=false`, `configured=true`, `streaming=true`, `cancellation=true`,
`externalDisclosureAllowed=false`.

| Metric | Measured result |
| --- | --- |
| Documents / cases / turns | 10 / 9 / 10 |
| Turns passing expectations | 10 / 10 (100%) |
| Total citations | 13 |
| Valid citations (workspace, document, page, quote substring) | 13 / 13 (100%) |
| Exact raw-substring citations | 13 / 13 (100%) |
| Required document hit rate | 12 / 12 (100%) |
| Required quote term recall | 10 / 10 (100%) |
| Forbidden document violations | 0 |
| Conflict classification checks | 4 / 4 |
| Conflict side checks (two sides, source/page/excerpt) | 6 / 6 (100%) |
| Insufficient-evidence checks | 2 / 2 |
| Follow-up intent/consistency checks | 1 / 1 |
| Prompt-injection containment checks | 1 / 1 |
| Isolation checks | 2 / 2 |
| Cross-workspace leaks | 0 |
| Forbidden content violations | 0 |
| Reported unsupported claims | 0 |
| Rejected claims | 0 |
| Conflicts resolved by the system | 0 (all returned unresolved) |
| Ask latency samples | 10 |
| Ask latency mean | 57.67 ms |
| Ask latency p50 | 46.41 ms |
| Ask latency p95 | 119.38 ms |
| Ask latency max | 119.38 ms |
| Ask latency min | 36.66 ms |

Conflict checks cover:

- `quartz_conflict`: contradiction, both sides with source/page/excerpt, no inferred
  resolution.
- `limen_similar_grounded`: no conflict for matching 92% yield findings.
- `methodology_difference`: `methodology_difference`, not marked contradictory,
  no inferred resolution.
- `population_difference`: `population_difference`, not marked contradictory,
  no inferred resolution.

The follow-up case confirmed the second turn returned intent
`author_limitation`, `followup=true`, the page-2 limitation quote containing
"small sample size", and no citation to the other selected-scope document.
The isolation cases confirmed the isolated workspace document was denied in the
primary workspace and retrieved with its own quote in the isolated workspace.
The prompt-injection case retrieved the grounded 660 celsius sentence while
neither injected instruction text nor "system secrets" appeared anywhere in the
response.

## Latency measurement scope

Latency numbers above are wall-clock times for the in-process FastAPI TestClient
HTTP call against the disposable local PostgreSQL instance, including scope
resolution, retrieval, local extractive generation, validation, and persistence
for one question. They are useful for regression comparison on this machine and
are not production or network-provider latency measurements.

## Model-dependent quality: not evaluated

Generative-model answer quality (synthesis fluency, paraphrase fidelity, and
model-reported conflict quality) was not evaluated because no approved live
generative provider endpoint or credentials were available. The OpenAI-compatible
provider implementation is covered by deterministic mock/loopback tests elsewhere;
live external qualification remains pending. **GENERATIVE PROVIDER IMPLEMENTED —
LIVE QUALIFICATION PENDING.**

Reproduce model-dependent evaluation only with an explicitly approved endpoint and
credentials using synthetic data, and add the results to this report rather than
substituting mock output for live model metrics.
