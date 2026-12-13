# WP-11 Performance, Load, Soak and Failure Testing

Rehearsal date: December 13, 2026 (IST).

## Environment and workload

- Dedicated PostgreSQL 16 Alpine container bound to loopback, capped at two logical CPUs and 1 GiB. The local Uvicorn process used the restricted PostgreSQL runtime login, with startup role validation enabled. The pool had four base connections, four overflow connections and a five-second checkout timeout.
- Two synthetic workspaces started with 100 generated projects each. Eight HTTP clients were split evenly across the workspaces. Reads rotated through pages 1–4 of the project list at 25 rows per page. Each successful write batch created five projects atomically.
- The read and write profiles were unpaced for 20 seconds apiece. The approved mixed soak ran for five minutes with approximately 80% reads and 20% batch writes, paced to at most four starts per second per client. The single-origin harness disabled application rate limiting for these runs.
- The load harness measures client-side latency and samples API pool metrics roughly once per second. Throughput counts successful responses. Invalid HTTP statuses and unexpected payload sizes count as errors. The approved soak limits were p95 below 1,000 ms and unexpected errors below 1%.

## Finding and correction

The first attempt failed while seeding with the restricted runtime role. PostgreSQL denied an idempotency-ledger insert because its connection lacked the active workspace setting. Committing the old session setup released its physical connection back to the pool before the API mutation started. The workspace setting could also remain on that released connection. The request session now sets a transaction-local workspace on each outer transaction's actual connection. PostgreSQL clears the setting at commit or rollback. The first full regression run found that the new workspace query ran before sync could set repeatable-read isolation. Both sync routes now use a snapshot session that sets transaction isolation before the workspace query. A direct check using the restricted runtime role returned a snapshot and cursor in both workspaces. A regression test forces the request onto a different physical connection after commit and checks both scope restoration and pool isolation.

## Load and soak results

| Profile | Duration | Requests | Successful req/s | p50 | p95 | p99 | Unexpected errors |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Page reads | 20.05 s | 1,294 | 64.55 | 100.91 ms | 162.75 ms | 242.91 ms | 0 |
| Five-project batch writes | 20.21 s | 399 | 19.74 | 356.02 ms | 462.06 ms | 509.99 ms | 0 |
| Mixed soak | 300.19 s | 9,481 | 31.58 | 38.46 ms | 165.39 ms | 274.73 ms | 0 |

The mixed soak passed both approved limits. Its traffic covered the regular read and write session path. The later snapshot-session correction was verified separately by the sync regression, restricted-role and Chrome checks. It completed 7,584 page reads and 1,897 successful batches, creating 9,485 synthetic projects. The write-only profile created 1,995 projects, approximately 98.7 per second. All three phases reached 8 of 8 checked-out connections and used all four overflow connections at sampled peaks. Across 319 pool samples there were no sampling errors or reported pool timeouts. Two point-in-time samples during the soak showed 48–69 MiB of database memory and approximately 49–56% Docker-reported CPU. Those samples do not establish peak resource usage or production capacity.

## Recovery results

| Scenario | Observation |
| --- | --- |
| API process restart | A health request failed to connect while the process was stopped. Readiness returned 200 within 3.847 s of launch. The duplicate batch replay returned the original result. |
| PostgreSQL restart | After stop completed, API readiness returned 503 in 5.007 s. Liveness stayed at 200. Readiness returned 200 within 0.349 s after the fixed-port Docker start command returned. The duplicate batch returned the original result, exactly one matching project persisted, and a new write returned 200. |
| Connection exhaustion | PostgreSQL integration tests forced checkout timeout, overflow, and readiness 503 with liveness healthy, then verified recovery after a connection was returned. |
| Connection loss and stale edit | Real Chrome intercepted the batch request with a connection failure, preserved the draft, and saved it after the route was restored. The same flow handled a 409. A separate two-browser run verified workspace isolation across reloads. |
| Lost or delayed response | Client tests modeled a committed request with a lost acknowledgement, checked identical-key retries, and exercised a delayed request beyond its deadline. |
| Worker interruption and outbox retry | Integration tests rolled back an interrupted worker's claim, verified that a replacement could claim the row, and covered retry backoff and dead-letter handling. |
| Database storage failure | An injected PostgreSQL disk-full SQLSTATE `53100` on the second project insert rolled back both projects. Removing the fault and retrying the original key produced exactly two projects. |
| Browser storage quota | Journal and transport tests injected a localStorage quota exception and verified that the client retained or recovered the committed batch. |
| Partial legacy migration | Synthetic ETL tests verified that a reconciliation failure rolled back its commit and that duplicate source IDs were quarantined. |
| First restart attempt | The first container used a randomly published host port. Docker assigned it a different port on start, so the API timed out while probing its old endpoint. The recovery rerun used a fresh container with a fixed loopback port. The harness now requires that configuration. |

