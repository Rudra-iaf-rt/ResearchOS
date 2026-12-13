# Database recovery runbook

## Choose the recovery point

Record the incident time, last verified transaction, PostgreSQL major version,
database revision, and backup identifier. Confirm the recovery objective with
the data owner. Preserve the current database and available WAL. Stop or drain
writers through the approved maintenance procedure before any planned switch.
Use a separate target for every trial restore.

### Logical archive

Use the PostgreSQL client tools compatible with the source. Obtain the
rotation-controlled connection settings outside the command line. For the
commands below, configure the shell environment or PostgreSQL service aliases
to point to the verified source and a new isolated restore target. Check endpoint
identity, permissions and free space before proceeding.

```bash
pg_dump --dbname=service=researchos_source --format=custom --file=researchos.dump
pg_restore --list researchos.dump
pg_restore --dbname=service=researchos_restore --exit-on-error --single-transaction researchos.dump
```

An archive may reference roles or extensions that must exist on the trial
target. Provision and verify the migration owner and runtime access from the
secure deployment configuration. Keep an access-controlled checksum and the
archive inventory with the backup. Create a fresh isolated database for each
retry so partial results from a prior rehearsal cannot distort validation.

### Point-in-time recovery

A physical base backup and a continuous archive of WAL from that backup are
required. Verify the archive continuity and recovery target before using the
environment's PostgreSQL recovery procedure on an isolated cluster. The
logical archive above supports a snapshot restore. PITR and WAL recovery need
an environment-specific drill before use. [PostgreSQL continuous archiving](https://www.postgresql.org/docs/16/continuous-archiving.html)

## Verify before switching

1. Compare the expected Alembic revision, table counts, and representative
   workspace checksums against the source evidence. Check both live rows and
   tombstones, audit history, outbox and ID mappings.
2. Connect with the actual non-owner runtime role. Verify readiness and that
   a representative workspace read is scoped correctly. Confirm unauthorized
   access is rejected and audit append-only protections still apply.
3. Rehearse one synthetic write and its audit event. Verify checkpoint,
   idempotency and outbox recovery without sending real external deliveries.
4. Obtain approval before changing live connection settings. Retain the old
   database for rollback and record the recovery point and integrity checks.

The December 13, 2026 rehearsal restored a logical archive into a new
synthetic database at revision `e6f2c8a4d901`. Counts and ordered-row SHA-256
hashes matched for 49 tables. Readiness, a batch write and replay,
cross-workspace denial, and snapshot cursor issuance passed as the restricted
runtime role. The archive contained no outbox or ID-map rows. Keep WAL/PITR
qualification separate from this result.

Logical dump and restore behavior follows the PostgreSQL utility documentation.
[PostgreSQL logical dumps](https://www.postgresql.org/docs/16/backup-dump.html) · [pg_restore](https://www.postgresql.org/docs/16/app-pgrestore.html)
