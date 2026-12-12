# Phase 8 WP-9 - Integrations Report

Date: **December 9, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-10 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-9 adds simulated provider integrations with vault-only secrets:

- A provider catalogue for Zotero, ORCID, Google Drive, GitHub, and Slack with
  server-side configuration validation and deterministic previews.
- Provider connections whose secrets are held only by a `SecretVault`; the
  database keeps non-secret configuration and the secret's last four characters.
- Deterministic syncs that persist jobs and external records and are idempotent
  per workspace/provider/external id.
- API keys generated as `ros_key_<token>`, stored as a SHA-256 hash plus prefix
  and last four characters, and returned in full exactly once at creation.
- Simulated webhooks with URL safety checks and idempotent delivery retries.
- Explicit simulation metadata (`simulated: true`, `environment: "demo"`) instead
  of demo-account literals in production DTOs.
- Migration `e9b2d7c4a110` for the API-key hash and webhook-delivery idempotency
  key.

Out of scope: ETL/shadow/cutover (WP-10) and object storage. No frontend HTTP
adapter was added; the local adapter remains authoritative.

---

## 2. Contract added

All routes are under `/api/v1/workspaces/{workspaceId}` and require
authentication. Reads use `artifact:read`; writes use `integration:manage`.

| Method | Path | Permission | Behaviour |
| --- | --- | --- | --- |
| `GET` | `/integration-providers` | `artifact:read` | Provider catalogue with validation fields and simulation metadata. |
| `GET` | `/integrations` | `artifact:read` | Provider status joined with sync jobs and external records. |
| `POST` | `/integrations/{provider}/connect` | `integration:manage` | Store non-secret config; secret goes to the vault. |
| `PATCH` | `/integrations/{provider}` | `integration:manage` | Update scopes and/or non-secret config. |
| `DELETE` | `/integrations/{provider}` | `integration:manage` | Disconnect, delete vault secrets and external records. |
| `POST` | `/integrations/{provider}/sync-preview` | `artifact:read` | Deterministic preview; no provider contact. |
| `POST` | `/integrations/{provider}/sync` | `integration:manage` | Run a simulated sync; idempotent per external id. |
| `GET` | `/integration-jobs` | `artifact:read` | List sync jobs, optional `provider` filter. |
| `GET` | `/integrations/{provider}/jobs` | `artifact:read` | List one provider's sync jobs. |
| `GET` | `/integration-records` | `artifact:read` | List linked external records, optional provider/project filters. |
| `DELETE` | `/integration-records/{recordId}` | `integration:manage` | Unlink one external record. |
| `GET` | `/api-keys` | `artifact:read` | List key metadata; never a token or hash. |
| `POST` | `/api-keys` | `integration:manage` | `201`; return the full token exactly once. |
| `DELETE` | `/api-keys/{keyId}` | `integration:manage` | Revoke a key. |
| `POST` | `/api-keys/{keyId}/usage` | `integration:manage` | Simulated usage metadata; no network call. |
| `GET` | `/webhooks` | `artifact:read` | List webhooks. |
| `POST` | `/webhooks` | `integration:manage` | `201`; validate and create a webhook. |
| `PATCH` | `/webhooks/{id}` | `integration:manage` | Update name/URL/events/enabled. |
| `DELETE` | `/webhooks/{id}` | `integration:manage` | Delete a webhook and its deliveries. |
| `POST` | `/webhooks/{id}/test` | `integration:manage` | Simulated delivery; no network request. |
| `GET` | `/webhook-deliveries` | `artifact:read` | List deliveries, optional `webhookId` filter. |
| `POST` | `/webhook-deliveries/{id}/retry` | `integration:manage` | Idempotent retry on `Idempotency-Key`. |

---

## 3. Implementation

### 3.1 Provider catalogue and validation

- `app/integrations/providers.py` defines the five simulated providers, their
  capabilities, scopes, and typed configuration fields.
- Validation covers required fields, Zotero secret presence, ORCID format, GitHub
  usernames, Google Drive folder ids/URLs, and Slack channels.
- Account labels are derived from user configuration, so no demo account literal
  is stored or returned.
- Previews and syncs use bundled fixtures and never contact a provider.

### 3.2 Secret vault

- `app/integrations/vault.py` defines a small `SecretVault` protocol:
  `store`, `retrieve`, `delete`, and `delete_connection`.
- `InMemorySecretVault` is thread-safe and process-local. It is honest for
  deterministic simulations: nothing is persisted, so nothing can leak from a
  database backup.
- `app/main.py` assigns one vault to `app.state.secret_vault`; routes and services
  depend only on the protocol, so a KMS-backed implementation is a drop-in
  replacement.

### 3.3 Connections and syncs

- `app/integrations/service.py` implements connect, update, disconnect, preview,
  run, and unlink operations with explicit workspace filters.
- A connect or update validates the merged public configuration and stores only
  non-secret values plus `secretLastFour`. The full secret is written to the
  vault under `integration:{connection_id}:{field}`.
