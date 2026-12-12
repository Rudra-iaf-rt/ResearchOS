# Phase 8 WP-8 - Data Jobs Report

Date: **December 9, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-9 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-8 adds durable import, export, backup, and restore jobs:

- Server-validated, durable imports with persisted source rows, mapping, status, and cancellation.
- Server-side revalidation on execution; client-supplied `status` and `mapped` are ignored.
- Signed JSON exports and backups with a checksum, HMAC signature, per-collection checksums, counts, identity, and exclusions.
- CSV, BibTeX, and Markdown exports with the existing frontend formula guard.
- Validate-first, savepoint-atomic restore with relationship checks and workspace remapping.
- Signed-manifest preview and `confirm=true` restore.
- A `data.restore` audit event and retention purge for expired export/backup artifacts.
- Migration `c4e8a1f6b920` for the new payload/signature and import `project_id` columns.

Out of scope: integrations and vaulted secrets (WP-9), ETL/shadow/cutover (WP-10), and object storage. No frontend HTTP adapter was added; the local adapter remains authoritative.

---

## 2. Contract added

All routes are under `/api/v1/workspaces/{workspaceId}` and require authentication.

| Method | Path | Permission | Behaviour |
| --- | --- | --- | --- |
| `POST` | `/imports/validate` | `artifact:write` | Validate parsed rows; no job persisted. |
| `GET` | `/imports` | `artifact:read` | List import jobs. |
| `POST` | `/imports` | `artifact:write` | `201`; store source rows and mapping, derive status. |
| `GET` | `/imports/{id}` | `artifact:read` | Read one job. |
| `POST` | `/imports/{id}/execute` | `artifact:write` | Revalidate and import; idempotent when complete. |
| `POST` | `/imports/{id}/cancel` | `artifact:write` | Persist cancellation. |
| `GET` | `/exports` | `data:export` | List export jobs. |
| `POST` | `/exports` | `data:export` | `201`; create an export artifact. |
| `GET` | `/backups` | `data:export` | List backup manifests. |
| `POST` | `/backups` | `data:export` | `201`; create a signed full backup. |
| `POST` | `/backups/preview` | `data:export` | Verify and preview an envelope or stored backup. |
| `POST` | `/backups/{id}/restore` | `data:restore` | Atomically restore after `confirm=true`. |

Import status values are `ready | importing | completed | cancelled | failed`; record status values are `valid | invalid | duplicate | imported | skipped | failed`.

---

## 3. Implementation

### 3.1 Portable collection registry

- `app/data/registry.py` defines an explicit, dependency-ordered core registry covering projects, notebooks, papers, citations, experiments, hypotheses, decisions, snapshots, files, and collaboration content.
- Rows serialize with database column names; wire collection names stay camelCase.
- Identity, secrets/integrations, import/export/backup jobs, audit events, outbox messages, and idempotency rows are excluded and documented in `EXCLUDED_COLLECTIONS`.
- Restore deletes in reverse registry order and inserts forward, satisfying foreign keys.

### 3.2 Envelope integrity

- `app/data/envelope.py` uses canonical JSON (`sort_keys`, compact separators) for stable hashes.
- Each JSON export/backup carries a SHA-256 payload checksum, an HMAC-SHA256 signature, `signatureAlgorithm`, per-collection checksums, counts, workspace identity, and the exclusion list.
- `parse_envelope` rejects an unknown kind, a future schema version, and non-array collections.
- Signature verification uses `hmac.compare_digest`.

### 3.3 Imports

- `app/data/imports.py` validates rows from source values and the mapping. It assigns a stable UUIDv7 record id, derives `status` and `mapped`, and detects duplicates by DOI, external id, and normalized title/year, mirroring `src/features/import/lib/mapping.ts`.
- `create_import_job` stores only source rows and the mapping; the client's `status`/`mapped` are accepted for wire compatibility and discarded.
- `execute_import` rederives validation from the stored rows and mapping, then inserts new papers. Re-execution after completion returns the stored summary without inserting duplicates.
- `cancel_import` persists `cancelled` and a summary; reloaded and executed jobs stay cancelled.

### 3.4 Exports and backups

- `app/data/export.py` supports `workspace`, `project`, `notebook`, `library`, `experiments`, `hypotheses`, `decisions`, `snapshots`, `comments`, `files`, and `activity` scopes.
- JSON returns `{kind, schemaVersion: 8, appVersion, manifest, payload}`.
- CSV, BibTeX, and Markdown rendering reuse the frontend semantics; CSV values beginning with `=`, `+`, `-`, `@`, tab, or carriage return get the apostrophe guard.