## Verification and approval

- Python lint and format checks passed. Mypy passed for 140 files.
- The targeted PostgreSQL regression suite passed all 30 checks. The full backend rerun passed all 643 checks with the restricted-role and disposable migration tests enabled.
- Cutover unit tests passed 49 checks across the client, transport and journal. Chrome passed both the failure-recovery and two-browser workspace tests.
- Scope was disposable, local infrastructure with generated records. Worker interruption, storage exhaustion and lost replies used controlled fault injection. The load numbers apply to this host and workload. The report requests WP-11 approval before WP-12.

## Reproduction

The following PowerShell commands create a fresh, loopback-only test instance. The credentials and identifiers are synthetic fixtures. Use a distinct container name on each run to start with an empty dataset.

```powershell
$db = 'researchos-wp11-db-replay'
$dbPort = 25471 # Choose an unused local port.
docker run -d --name $db --label researchos.test=wp11 --cpus 2 --memory 1g -p "127.0.0.1:${dbPort}:5432" -e POSTGRES_DB=researchos_wp11_test -e POSTGRES_PASSWORD=wp11_fixture_only postgres:16-alpine
docker exec $db pg_isready -h 127.0.0.1 -U postgres -d researchos_wp11_test # Wait for acceptance before proceeding.
docker exec $db psql -U postgres -d researchos_wp11_test -v ON_ERROR_STOP=1 -c "CREATE ROLE wp11_runtime LOGIN PASSWORD 'wp11_runtime_fixture';"
$endpoint = docker port $db 5432/tcp
$env:RESEARCHOS_DATABASE_URL = "postgresql+psycopg://postgres:wp11_fixture_only@$endpoint/researchos_wp11_test"
$env:RESEARCHOS_ENVIRONMENT = 'development'
$env:RESEARCHOS_DEV_PRINCIPAL_ENABLED = 'true'
$env:RESEARCHOS_DEV_WORKSPACE_ID = '0192f5c0-0000-7000-8000-000000000002'
$env:RESEARCHOS_DEV_WORKSPACE_IDS = '["0192f5c0-0000-7000-8000-000000000002","0192f5c0-0000-7000-8000-000000000003"]'
Push-Location backend
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m app.db.roles wp11_runtime --seed-development
.venv/Scripts/python.exe scripts/performance_rehearsal.py $db "$env:TEMP/wp11-evidence.json"
$env:RESEARCHOS_TEST_DATABASE_URL = $env:RESEARCHOS_DATABASE_URL
$env:RESEARCHOS_RUNTIME_TEST_DATABASE_URL = "postgresql+psycopg://wp11_runtime:wp11_runtime_fixture@$endpoint/researchos_wp11_test"
docker exec $db createdb -U postgres researchos_wp11_migration
$env:RESEARCHOS_MIGRATION_TEST_DATABASE_URL = "postgresql+psycopg://postgres:wp11_fixture_only@$endpoint/researchos_wp11_migration"
.venv/Scripts/python.exe -m pytest -q --tb=short
Pop-Location
npm.cmd test -- src/services/cutover/client.test.ts src/services/cutover/transport.test.ts src/services/cutover/journal.test.ts
$env:Path = "$(Resolve-Path backend/.venv/Scripts);$env:Path"
$env:RESEARCHOS_E2E_DATABASE_URL = "postgresql+psycopg://postgres:wp11_fixture_only@$endpoint/researchos_wp11_e2e"
$env:RESEARCHOS_E2E_API_PORT = '28011'
$env:RESEARCHOS_E2E_WEB_PORT = '25174'
$env:RESEARCHOS_E2E_OTHER_WEB_PORT = '25175'
$env:RESEARCHOS_E2E_LOCAL_WEB_PORT = '25176'
python backend/scripts/prepare_e2e_database.py
npx.cmd playwright test --project=chrome-cutover e2e/cutover-recovery.spec.ts e2e/workspace-sync.spec.ts
docker stop $db
```

