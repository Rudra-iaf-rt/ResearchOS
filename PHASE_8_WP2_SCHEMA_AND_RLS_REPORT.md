# Phase 8 WP-2 - Schema and RLS Report

Date: **December 7, 2026**
Status: **Implemented and verified locally. Awaiting explicit WP-3 approval. Backend readiness: NOT READY.**

---

## 1. Scope

WP-2 delivers the relational schema and tenant isolation only:

- 44 PostgreSQL application tables from `DOMAIN_MODEL_AND_DATABASE_MAPPING.md`.
- Mandatory tenancy, audit, version, and soft-delete columns on every tenant table.
- Foreign keys for typed relationships.
- `id_map` legacy ID aliases for ETL and dual-run.
- System-template global exception.
- RLS enabled and forced on 39 tenant tables and `templates`.
- Reversible Alembic migrations and schema/RLS integration tests.

Out of scope: domain HTTP routes, authentication, tenancy middleware, permissions, audit/outbox, jobs, ETL, dual-run, shadow mode, cutover.

---

## 2. Tables

| Group | Tables |
| --- | --- |
| Identity | `users`, `workspaces`, `workspace_members`, `member_invitations`, `user_preferences`, `id_map` |
| Projects | `projects`, `project_members`, `tasks`, `milestones` |
| Knowledge | `notebooks`, `notebook_entries`, `papers`, `files`, `folders`, `citations` |
| Reasoning | `experiments`, `experiment_runs`, `hypotheses`, `hypothesis_evidence`, `decisions`, `snapshots`, `artifact_versions` |
| Graph | `graph_nodes`, `graph_edges` |
| Collaboration | `shares`, `share_links`, `share_invitations`, `comments`, `reviews` |
| Activity | `activity_events`, `research_log_entries`, `notifications` |
| Templates | `templates` |
| Integrations | `integrations`, `integration_sync_jobs`, `integration_external_records`, `api_keys`, `webhooks`, `webhook_deliveries` |
| Data jobs | `import_jobs`, `export_jobs`, `backup_manifests` |
| Trash | `trash_items` |

Count: 44 application tables. The database also contains `alembic_version`.

---

## 3. Tenant contract

Every tenant table has:

`id`, `workspace_id`, `created_at`, `created_by`, `updated_at`, `updated_by`, `version`, `deleted_at`, `deleted_by`.

- `workspace_id` is `NOT NULL`, indexed, and references `workspaces(id)` with `ON DELETE CASCADE`.
- `created_by`, `updated_by`, and `deleted_by` reference `users(id)` with `ON DELETE SET NULL`.
- `version` defaults to 1.
- `created_at`/`updated_at` default to `now()`.
- IDs are UUIDv7 in application code, with `gen_random_uuid()` as a raw-SQL fallback.

---

## 4. RLS

Policies are named `tenant_isolation` and compare `workspace_id` with:

```sql
NULLIF(current_setting('app.workspace_id', true), '')::uuid
```

- 39 tenant tables: `USING` and `WITH CHECK` both require the active workspace.
- `templates`: `USING` allows `workspace_id IS NULL` for system templates; `WITH CHECK` requires the active workspace.
- RLS is both enabled and forced.
- A missing setting yields NULL, so no tenant rows are visible.
- The compose `researchos` user is a superuser and bypasses RLS; the test uses a non-superuser role to prove enforcement.

---

## 5. Migrations

| Revision | Purpose |
| --- | --- |
| `2d5f833c0997` | Initial schema, indexes, foreign keys, check constraints |
| `8f1c2b7a4d90` | RLS enablement and `tenant_isolation` policies |

Verified commands:

```bash
alembic upgrade head
alembic downgrade base
alembic upgrade head
alembic check
```

All exit 0; `alembic check` reports no drift.

---

## 6. Tests

| Gate | Result |
| --- | --- |
| Backend unit | **39 passed / 45 skipped** without a test database |
| Backend integration | **46 passed** against PostgreSQL 16 |
| Schema columns | 39 parametrized tenant-table checks pass |
| RLS state | 40 tables enabled + forced, one policy each |
| Cross-workspace denial | Select, insert, update, delete denied for the test role |
| System templates | Global template readable; global insert denied |
| Foreign keys | Missing workspace and missing project rejected |
| Audit defaults | `version = 1`, timestamps set, `deleted_at` null |
| Ruff lint/format | Pass |
| mypy strict | Pass, 44 files |
| Frontend tests | **214 passed / 214** |
| Frontend lint/build | Pass; chunk-size warning only |

The RLS test creates and drops `researchos_rls_test`; it does not persist a production role.

---

## 7. CI

`.github/workflows/ci.yml` now runs, in the `backend-database` job:

1. `alembic upgrade head`.
2. `alembic downgrade base`.
3. `alembic upgrade head`.
4. `alembic check`.
5. `alembic current`.
6. `pytest -m integration -q`.

The workflow has been parsed locally but has **not** run on GitHub.

---

## 8. Limitations

- No domain HTTP endpoints, authentication, tenancy middleware, permissions, or audit/outbox.
- No ETL or dual-run; the local app remains authoritative.
- The local compose database user is a superuser; production must use a non-superuser role.
- `app.workspace_id` is not yet set by the application; WP-3 owns that.
- E2E, Playwright, axe, and viewport tests remain uninstalled and unclaimed.
- GitHub Actions has not executed.

---

## 9. Preservation

- Frontend source and all 214 tests unchanged.
- Storage key `researchos.demo.db.v1` unchanged.
- Schema v8 and the v1 -> ... -> v8 migration history unchanged.
- IDs, relationships, local adapter, and user data unchanged.
- No test was weakened or skipped, and no dependency gate was removed.

---

## 10. Traceability

| WP-2 requirement | Evidence |
| --- | --- |
| Tables from the mapping | 44 models, `2d5f833c0997` |
| Tenancy/audit/version columns | `TenantMixin`, parametrized column test |
| RLS | `8f1c2b7a4d90`, RLS state and denial tests |
| FK constraints | Typed FKs, dangling-reference tests |
| `id_map` | `id_map` table and unique legacy alias |
| Reversible migrations | downgrade base -> upgrade head verification |
| Migration drift gate | `alembic check` |
| CI | `.github/workflows/ci.yml` backend-database job |

---

## 11. Approval

WP-2 is complete. Work stops here.

**Requested decision:** approve WP-2 and authorize WP-3 (identity and tenancy middleware). WP-3 must not begin without explicit approval.