- `run_sync` validates any `project_id` against the workspace before writing and
  skips existing external ids, so repeated runs never duplicate papers, files, or
  provenance rows.
- Zotero creates paper rows with provenance; Google Drive creates metadata-only
  file rows; ORCID, GitHub, and Slack link external provenance only.
- Sync summaries are copied and `flag_modified` marks the JSONB column so the
  counters persist.

### 3.4 API keys

- Tokens are `ros_key_<secrets.token_urlsafe(24)>`.
- The database stores only `key_hash` (SHA-256), `prefix = "ros_key"`, and
  `last_four`.
- The creation response returns the full token once; list, revoke, and usage
  responses exclude the token and hash.
- Revoked keys cannot be used; usage is simulated and audit-logged.

### 3.5 Webhooks and deliveries

- Creation and update reject non-HTTPS URLs, credentials in the URL, localhost,
  private IPs, and `.local`/`.internal` hosts.
- Events must come from the documented catalogue.
- Test deliveries and retries are simulated; no endpoint is contacted.
- Retries are idempotent per workspace on `Idempotency-Key` (default
  `retry:{original_delivery_id}`). A replay returns the original delivery and
  emits no second audit event.
- Deleting a webhook removes its deliveries.

### 3.6 Routes, permissions, and audit

- `app/api/integrations.py` implements the routes, workspace checks, response
  shaping, `Location` headers, and audit emission.
- Audit actions: `integration.connect`, `integration.update`,
  `integration.disconnect`, `integration.sync`, `integration.record.unlink`,
  `integration.key.create`, `integration.key.revoke`, `integration.key.use`,
  `integration.webhook.create`, `integration.webhook.update`,
  `integration.webhook.delete`, `integration.webhook.test`, and
  `integration.webhook.retry`.
- Audit metadata carries provider, scopes, account label, and counts, but never a
  secret, token, or hash.

### 3.7 Schema and configuration

- `ApiKey.key_hash` (`String(64)`, nullable for legacy rows).
- `WebhookDelivery.idempotency_key` (`String(120)`, nullable) with a
  `(workspace_id, idempotency_key)` unique constraint that permits multiple
  NULLs.
- Migration `e9b2d7c4a110` revises `c4e8a1f6b920`; no existing column is altered
  or dropped.
- No new environment variable: the default vault is process-local.

---

## 4. Files

| Area | Path |
| --- | --- |
| Provider catalogue and validation | `backend/app/integrations/providers.py` |
| Integration operations | `backend/app/integrations/service.py` |
| Secret vault | `backend/app/integrations/vault.py` |
| Package exports | `backend/app/integrations/__init__.py` |
| DTOs | `backend/app/schemas/integrations.py` |
| Routes | `backend/app/api/integrations.py` |
| Router registration | `backend/app/api/router.py` |
| Vault wiring | `backend/app/main.py` |
| Models | `backend/app/models/integrations.py` |
| Migration | `backend/alembic/versions/e9b2d7c4a110_add_api_key_hash_and_delivery_idempotency.py` |
| Unit tests | `backend/tests/test_integrations_units.py` |
| Integration tests | `backend/tests/test_integrations_integration.py` |
| Docs | `backend/README.md`, `DEVELOPMENT_LOG.md`, `IMPLEMENTATION_STATUS.md`, `TESTING.md` |

---

## 5. Tests

| Gate | Result |
| --- | --- |
| Backend full (PostgreSQL 16) | **438 passed** |
| WP-9 units | **24 passed** |
| WP-9 integration | **10 passed** |
| Ruff format | Pass, 101 files |
| Ruff lint | Pass |
| mypy | Pass, 73 source files |
| `alembic upgrade head` | `c4e8a1f6b920 -> e9b2d7c4a110` |
| `alembic downgrade -1` / re-upgrade | `e9b2d7c4a110 -> c4e8a1f6b920 -> e9b2d7c4a110` |
| `alembic current` | `e9b2d7c4a110 (head)` |
| `alembic check` | No drift |
| Frontend tests | **214 passed / 214** |
| Frontend lint/build | Pass; pre-existing chunk-size warning only |

### WP-9 test inventory

- `test_integrations_units.py` (24): provider catalogue completeness and absence
  of demo-only literals; labels derived from user configuration; secret fields
  stripped from public config; required-field and provider-specific validation;
  deterministic previews; duplicate detection by DOI/title/external id;
  selection and repository filters; empty preview without sync capability;
  webhook URL acceptance/rejection; vault round-trip, workspace isolation, and
  per-connection deletion.
- `test_integrations_integration.py` (10, fresh workspace per test):
  vault-only connection secrets and audit redaction; validation, unknown-provider,
  and editor/viewer denial; API-key lifecycle and non-disclosure; Zotero sync
  provenance and idempotency; ORCID and Drive idempotency; unknown-project and
  unsupported-provider rejection; webhook lifecycle and idempotent retry;
  workspace isolation and write permissions; disconnect removes secrets and
  records; overview reports explicit simulation metadata.

