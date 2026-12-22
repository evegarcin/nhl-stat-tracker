"""Command-line entry point: python -m nhl_tracker build."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from . import __version__
from .clean import load_clean_data
from .database import write_database
from .download import download_all
from .validation import build_validation_report, write_report

LOGGER = logging.getLogger("nhl_tracker")


def _mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def run_build(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    data_dir = Path(args.data_dir)
    raw_dir = data_dir / "raw"
    db_path = Path(args.db) if args.db else data_dir / "nhl.db"
    report_path = data_dir / "clean_report.json"

    manifest = download_all(raw_dir, refresh=args.refresh, delay=args.delay)
    clean_data = load_clean_data(raw_dir, manifest)
    report = build_validation_report(clean_data)
    summary = write_database(clean_data, db_path)
    report["database"] = summary
    write_report(report, report_path)

    season_dim = clean_data.tables["seasons"]
    in_progress = season_dim.loc[season_dim["is_complete"] == 0, "season_label"].tolist()
    complete_count = int((season_dim["is_complete"] == 1).sum())
    print()
    print("NHL Stat Tracker — build complete")
    print(
        f"Seasons: {season_dim['season_label'].iloc[0]} to "
        f"{season_dim['season_label'].iloc[-1]} "
        f"({complete_count} complete, {len(in_progress)} in progress"
        + (f": {', '.join(in_progress)}" if in_progress else "")
        + ")"
    )
    for table, count in summary["tables"].items():
        print(f"  {table:<16} {count:>9,} rows")
    print(f"Views: {', '.join(summary['views'])}")
    print(f"Database: {db_path} ({_mb(summary['bytes'])})")
    passed = sum(1 for check in report["checks"] if check["passed"])
    print(f"Checks: {passed}/{len(report['checks'])} passed")
    if report["warnings"]:
        print(f"Warnings/notes: {len(report['warnings'])} (see {report_path})")
    print(f"Report: {report_path}")
    if not report["all_checks_passed"]:
        failed = [c["name"] for c in report["checks"] if not c["passed"]]
        print("FAILED CHECKS: " + "; ".join(failed))
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m nhl_tracker",
        description="Build a local SQLite database from MoneyPuck's season-summary data.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser(
        "build", help="Download (or reuse cached) raw files, clean, validate, and build SQLite."
    )
    build.add_argument(
        "--refresh",
        action="store_true",
        help="Re-download every raw file even if the cached manifest is valid.",
    )
    build.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="Seconds to wait between network requests (default: 2.0).",
    )
    build.add_argument(
        "--data-dir",
        default="data",
        help="Directory for raw/, nhl.db, and clean_report.json (default: data).",
    )
    build.add_argument(
        "--db",
        default=None,
        help="Optional SQLite path (default: <data-dir>/nhl.db).",
    )
    build.set_defaults(func=run_build)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
