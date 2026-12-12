# Phase 8 WP-10 - ETL Dry-Run Report

Date: **December 10, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-11 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-10 loads a real complete v8 workspace backup into PostgreSQL staging and
reconciles it:

- Verifies the source envelope, payload checksum, per-collection checksums,
  manifest counts, and relationship graph.
- Accounts for all 38 backup collections; maps 37 to target tables and
  documents `backupManifests` as an explicit exclusion.
- Allocates new UUIDv7 primary keys and records `id_map` aliases for every
  accepted source id.
- Resolves live foreign keys and nested references, preserves embedded person
  snapshots, and quarantines records that cannot be migrated without inventing
  a relationship.
- Reconciles counts, field fidelity, target checksums, foreign keys, nested
  references, tenancy, duplicate ids, snapshots, and unknown fields.
- Writes an HMAC-SHA256-signed report with a digest.

Out of scope: WP-11 dual-run shadow, WP-12 cutover, production data migration,
object storage for file bytes, and any public HTTP route. No frontend adapter
was added; the local adapter remains authoritative.

---

## 2. Operator interface

Execution is an internal service plus a CLI. There is no HTTP endpoint.

```bash
cd backend
# Default dry-run: full load and reconciliation, then rollback.
python -m app.etl.cli --backup tests/fixtures/v8_workspace_backup.json --report etl_report.json

# Commit a staging workspace for inspection.
python -m app.etl.cli --backup tests/fixtures/v8_workspace_backup.json --commit --report etl_commit.json
```

| Exit code | Meaning |
| --- | --- |
| `0` | Run passed and the signed report was written. |
| `1` | Reconciliation failed; the report records the failures. |
| `2` | Source was rejected before any write. |
| `3` | State or load refused the run (for example, an existing committed import). |

Flags: `--commit` persists staging; `--workspace-name` and `--workspace-slug`
override staging identity; `--quiet` suppresses the summary JSON. A committed
run must be cleaned before the same source can be imported again.

---

## 3. Implementation

### 3.1 Source verification (`app/etl/source.py`, `app/etl/jsjson.py`)

- Accepts only `kind = researchos.backup`, `schemaVersion = 8`,
  `manifest.scope = "workspace"`, and `manifest.complete = true`.
- Reproduces the browser checksum with JavaScript semantics: `sha256` over a
  JavaScript-compatible `JSON.stringify`, including number and exponent
  normalization. Python `json.dumps` alone would not match the source file.
- Verifies every per-collection checksum and every manifest record count.
- Runs a two-pass relationship validation before writing anything.

### 3.2 Collection registry (`app/etl/spec.py`)

- Declares all 38 backup collections in the exact frontend order.
- Declares 37 target mappings with direct columns, reference columns, person
  snapshot columns, required references, self-references, timestamp sources,
  and warning policy.
- Declares five explicit exclusions with reasons: one payload collection
  (`backupManifests`) and four non-payload collections (`analytics`, `user`,
  `workspace`, `preferences`).
- Declares artifact-type and trash-artifact collections used by nested
  reference rewriting and trash snapshots.

### 3.3 Transformation (`app/etl/transform.py`)

- Coerces scalar, array, JSONB, date, timestamp, UUID, and numeric values to
  their target column types; a bad value quarantines the record rather than
  writing an invalid row.
- Resolves live person keys through a `PersonDirectory`, first by legacy id and
  then by name plus initials; ambiguous identities do not resolve.
- Copies person snapshots byte-for-byte, including snapshots whose alias id
  differs from the member's user id.
- Rewrites nested artifact references, project references, and metadata to new
  ids, and records every unresolved nested reference with its context.
- Clears optional self-references that cannot resolve instead of writing a
  dangling key.
- Regenerates a share-link token hash when the source has no token.
- Applies a stable synthetic pointer for trash artifacts that no longer exist,
  so `artifact_id` is never NULL or dangling.
- Records unknown source fields instead of silently dropping them.

### 3.4 Staging load (`app/etl/service.py`)

- Creates a dedicated staging workspace (`plan = "etl-staging"`).
- Inserts in dependency order, including global users before workspace rows.
- Writes tenant rows only under the staging workspace; the source workspace id
  appears only in the report.
- Writes system templates with `workspace_id = NULL`.
- Records every alias in `id_map(collection, legacy_id, new_id)`.
- Dry-run: performs the complete load and reconciliation inside one transaction
  and rolls it back.
- Commit: leaves the staging workspace in place.
- Refuses a repeated committed import while matching `id_map` aliases exist.
- Cleanup deletes the staging workspace, ETL-created system templates by id,
  and `id_map` rows by new id. Member users are retained globally and reused by
  email.

### 3.5 Reconciliation (`app/etl/reconcile.py`)

Checks, all required to pass:

