"""Command-line entry point: build the database and generate the insights report."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from . import __version__
from .analysis import build_player_season_analysis
from .clean import load_clean_data
from .database import write_database
from .download import download_all
from .draft_bios import (
    DRAFT_BIO_COLUMNS,
    download_historical_bios,
    enrich_draft_picks_with_bios,
    load_historical_bios,
    resolve_remaining_draft_birth_dates,
)
from .insights import write_insights_report
from .model_report import (
    DEFAULT_REPORT_PATH as DEFAULT_MODEL_REPORT_PATH,
    run_prediction_pipeline,
)
from .nhl_draft import (
    DRAFT_COLUMNS,
    download_draft_picks,
    load_draft_picks,
    match_draft_picks,
)
from .nhl_players import (
    PLAYER_COLUMNS,
    download_player_details,
    fill_missing_bio_fields,
    load_player_details,
)
from .playoffs import run_playoff_pipeline
from .team_analysis import run_team_analysis_pipeline
from .update import UpdateManager, run_update
from .validation import build_validation_report, write_report

LOGGER = logging.getLogger("nhl_tracker")
DEFAULT_REPORT_PATH = Path("reports/breakout_rookie_report.md")


def _mb(num_bytes: int) -> str:
    return f"{num_bytes / (1024 * 1024):.1f} MB"


def _resolve_draft_and_bios(
    clean_data,
    raw_dir: Path,
    *,
    refresh: bool,
    nhl_delay: float,
    nhl_bios_delay: float = 0.3,
) -> tuple[dict, dict]:
    """Fetch/link NHL draft picks and enrich bios where needed."""
    draft_manifest = download_draft_picks(
        raw_dir / "nhl_draft", refresh=refresh, delay=nhl_delay
    )
    picks, draft_meta = load_draft_picks(raw_dir / "nhl_draft", draft_manifest)

    players = clean_data.tables["players"]
    missing_bio_ids = (
        players.loc[
            players["birth_date"].isna() | players["birth_year"].isna(), "player_id"
        ]
        .astype(int)
        .tolist()
    )
    player_manifest = download_player_details(
        raw_dir / "nhl_players", missing_bio_ids, refresh=refresh, delay=nhl_delay
    )
    details, details_meta = load_player_details(raw_dir / "nhl_players", player_manifest)
    clean_data.tables["players"] = fill_missing_bio_fields(players, details)

    match_report: dict = {}
    matched_picks = picks
    for _ in range(6):
        matched_picks, match_report = match_draft_picks(
            clean_data.tables["players"], picks, details
        )
        detailed_ids = set(details["player_id"].astype(int)) if len(details) else set()
        unavailable_ids = {
            int(k) for k in player_manifest.get("unavailable", {}) if str(k).isdigit()
        }
        pending = [
            int(pid)
            for pid in match_report["needs_review_ids"]
            if int(pid) not in detailed_ids and int(pid) not in unavailable_ids
        ]
        if not pending:
            break
        LOGGER.info(
            "Verifying %d ambiguous/unmatched draft candidate(s) via NHL player details",
            len(pending),
        )
        player_manifest = download_player_details(
            raw_dir / "nhl_players", pending, refresh=False, delay=nhl_delay
        )
        details, details_meta = load_player_details(
            raw_dir / "nhl_players", player_manifest
        )
        clean_data.tables["players"] = fill_missing_bio_fields(
            clean_data.tables["players"], details
        )
    else:
        # The last loop iteration fetched new details; recompute against them.
        matched_picks, match_report = match_draft_picks(
            clean_data.tables["players"], picks, details
        )

    # Historical NHL stats bios cover drafts outside MoneyPuck's 2008-09+ window.
    # Fill linked-player dates first, then exact draft-key matches, then use
    # NHL.com search + landing pages for picks who never appeared in an NHL game.
    latest_season = int(clean_data.tables["seasons"]["season"].max())
    bios_manifest = download_historical_bios(
        raw_dir / "nhl_bios",
        min_start_year=1967,
        max_start_year=latest_season,
        refresh=refresh,
        delay=nhl_bios_delay,
    )
    bios, bios_meta = load_historical_bios(raw_dir / "nhl_bios", bios_manifest)
    matched_picks, draft_bios_report = enrich_draft_picks_with_bios(
        matched_picks, bios, clean_data.tables["players"]
    )
    matched_picks, search_report = resolve_remaining_draft_birth_dates(
        matched_picks,
        raw_dir / "nhl_bios",
        raw_dir / "nhl_players",
        refresh=refresh,
        max_workers=4,
        delay=min(float(nhl_bios_delay), 0.25),
    )
    draft_bios_report["search_landing"] = search_report
    draft_bios_report["picks_with_birth_date"] = search_report.get(
        "picks_with_birth_date", draft_bios_report.get("picks_with_birth_date")
    )
    draft_bios_report["picks_missing_birth_date"] = search_report.get(
        "picks_missing_birth_date", draft_bios_report.get("picks_missing_birth_date")
    )
    draft_bios_report["birth_date_coverage_pct"] = search_report.get(
        "birth_date_coverage_pct", draft_bios_report.get("birth_date_coverage_pct")
    )
    draft_bios_report["first_round_with_birth_date"] = search_report.get(
        "first_round_with_birth_date",
        draft_bios_report.get("first_round_with_birth_date"),
    )
    draft_bios_report["first_round_missing_birth_date"] = search_report.get(
        "first_round_missing_birth_date",
        draft_bios_report.get("first_round_missing_birth_date"),
    )
    draft_bios_report["first_round_coverage_pct"] = search_report.get(
        "first_round_coverage_pct",
        draft_bios_report.get("first_round_coverage_pct"),
    )
    draft_bios_report["sources"] = search_report.get(
        "sources", draft_bios_report.get("sources")
    )
    # Reload the landing-detail table so the database includes any search-index
    # candidates fetched while resolving the remaining draft picks.
    details, details_meta = load_player_details(raw_dir / "nhl_players")

    clean_data.tables["draft_picks"] = matched_picks[
        DRAFT_COLUMNS
        + ["player_id", "match_method"]
        + DRAFT_BIO_COLUMNS
    ].copy()
    clean_data.tables["nhl_player_details"] = details[PLAYER_COLUMNS].copy()
    clean_data.extras = {
        "draft_meta": draft_meta,
        "draft_match_report": match_report,
        "draft_bios_report": draft_bios_report,
        "draft_bios_meta": bios_meta,
        "player_details_meta": details_meta,
    }
    return matched_picks, match_report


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
    insights_path = Path(args.report) if args.report else None

    # 1. MoneyPuck raw data (cached; exported parquet/CSV untouched).
    mp_manifest = download_all(raw_dir, refresh=args.refresh, delay=args.delay)
    clean_data = load_clean_data(raw_dir, mp_manifest)

    # 2. NHL.com draft picks + targeted player-detail enrichment + matching.
    matched_picks, _ = _resolve_draft_and_bios(
        clean_data,
        raw_dir,
        refresh=args.refresh,
        nhl_delay=args.nhl_delay,
        nhl_bios_delay=getattr(args, "nhl_bios_delay", 0.3),
    )

    # 3. Analysis table and validation.
    analysis = build_player_season_analysis(clean_data, matched_picks)
    clean_data.tables["player_season_analysis"] = analysis
    report = build_validation_report(clean_data)

    # 4. SQLite database, then the Markdown insights report from that database.
    summary = write_database(clean_data, db_path)
    insights_summary = None
    if insights_path is not None:
        insights_summary = write_insights_report(db_path, insights_path)
    report["database"] = summary
    report["insights"] = insights_summary
    write_report(report, report_path)

    season_dim = clean_data.tables["seasons"]
    in_progress = season_dim.loc[season_dim["is_complete"] == 0, "season_label"].tolist()
    complete_count = int((season_dim["is_complete"] == 1).sum())
    draft_section = report.get("draft", {}).get("matching", {})
    analysis_section = report.get("analysis", {})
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
        print(f"  {table:<24} {count:>9,} rows")
    if draft_section:
        print(
            "Draft: "
            f"{draft_section.get('picks_total', 0):,} NHL picks; "
            f"{draft_section.get('players_matched_to_pick', 0):,} linked to MoneyPuck players "
            f"{draft_section.get('matches_by_method', {})}; "
            f"{analysis_section.get('rookie_seasons', 0):,} rookie seasons flagged"
        )
    print(f"Views: {', '.join(summary['views'])}")
    print(f"Database: {db_path} ({_mb(summary['bytes'])})")
    passed = sum(1 for check in report["checks"] if check["passed"])
    print(f"Checks: {passed}/{len(report['checks'])} passed")
    if report["warnings"]:
        print(f"Warnings/notes: {len(report['warnings'])} (see {report_path})")
    print(f"Report: {report_path}")
    if insights_summary:
        print(
            f"Insights: {insights_path} "
            f"(breakout qualifiers: {insights_summary['breakout_qualifiers']}, "
            f"rookie seasons: {insights_summary['rookie_seasons_total']})"
        )
    if not report["all_checks_passed"]:
        failed = [c["name"] for c in report["checks"] if not c["passed"]]
        print("FAILED CHECKS: " + "; ".join(failed))
        return 1
    return 0


def run_report(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    data_dir = Path(args.data_dir)
    db_path = Path(args.db) if args.db else data_dir / "nhl.db"
    out_path = Path(args.out)
    if not db_path.is_file():
        print(f"Database not found: {db_path}. Run `python -m nhl_tracker build` first.")
        return 1
    summary = write_insights_report(
        db_path,
        out_path,
        season=args.season,
        top_n=args.top,
    )
    print(
        f"Wrote {out_path} for {summary['season_label']}: "
        f"{summary['breakout_qualifiers']} breakout qualifiers; "
        f"{summary['rookie_qualifiers']} rookie seasons with >= 40 GP."
    )
    return 0


def run_model(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    data_dir = Path(args.data_dir)
    db_path = Path(args.db) if args.db else data_dir / "nhl.db"
    report_path = Path(args.report)
    if not db_path.is_file():
        print(f"Database not found: {db_path}. Run `python -m nhl_tracker build` first.")
        return 1
    summary = run_prediction_pipeline(
        db_path,
        data_dir,
        report_path=report_path,
        diagnostics_dir=report_path.parent / "model_diagnostics",
        predictions_dir=report_path.parent / "predictions",
        refresh_game_logs=args.refresh,
        delay=args.delay,
    )
    top = summary["top_current"]
    print()
    print("NHL Stat Tracker — prediction run complete")
    print(
        f"Current season: {summary['current_rows']:,} player projections; top = "
        f"{top['player_name']} ({top['projected_ros_points']:.1f} ROS pts, "
        f"{top['projected_final_points']:.1f} projected final pts)"
    )
    print(f"  CSV: {summary['current_csv']} | SQLite: current_season_projections")
    print(
        f"Draft prospects: {summary['prospect_rows']} 2026 picks; "
        f"skater regular-probability holdout AUC = {summary['prospect_skater_holdout_auc']:.3f}"
    )
    print(f"  CSV: {summary['prospect_csv']} | SQLite: draft_prospect_projections")
    print(f"Report: {summary['report_path']}")
    return 0


def run_team(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    data_dir = Path(args.data_dir)
    db_path = Path(args.db) if args.db else data_dir / "nhl.db"
    if not db_path.is_file():
        print(f"Database not found: {db_path}. Run `python -m nhl_tracker build` and `model` first.")
        return 1
    summary = run_team_analysis_pipeline(
        db_path,
        data_dir,
        refresh_context=args.refresh,
        delay=args.delay,
        sims=args.sims,
    )
    print()
    print("Team analysis complete")
    print(
        f"As of {summary['as_of_date']}: {summary['teams']} teams, "
        f"{summary['injuries']} injuries ({summary['ir_count']} IR), "
        f"{summary['players']} player impact rows, {summary['sims']} simulations."
    )
    for row in summary["top_playoff_odds"]:
        print(f"  {row['team']}: {row['playoff_odds']:.1%} playoff odds")
    return 0


def run_playoffs(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    data_dir = Path(args.data_dir)
    db_path = Path(args.db) if args.db else data_dir / "nhl.db"
    if not db_path.is_file():
        print(f"Database not found: {db_path}. Run `python -m nhl_tracker build` and `model` first.")
        return 1
    summary = run_playoff_pipeline(
        db_path,
        data_dir,
        refresh_playoffs=args.refresh,
        delay=args.delay,
        sims=args.sims,
    )
    print()
    print("Playoff predictor complete")
    print(
        f"Historical series: {summary['historical_series']}; "
        f"players: {summary['historical_player_career_rows']}; "
        f"model: {summary['series_model']['selected_model']}."
    )
    fav = summary.get("favorite") or {}
    if fav:
        print(
            f"Title favorite: {fav['team']} ({fav['title_odds']:.1%} title, "
            f"{fav['playoff_odds']:.1%} playoff odds)"
        )
    return 0


def run_update_cli(args: argparse.Namespace) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    data_dir = Path(args.data_dir)
    db_path = Path(args.db) if args.db else data_dir / "nhl.db"
    if not db_path.is_file():
        print(f"Database not found: {db_path}. Run `python -m nhl_tracker build` first.")
        return 1
    try:
        result = run_update(
            db_path,
            data_dir,
            force=args.force,
            delay=args.delay,
            refresh_context=not args.skip_context,
        )
    except Exception as exc:
        print(f"Update failed: {type(exc).__name__}: {exc}")
        return 1
    print()
    print(f"Update status: {result.get('status')}")
    for message in result.get("messages", []):
        print(f"  - {message}")
    if result.get("ran_model"):
        print("  - Refit current-season and prospect models.")
    if result.get("ran_team_analysis"):
        print("  - Rebuilt playoff odds, injuries, and load-bearing tables.")
    if result.get("ran_playoffs"):
        print("  - Updated historical playoff performer ratings and title odds.")
    return 0


def run_serve(args: argparse.Namespace) -> int:
    data_dir = Path(args.data_dir)
    db_path = Path(args.db) if args.db else data_dir / "nhl.db"
    if not db_path.is_file():
        print(f"Database not found: {db_path}. Run `python -m nhl_tracker build` first.")
        return 1
    try:
        from .web import create_app
    except ImportError as exc:  # pragma: no cover - dependency guard
        print(f"Flask is required for the UI. Install requirements first: {exc}")
        return 1
    app = create_app(db_path=db_path, data_dir=data_dir)
    updater = None
    if args.auto_update:
        updater = UpdateManager(
            db_path,
            data_dir,
            interval_minutes=args.refresh_minutes,
            delay=args.delay,
        )
        app.config["UPDATER"] = updater
        updater.start()
    print(f"Puck Lab running at http://{args.host}:{args.port} (db: {db_path})")
    if updater is not None:
        print(
            f"Auto-update enabled: checking every {args.refresh_minutes:g} minutes "
            "(MoneyPuck, NHL standings, ESPN injuries)."
        )
    app.run(host=args.host, port=args.port, debug=args.debug)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m nhl_tracker",
        description=(
            "Build a local SQLite database from MoneyPuck season data and NHL.com draft "
            "picks, generate breakout/rookie analysis, fit current-season + draft "
            "prospect prediction models, and serve the local dashboard."
        ),
    )
    parser.add_argument("--version", action="version", version=__version__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    build = subparsers.add_parser(
        "build",
        help="Download (or reuse cached) data, clean, validate, build SQLite, and write the report.",
    )
    build.add_argument(
        "--refresh",
        action="store_true",
        help="Re-download every raw file (MoneyPuck, NHL draft picks, NHL player details).",
    )
    build.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="Seconds to wait between MoneyPuck requests (default: 2.0).",
    )
    build.add_argument(
        "--nhl-delay",
        type=float,
        default=1.2,
        help="Seconds to wait between NHL.com API requests (default: 1.2).",
    )
    build.add_argument(
        "--nhl-bios-delay",
        type=float,
        default=0.3,
        help="Seconds to wait between historical NHL stats bio / draft landing requests (default: 0.3).",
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
    build.add_argument(
        "--report",
        default=str(DEFAULT_REPORT_PATH),
        help=f"Markdown insights report path (default: {DEFAULT_REPORT_PATH}).",
    )
    build.set_defaults(func=run_build)

    report = subparsers.add_parser(
        "report",
        help="Regenerate the breakout/rookie Markdown report from an existing database.",
    )
    report.add_argument("--data-dir", default="data", help="Directory containing nhl.db.")
    report.add_argument("--db", default=None, help="Optional SQLite path.")
    report.add_argument(
        "--out",
        default=str(DEFAULT_REPORT_PATH),
        help=f"Markdown output path (default: {DEFAULT_REPORT_PATH}).",
    )
    report.add_argument(
        "--season",
        type=int,
        default=None,
        help="Season starting year to analyze (default: latest complete season).",
    )
    report.add_argument("--top", type=int, default=15, help="Rows per leaderboard (default: 15).")
    report.set_defaults(func=run_report)

    model = subparsers.add_parser(
        "model",
        help="Fit/validate current-season and draft-prospect models and write predictions/report.",
    )
    model.add_argument("--data-dir", default="data", help="Directory containing nhl.db and raw/.")
    model.add_argument("--db", default=None, help="Optional SQLite path.")
    model.add_argument(
        "--report",
        default=str(DEFAULT_MODEL_REPORT_PATH),
        help=f"Markdown prediction report path (default: {DEFAULT_MODEL_REPORT_PATH}).",
    )
    model.add_argument(
        "--refresh",
        action="store_true",
        help="Re-download all model inputs: game logs, NCAA stats, and combine data.",
    )
    model.add_argument(
        "--delay",
        type=float,
        default=2.0,
        help="Seconds between MoneyPuck game-log requests (default: 2.0).",
    )
    model.set_defaults(func=run_model)

    team = subparsers.add_parser(
        "team",
        help="Build team playoff odds, injury adjustments, and load-bearing player tables.",
    )
    team.add_argument("--data-dir", default="data", help="Directory containing nhl.db and raw/.")
    team.add_argument("--db", default=None, help="Optional SQLite path.")
    team.add_argument("--refresh", action="store_true", help="Refresh NHL standings and ESPN injuries.")
    team.add_argument("--delay", type=float, default=1.0, help="Seconds between context requests (default: 1.0).")
    team.add_argument("--sims", type=int, default=4000, help="Monte Carlo simulations (default: 4000).")
    team.set_defaults(func=run_team)

    playoffs = subparsers.add_parser(
        "playoffs",
        help="Build historical playoff player/team tables and update title odds.",
    )
    playoffs.add_argument("--data-dir", default="data", help="Directory containing nhl.db and raw/.")
    playoffs.add_argument("--db", default=None, help="Optional SQLite path.")
    playoffs.add_argument("--refresh", action="store_true", help="Refresh cached historical playoff data from NHL API.")
    playoffs.add_argument("--delay", type=float, default=0.35, help="Seconds between playoff data requests (default: 0.35).")
    playoffs.add_argument("--sims", type=int, default=3000, help="Title simulation runs (default: 3000).")
    playoffs.set_defaults(func=run_playoffs)

    update = subparsers.add_parser(
        "update",
        help="Check MoneyPuck/NHL/ESPN updates and refresh models + team analysis only if changed.",
    )
    update.add_argument("--data-dir", default="data", help="Directory containing nhl.db and raw/.")
    update.add_argument("--db", default=None, help="Optional SQLite path.")
    update.add_argument("--force", action="store_true", help="Refresh current game log and refit even if update time is unchanged.")
    update.add_argument("--delay", type=float, default=1.0, help="Seconds between update requests (default: 1.0).")
    update.add_argument("--skip-context", action="store_true", help="Skip refreshing standings/injuries.")
    update.set_defaults(func=run_update_cli)

    serve = subparsers.add_parser(
        "serve",
        help="Launch the local read-only web dashboard (Flask) over the built database.",
    )
    serve.add_argument("--data-dir", default="data", help="Directory containing nhl.db.")
    serve.add_argument("--db", default=None, help="Optional SQLite path.")
    serve.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    serve.add_argument("--port", type=int, default=5000, help="Bind port (default: 5000).")
    serve.add_argument("--debug", action="store_true", help="Run Flask in debug mode.")
    serve.add_argument(
        "--no-auto-update",
        dest="auto_update",
        action="store_false",
        help="Disable background MoneyPuck/NHL/ESPN update checks.",
    )
    serve.set_defaults(auto_update=True)
    serve.add_argument("--refresh-minutes", type=float, default=15.0, help="Minutes between background update checks (default: 15).")
    serve.add_argument("--delay", type=float, default=1.0, help="Seconds between update requests (default: 1.0).")
    serve.set_defaults(func=run_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
