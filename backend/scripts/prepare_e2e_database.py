"""Prepare the isolated database used by the browser cutover E2E test.

The live ``researchos`` database is never created, migrated, or touched. Only a
database whose name contains ``e2e`` (or ``test``) is accepted, so pointing this
script at production data fails fast.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import psycopg
from psycopg import sql

DEFAULT_URL = "postgresql+psycopg://researchos:researchos@localhost:55432/researchos_wp4_e2e"
BACKEND_DIR = Path(__file__).resolve().parents[1]
PROTECTED_NAMES = frozenset({"researchos", "postgres", "template0", "template1"})


def main() -> int:
    database_url = os.environ.get("RESEARCHOS_E2E_DATABASE_URL", DEFAULT_URL)
    plain = database_url.replace("postgresql+psycopg://", "postgresql://", 1)
    parts = urlsplit(plain)
    name = parts.path.lstrip("/")

    if not name or ("e2e" not in name and "test" not in name):
        raise SystemExit(
            "refusing to prepare a database whose name does not contain 'e2e' or 'test'"
        )
    if name in PROTECTED_NAMES:
        raise SystemExit(f"refusing to prepare protected database {name!r}")

    admin = urlunsplit((parts.scheme, parts.netloc, "/postgres", "", ""))
    with psycopg.connect(admin, autocommit=True) as connection:
        exists = connection.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (name,)
        ).fetchone()
        if exists:
            print(f"database {name!r} already exists")
        else:
            connection.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
            print(f"created database {name!r}")

    env = dict(os.environ, RESEARCHOS_DATABASE_URL=database_url)
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR,
        env=env,
        check=True,
    )
    print(f"database {name!r} is at head")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