### 3.5 Restore

- `app/data/restore.py` verifies checksum and signature first, then parses, coerces, and relationship-checks every row before writing.
- Restore requires `confirm=true`. Clean restore requires a complete backup; partial backups are merge-only.
- All writes run inside `session.begin_nested()`; any failure rolls back and returns a validation error stating the workspace was left unchanged.
- Self-referencing FKs are inserted null and updated in a second pass.
- Cross-workspace records require `remapWorkspace=true`; `share_links.token_hash` is regenerated on remap and on merge collisions.
- Unknown collections and unknown columns are reported as warnings rather than silently applied.

### 3.6 Routes, permissions, and audit

- `app/api/data_jobs.py` implements the routes, workspace filters, permissions, response shaping, `Location`, `Content-Disposition`, and `X-Checksum-SHA256`.
- Import create/execute/cancel audit as `import.create`, `import.execute`, and `import.cancel`; export/backup as `export.create`/`backup.create`; restore as `data.restore` on the workspace.
- Every successful write emits exactly one audit event through the WP-6 recorder.

### 3.7 Schema and configuration

- `ImportJob.project_id` (FK `projects.id`, `SET NULL`).
- `BackupManifest.payload` (JSONB) and `BackupManifest.signature`.
- Migration `c4e8a1f6b920` revises `9b1e4c7d2a63`.
- `Settings.backup_signing_key` defaults to the documented development key; an empty key is rejected by the settings validator.
- The production default-key rejection runs at application startup (`lifespan`), so importing `app.main` for tests/tools works while a production process cannot boot with the development key.

---

## 4. Files

| Area | Path |
| --- | --- |
| Collection registry | `backend/app/data/registry.py` |
| Envelope integrity | `backend/app/data/envelope.py` |
| Export/backup | `backend/app/data/export.py` |
| Imports | `backend/app/data/imports.py` |
| Restore | `backend/app/data/restore.py` |
| Data package exports | `backend/app/data/__init__.py` |
| DTOs | `backend/app/schemas/data_jobs.py` |
| Routes | `backend/app/api/data_jobs.py` |
| Router registration | `backend/app/api/router.py` |
| Models | `backend/app/models/data_jobs.py` |
| Migration | `backend/alembic/versions/c4e8a1f6b920_add_backup_payload_signature.py` |
| Configuration | `backend/app/core/config.py` |
| Startup guard | `backend/app/main.py` |
| Unit tests | `backend/tests/test_data_jobs_units.py` |
| Integration tests | `backend/tests/test_data_jobs_integration.py` |
| Docs | `backend/README.md`, `backend/.env.example`, `DEVELOPMENT_LOG.md`, `IMPLEMENTATION_STATUS.md`, `TESTING.md` |

---

## 5. Tests

| Gate | Result |
| --- | --- |
| Backend full (PostgreSQL 16) | **404 passed** |
| WP-8 data-job units | **13 passed** |
| WP-8 data-job integration | **11 passed** |
| Ruff format | Pass, 93 files |
| Ruff lint | Pass |
| mypy | Pass |
| `alembic upgrade head` | `9b1e4c7d2a63 -> c4e8a1f6b920` |
| `alembic downgrade -1` / re-upgrade | `c4e8a1f6b920 -> 9b1e4c7d2a63 -> c4e8a1f6b920` |
| `alembic current` | `c4e8a1f6b920 (head)` |
| `alembic check` | No drift |
| Frontend tests | **214 passed / 214** |
| Frontend lint/build | Pass; pre-existing chunk-size warning only |

### WP-8 test inventory

- `test_data_jobs_units.py` (13): canonical JSON stability; checksum/signature tamper detection; required-values rejection; envelope kind/schema/collection rejection; CSV formula guarding; DOI/list/author normalization; mapping coercion; server revalidation ignoring client status/mapped; DOI/external/title duplicates; dependency-ordered registry with exclusions; signing-key validation.
- `test_data_jobs_integration.py` (11): import validate/execute/idempotency/cancel persistence; duplicate skip without overwrite; CSV formula guard in exports; backup preview and tamper rejection; failed-restore atomicity; successful clean replacement; `data.restore` audit; retention purge; permissions; workspace isolation.