1. source checksum verified;
2. source ids accounted for (accepted plus quarantined);
3. per-collection counts agree;
4. target ids complete;
5. no field-fidelity mismatch;
6. no dangling foreign keys;
7. nested references resolved;
8. no cross-tenant rows;
9. no duplicate ids;
10. person snapshots preserved;
11. no unknown fields silently dropped;
12. target checksums reconciled.

### 3.6 Signed report (`app/etl/report.py`)

- Canonical JSON body with the signature member removed.
- HMAC-SHA256 over the canonical body using
  `RESEARCHOS_BACKUP_SIGNING_KEY`.
- Includes a SHA-256 digest for quick tamper detection.
- `verify_report` recomputes and compares the signature.

---

## 4. Source fixture

`backend/tests/fixtures/v8_workspace_backup.json` was generated from the real
frontend `createBackup()` code path, not written by hand.

| Property | Value |
| --- | --- |
| Size | 2,847,740 bytes |
| Kind | `researchos.backup` |
| Schema version | 8 |
| Scope | `workspace` |
| Complete | `true` |
| Collections | 38 |
| Source workspace | `ws_northlight` (`Northlight Cognition Lab`) |
| Source payload checksum | `b75233d1ec44298e98df5b3c6c8e55596088c1cba50d2bdc3e84c3a570fa2b2d` |

Notable source facts: 36 of 67 graph edges and 6 of 17 citations cannot resolve
to persisted rows; share links carry no `token`; system templates still carry a
`workspaceId`; one trash item references a missing legacy paper.

---

## 5. Per-collection accounting

Source counts from the real fixture. Loaded collections reconcile their staged
counts to the accepted count; excluded collections are counted but not loaded.

| Collection | Source | Accepted | Warning-quarantined | Disposition |
| --- | ---: | ---: | ---: | --- |
| `projects` | 6 | 6 | 0 | loaded |
| `milestones` | 10 | 10 | 0 | loaded |
| `hypotheses` | 9 | 9 | 0 | loaded |
| `experiments` | 8 | 8 | 0 | loaded |
| `experimentRuns` | 13 | 13 | 0 | loaded |
| `snapshots` | 3 | 3 | 0 | loaded |
| `decisions` | 4 | 4 | 0 | loaded |
| `folders` | 5 | 5 | 0 | loaded |
| `papers` | 12 | 12 | 0 | loaded |
| `notebooks` | 6 | 6 | 0 | loaded |
| `files` | 12 | 12 | 0 | loaded |
| `tasks` | 23 | 23 | 0 | loaded |
| `evidence` | 17 | 17 | 0 | loaded |
| `graphNodes` | 36 | 36 | 0 | loaded |
| `graphEdges` | 67 | 31 | 36 | loaded |
| `citations` | 17 | 11 | 6 | loaded |
| `versions` | 10 | 10 | 0 | loaded |
| `comments` | 3 | 3 | 0 | loaded |
| `reviews` | 4 | 4 | 0 | loaded |
| `shares` | 9 | 9 | 0 | loaded |
| `shareLinks` | 1 | 1 | 0 | loaded |
| `shareInvitations` | 1 | 1 | 0 | loaded |
| `researchLog` | 26 | 26 | 0 | loaded |
| `activity` | 16 | 16 | 0 | loaded |
| `notifications` | 7 | 7 | 0 | loaded |
| `trash` | 1 | 1 | 0 | loaded |
| `members` | 6 | 6 | 0 | loaded |
| `memberInvitations` | 1 | 1 | 0 | loaded |
| `templates` | 11 | 11 | 0 | loaded |
| `integrations` | 2 | 2 | 0 | loaded |
| `integrationSyncJobs` | 0 | 0 | 0 | loaded |
| `integrationExternalRecords` | 0 | 0 | 0 | loaded |
| `apiKeys` | 0 | 0 | 0 | loaded |
| `webhooks` | 1 | 1 | 0 | loaded |
| `webhookDeliveries` | 0 | 0 | 0 | loaded |
| `importJobs` | 1 | 1 | 0 | loaded |
| `exportJobs` | 0 | 0 | 0 | loaded |
| `analytics` | 0 | 0 | 0 | excluded |
| `user` | 0 | 0 | 0 | excluded |
| `workspace` | 0 | 0 | 0 | excluded |
| `preferences` | 0 | 0 | 0 | excluded |
| `backupManifests` | 0 | 0 | 0 | excluded |

Nested records: `project_members` 16, `notebook_entries` 8, notebook
`documents` 0. Their legacy ids also appear in `id_map`.

---

## 6. Quarantine breakdown

