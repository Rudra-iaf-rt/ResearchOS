"""Command line entry point for the WP-10 ETL dry-run.

Examples::

    python -m app.etl.cli --backup path/to/backup.json --report report.json
    python -m app.etl.cli --backup path/to/backup.json --commit --report report.json

A dry-run is the default. It performs the complete load and reconciliation in a
single transaction, then rolls it back. A passing ``--commit`` leaves the staging
workspace in place. Reuse ``--staging-id`` across dry-run and commit to keep
target identifiers stable and prevent a duplicate committed load.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.session import build_engine
from app.etl.report import verify_report
from app.etl.service import EtlRunResult, EtlStateError, run_etl
from app.etl.source import EtlSourceError, prepare_backup


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.etl.cli",
        description="Verify and load a complete v8 workspace backup into staging.",
    )
    parser.add_argument("--backup", required=True, type=Path, help="Path to a v8 backup JSON file.")
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("etl_report.json"),
        help="Where to write the signed report (default: etl_report.json).",
    )
    parser.add_argument(
        "--commit",
        action="store_true",
        help="Commit the staging workspace instead of rolling it back.",
    )
    parser.add_argument("--workspace-name", help="Override the staging workspace name.")
    parser.add_argument("--workspace-slug", help="Override the staging workspace slug prefix.")
    parser.add_argument("--staging-id", type=UUID, help="Stable checkpoint ID for a staged load.")
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Only write the report; do not print the summary JSON.",
    )
    return parser


def _summary(result: EtlRunResult) -> dict[str, Any]:
    return {
        "mode": result.mode,
        "passed": result.passed,
        "workspaceId": str(result.workspace_id),
        "workspaceSlug": result.workspace_slug,
        "checks": result.reconciliation.checks,
        "failures": result.reconciliation.failures,
        "quarantine": result.report.get("quarantine", {}),
    }


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = Settings()
    try:
        prepared = prepare_backup(args.backup)
    except EtlSourceError as exc:
        print(f"ETL source rejected: {exc}", file=sys.stderr)
        return 2

    engine = build_engine(settings)
    try:
        with Session(engine) as session:
            try:
                result = run_etl(
                    session,
                    prepared,
                    settings,
                    commit=args.commit,
                    workspace_name=args.workspace_name,
                    workspace_slug=args.workspace_slug,
                    source_file=str(args.backup),
                    staging_id=args.staging_id,
                )
            except (EtlSourceError, EtlStateError) as exc:
                print(f"ETL failed: {exc}", file=sys.stderr)
                return 3
    finally:
        engine.dispose()

    assert verify_report(result.report, settings.backup_signing_key)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(result.report, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    if not args.quiet:
        print(json.dumps(_summary(result), indent=2, ensure_ascii=False, default=str))
    print(f"Signed report: {args.report}", file=sys.stderr)
    if not result.passed:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover - module execution
    raise SystemExit(main())