### Live behaviour confirmed

| Scenario | Result |
| --- | --- |
| Connect Zotero with an API key | Secret only in the vault; row/response keep the last four characters. |
| Read the connect audit event | Secret absent from metadata. |
| Create an API key | Full token returned once; only its SHA-256 hash is stored. |
| List API keys | No token, hash, or `key_hash` field. |
| Sync the same Zotero selection twice | Second run creates 0 and skips 2; counts stay stable. |
| Sync ORCID twice | First links 5 records; second skips 5. |
| Sync Google Drive twice | First creates 4 metadata-only files; second skips 5. |
| Retry with the same `Idempotency-Key` | Original delivery returned; one retry audit event. |
| Retry while the webhook is disabled | `409`. |
| Delete a webhook | Its deliveries are removed. |
| Editor or viewer connects/syncs | `403`. |
| Viewer reads providers/records | `200`. |
| Foreign workspace | `404`. |
| Overview after a simulated sync | `simulated: true`, `environment: "demo"`, no demo account literals. |

---

## 6. Preservation

- Frontend source and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the local migration history unchanged.
- IDs, relationships, the local adapter, and user data unchanged.
- No test was weakened or skipped, and no dependency gate was removed.
- The only schema change is two additive nullable columns and one unique
  constraint; no existing column was altered or dropped.

---

## 7. Limitations

- The default vault is process-local and in-memory, so secrets do not survive a
  restart and are per-app-instance. Production must use a KMS-backed
  implementation.
- API-key verification uses stdlib SHA-256; production should use a slow KDF
  (for example Argon2) or a keyed hash managed by a KMS.
- No real identity provider; protected requests still use the development
  principal.
- No real provider network calls; every sync, delivery, and usage event is a
  deterministic simulation.
- No object storage and no ETL/shadow/cutover.
- No frontend HTTP adapter; the local adapter remains authoritative.
- The compose database user is a superuser; production must use a non-superuser
  role.
- E2E, Playwright, axe, device, and viewport tests remain uninstalled and
  unclaimed. GitHub Actions has not executed.

---

## 8. Traceability

| WP-9 / S9 requirement | Evidence |
| --- | --- |
| No secret in the database or logs | Secrets go only to the vault; integration tests read the row, response, and audit metadata and assert the secret is absent. |
| Delivery retries are idempotent | `(workspace_id, idempotency_key)` uniqueness; replay test asserts one delivery and one audit event. |
| API keys are never returned after creation | Creation returns the token once; list/revoke/usage tests assert the token and hash are absent. |
| Production DTOs contain no demo-only literal | Explicit `simulated`/`environment` metadata; unit guard scans the catalogue for demo literals. |
| Simulated adapters still work | Zotero, ORCID, Google Drive, GitHub, and Slack connect/preview/sync tests pass. |
| Workspace isolation | Every query filters `workspace_id`; foreign-workspace test returns `404`. |
| Permissions | `artifact:read` and `integration:manage`; editor/viewer denial tests. |
| Migration quality | Upgrade applied; current at head; downgrade and re-upgrade succeed; `alembic check` clean. |

---

## 9. Approval

WP-9 is complete. Work stops here.

**Requested decision:** approve WP-9 and authorize WP-10 (ETL dry-run, shadow,
and cutover). WP-10 must not begin without explicit approval.

## 10. A-L verification summary

| Letter | Area | Result |
| --- | --- | --- |
| A | Scope delivered | Providers, connections, syncs, records, API keys, webhooks, deliveries, vault, migration, tests, docs. |
| B | Functional correctness | **PASS** locally; 438 backend tests pass. |
| C | Authorization correctness | **PASS**; read/manage split, editor/viewer denials, foreign workspace `404`. |
| D | Lifecycle correctness | **PASS**; connect/update/disconnect, key create/use/revoke, webhook create/test/retry/delete verified. |
| E | Data-integrity safety | **PASS**; secrets vault-only, hash-only keys, idempotent syncs, unique retry key. |
| F | Concurrency / idempotency | **PASS**; repeated sync skips existing records; retry replay returns the original delivery. |
| G | Audit integration | **PASS**; one event per write; replay emits no second retry event; secrets redacted. |
| H | Workspace isolation | **PASS**; explicit filters on every query; foreign workspace returns `404`. |
| I | Preservation | **PASS**; frontend 214/214, schema v8, storage key, IDs, relationships, and user data unchanged. |
| J | Quality gates | **PASS**; Ruff format/lint, mypy, `alembic check`, frontend lint/build pass. |
| K | Not run / not claimed | GitHub Actions, E2E/Playwright/axe/device/viewport, frontend HTTP adapter, real providers, ETL/shadow/cutover. |
| L | Readiness | **NOT READY**; WP-10 and Phase 9 remain. |
