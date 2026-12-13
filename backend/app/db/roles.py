"""Provision and verify the isolated PostgreSQL application login.

Run the grants after migrations using the database owner. Password creation and
rotation are handled by the database administrator.
"""

from __future__ import annotations

from argparse import ArgumentParser

from sqlalchemy import Connection, create_engine, text

from app import models  # noqa: F401 - register tables before provisioning
from app.core.config import AppEnvironment, get_settings
from app.db.base import Base
from app.db.bootstrap import ensure_dev_identity


def verify_runtime_role(connection: Connection, role: str | None = None) -> None:
    """Reject role ownership, administrative privileges and role memberships."""
    eligible = connection.execute(
        text("""
            SELECT rolcanlogin
                AND NOT (rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb OR rolreplication)
                AND NOT has_database_privilege(oid, current_database(), 'CREATE')
                AND NOT has_schema_privilege(oid, 'public', 'CREATE')
                AND NOT EXISTS (SELECT 1 FROM pg_auth_members WHERE member = pg_roles.oid)
                AND NOT EXISTS (
                    SELECT 1 FROM pg_class
                    JOIN pg_namespace ON relnamespace = pg_namespace.oid
                    WHERE relowner = pg_roles.oid AND nspname = 'public'
                )
            FROM pg_roles
            WHERE rolname = COALESCE(:role, current_user)
        """),
        {"role": role},
    ).scalar_one_or_none()
    if eligible is not True:
        raise RuntimeError("The API database login must be an isolated, non-owner runtime role.")


def grant_runtime_access(connection: Connection, role: str) -> None:
    """Grant schema access and runtime DML on registered, RLS-protected tables."""
    verify_runtime_role(connection, role)
    forced_tables = set(
        connection.execute(
            text("""
        SELECT relname
        FROM pg_class JOIN pg_namespace ON relnamespace = pg_namespace.oid
        WHERE nspname = 'public' AND relrowsecurity AND relforcerowsecurity
    """)
        ).scalars()
    )
    tenant_tables = {
        table.name for table in Base.metadata.tables.values() if "workspace_id" in table.c
    }
    if missing := tenant_tables - forced_tables:
        raise RuntimeError(f"Missing forced RLS: {', '.join(sorted(missing))}")

    quote = connection.dialect.identifier_preparer.quote_identifier
    grantee = quote(role)
    connection.exec_driver_sql(f"GRANT USAGE ON SCHEMA public TO {grantee}")
    connection.exec_driver_sql(f"GRANT SELECT ON public.workspaces TO {grantee}")
    for table in sorted(tenant_tables):
        privileges = "SELECT, INSERT"
        if table != "audit_events":
            privileges += ", UPDATE, DELETE"
        connection.exec_driver_sql(f"GRANT {privileges} ON public.{quote(table)} TO {grantee}")


def main() -> None:
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("role", help="Name of the existing restricted application login")
    parser.add_argument("--seed-development", action="store_true", help="Seed local demo identity")
    options = parser.parse_args()
    settings = get_settings()
    if options.seed_development and settings.environment is not AppEnvironment.DEVELOPMENT:
        parser.error("--seed-development requires the development environment")
    engine = create_engine(settings.database_url, hide_parameters=True)
    try:
        with engine.begin() as connection:
            grant_runtime_access(connection, options.role)
        if options.seed_development and not ensure_dev_identity(engine, settings):
            raise RuntimeError("Could not seed the development identity. Check its settings.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