| Category | Count | Severity | Reason |
| --- | ---: | --- | --- |
| Graph edges with one unresolvable endpoint | 23 | warning | Endpoint is a namespaced artifact (`project:...`, `paper:...`) that was never persisted as a graph node. |
| Graph edges with both endpoints unresolvable | 13 | warning | Same, both sides. |
| Citations with an unresolvable endpoint | 6 | warning | Endpoint is an external paper (`paper_ext_...`). |
| Structural errors | 0 | error | No missing/duplicate id, required-reference, or artifact-type error in the fixture. |

Every warning carries `collection`, `legacyId`, `index`, `reason`, and
`severity`. A committed run refuses structural errors instead of writing them;
a dry-run still reports the failure and rolls back.

---

## 7. Identity and snapshots

| Metric | Value |
| --- | ---: |
| Source members / user ids | 6 / 6 |
| Mapped users | 6 |
| `id_map` user aliases | 6 |
| Reused existing users | 0 |
| Person snapshots examined | 138 |
| Resolved by id | 137 |
| Resolved by identity | 1 |
| Unresolved snapshots | 0 |
| Aliases | 1 (`person_maya` -> member user) |

Member users are global and reused by email across imports; snapshots remain
verbatim display data.

---

## 8. Files

- `backend/app/etl/jsjson.py` - JavaScript-compatible JSON and checksum.
- `backend/app/etl/spec.py` - 38-collection accounting and 37 mappings.
- `backend/app/etl/source.py` - envelope verification and accepted records.
- `backend/app/etl/transform.py` - two-pass validation, coercion, snapshots,
  nested references, row building.
- `backend/app/etl/service.py` - staging load, `id_map`, dry-run/commit,
  cleanup.
- `backend/app/etl/reconcile.py` - counts, fidelity, checksums, FK/nested/tenant
  checks.
- `backend/app/etl/report.py` - signed report and verification.
- `backend/app/etl/cli.py` - operator CLI.
- `backend/app/etl/__init__.py` - package surface.
- `backend/tests/fixtures/v8_workspace_backup.json` - real v8 fixture.
- `backend/tests/test_etl_units.py` - 45 unit tests.
- `backend/tests/test_etl_integration.py` - 7 database tests.
- `backend/README.md`, `DEVELOPMENT_LOG.md`, `IMPLEMENTATION_STATUS.md`,
  `TESTING.md`, `DATA_MIGRATION_STRATEGY.md`,
  `DOMAIN_MODEL_AND_DATABASE_MAPPING.md` - updated documentation.

---

## 9. Tests

| Gate | Command | Result |
| --- | --- | --- |
| Backend full run | `pytest -q` with `RESEARCHOS_TEST_DATABASE_URL` | **490 passed** |
| WP-10 units | `pytest -q tests/test_etl_units.py` | **45 passed** |
| WP-10 integration | `pytest -q tests/test_etl_integration.py` | **7 passed** |
| Ruff format | `ruff format --check .` | Pass, 113 files |
| Ruff lint | `ruff check .` | Pass |
| Type checking | `mypy app` | Pass, 82 source files |
| Migration drift | `alembic check` | Pass at `e9b2d7c4a110`; WP-10 adds no migration |
| Frontend regression | `npm test` | **214 passed / 214**, 23 files |
| Frontend lint | `npm run lint` | Pass |
| Frontend build | `npm run build` | Pass; pre-existing chunk-size warning only |

Unit coverage includes JavaScript number/exponent/boolean/null/string/key-order
serialization, checksum compatibility, non-JSON rejection, 38-collection
accounting, mapping uniqueness/order/columns/required references, coercion and
rejection, person-directory resolution and ambiguity, two-pass severity,
system-template globality, share-token hashing/regeneration, trash fallback,
snapshot preservation, self-reference clearing, unknown fields, nested
rewrites, report signing/tamper detection, source rejection paths, and fixture
sanity.

Integration coverage includes dry-run reconciliation and rollback, committed
persistence and reconciliation, template globality, cleanup of workspace and
aliases, repeated-import refusal, tampered-file rejection, duplicate-id
quarantine plus commit refusal, and the CLI signed-report path.

---

## 10. Verification evidence

### 10.1 Real-fixture dry-run

| Check | Result |
| --- | --- |
| Mode / passed | `dry-run` / `true` |
| All 12 reconciliation checks | `true` |
| Failures / field mismatches | 0 / 0 |
| Critical / warning quarantines | 0 / 42 |
| Source checksum | `b75233d1ec44298e98df5b3c6c8e55596088c1cba50d2bdc3e84c3a570fa2b2d` |
| Report signature | `de0e107cf8fc2b94ddda42d6480b25961a5557f5161986e3b5193f514878e156` |
| Report digest | `6f2414dca490b14c37cc73361b732e0530d7df95fd5edd85c18b7dc18186ebe2` |
| Signature verified | `true` |
| Rollback | No staging workspace, tenant rows, or `id_map` aliases remain. |

