# Phase 10 generative provider qualification

Date: 2026-12-17

Script: `backend/scripts/qualify_assistant_provider.py`
Tests: `backend/tests/test_assistant_qualification.py`

**GENERATIVE PROVIDER IMPLEMENTED — LIVE QUALIFICATION PENDING.**

## Scope

The Ask ResearchOS generative provider is an OpenAI-compatible
`/chat/completions` adapter (`backend/app/assistant/http_provider.py`). This
procedure qualifies the adapter contract, failure typing, streaming,
cancellation, disclosure boundary, endpoint policy, secret handling and
post-generation validation using a real loopback HTTP mock server and synthetic
research passages only. No external provider was called.

## Deterministic loopback qualification

Run from `backend/`:

```powershell
.\.venv\Scripts\python.exe scripts\qualify_assistant_provider.py
.\.venv\Scripts\python.exe -m pytest tests\test_assistant_qualification.py -q
```

The script prints a JSON report and exits `0` only when every check passes. The
loopback mock server binds `127.0.0.1` on an ephemeral port, requires a
synthetic bearer key, and emits both JSON and SSE responses. The script never
prints the configured key; internal mock request records store only whether
authorization was present and matched, never the credential value.

Covered checks (13):

| Check | What is exercised |
| --- | --- |
| `valid_grounded_request` | Authorized request to `/v1/chat/completions`, structured output with exact source quote, model and token usage; key not in payload |
| `streaming_deltas_and_completion` | Incremental SSE answer deltas match the validated structured answer and usage |
| `invalid_credentials_rejected` | HTTP 401 maps to typed `UNAVAILABLE` credentials error and is not retried |
| `timeout_classified` | Slow response maps to typed `GATEWAY_TIMEOUT` |
| `unavailable_classified` | HTTP 503 maps to typed `UNAVAILABLE` |
| `malformed_response_rejected` | Non-JSON provider content maps to typed invalid-data error |
| `rate_limit_retried` | First HTTP 429 is retried once and the second grounded response succeeds (observed statuses `[429, 200]`) |
| `interrupted_stream_rejected` | SSE ending before `finish_reason`/`[DONE]` maps to typed interrupted-stream error |
| `cancellation_stops_stream` | Cancelling the streaming task during a slow provider response propagates `CancelledError` after partial output |
| `post_generation_citation_validation` | Fabricated citation ref is rejected; unsupported generative sentence/claim is excluded before persistence |
| `disclosure_gate_blocks_network` | `assistant_external_evidence_allowed=false` blocks configuration and generation with zero server requests |
| `endpoint_policy` | Non-loopback HTTP, embedded URL credentials, query strings and fragments are rejected with zero network calls |
| `secret_redaction` | Provider `repr`/`str` and safe provider status omit the API key |

Actual run result:

```text
4 passed, 1 skipped in 8.71s
```

The skipped test is the separately gated live-provider probe.

## Configuration safety

Environment prefix: `RESEARCHOS_`. Relevant settings:

| Environment variable | Purpose |
| --- | --- |
| `RESEARCHOS_ASSISTANT_PROVIDER` | `disabled`, `local` (deterministic extractive) or `http` (OpenAI-compatible generative) |
| `RESEARCHOS_ASSISTANT_BASE_URL` | Provider API base; endpoint policy permits HTTPS or explicit loopback HTTP only, with no userinfo/query/fragment |
| `RESEARCHOS_ASSISTANT_MODEL` | Provider model identifier |
| `RESEARCHOS_ASSISTANT_API_KEY` | Backend-only `SecretStr`; never serialized or returned to the browser |
| `RESEARCHOS_ASSISTANT_EXTERNAL_EVIDENCE_ALLOWED` | Explicit disclosure gate; must be `true` before evidence is sent externally |
| `RESEARCHOS_ASSISTANT_TIMEOUT_SECONDS` | Per-request timeout (`>0`–`30`) |
| `RESEARCHOS_ASSISTANT_MAX_OUTPUT_TOKENS` | Requested output token cap (`128`–`2000`) |
| `RESEARCHOS_ASSISTANT_RETRIES` | Retry count (`0`–`2`) for retryable 429/5xx/transport failures before any streamed delta |
| `RESEARCHOS_ASSISTANT_RETRY_BACKOFF_SECONDS` | Exponential backoff base (`0`–`5`) |
| `RESEARCHOS_ASSISTANT_MAX_RESPONSE_BYTES` | Bounded response/stream size |
| `RESEARCHOS_ASSISTANT_CONTEXT_CHARS` | Bounded representative evidence characters |
| `RESEARCHOS_ASSISTANT_STREAMING_ENABLED` | Enables incremental streaming path |
| `RESEARCHOS_ASSISTANT_FALLBACK_TO_LOCAL` | Opt-in fallback to deterministic local extractive provider when the configured provider is unavailable |

Provider redirects are never followed, `trust_env` is disabled, and secrets are
never included in API responses, reports, audit payloads or provider status.

## Live qualification procedure (pending)

Live qualification is gated separately and must use synthetic documents only.
The script never calls an external endpoint unless **all** of the following
are present:

1. Explicit approval: `RESEARCHOS_LIVE_QUALIFICATION_APPROVED=1`.
2. `RESEARCHOS_ASSISTANT_BASE_URL` (HTTPS, or loopback HTTP for local
   qualifying servers).
3. `RESEARCHOS_ASSISTANT_MODEL`.
4. `RESEARCHOS_ASSISTANT_API_KEY`.
5. Explicit disclosure: `RESEARCHOS_ASSISTANT_EXTERNAL_EVIDENCE_ALLOWED=true`.

Status check and probe command:

```powershell
.\.venv\Scripts\python.exe scripts\qualify_assistant_provider.py --live
```

Without approval, the command prints a status such as `pending_approval` or
`pending_configuration` with `externalCallsMade: false`, never prints secret
values, and exits non-zero without contacting any provider. At the time of this
report no approved live endpoint or credentials were present in the environment
(`RESEARCHOS_ASSISTANT_BASE_URL`, `RESEARCHOS_ASSISTANT_MODEL`,
`RESEARCHOS_ASSISTANT_API_KEY`, and `RESEARCHOS_LIVE_QUALIFICATION_APPROVED`
were absent).

The separate live test is
`tests/test_assistant_qualification.py::test_live_provider_qualification_guarded_by_explicit_environment`.
It is skipped in the current environment and, when explicitly approved, runs a
single synthetic-evidence grounded request through the configured provider and
validates it with the same server-side citation/claim validator.

## Limitations

- Deterministic loopback qualification validates the adapter contract, failure
  handling, safety gates and validation pipeline; it does not measure or qualify
  live model answer quality, latency, rate limits or provider-specific token
  accounting.
- Live qualification remains pending until an approved endpoint and credentials
  are supplied and recorded in a follow-up report. Do not treat deterministic
  mock results as live-provider evidence.
