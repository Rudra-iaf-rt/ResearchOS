"""Fail-loud deployment checks (WP-6 / E-3, E-9).

Settings construction stays permissive so tooling and tests can import and
inspect a production configuration. These checks run at application startup,
where a misconfigured production process must refuse to serve rather than
silently downgrade a security or retention guarantee.
"""

from __future__ import annotations

from app.core.config import Settings


def validate_deployment(settings: Settings) -> None:
    """Raise ``RuntimeError`` when a production deployment is unsafe."""
    if not settings.is_production:
        return

    if settings.uses_development_backup_key:
        raise RuntimeError(
            "RESEARCHOS_BACKUP_SIGNING_KEY must be set to a non-development value in production"
        )

    if not settings.trusted_hosts:
        raise RuntimeError(
            "RESEARCHOS_TRUSTED_HOSTS must list every hostname this deployment serves in "
            "production; the Host header would otherwise be unvalidated"
        )

    if not settings.background_jobs_enabled and not settings.background_jobs_external:
        raise RuntimeError(
            "Background jobs are disabled. Retention (E-9) would never run. Set "
            "RESEARCHOS_BACKGROUND_JOBS_ENABLED=true on the worker process, or set "
            "RESEARCHOS_BACKGROUND_JOBS_EXTERNAL=true on a web process that depends on a "
            "separate worker deployment"
        )


__all__ = ["validate_deployment"]
