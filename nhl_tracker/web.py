"""Flask UI and JSON API for exploring the NHL Stat Tracker database.

The UI is intentionally read-only and database-driven: rebuilding data/models
updates the views with no frontend build step or duplicated static snapshots.
Run with ``python app.py`` or ``python -m nhl_tracker serve``.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from flask import Flask, abort, g, jsonify, render_template, request, send_from_directory

from . import __version__
from .ask import AskError, ask_question, llm_status
from .headshots import fetch_headshot
from .ncaa import _ncaa_name_keys, normalize_school_name
from .update import UpdateManager

LOGGER = logging.getLogger(__name__)
ROOT_DIR = Path(__file__).resolve().parent.parent
APP_NAME = "Puck Lab"
DATA_TABLES = [
    "players",
    "player_season_analysis",
    "skater_seasons",
    "goalie_seasons",
    "team_seasons",
    "line_seasons",
    "line_members",
    "draft_picks",
    "nhl_player_details",
    "seasons",
    "current_season_projections",
    "draft_prospect_projections",
    "ncaa_skater_seasons",
    "combine_top10_results",
    "team_playoff_odds",
    "team_player_impact",
    "team_injuries",
    "playoff_series",
    "playoff_team_seasons",
    "playoff_player_seasons",
    "playoff_player_career",
    "playoff_title_odds",
    "playoff_projected_bracket",
]
REPORT_FILES = [
    ("reports/prediction_report.md", "Prediction report", "model"),
    ("reports/breakout_rookie_report.md", "Breakout & rookie report", "analysis"),
    ("reports/predictions/current_season_projections.csv", "Current-season projections CSV", "data"),
    ("reports/predictions/draft_prospect_projections.csv", "Draft prospect projections CSV", "data"),
    ("reports/team_analysis_report.md", "Team analysis report", "analysis"),
    ("reports/predictions/team_playoff_odds.csv", "Playoff odds CSV", "data"),
    ("reports/predictions/team_player_impact.csv", "Load-bearing player impact CSV", "data"),
    ("reports/playoff_report.md", "Playoff predictor report", "analysis"),
    ("reports/predictions/playoff_title_odds.csv", "Playoff title odds CSV", "data"),
    ("reports/predictions/playoff_player_career.csv", "Playoff performer career CSV", "data"),
    ("reports/predictions/playoff_projected_bracket.csv", "Projected playoff bracket CSV", "data"),
    ("reports/model_diagnostics/current_holdout_calibration.png", "Current-season calibration plot", "chart"),
    ("reports/model_diagnostics/prospect_probability_calibration.png", "Prospect probability calibration plot", "chart"),
    ("reports/model_diagnostics/prospect_career_ppg_holdout.png", "Prospect career-scoring holdout plot", "chart"),
    ("data/clean_report.json", "Data validation report", "validation"),
]


def _live_report_files(root: Path) -> list[dict]:
    out = []
    for rel, title, kind in REPORT_FILES:
        path = root / rel
        if not path.is_file():
            continue
        stat = path.stat()
        out.append(
            {
                "path": rel,
                "title": title,
                "kind": kind,
                "url": f"/files/{rel}",
                "size": stat.st_size,
                "modified": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(timespec="seconds"),
                "extension": path.suffix.lower().lstrip("."),
            }
        )
    return out


def _json_default(obj):
    if hasattr(obj, "item"):
        return obj.item()
    return str(obj)


def _parse_json(value: str | None):
    if not value:
        return {}
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return {}


def _metadata(db: sqlite3.Connection) -> dict[str, str]:
    return {row["key"]: row["value"] for row in db.execute("SELECT key, value FROM metadata")}


def _records(df: pd.DataFrame) -> list[dict]:
    if df.empty:
        return []
    clean = df.astype(object).where(pd.notna(df), None)
    return clean.to_dict("records")


def _num(value):
    if value is None:
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def _int_arg(name: str, default: int, low: int, high: int) -> int:
    try:
        value = int(request.args.get(name, default))
    except (TypeError, ValueError):
        value = default
    return max(low, min(high, value))


def _paging() -> tuple[int, int]:
    page = _int_arg("page", 1, 1, 100000)
    page_size = _int_arg("page_size", 25, 1, 100)
    return page, page_size


def _order(sort: str, order: str, allowed: dict[str, str], default_sort: str, default_order: str, tiebreak: str) -> tuple[str, str, str]:
    if sort not in allowed:
        sort, order = default_sort, default_order
    direction = "ASC" if str(order).lower() == "asc" else "DESC"
    return allowed[sort], direction, sort


def _seasons(db: sqlite3.Connection) -> list[dict]:
    return [dict(row) for row in db.execute("SELECT season, season_label, status, is_complete FROM seasons ORDER BY season")]


def _latest_complete(db: sqlite3.Connection) -> dict:
    row = db.execute(
        "SELECT season, season_label, status, is_complete FROM seasons WHERE is_complete = 1 ORDER BY season DESC LIMIT 1"
    ).fetchone()
    if row is None:
        abort(404)
    return dict(row)


def _latest_season(db: sqlite3.Connection) -> dict | None:
    row = db.execute("SELECT season, season_label, status, is_complete FROM seasons ORDER BY season DESC LIMIT 1").fetchone()
    return dict(row) if row else None


def _breakout_payload(db: sqlite3.Connection, season: int | None = None) -> dict:
    """Computed breakout/rookie payload shared by /api/breakouts and /api/overview."""
    if season is None:
        season_row = db.execute(
            "SELECT season, season_label FROM seasons WHERE is_complete = 1 ORDER BY season DESC LIMIT 1"
        ).fetchone()
    else:
        season_row = db.execute("SELECT season, season_label FROM seasons WHERE season = ?", (season,)).fetchone()
    if season_row is None:
        abort(404)
    season_id, season_label = int(season_row["season"]), season_row["season_label"]
    breakout = pd.read_sql_query(
        """
        SELECT player_id, player_name, team, position, age_at_season_start AS age, draft_label, draft_tier,
               games_played AS gp, prev_games_played AS prev_gp, points, prev_points,
               points_per_game AS ppg, prev_points_per_game AS prev_ppg, points_per_game_change AS delta_ppg,
               points_per_60, points_per_60_change AS delta_points_per_60,
               power_play_ice_time_per_game AS pp_toi_seconds, prev_power_play_ice_time_per_game AS prev_pp_toi_seconds,
               power_play_ice_time_per_game_change AS delta_pp_toi_seconds,
               teammate_ppg_weighted, prev_teammate_ppg_weighted, teammate_ppg_change AS delta_teammate_ppg,
               teammate_coverage_pct,
               shooting_pct, prev_shooting_pct, shooting_pct_change AS delta_shooting_pct,
               on_ice_x_goals_pct, prev_on_ice_x_goals_pct, on_ice_x_goals_pct_change AS delta_on_ice_xg_pct,
               ice_time_per_game_change AS delta_ice_time_seconds
        FROM player_season_analysis
        WHERE season = ? AND games_played >= 50 AND prev_games_played >= 40 AND age_at_season_start <= 25
        ORDER BY points_per_game_change DESC, points DESC
        """,
        db,
        params=(season_id,),
    )
    breakout["pp_toi_pg"] = breakout["pp_toi_seconds"] / 60.0
    breakout["prev_pp_toi_pg"] = breakout["prev_pp_toi_seconds"] / 60.0
    breakout["delta_pp_toi_pg"] = breakout["delta_pp_toi_seconds"] / 60.0
    breakout["delta_ice_time_pg"] = breakout["delta_ice_time_seconds"] / 60.0
    driver_cols = [
        ("PP ice time / GP", "delta_pp_toi_pg"),
        ("Teammate PPG", "delta_teammate_ppg"),
        ("Own shooting %", "delta_shooting_pct"),
        ("On-ice xG%", "delta_on_ice_xg_pct"),
        ("Ice time / GP", "delta_ice_time_pg"),
    ]
    drivers = []
    for label, col in driver_cols:
        sub = breakout[[col, "delta_ppg"]].dropna()
        corr = float(sub[col].corr(sub["delta_ppg"])) if len(sub) >= 10 and sub[col].nunique() > 1 else None
        drivers.append({"label": label, "correlation": corr, "n": int(len(sub))})
    tier_order = ["Top 3", "Top 10", "Rest of 1st", "2nd-3rd", "4th-7th", "8th+", "Undrafted"]
    tier_breakouts = []
    for tier in tier_order:
        group = breakout.loc[breakout["draft_tier"] == tier]
        if group.empty:
            continue
        tier_breakouts.append(
            {
                "draft_tier": tier,
                "count": int(len(group)),
                "avg_delta_ppg": _num(group["delta_ppg"].mean()),
                "median_delta_ppg": _num(group["delta_ppg"].median()),
                "avg_delta_pp_toi_pg": _num(group["delta_pp_toi_pg"].mean()),
                "avg_delta_teammate_ppg": _num(group["delta_teammate_ppg"].mean()),
            }
        )
    rookies_all = pd.read_sql_query(
        """
        SELECT player_id, player_name, season_label, team, position, age_at_season_start AS age, draft_label, draft_tier,
               games_played AS gp, goals, assists, points, points_per_game AS ppg, power_play_points AS pp_points,
               power_play_ice_time_per_game AS pp_toi_seconds, teammate_ppg_weighted, teammate_coverage_pct
        FROM rookie_seasons
        WHERE is_season_complete = 1 AND games_played >= 40
        ORDER BY points_per_game DESC, points DESC
        """,
        db,
    )
    rookie_tiers = []
    for tier in tier_order:
        group = rookies_all.loc[rookies_all["draft_tier"] == tier]
        if group.empty:
            continue
        best = group.sort_values(["ppg", "points"], ascending=False).iloc[0]
        rookie_tiers.append(
            {
                "draft_tier": tier,
                "rookies": int(len(group)),
                "avg_gp": _num(group["gp"].mean()),
                "avg_age": _num(group["age"].mean()),
                "avg_ppg": _num(group["ppg"].mean()),
                "median_ppg": _num(group["ppg"].median()),
                "avg_pp_toi_pg": _num(group["pp_toi_seconds"].mean() / 60.0),
                "best_ppg": _num(best["ppg"]),
                "best_player": best["player_name"],
                "best_season": best["season_label"],
            }
        )
    rookies = rookies_all.head(100).copy()
    rookies["pp_toi_pg"] = rookies["pp_toi_seconds"] / 60.0
    breakout = breakout.copy()
    breakout["ppm_delta"] = pd.to_numeric(breakout["delta_ppg"], errors="coerce").round(3)
    return {
        "season": season_id,
        "season_label": season_label,
        "methodology": {
            "breakout_min_gp": 50,
            "breakout_min_prev_gp": 40,
            "breakout_max_age": 25,
            "rookie_min_gp": 40,
        },
        "breakouts": _records(breakout.drop(columns=["pp_toi_seconds", "prev_pp_toi_seconds", "delta_pp_toi_seconds", "delta_ice_time_seconds"])),
        "drivers": drivers,
        "tier_breakouts": tier_breakouts,
        "rookies": _records(rookies.drop(columns=["pp_toi_seconds"])),
        "rookie_tiers": rookie_tiers,
        "rookie_qualifier_count": int(len(rookies_all)),
    }


def _meta_bundle(db: sqlite3.Connection, root: Path) -> dict:
    meta = _metadata(db)
    seasons = _seasons(db)
    latest_complete = _latest_complete(db)
    latest_season = _latest_season(db)
    counts = {}
    for table in DATA_TABLES:
        try:
            counts[table] = int(db.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
        except sqlite3.Error:
            counts[table] = 0
    views = [
        row["name"]
        for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'view' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    ]
    tables = [
        row["name"]
        for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")
    ]
    current_summary = _parse_json(meta.get("current_model_summary"))
    prospect_summary = _parse_json(meta.get("prospect_model_summary"))
    current_progress = db.execute(
        "SELECT season_label, COUNT(*) AS n, MIN(team_games_played) AS min_team_gp, MAX(team_games_played) AS max_team_gp FROM current_season_projections GROUP BY season_label"
    ).fetchone()
    draft_cutoff = db.execute("SELECT MAX(draft_year) AS draft_year, COUNT(*) AS n FROM draft_prospect_projections").fetchone()
    return {
        "app": {"name": APP_NAME, "version": __version__},
        "seasons": seasons,
        "latest_complete": latest_complete,
        "latest_season": latest_season,
        "counts": counts,
        "tables": tables,
        "views": views,
        "source": {
            "name": meta.get("source_name", "MoneyPuck.com"),
            "updated_at": meta.get("source_updated_at"),
            "downloaded_at": meta.get("downloaded_at_utc"),
            "built_at": meta.get("built_at_utc"),
            "model_built_at": meta.get("model_built_at_utc"),
            "credit": meta.get("source_credit", ""),
            "ncaa_source": meta.get("ncaa_source_name", "College Hockey News"),
            "ncaa_url": meta.get("ncaa_source_url", ""),
            "combine_history_source": meta.get("combine_history_source", "Topend Sports"),
            "combine_2026_source": meta.get("combine_2026_source", ""),
            "draft_source": meta.get("draft_source_name", "NHL.com official API"),
            "draft_url": meta.get("draft_source_url", ""),
            "team_context_source": meta.get("team_context_source", "NHL.com official API standings + ESPN injuries"),
            "team_analysis_built_at": meta.get("team_analysis_built_at_utc"),
            "playoff_source": meta.get("playoff_source", "NHL.com official API playoff brackets and club stats"),
            "playoff_built_at": meta.get("playoff_built_at_utc"),
            "last_update_check": meta.get("last_update_check_utc"),
            "last_update_status": meta.get("last_update_status"),
            "last_pulled": meta.get("last_data_pulled_utc")
            or meta.get("last_update_check_utc")
            or meta.get("downloaded_at_utc"),
        },
        "current": {
            "season": int(current_summary["season"]) if current_summary.get("season") else None,
            "season_label": current_summary.get("season_label") or (current_progress["season_label"] if current_progress else None),
            "n": int(current_progress["n"]) if current_progress else 0,
            "min_team_gp": int(current_progress["min_team_gp"]) if current_progress else None,
            "max_team_gp": int(current_progress["max_team_gp"]) if current_progress else None,
        },
        "draft": {
            "year": int(draft_cutoff["draft_year"]) if draft_cutoff and draft_cutoff["draft_year"] else None,
            "n": int(draft_cutoff["n"]) if draft_cutoff else 0,
        },
        "model": {
            "built_at": meta.get("model_built_at_utc"),
            "current": current_summary,
            "prospect": prospect_summary,
        },
        "team_analysis": _parse_json(meta.get("team_analysis_summary")),
        "playoff_analysis": _parse_json(meta.get("playoff_analysis_summary")),
        "update": {
            "last_check": meta.get("last_update_check_utc"),
            "last_status": meta.get("last_update_status"),
            "last_message": meta.get("last_update_message"),
            "last_run": meta.get("last_update_run_utc"),
        },
        "reports": _live_report_files(root),
        "metadata": meta,
        "api_version": 1,
    }


def _augment_prospect_rows(connection: sqlite3.Connection, rows: list[dict], draft_year: int) -> list[dict]:
    if not rows:
        return rows
    picks = {
        int(r["overall_pick"]): dict(r)
        for r in connection.execute(
            "SELECT overall_pick, amateur_club, amateur_league FROM draft_picks WHERE draft_year = ?",
            (draft_year,),
        ).fetchall()
    }
    pick_player_ids = {}
    try:
        pick_player_ids = {
            int(r["overall_pick"]): int(r["player_id"])
            for r in connection.execute(
                "SELECT overall_pick, player_id FROM draft_picks WHERE draft_year = ? AND player_id IS NOT NULL",
                (draft_year,),
            ).fetchall()
        }
        current_rows = connection.execute(
            "SELECT player_id, player_name, team, games_played_to_date, points_to_date "
            "FROM current_season_projections"
        ).fetchall()
        current_by_id = {int(r["player_id"]): dict(r) for r in current_rows}
        current_by_name = {
            str(r["player_name"]).strip().casefold(): dict(r) for r in current_rows
        }
    except sqlite3.Error:
        current_by_id, current_by_name = {}, {}
    for row in rows:
        pick_no = int(row["overall_pick"])
        pick = picks.get(pick_no, {})
        row["amateur_club"] = pick.get("amateur_club")
        row["draft_league"] = pick.get("amateur_league") or row.get("amateur_league")
        current = None
        pid = pick_player_ids.get(pick_no)
        if pid is not None:
            current = current_by_id.get(pid)
        if current is None:
            current = current_by_name.get(str(row.get("player_name", "")).strip().casefold())
        row["current_team"] = current["team"] if current else None
        row["current_games_played"] = current["games_played_to_date"] if current else None
        row["current_points"] = current["points_to_date"] if current else None
    return rows


def create_app(
    db_path: str | Path | None = None,
    root_dir: str | Path | None = None,
    data_dir: str | Path | None = None,
    updater: UpdateManager | None = None,
) -> Flask:
    root = Path(root_dir).resolve() if root_dir else ROOT_DIR
    db_path_resolved = Path(db_path or os.environ.get("NHL_DB_PATH") or (root / "data" / "nhl.db")).resolve()
    resolved_data_dir = Path(data_dir).resolve() if data_dir else db_path_resolved.parent
    app = Flask(__name__, template_folder=str(root / "templates"), static_folder=str(root / "static"), static_url_path="/static")
    app.config["ROOT_DIR"] = str(root)
    app.config["DB_PATH"] = str(db_path_resolved)
    app.config["DATA_DIR"] = str(resolved_data_dir)
    if updater is not None:
        app.config["UPDATER"] = updater
    app.json.sort_keys = False

    def get_updater() -> UpdateManager:
        if "UPDATER" not in app.config:
            app.config["UPDATER"] = UpdateManager(
                Path(app.config["DB_PATH"]), Path(app.config["DATA_DIR"])
            )
        return app.config["UPDATER"]

    def db() -> sqlite3.Connection:
        if "db" not in g:
            connection = sqlite3.connect(app.config["DB_PATH"])
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA query_only = ON")
            connection.execute("PRAGMA busy_timeout = 3000")
            g.db = connection
        return g.db

    @app.teardown_appcontext
    def close_db(_exc):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.errorhandler(404)
    def not_found(_error):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Not found"}), 404
        return render_template("index.html", app_version=__version__), 404

    @app.route("/")
    def index():
        return render_template("index.html", app_version=__version__)

    @app.route("/files/<path:relpath>")
    def files(relpath: str):
        target = (root / relpath).resolve()
        allowed_roots = [(root / "reports").resolve(), (root / "data").resolve()]
        if not any(target == base or base in target.parents for base in allowed_roots):
            abort(404)
        if not target.is_file() or target.name.startswith(".") or target.suffix.lower() not in {".md", ".csv", ".png", ".json"}:
            abort(404)
        if target.parent == (root / "data").resolve() and target.name != "clean_report.json":
            abort(404)
        return send_from_directory(str(target.parent), target.name, as_attachment=False)

    @app.route("/favicon.ico")
    def favicon():
        return ("", 204)

    @app.route("/api/health")
    def health():
        return jsonify({"ok": True, "db": Path(app.config["DB_PATH"]).name, "version": __version__})

    @app.route("/api/meta")
    def meta():
        return jsonify(_meta_bundle(db(), root))

    @app.route("/api/overview")
    def overview():
        connection = db()
        bundle = _meta_bundle(connection, root)
        latest = bundle["latest_complete"]
        current_cols = {
            row["name"] for row in connection.execute("PRAGMA table_info(current_season_projections)")
        }
        has_injury_cols = {"injury_status", "injury_adjusted_ros_points", "injury_adjusted_final_points"}.issubset(current_cols)
        if has_injury_cols:
            top_current_sql = """
                SELECT player_id, player_name, team, position, age, draft_label, cohort, games_played_to_date,
                       points_to_date, current_ppg, prior_ppg, projected_ros_pts_per_team_game, projected_ros_points,
                       projected_final_points, pi80_low_ros_points, pi80_high_ros_points,
                       projected_ros_pts_per_team_game - current_ppg AS pace_change,
                       injury_status, injury_group, injury_adjusted_ros_points, injury_adjusted_final_points
                FROM current_season_projections
                ORDER BY COALESCE(injury_adjusted_ros_points, projected_ros_points) DESC, projected_ros_points DESC LIMIT 8
            """
        else:
            top_current_sql = """
                SELECT player_id, player_name, team, position, age, draft_label, cohort, games_played_to_date,
                       points_to_date, current_ppg, prior_ppg, projected_ros_pts_per_team_game, projected_ros_points,
                       projected_final_points, pi80_low_ros_points, pi80_high_ros_points,
                       projected_ros_pts_per_team_game - current_ppg AS pace_change
                FROM current_season_projections
                ORDER BY projected_ros_points DESC LIMIT 8
            """
        top_current = [dict(row) for row in connection.execute(top_current_sql)]
        top_prospects = [
            dict(row)
            for row in connection.execute(
                """
                SELECT p.overall_pick, p.player_name, p.position_code, p.country_code, p.amateur_league,
                       p.skater_prospect_rank, p.p_nhl_regular_100gp, p.projected_career_ppg_if_regular,
                       p.expected_career_ppg_unconditional, p.combine_perf_score,
                       dp.amateur_club, c.team AS current_team, c.games_played_to_date AS current_games_played
                FROM draft_prospect_projections p
                LEFT JOIN draft_picks dp
                  ON dp.draft_year = p.draft_year AND dp.overall_pick = p.overall_pick
                LEFT JOIN current_season_projections c ON c.player_id = dp.player_id
                WHERE p.is_skater_pick = 1
                ORDER BY p.expected_career_ppg_unconditional DESC, p.overall_pick ASC LIMIT 8
                """
            )
        ]
        top_teams = [
            dict(row)
            for row in connection.execute(
                """
                SELECT team, games_played, x_goals_pct, corsi_pct, fenwick_pct, goals_for, goals_against, goal_diff,
                       power_play_goals_for, penalty_kill_goals_against
                FROM team_season_totals WHERE season = ? ORDER BY x_goals_pct DESC LIMIT 8
                """,
                (latest["season"],),
            )
        ]
        top_goalies = [
            dict(row)
            for row in connection.execute(
                """
                SELECT player_name, team, age_at_season_start AS age, games_played, save_pct, goals_against_avg,
                       goals_saved_above_expected
                FROM goalie_season_totals WHERE season = ? AND games_played >= 15
                ORDER BY goals_saved_above_expected DESC LIMIT 5
                """,
                (latest["season"],),
            )
        ]
        breakouts = _breakout_payload(connection, latest["season"])
        return jsonify(
            {
                "meta": bundle,
                "top_current": top_current,
                "top_prospects": top_prospects,
                "top_teams": top_teams,
                "top_goalies": top_goalies,
                "breakout_preview": breakouts["breakouts"][:6],
                "rookie_preview": breakouts["rookies"][:6],
                "breakout_season": {"season": breakouts["season"], "season_label": breakouts["season_label"]},
                "leader_metrics": {
                    "current_model": (bundle["model"].get("current") or {}).get("validation", {}).get("model", {}),
                    "current_baseline": (bundle["model"].get("current") or {}).get("validation", {}).get("current", {}),
                    "prospect_probability": (bundle["model"].get("prospect") or {}).get("skater_probability", {}).get("holdout", {}),
                    "prospect_career": (bundle["model"].get("prospect") or {}).get("career_ppg", {}).get("holdout", {}),
                },
            }
        )

    @app.route("/api/ask/status")
    def ask_status():
        return jsonify(llm_status())

    @app.route("/api/ask", methods=["POST"])
    def ask():
        payload = request.get_json(silent=True) or {}
        question = str(payload.get("question") or "").strip()
        try:
            result = ask_question(app.config["DB_PATH"], question)
        except AskError as exc:
            return jsonify({"error": str(exc)}), 400
        except Exception:
            LOGGER.exception("Ask request failed")
            return (
                jsonify(
                    {
                        "status": "unable",
                        "answer": "Unable to determine.",
                        "reason": "The analysis request failed unexpectedly.",
                        "queries": [],
                    }
                ),
                500,
            )
        return jsonify(result)

    @app.route("/api/current")
    def current():
        connection = db()
        q = (request.args.get("q") or "").strip()
        team = (request.args.get("team") or "").strip()
        position = (request.args.get("position") or "").strip()
        cohort = (request.args.get("cohort") or "").strip()
        min_gp = _int_arg("min_gp", 0, 0, 82)
        page, page_size = _paging()
        sort_map = {
            "projected_ros_points": "projected_ros_points",
            "projected_final_points": "projected_final_points",
            "injury_adjusted_ros_points": "COALESCE(injury_adjusted_ros_points, projected_ros_points)",
            "injury_adjusted_final_points": "COALESCE(injury_adjusted_final_points, projected_final_points)",
            "projected_ros_pts_per_team_game": "projected_ros_pts_per_team_game",
            "current_ppg": "current_ppg",
            "prior_ppg": "prior_ppg",
            "points_to_date": "points_to_date",
            "games_played_to_date": "games_played_to_date",
            "age": "age",
            "pace_change": "(projected_ros_pts_per_team_game - current_ppg)",
        }
        current_cols = {
            row[1] for row in connection.execute("PRAGMA table_info(current_season_projections)")
        }
        if "injury_adjusted_ros_points" not in current_cols:
            sort_map.pop("injury_adjusted_ros_points", None)
            sort_map.pop("injury_adjusted_final_points", None)
        sort_expr, direction, sort_key = _order(
            request.args.get("sort", "projected_ros_points"),
            request.args.get("order", "desc"),
            sort_map,
            "projected_ros_points",
            "desc",
            "projected_ros_points",
        )
        where = ["1 = 1"]
        params: list = []
        if q:
            where.append("instr(lower(player_name), lower(?)) > 0")
            params.append(q)
        if team:
            where.append("team = ?")
            params.append(team)
        if position:
            where.append("position = ?")
            params.append(position)
        if cohort:
            where.append("cohort = ?")
            params.append(cohort)
        if min_gp:
            where.append("games_played_to_date >= ?")
            params.append(min_gp)
        where_sql = " AND ".join(where)
        total = connection.execute(f"SELECT COUNT(*) FROM current_season_projections WHERE {where_sql}", params).fetchone()[0]
        pages = max(1, (int(total) + page_size - 1) // page_size)
        rows = [
            dict(row)
            for row in connection.execute(
                f"""
                SELECT *, ROUND(projected_ros_pts_per_team_game - current_ppg, 3) AS pace_change
                FROM current_season_projections
                WHERE {where_sql}
                ORDER BY {sort_expr} {direction}, projected_ros_points DESC, player_name ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, (page - 1) * page_size],
            )
        ]
        filters = {
            "teams": [r[0] for r in connection.execute("SELECT DISTINCT team FROM current_season_projections ORDER BY team")],
            "positions": [r[0] for r in connection.execute("SELECT DISTINCT position FROM current_season_projections ORDER BY position")],
            "cohorts": [r[0] for r in connection.execute("SELECT DISTINCT cohort FROM current_season_projections ORDER BY cohort")],
        }
        return jsonify(
            {
                "rows": rows,
                "total": int(total),
                "page": page,
                "page_size": page_size,
                "pages": pages,
                "sort": sort_key,
                "order": direction.lower(),
                "filters": filters,
                "snapshot": _meta_bundle(connection, root)["current"],
            }
        )

    @app.route("/api/players")
    def players():
        connection = db()
        q = (request.args.get("q") or "").strip()
        position = (request.args.get("position") or "").strip()
        draft_tier = (request.args.get("draft_tier") or "").strip()
        active = request.args.get("active") in {"1", "true", "yes"}
        page, page_size = _paging()
        sort_map = {
            "career_points": "agg.career_points",
            "career_goals": "agg.career_goals",
            "career_ppg": "agg.career_ppg",
            "best_ppg": "agg.best_ppg",
            "last_season": "agg.last_season",
            "player_name": "p.player_name",
            "projected_final_points": "COALESCE(c.projected_final_points, -1)",
            "age": "COALESCE(p.birth_year, 0)",
        }
        sort_expr, direction, sort_key = _order(
            request.args.get("sort", "career_points"),
            request.args.get("order", "desc"),
            sort_map,
            "career_points",
            "desc",
            "career_points",
        )
        where = ["1 = 1"]
        params: list = []
        if q:
            where.append("instr(lower(p.player_name), lower(?)) > 0")
            params.append(q)
        if position:
            where.append("latest.position = ?")
            params.append(position)
        if draft_tier:
            where.append("latest.draft_tier = ?")
            params.append(draft_tier)
        if active:
            where.append("agg.last_season = (SELECT MAX(season) FROM seasons)")
        where_sql = " AND ".join(where)
        base = f"""
            WITH agg AS (
                SELECT player_id, COUNT(*) AS seasons, SUM(games_played) AS career_gp,
                       SUM(goals) AS career_goals, SUM(assists) AS career_assists, SUM(points) AS career_points,
                       ROUND(1.0 * SUM(points) / NULLIF(SUM(games_played), 0), 3) AS career_ppg,
                       ROUND(MAX(points_per_game), 3) AS best_ppg, MAX(season) AS last_season
                FROM player_season_analysis GROUP BY player_id
            ), latest AS (
                SELECT psa.player_id, psa.team, psa.position, psa.draft_label, psa.draft_tier, psa.draft_overall_pick
                FROM player_season_analysis psa
                JOIN (SELECT player_id, MAX(season) AS max_season FROM player_season_analysis GROUP BY player_id) m
                  ON m.player_id = psa.player_id AND m.max_season = psa.season
            )
            SELECT agg.*, p.player_name, latest.team AS last_team, latest.position, latest.draft_label, latest.draft_tier,
                   latest.draft_overall_pick, p.birth_date, p.birth_year, p.nationality, p.height_inches, p.weight_lbs,
                   c.team AS current_team, c.projected_ros_points, c.projected_final_points
            FROM agg JOIN latest ON latest.player_id = agg.player_id JOIN players p ON p.player_id = agg.player_id
            LEFT JOIN current_season_projections c ON c.player_id = agg.player_id
            WHERE {where_sql}
        """
        total = connection.execute(f"SELECT COUNT(*) FROM ({base})", params).fetchone()[0]
        pages = max(1, (int(total) + page_size - 1) // page_size)
        rows = [
            dict(row)
            for row in connection.execute(
                f"{base} ORDER BY {sort_expr} {direction}, p.player_name ASC LIMIT ? OFFSET ?",
                [*params, page_size, (page - 1) * page_size],
            )
        ]
        filters = {
            "positions": [r[0] for r in connection.execute("SELECT DISTINCT position FROM players WHERE position IS NOT NULL ORDER BY position")],
            "draft_tiers": [r[0] for r in connection.execute("SELECT DISTINCT draft_tier FROM player_season_analysis WHERE draft_tier IS NOT NULL ORDER BY draft_tier")],
        }
        return jsonify({"rows": rows, "total": int(total), "page": page, "page_size": page_size, "pages": pages, "sort": sort_key, "order": direction.lower(), "filters": filters})

    @app.route("/api/players/<int:player_id>")
    def player_detail(player_id: int):
        connection = db()
        bio = connection.execute("SELECT * FROM players WHERE player_id = ?", (player_id,)).fetchone()
        if bio is None:
            abort(404)
        seasons = [dict(row) for row in connection.execute("SELECT * FROM player_season_analysis WHERE player_id = ? ORDER BY season", (player_id,))]
        if not seasons:
            abort(404)
        projection = connection.execute("SELECT * FROM current_season_projections WHERE player_id = ?", (player_id,)).fetchone()
        injury_rows = []
        try:
            injury_rows = [
                dict(r)
                for r in connection.execute(
                    "SELECT status, status_group, is_ir, is_out, availability_factor, injury_date, short_comment "
                    "FROM team_injuries WHERE player_id = ? ORDER BY is_ir DESC, injury_date DESC",
                    (player_id,),
                )
            ]
        except sqlite3.Error:
            injury_rows = []
        impact_row = None
        try:
            row_impact = connection.execute(
                "SELECT * FROM team_player_impact WHERE player_id = ? ORDER BY season DESC LIMIT 1",
                (player_id,),
            ).fetchone()
            impact_row = dict(row_impact) if row_impact else None
        except sqlite3.Error:
            impact_row = None
        playoff_career = None
        try:
            row_career = connection.execute(
                "SELECT * FROM playoff_player_career WHERE player_id = ? ORDER BY last_season DESC LIMIT 1",
                (player_id,),
            ).fetchone()
            playoff_career = dict(row_career) if row_career else None
        except sqlite3.Error:
            playoff_career = None
        draft_pick_row = connection.execute(
            "SELECT draft_year, round, overall_pick, team_abbrev, amateur_club, amateur_league "
            "FROM draft_picks WHERE player_id = ? LIMIT 1",
            (player_id,),
        ).fetchone()
        if not injury_rows and projection is not None and "injury_status" in projection.keys():
            if projection["injury_status"]:
                injury_rows.append(
                    {
                        "status": projection["injury_status"],
                        "status_group": projection["injury_group"] if "injury_group" in projection.keys() else None,
                        "is_ir": projection["injury_is_ir"] if "injury_is_ir" in projection.keys() else 0,
                        "is_out": projection["injury_is_out"] if "injury_is_out" in projection.keys() else 0,
                        "availability_factor": projection["availability_factor"],
                        "injury_date": None,
                        "short_comment": None,
                    }
                )
        requested_season = request.args.get("season")
        latest_season = int(requested_season) if requested_season and requested_season.isdigit() else int(seasons[-1]["season"])
        if latest_season not in {int(s["season"]) for s in seasons}:
            latest_season = int(seasons[-1]["season"])
        selected = next(s for s in seasons if int(s["season"]) == latest_season)
        line_type = "pairing" if selected["position"] == "D" else "line"
        linemates = [
            dict(row)
            for row in connection.execute(
                """
                SELECT b.player_id AS teammate_id, b.player_name AS teammate,
                       COUNT(*) AS line_rows, ROUND(SUM(a.line_ice_time) / 60.0, 1) AS shared_minutes,
                       ROUND(AVG(a.x_goals_pct), 3) AS x_goals_pct, ROUND(AVG(a.corsi_pct), 3) AS corsi_pct,
                       SUM(a.goals_for) AS goals_for, SUM(a.goals_against) AS goals_against
                FROM skater_linemates a JOIN skater_linemates b
                  ON b.season = a.season AND b.team = a.team AND b.line_id = a.line_id AND b.player_id <> a.player_id
                WHERE a.player_id = ? AND a.season = ? AND a.line_type = ?
                GROUP BY b.player_id, b.player_name ORDER BY shared_minutes DESC LIMIT 8
                """,
                (player_id, latest_season, line_type),
            )
        ]
        career = {
            "seasons": len(seasons),
            "gp": int(sum(float(s["games_played"] or 0) for s in seasons)),
            "goals": int(sum(float(s["goals"] or 0) for s in seasons)),
            "assists": int(sum(float(s["assists"] or 0) for s in seasons)),
            "points": int(sum(float(s["points"] or 0) for s in seasons)),
            "peak_points": int(max(float(s["points"] or 0) for s in seasons)),
            "peak_ppg": max(float(s["points_per_game"] or 0) for s in seasons),
            "first_season": seasons[0]["season_label"],
            "last_season": seasons[-1]["season_label"],
        }
        career["career_ppg"] = round(career["points"] / career["gp"], 3) if career["gp"] else None
        return jsonify(
            {
                "bio": dict(bio),
                "draft": {
                    "draft_label": selected["draft_label"],
                    "draft_tier": selected["draft_tier"],
                    "draft_year": selected["draft_year"],
                    "draft_overall_pick": selected["draft_overall_pick"],
                    "amateur_club": draft_pick_row["amateur_club"] if draft_pick_row else None,
                    "amateur_league": draft_pick_row["amateur_league"] if draft_pick_row else None,
                    "draft_team_abbrev": draft_pick_row["team_abbrev"] if draft_pick_row else None,
                },
                "career": career,
                "seasons": seasons,
                "projection": dict(projection) if projection else None,
                "injuries": injury_rows,
                "impact": impact_row,
                "playoff_career": playoff_career,
                "headshot_url": f"/api/players/{player_id}/headshot",
                "linemates": linemates,
                "linemate_season": latest_season,
                "linemate_season_label": selected["season_label"],
                "linemate_type": line_type,
            }
        )

    @app.route("/api/players/<int:player_id>/headshot")
    def player_headshot(player_id: int):
        connection = db()
        exists = connection.execute(
            "SELECT 1 FROM players WHERE player_id = ? LIMIT 1", (player_id,)
        ).fetchone()
        if exists is None:
            exists = connection.execute(
                "SELECT 1 FROM current_season_projections WHERE player_id = ? LIMIT 1",
                (player_id,),
            ).fetchone()
        if exists is None:
            abort(404)
        try:
            path = fetch_headshot(player_id, app.config["DATA_DIR"])
        except Exception as exc:  # network/asset failure falls back to initials in UI
            LOGGER.debug("Headshot unavailable for %s: %s", player_id, exc)
            abort(404)
        response = send_from_directory(
            str(path.parent), path.name, mimetype="image/png", max_age=86400
        )
        return response

    @app.route("/api/prospects")
    def prospects():
        connection = db()
        group = "goalie" if request.args.get("group", "skater").lower() in {"goalie", "goalies", "g"} else "skater"
        year_row = connection.execute("SELECT MAX(draft_year) AS y FROM draft_prospect_projections").fetchone()
        draft_year = int(year_row["y"]) if year_row and year_row["y"] else 2026
        q = (request.args.get("q") or "").strip()
        position = (request.args.get("position") or "").strip()
        country = (request.args.get("country") or "").strip()
        league = (request.args.get("league") or "").strip()
        flag = (request.args.get("flag") or "").strip()
        page, page_size = _paging()
        if group == "goalie":
            base_where = ["draft_year = ?", "is_goalie_pick = 1"]
            sort_map = {
                "goalie_prospect_rank": "goalie_prospect_rank",
                "overall_pick": "overall_pick",
                "p_goalie_50gp": "p_goalie_50gp",
                "combine_perf_score": "combine_perf_score",
            }
            default_sort = "goalie_prospect_rank"
        else:
            base_where = ["draft_year = ?", "is_skater_pick = 1"]
            sort_map = {
                "skater_prospect_rank": "skater_prospect_rank",
                "overall_pick": "overall_pick",
                "p_nhl_regular_100gp": "p_nhl_regular_100gp",
                "projected_career_ppg_if_regular": "projected_career_ppg_if_regular",
                "expected_career_ppg_unconditional": "expected_career_ppg_unconditional",
                "combine_perf_score": "combine_perf_score",
                "ncaa_draft_season_ppg_rel": "ncaa_draft_season_ppg_rel",
            }
            default_sort = "skater_prospect_rank"
        sort_expr, direction, sort_key = _order(
            request.args.get("sort", default_sort),
            request.args.get("order", "asc" if default_sort.endswith("rank") or default_sort == "overall_pick" else "desc"),
            sort_map,
            default_sort,
            "asc",
            default_sort,
        )
        where = list(base_where)
        params: list = [draft_year]
        if q:
            where.append("instr(lower(player_name), lower(?)) > 0")
            params.append(q)
        if position:
            where.append("position_code = ?")
            params.append(position)
        if country:
            where.append("country_code = ?")
            params.append(country)
        if league:
            where.append("league_group = ?")
            params.append(league)
        if flag == "ncaa":
            where.append("has_ncaa_pre_draft = 1")
        elif flag == "combine":
            where.append("combine_any_perf_top10 = 1")
        where_sql = " AND ".join(where)
        total = connection.execute(f"SELECT COUNT(*) FROM draft_prospect_projections WHERE {where_sql}", params).fetchone()[0]
        pages = max(1, (int(total) + page_size - 1) // page_size)
        tiebreak = "overall_pick ASC"
        rows = [
            dict(row)
            for row in connection.execute(
                f"SELECT * FROM draft_prospect_projections WHERE {where_sql} ORDER BY {sort_expr} {direction}, {tiebreak} LIMIT ? OFFSET ?",
                [*params, page_size, (page - 1) * page_size],
            )
        ]
        rows = _augment_prospect_rows(connection, rows, draft_year)
        options_rows = connection.execute(
            f"SELECT DISTINCT position_code, country_code, league_group FROM draft_prospect_projections WHERE {' AND '.join(base_where)}",
            (draft_year,),
        ).fetchall()
        filters = {
            "positions": sorted({r["position_code"] for r in options_rows if r["position_code"]}),
            "countries": sorted({r["country_code"] for r in options_rows if r["country_code"]}),
            "leagues": sorted({r["league_group"] for r in options_rows if r["league_group"]}),
        }
        context = {}
        if group == "skater":
            context = {
                "top_combine": [
                    dict(r)
                    for r in connection.execute(
                        """
                        SELECT overall_pick, player_name, position_code, team_abbrev, amateur_league,
                               combine_perf_top10_count, combine_perf_score, skater_prospect_rank
                        FROM draft_prospect_projections WHERE draft_year = ? AND is_skater_pick = 1 AND combine_any_perf_top10 = 1
                        ORDER BY combine_perf_score DESC, overall_pick ASC LIMIT 8
                        """,
                        (draft_year,),
                    )
                ],
                "top_ncaa": [
                    dict(r)
                    for r in connection.execute(
                        """
                        SELECT overall_pick, player_name, position_code, team_abbrev, ncaa_pre_draft_gp,
                               ncaa_draft_season_ppg, ncaa_draft_season_ppg_rel, ncaa_draft_season_class_code,
                               skater_prospect_rank
                        FROM draft_prospect_projections WHERE draft_year = ? AND is_skater_pick = 1 AND has_ncaa_pre_draft = 1
                        ORDER BY ncaa_draft_season_ppg_rel DESC, overall_pick ASC LIMIT 8
                        """,
                        (draft_year,),
                    )
                ],
            }
        summary = _meta_bundle(connection, root)
        return jsonify(
            {
                "group": group,
                "draft_year": draft_year,
                "rows": rows,
                "total": int(total),
                "page": page,
                "page_size": page_size,
                "pages": pages,
                "sort": sort_key,
                "order": direction.lower(),
                "filters": filters,
                "context": context,
                "enrichment": (summary["model"].get("prospect") or {}).get("enrichment", {}),
                "model": {
                    "probability": (summary["model"].get("prospect") or {}).get("skater_probability", {}),
                    "career": (summary["model"].get("prospect") or {}).get("career_ppg", {}),
                    "goalie": (summary["model"].get("prospect") or {}).get("goalie_probability", {}),
                },
            }
        )

    @app.route("/api/prospects/<int:overall_pick>")
    def prospect_detail(overall_pick: int):
        connection = db()
        year_row = connection.execute("SELECT MAX(draft_year) AS y FROM draft_prospect_projections").fetchone()
        draft_year = int(year_row["y"]) if year_row and year_row["y"] else 2026
        row = connection.execute(
            "SELECT * FROM draft_prospect_projections WHERE draft_year = ? AND overall_pick = ?",
            (draft_year, overall_pick),
        ).fetchone()
        if row is None:
            abort(404)
        pick = connection.execute(
            "SELECT amateur_club, amateur_league, first_name, last_name, team_name, player_id, nhl_player_id, birth_date, birth_year, birth_date_source FROM draft_picks WHERE draft_year = ? AND overall_pick = ?",
            (draft_year, overall_pick),
        ).fetchone()
        row_dict = _augment_prospect_rows(connection, [dict(row)], draft_year)[0]
        current_player = None
        if pick is not None and pick["player_id"] is not None:
            row_current = connection.execute(
                "SELECT player_id, player_name, team, position, games_played_to_date, points_to_date "
                "FROM current_season_projections WHERE player_id = ?",
                (pick["player_id"],),
            ).fetchone()
            current_player = dict(row_current) if row_current else None
        keys = list(_ncaa_name_keys(row_dict["player_name"]))
        combine_tests = []
        if keys:
            marks = ",".join("?" for _ in keys)
            combine_tests = [
                dict(r)
                for r in connection.execute(
                    f"SELECT test_name, test_group, rank, value_text FROM combine_top10_results WHERE draft_year = ? AND name_key IN ({marks}) ORDER BY test_group DESC, test_name, rank",
                    [draft_year, *keys],
                )
            ]
        ncaa_seasons = []
        if keys:
            marks = ",".join("?" for _ in keys)
            candidates = connection.execute(
                f"""
                SELECT season_end, season_label, player_name, team, position, class_year, gp, goals, assists, points,
                       points_per_game, ppg_rel, league_ppg
                FROM ncaa_skater_seasons
                WHERE name_key IN ({marks}) AND season_end BETWEEN ? AND ?
                ORDER BY season_end DESC
                """,
                [*keys, draft_year - 3, draft_year],
            ).fetchall()
            school = normalize_school_name(pick["amateur_club"]) if pick and pick["amateur_club"] else ""
            for candidate in candidates:
                if not school or normalize_school_name(candidate["team"]) == school:
                    ncaa_seasons.append(dict(candidate))
        return jsonify({"row": row_dict, "draft_pick": dict(pick) if pick else None, "current_player": current_player, "combine_tests": combine_tests, "ncaa_seasons": ncaa_seasons})

    @app.route("/api/playoffs")
    def playoffs():
        connection = db()
        q = (request.args.get("q") or "").strip()
        conference = (request.args.get("conference") or "").strip().upper()
        try:
            rows = [
                dict(r)
                for r in connection.execute(
                    "SELECT * FROM team_playoff_odds ORDER BY playoff_odds DESC, points DESC, team ASC"
                )
            ]
        except sqlite3.Error:
            return jsonify({"rows": [], "summary": {}, "filters": {"conferences": []}})
        filters = {
            "conferences": sorted({r["conference"] for r in rows if r.get("conference")}),
            "divisions": sorted({r["division"] for r in rows if r.get("division")}),
        }
        if q:
            needle = q.casefold()
            rows = [
                r
                for r in rows
                if needle in str(r.get("team", "")).casefold()
                or needle in str(r.get("team_name", "")).casefold()
            ]
        if conference:
            rows = [r for r in rows if str(r.get("conference", "")).upper() == conference]
        try:
            injury_rows = [
                dict(r) for r in connection.execute("SELECT * FROM team_injuries ORDER BY is_ir DESC, team, player_name")
            ]
        except sqlite3.Error:
            injury_rows = []
        try:
            impact_rows = [
                dict(r)
                for r in connection.execute(
                    """
                    SELECT player_id, player_name, team, position, games_played, missed_games, projected_ros_points,
                           injury_adjusted_ros_points, xg_swing_per_game, goal_swing_per_game, win_swing,
                           est_points_swing, points_share, impact_driver, playoff_odds_delta,
                           injury_status, injury_group, load_bearing_label
                    FROM team_player_impact ORDER BY est_points_swing DESC LIMIT 8
                    """
                )
            ]
        except sqlite3.Error:
            impact_rows = []
        meta = _meta_bundle(connection, root)
        return jsonify(
            {
                "rows": rows,
                "total": len(rows),
                "filters": filters,
                "summary": meta.get("team_analysis") or {},
                "top_impact": impact_rows,
                "injuries": injury_rows[:200],
                "injury_count": len(injury_rows),
                "context_downloaded_at_utc": (meta.get("team_analysis") or {}).get("context_downloaded_at_utc"),
                "source": meta.get("source", {}),
            }
        )

    @app.route("/api/team-analysis/players")
    def team_analysis_players():
        connection = db()
        q = (request.args.get("q") or "").strip()
        team = (request.args.get("team") or "").strip().upper()
        label = (request.args.get("label") or "").strip()
        injured = request.args.get("injured") in {"1", "true", "yes"}
        page, page_size = _paging()
        sort_map = {
            "est_points_swing": "est_points_swing",
            "playoff_odds_delta": "playoff_odds_delta",
            "xg_swing_per_game": "xg_swing_per_game",
            "goal_swing_per_game": "goal_swing_per_game",
            "win_swing": "win_swing",
            "missed_games": "missed_games",
            "points_share": "points_share",
            "projected_ros_points": "projected_ros_points",
            "impact_driver": "impact_driver",
            "injury_adjusted_ros_points": "injury_adjusted_ros_points",
            "toi5v5_per_game": "toi5v5_per_game",
            "games_played": "games_played",
            "player_name": "player_name",
            "team": "team",
        }
        sort_expr, direction, sort_key = _order(
            request.args.get("sort", "est_points_swing"),
            request.args.get("order", "desc"),
            sort_map,
            "est_points_swing",
            "desc",
            "est_points_swing",
        )
        where = ["1 = 1"]
        params: list = []
        if q:
            where.append("instr(lower(player_name), lower(?)) > 0")
            params.append(q)
        if team:
            where.append("team = ?")
            params.append(team)
        if label:
            where.append("load_bearing_label = ?")
            params.append(label)
        if injured:
            where.append("COALESCE(injury_status, '') <> ''")
        where_sql = " AND ".join(where)
        try:
            total = connection.execute(
                f"SELECT COUNT(*) FROM team_player_impact WHERE {where_sql}", params
            ).fetchone()[0]
            pages = max(1, (int(total) + page_size - 1) // page_size)
            rows = [
                dict(r)
                for r in connection.execute(
                    f"SELECT * FROM team_player_impact WHERE {where_sql} "
                    f"ORDER BY {sort_expr} {direction}, projected_ros_points DESC, player_name ASC "
                    "LIMIT ? OFFSET ?",
                    [*params, page_size, (page - 1) * page_size],
                )
            ]
            filters = {
                "teams": [r[0] for r in connection.execute("SELECT DISTINCT team FROM team_player_impact ORDER BY team")],
                "labels": [r[0] for r in connection.execute("SELECT DISTINCT load_bearing_label FROM team_player_impact ORDER BY load_bearing_label")],
            }
        except sqlite3.Error:
            total, pages, rows = 0, 1, []
            filters = {"teams": [], "labels": []}
        return jsonify(
            {
                "rows": rows,
                "total": int(total),
                "page": page,
                "page_size": page_size,
                "pages": pages,
                "sort": sort_key,
                "order": direction.lower(),
                "filters": filters,
            }
        )

    @app.route("/api/playoff-predictor")
    def playoff_predictor():
        connection = db()
        try:
            title_odds = [
                dict(r)
                for r in connection.execute(
                    """
                    SELECT t.*, p.team_name, p.conference_name, p.division_name
                    FROM playoff_title_odds t
                    LEFT JOIN team_playoff_odds p ON p.team = t.team AND p.season = t.season
                    ORDER BY t.title_odds DESC, t.finals_odds DESC, t.conference_odds DESC, t.team ASC
                    """
                )
            ]
        except sqlite3.Error:
            title_odds = []
        try:
            top_skaters = [
                dict(r)
                for r in connection.execute(
                    """
                    SELECT c.*, CASE WHEN p.player_id IS NOT NULL THEN 1 ELSE 0 END AS has_profile
                    FROM playoff_player_career c
                    LEFT JOIN players p ON p.player_id = c.player_id
                    WHERE c.player_type = 'skater' AND c.playoff_gp >= 20
                    ORDER BY c.clutch_score DESC, c.points DESC LIMIT 8
                    """
                )
            ]
            top_goalies = [
                dict(r)
                for r in connection.execute(
                    """
                    SELECT c.*, CASE WHEN p.player_id IS NOT NULL THEN 1 ELSE 0 END AS has_profile
                    FROM playoff_player_career c
                    LEFT JOIN players p ON p.player_id = c.player_id
                    WHERE c.player_type = 'goalie' AND c.playoff_gp >= 10
                    ORDER BY c.clutch_score DESC, c.playoff_gp DESC LIMIT 6
                    """
                )
            ]
        except sqlite3.Error:
            top_skaters, top_goalies = [], []
        try:
            bracket = [
                dict(r)
                for r in connection.execute(
                    "SELECT * FROM playoff_projected_bracket ORDER BY round, CASE conference WHEN 'E' THEN 1 WHEN 'W' THEN 2 ELSE 3 END, slot"
                )
            ]
        except sqlite3.Error:
            bracket = []
        meta = _meta_bundle(connection, root)
        summary = meta.get("playoff_analysis") or {}
        return jsonify(
            {
                "summary": summary,
                "title_odds": title_odds,
                "bracket": bracket,
                "top_skaters": top_skaters,
                "top_goalies": top_goalies,
                "recent_champions": summary.get("recent_champions", []),
                "movement": summary.get("movement") or {},
                "model": summary.get("series_model", {}),
                "source": meta.get("source", {}),
            }
        )

    @app.route("/api/playoff-performers")
    def playoff_performers():
        connection = db()
        player_type = "goalie" if request.args.get("type", "skater").lower() in {"goalie", "goalies", "g"} else "skater"
        q = (request.args.get("q") or "").strip()
        team = (request.args.get("team") or "").strip().upper()
        page, page_size = _paging()
        sort_map = {
            "clutch_score": "c.clutch_score",
            "playoff_ppg": "c.playoff_ppg",
            "ppg_delta": "c.ppg_delta",
            "points": "c.points",
            "goals": "c.goals",
            "playoff_gp": "c.playoff_gp",
            "playoff_sv_pct": "c.playoff_sv_pct",
            "sv_pct_delta": "c.sv_pct_delta",
            "championships": "c.championships",
            "player_name": "c.player_name",
            "last_team": "c.last_team",
        }
        sort_expr, direction, sort_key = _order(
            request.args.get("sort", "clutch_score"),
            request.args.get("order", "desc"),
            sort_map,
            "clutch_score",
            "desc",
            "clutch_score",
        )
        where = ["c.player_type = ?"]
        params: list = [player_type]
        if q:
            where.append("instr(lower(c.player_name), lower(?)) > 0")
            params.append(q)
        if team:
            where.append("c.last_team = ?")
            params.append(team)
        if player_type == "skater":
            where.append("c.playoff_gp >= 10")
        else:
            where.append("c.playoff_gp >= 5")
        where_sql = " AND ".join(where)
        try:
            total = connection.execute(
                f"SELECT COUNT(*) FROM playoff_player_career c WHERE {where_sql}", params
            ).fetchone()[0]
            pages = max(1, (int(total) + page_size - 1) // page_size)
            rows = [
                dict(r)
                for r in connection.execute(
                    f"""
                    SELECT c.*, CASE WHEN p.player_id IS NOT NULL THEN 1 ELSE 0 END AS has_profile
                    FROM playoff_player_career c
                    LEFT JOIN players p ON p.player_id = c.player_id
                    WHERE {where_sql}
                    ORDER BY {sort_expr} {direction}, c.points DESC, c.player_name ASC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, page_size, (page - 1) * page_size],
                )
            ]
            teams = [
                r[0]
                for r in connection.execute(
                    "SELECT DISTINCT last_team FROM playoff_player_career WHERE player_type = ? AND last_team IS NOT NULL ORDER BY last_team",
                    (player_type,),
                )
            ]
        except sqlite3.Error:
            total, pages, rows, teams = 0, 1, [], []
        return jsonify(
            {
                "rows": rows,
                "total": int(total),
                "page": page,
                "page_size": page_size,
                "pages": pages,
                "sort": sort_key,
                "order": direction.lower(),
                "filters": {"teams": teams},
                "type": player_type,
            }
        )

    @app.route("/api/update/status")
    def update_status():
        updater = get_updater()
        status = updater.status()
        meta = _metadata(db())
        status["last_check_utc"] = meta.get("last_update_check_utc")
        status["last_data_pulled_utc"] = meta.get("last_data_pulled_utc")
        status["last_status"] = meta.get("last_update_status")
        status["last_message"] = meta.get("last_update_message")
        status["last_run_utc"] = meta.get("last_update_run_utc")
        status["model_built_at_utc"] = meta.get("model_built_at_utc")
        status["team_analysis_built_at_utc"] = meta.get("team_analysis_built_at_utc")
        return jsonify(status)

    @app.route("/api/update", methods=["POST"])
    def trigger_update():
        updater = get_updater()
        status = updater.trigger(force=True)
        return jsonify(status), 202

    @app.route("/api/breakouts")
    def breakouts():
        connection = db()
        season_arg = request.args.get("season")
        season = int(season_arg) if season_arg and season_arg.isdigit() else None
        return jsonify(_breakout_payload(connection, season))

    @app.route("/api/teams")
    def teams():
        connection = db()
        season_arg = request.args.get("season")
        season = int(season_arg) if season_arg and season_arg.isdigit() else _latest_complete(connection)["season"]
        season_row = connection.execute("SELECT season, season_label, status, is_complete FROM seasons WHERE season = ?", (season,)).fetchone()
        if season_row is None:
            abort(404)
        rows = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM team_season_totals WHERE season = ? ORDER BY x_goals_pct DESC, team ASC",
                (season,),
            )
        ]
        leaders = {
            "x_goals_pct": max(rows, key=lambda r: r["x_goals_pct"] or 0, default=None),
            "goals_for": max(rows, key=lambda r: r["goals_for"] or 0, default=None),
            "goals_against": min(rows, key=lambda r: r["goals_against"] or 10**9, default=None),
        }
        return jsonify(
            {
                "season": season,
                "season_row": dict(season_row),
                "rows": rows,
                "leaders": leaders,
                "seasons": _seasons(connection),
            }
        )

    @app.route("/api/teams/<team>")
    def team_detail(team: str):
        connection = db()
        team = team.upper()
        row = connection.execute("SELECT 1 FROM team_season_totals WHERE team = ? LIMIT 1", (team,)).fetchone()
        if row is None:
            abort(404)
        season_arg = request.args.get("season")
        season = int(season_arg) if season_arg and season_arg.isdigit() else _latest_complete(connection)["season"]
        selected = connection.execute("SELECT * FROM team_season_totals WHERE team = ? AND season = ?", (team, season)).fetchone()
        history = [dict(r) for r in connection.execute("SELECT * FROM team_season_totals WHERE team = ? ORDER BY season", (team,))]
        skaters = [
            dict(r)
            for r in connection.execute(
                """
                SELECT player_id, player_name, position, age_at_season_start AS age, draft_label, games_played, goals,
                       assists, points, points_per_game, power_play_points, on_ice_x_goals_pct, teammate_ppg_weighted
                FROM player_season_analysis WHERE team = ? AND season = ? ORDER BY points DESC, player_name ASC LIMIT 12
                """,
                (team, season),
            )
        ]
        goalies = [
            dict(r)
            for r in connection.execute(
                """
                SELECT player_id, player_name, games_played, save_pct, goals_against_avg, goals_saved_above_expected
                FROM goalie_season_totals WHERE team = ? AND season = ? ORDER BY games_played DESC LIMIT 5
                """,
                (team, season),
            )
        ]
        playoff = None
        injuries = []
        impact_players = []
        title_row = None
        playoff_history = []
        try:
            row_playoff = connection.execute(
                "SELECT * FROM team_playoff_odds WHERE team = ? ORDER BY as_of_date DESC LIMIT 1", (team,)
            ).fetchone()
            playoff = dict(row_playoff) if row_playoff else None
            injuries = [
                dict(r)
                for r in connection.execute(
                    "SELECT * FROM team_injuries WHERE team = ? ORDER BY is_ir DESC, player_name", (team,)
                )
            ]
            impact_players = [
                dict(r)
                for r in connection.execute(
                    """
                    SELECT player_id, player_name, position, games_played, missed_games, toi5v5_per_game, points_share,
                           xg_swing_per_game, goal_swing_per_game, win_with, win_without, win_swing,
                           est_points_swing, injury_status, injury_group, impact_driver,
                           projected_ros_points, injury_adjusted_ros_points, playoff_odds_with,
                           playoff_odds_without, playoff_odds_delta, load_bearing_label
                    FROM team_player_impact WHERE team = ?
                    ORDER BY est_points_swing DESC, projected_ros_points DESC LIMIT 12
                    """,
                    (team,),
                )
            ]
            row_title = connection.execute(
                "SELECT * FROM playoff_title_odds WHERE team = ? ORDER BY season DESC LIMIT 1",
                (team,),
            ).fetchone()
            title_row = dict(row_title) if row_title else None
            playoff_history = [
                dict(r)
                for r in connection.execute(
                    "SELECT season, season_label, series_played, series_won, playoff_gp, playoff_wins, "
                    "playoff_losses, champion FROM playoff_team_seasons WHERE team = ? "
                    "ORDER BY season DESC LIMIT 8",
                    (team,),
                )
            ]
        except sqlite3.Error:
            playoff, injuries, impact_players = None, [], []
            title_row, playoff_history = None, []
        return jsonify(
            {
                "team": team,
                "season": season,
                "selected": dict(selected) if selected else None,
                "history": history,
                "skaters": skaters,
                "goalies": goalies,
                "playoff": playoff,
                "injuries": injuries,
                "impact_players": impact_players,
                "title": title_row,
                "playoff_history": playoff_history,
            }
        )

    @app.route("/api/goalies")
    def goalies():
        connection = db()
        season_arg = request.args.get("season")
        season = int(season_arg) if season_arg and season_arg.isdigit() else _latest_complete(connection)["season"]
        season_row = connection.execute("SELECT season, season_label, status, is_complete FROM seasons WHERE season = ?", (season,)).fetchone()
        if season_row is None:
            abort(404)
        rows = []
        for row in connection.execute(
            """
            SELECT g.*, d.draft_year, d.round, d.overall_pick, d.team_abbrev AS draft_team
            FROM goalie_season_totals g
            LEFT JOIN draft_picks d ON d.player_id = g.player_id AND d.draft_year IS NOT NULL
            WHERE g.season = ?
            ORDER BY g.goals_saved_above_expected DESC, g.save_pct DESC
            """,
            (season,),
        ):
            item = dict(row)
            item["draft_label"] = (
                f"{int(item['draft_year'])} R{int(item['round'])} #{int(item['overall_pick'])}"
                if item.get("draft_year") is not None and item.get("round") is not None and item.get("overall_pick") is not None
                else "Undrafted"
            )
            rows.append(item)
        return jsonify({"season": season, "season_row": dict(season_row), "rows": rows, "seasons": _seasons(connection)})

    @app.route("/api/data")
    def data_page():
        connection = db()
        bundle = _meta_bundle(connection, root)
        clean_report = {}
        report_path = root / "data" / "clean_report.json"
        if report_path.is_file():
            try:
                clean_report = json.loads(report_path.read_text())
            except ValueError:
                clean_report = {}
        manifests = {}
        for name, rel in (
            ("money_puck", "data/raw/manifest.json"),
            ("nhl_draft", "data/raw/nhl_draft/manifest.json"),
            ("nhl_bios", "data/raw/nhl_bios/manifest.json"),
            ("nhl_players", "data/raw/nhl_players/manifest.json"),
            ("game_logs", "data/raw/game_logs/manifest.json"),
            ("ncaa", "data/raw/ncaa/manifest.json"),
            ("combine", "data/raw/combine/manifest.json"),
            ("nhl_context", "data/raw/nhl_context/manifest.json"),
            ("headshots", "data/raw/headshots/manifest.json"),
            ("playoffs", "data/raw/playoffs/manifest.json"),
        ):
            path = root / rel
            if path.is_file():
                try:
                    manifest = json.loads(path.read_text())
                    manifests[name] = {
                        "files": len(manifest.get("files", [])),
                        "downloaded_at_utc": manifest.get("downloaded_at_utc"),
                        "warnings": manifest.get("warnings", []),
                    }
                except ValueError:
                    continue
        return jsonify(
            {
                "meta": bundle,
                "clean_report": {
                    "all_checks_passed": clean_report.get("all_checks_passed"),
                    "checks": clean_report.get("checks", []),
                    "warnings": clean_report.get("warnings", []),
                    "seasons": clean_report.get("seasons", {}),
                    "tables": clean_report.get("tables", {}),
                    "analysis": clean_report.get("analysis", {}),
                    "draft": clean_report.get("draft", {}),
                    "generated_at_utc": clean_report.get("generated_at_utc"),
                },
                "manifests": manifests,
                "reports": bundle["reports"],
            }
        )

    return app


app = create_app()
