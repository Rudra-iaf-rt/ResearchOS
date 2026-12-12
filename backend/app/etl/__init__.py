"""WP-10 v8 workspace migration tooling.

The package is deliberately internal: it has no FastAPI router and no public
HTTP surface. It verifies a real exported backup, loads it into a dedicated
staging workspace, reconciles ids/counts/references, and writes a signed report.
"""

from __future__ import annotations

from app.etl.reconcile import Reconciliation, TargetPlan, reconcile
from app.etl.report import REPORT_KIND, build_report, verify_report
from app.etl.service import (
    ETL_OPERATOR_EMAIL,
    ETL_OPERATOR_ID,
    EtlRunResult,
    EtlStateError,
    cleanup_staging,
    run_etl,
)
from app.etl.source import EtlSourceError, PreparedSource, prepare_backup, prepare_source
from app.etl.spec import EXCLUDED_COLLECTIONS, FULL_BACKUP_COLLECTIONS, MAPPINGS, mapping_for
from app.etl.transform import EtlContext, QuarantineRecord, validate_source

__all__ = [
    "ETL_OPERATOR_EMAIL",
    "ETL_OPERATOR_ID",
    "EXCLUDED_COLLECTIONS",
    "EtlContext",
    "EtlRunResult",
    "EtlSourceError",
    "EtlStateError",
    "FULL_BACKUP_COLLECTIONS",
    "MAPPINGS",
    "PreparedSource",
    "QuarantineRecord",
    "REPORT_KIND",
    "Reconciliation",
    "TargetPlan",
    "build_report",
    "cleanup_staging",
    "mapping_for",
    "prepare_backup",
    "prepare_source",
    "reconcile",
    "run_etl",
    "validate_source",
    "verify_report",
]