### Live behaviour confirmed

| Scenario | Result |
| --- | --- |
| Client marks an empty title `valid` | Server returns `invalid`; `mapped` is ignored. |
| Execute an import twice | One insert; second run is idempotent. |
| Cancel, reload, execute | Stays `cancelled`; imports 0. |
| Export a formula-like value | Apostrophe guard applied. |
| Tamper the payload | `422`; checksum mismatch. |
| Clear the signature | `422`; signature missing. |
| Restore a NOT NULL-violating row | `422`; workspace unchanged. |
| Clean restore | Selected collections replaced. |
| Successful restore | One `data.restore` event. |
| Retention after 90 days | Export and backup rows deleted. |
| Viewer exports/imports | `403`. |
| Editor restores | `403`. |
| Foreign workspace | `404`. |

---

## 6. Preservation

- Frontend source and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the local migration history unchanged.
- IDs, relationships, the local adapter, and user data unchanged.
- No test was weakened or skipped, and no dependency gate was removed.
- The only schema change is two additive manifest columns and one import FK; no existing column was altered or dropped.

---

## 7. Limitations

- No real identity provider; protected requests still use the development principal until Phase 9.
- No integrations or vaulted secrets; those records are intentionally excluded from backups.
- No object storage; manifests store the payload in PostgreSQL JSONB.
- No frontend HTTP adapter; the local adapter remains authoritative.
- The compose database user is a superuser; production must use a non-superuser role.
- E2E, Playwright, axe, device, and viewport tests remain uninstalled and unclaimed.
- GitHub Actions has not executed.

---

## 8. Traceability

| WP-8 / S8 / G8 requirement | Evidence |
| --- | --- |
| Failed restore leaves workspace unchanged | Savepoint apply; NOT NULL violation test returns `422` and reloads the original row. |
| Import ignores client `status`/`mapped` | `validate_records` derives both; unit and integration tests send conflicting values and assert server results. |
| Cancellation persists across reloads | `cancel_import` writes the row; reload and execute tests stay `cancelled`. |
| Restore emits `data.restore` | Route audits on success; integration test reads the event and metadata. |
| Expired export/backup artifacts purged | `purge_workspace` categories; test advances 120 days and asserts deletion. |
| Signed backup envelope | Checksum + HMAC manifest; tamper and missing-signature tests. |
| Atomic clean restore | Reverse-order delete, forward insert in one savepoint; clean replacement test. |
| Workspace isolation | Every query filters `workspace_id`; foreign-workspace test returns `404`. |
| Permissions | `data:export`, `data:restore`, `artifact:write`, `artifact:read`; viewer/editor denial tests. |
| Migration quality | Upgrade applied; `alembic current` at head; `alembic check` clean. |

---

## 9. Approval

WP-8 is complete. Work stops here.

**Requested decision:** approve WP-8 and authorize WP-9 (integrations: simulated providers and vaulted secrets). WP-9 must not begin without explicit approval.

## 10. A-L verification summary

| Letter | Area | Result |
| --- | --- | --- |
| A | Scope delivered | Imports, exports, backups, restore, envelope, registry, migration, tests, docs. |
| B | Functional correctness | **PASS** locally; 404 backend tests pass. |
| C | Authorization correctness | **PASS**; export/restore/import permissions and editor/viewer denials verified. |
| D | Lifecycle correctness | **PASS**; import validate/execute/cancel/idempotency and restore preview/apply verified. |
| E | Data-integrity safety | **PASS**; checksum/signature verification, relationship checks, atomic rollback. |
| F | Concurrency / idempotency | **PASS**; repeated execute does not duplicate; job status persists. |
| G | Audit integration | **PASS**; one event per write; successful restore emits `data.restore`. |
| H | Workspace isolation | **PASS**; foreign workspace returns `404`; explicit filters on every query. |
| I | Preservation | **PASS**; frontend 214/214, schema v8, storage key, IDs, relationships, and user data unchanged. |
| J | Quality gates | **PASS**; Ruff format/lint, mypy, `alembic check`, frontend lint/build pass. |
| K | Not run / not claimed | GitHub Actions, E2E/Playwright/axe/device/viewport, frontend HTTP adapter, integrations, ETL/shadow/cutover. |
| L | Readiness | **NOT READY**; WP-9 through WP-10 and Phase 9 remain. |