### 10.2 Committed-run evidence (cleaned after capture)

| Check | Result |
| --- | --- |
| Mode / passed | `commit` / `true` |
| Staging plan | `etl-staging` |
| Staging slug | `etl-staging-northlight-cognition-54acddb3` |
| Project rows / project `id_map` rows | 6 / 6 |
| All 12 checks | `true` |
| Failures | `[]` |
| Critical / warning | 0 / 42 |
| Source checksum | `b75233d1ec44298e98df5b3c6c8e55596088c1cba50d2bdc3e84c3a570fa2b2d` |
| Report signature | `0761f27402a3c0fc1e08ea7593b3fd012cbae32b1258778728a0d1593faea5d1` |
| Report digest | `f292721b12aee1aae23e511d1b9fbe29b74ad4baa8ad0a7bf7b22b7d1e1e8662` |
| Signature verified | `true` |
| Cleanup | Workspace removed; project rows 0; project `id_map` rows 0. |

Post-cleanup database state: staging workspaces 0, `id_map` rows 0, legacy-style
`id_map` rows 0. The 23 pre-existing system templates remain; they were not
created by ETL.

---

## 11. Preservation

- No frontend source or test was changed.
- Storage key `researchos.demo.db.v1`, schema v8, migration history, ids,
  relationships, the local adapter, and user data are unchanged.
- Backend schema head remains `e9b2d7c4a110`; WP-10 adds no migration.
- No test was weakened or skipped, and no dependency gate was removed.
- No production data was migrated; staging was rolled back or cleaned.

---

## 12. Limitations

- **No dual-run shadow or cutover.** WP-11 and WP-12 are not implemented.
- **No frontend HTTP adapter.** The local adapter remains authoritative.
- **No object storage.** File bytes still do not exist; file metadata is loaded.
- **No public route.** The ETL is an internal service and CLI only.
- **Warning quarantine is intentional.** 36 graph edges and 6 citations cannot
  resolve against persisted rows; they are reported, not fabricated.
- **Staging tokens/hashes are regenerated.** A missing share-link token becomes
  a new hash; the original token cannot be recovered.
- **Member users are global.** Cleanup deliberately retains them and reuses them
  by email.
- **The signing key is the development key** unless a deployment overrides
  `RESEARCHOS_BACKUP_SIGNING_KEY`.

---

## 13. Traceability

- Roadmap S10: verify a real export, reconcile counts/checksums, and produce a
  signed migration report.
- Blueprint WP-10: staging load, `id_map`, nested references, person snapshots,
  quarantine, and reconciliation.
- Migration strategy Phases M1-M2: source contract, transformers, staging,
  dry-run reconciliation. Phases M3-M5 remain pending.
- Do not implement WP-11 dual-run shadow or WP-12 cutover in this work package.

---

## 14. Approval

**Requested decision:** approve WP-10 and authorize WP-11 (dual-run shadow).

WP-11 must not begin until explicit approval is given. WP-11 will compare local
and server payloads behind a feature flag; it must not cut writes over.

---

## 15. A-L verification summary

| Letter | Area | Result |
| --- | --- | --- |
| A | Scope delivered | 38-collection accounting, 37 mappings, source verification, staging load with `id_map`, quarantine, reconciliation, signed report, CLI, real fixture, 52 tests, docs. |
| B | Functional correctness | **PASS** locally; 490 backend tests pass; real-fixture dry-run and committed staging both pass all 12 checks. |
| C | Authorization correctness | **N/A for WP-10**; no HTTP route or permission surface was added. |
| D | Lifecycle correctness | **PASS**; dry-run rolls back, commit persists, repeated import is refused, cleanup removes workspace/templates/aliases. |
| E | Data-integrity safety | **PASS**; checksums verified, IDs accounted for, no dangling FKs, no cross-tenant rows, no fabricated relationships. |
| F | Concurrency / idempotency | **PASS**; `id_map` uniqueness makes a repeated committed run deterministic; refused runs roll back. |
| G | Audit integration | **PASS for the ETL artifact**; the signed report records source identity, quarantine, accounting, checks, and staging identity. No domain audit row is emitted by this internal tool. |
| H | Workspace isolation | **PASS**; all rows are written under staging; source workspace id is provenance only; cross-tenant check passes. |
| I | Preservation | **PASS**; frontend 214/214, schema v8, storage key, IDs, relationships, local adapter, and user data unchanged. |
| J | Quality gates | **PASS**; Ruff format/lint, mypy, `alembic check`, frontend lint/build pass. |
| K | Not run / not claimed | GitHub Actions, E2E/Playwright/axe/device/viewport, frontend HTTP adapter, dual-run shadow, cutover, production migration, object storage. |
| L | Readiness | **NOT READY**; WP-11, WP-12, and Phase 9 remain. |
