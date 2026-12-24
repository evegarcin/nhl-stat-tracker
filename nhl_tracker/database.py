"""Write cleaned tables, indexes, views, and metadata into a SQLite database."""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .clean import CleanData

TABLE_WRITE_ORDER = (
    "seasons",
    "players",
    "skater_seasons",
    "goalie_seasons",
    "team_seasons",
    "line_seasons",
    "line_members",
    "draft_picks",
    "nhl_player_details",
    "player_season_analysis",
)
TABLE_NAME_FOR_KIND = {
    "seasons": "seasons",
    "players": "players",
    "skaters": "skater_seasons",
    "goalies": "goalie_seasons",
    "teams": "team_seasons",
    "lines": "line_seasons",
    "line_members": "line_members",
    "draft_picks": "draft_picks",
    "nhl_player_details": "nhl_player_details",
    "player_season_analysis": "player_season_analysis",
}

INDEX_SQL = """
CREATE UNIQUE INDEX ux_seasons ON seasons(season);
CREATE UNIQUE INDEX ux_players ON players(player_id);
CREATE UNIQUE INDEX ux_skater_seasons
    ON skater_seasons(season, player_id, situation);
CREATE INDEX ix_skater_seasons_player ON skater_seasons(player_id, season);
CREATE INDEX ix_skater_seasons_team ON skater_seasons(season, team);
CREATE UNIQUE INDEX ux_goalie_seasons
    ON goalie_seasons(season, player_id, situation);
CREATE INDEX ix_goalie_seasons_player ON goalie_seasons(player_id, season);
CREATE INDEX ix_goalie_seasons_team ON goalie_seasons(season, team);
CREATE UNIQUE INDEX ux_team_seasons ON team_seasons(season, team, situation);
CREATE INDEX ix_team_seasons_team ON team_seasons(team, season);
CREATE UNIQUE INDEX ux_line_seasons
    ON line_seasons(season, team, line_id, position);
CREATE INDEX ix_line_seasons_team ON line_seasons(season, team);
CREATE UNIQUE INDEX ux_line_members
    ON line_members(season, team, line_id, player_id);
CREATE INDEX ix_line_members_player ON line_members(player_id, season);
CREATE UNIQUE INDEX ux_draft_picks ON draft_picks(draft_year, overall_pick);
CREATE UNIQUE INDEX ux_draft_picks_player
    ON draft_picks(player_id) WHERE player_id IS NOT NULL;
CREATE INDEX ix_draft_picks_player ON draft_picks(player_id);
CREATE UNIQUE INDEX ux_nhl_player_details ON nhl_player_details(player_id);
CREATE UNIQUE INDEX ux_player_season_analysis
    ON player_season_analysis(season, player_id);
CREATE INDEX ix_player_season_analysis_player
    ON player_season_analysis(player_id, season);
CREATE INDEX ix_player_season_analysis_draft
    ON player_season_analysis(draft_year, draft_overall_pick);
CREATE INDEX ix_player_season_analysis_team
    ON player_season_analysis(season, team);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _views_sql_path() -> Path:
    return Path(__file__).resolve().parent.parent / "sql" / "views.sql"


def write_database(
    clean_data: CleanData,
    db_path: Path,
    *,
    views_sql_path: Path | None = None,
    built_at_utc: str | None = None,
) -> dict:
    """Build a fresh SQLite database atomically and return a summary."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_name(db_path.name + ".tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    views_path = Path(views_sql_path) if views_sql_path else _views_sql_path()
    views_sql = views_path.read_text()
    built_at = built_at_utc or _utc_now()

    tables_for_db = {
        TABLE_NAME_FOR_KIND[key]: frame for key, frame in clean_data.tables.items()
    }

    connection = sqlite3.connect(tmp_path)
    try:
        for table_name in TABLE_WRITE_ORDER:
            if table_name not in tables_for_db:
                raise KeyError(f"Missing table for database: {table_name}")
            tables_for_db[table_name].to_sql(
                table_name,
                connection,
                if_exists="fail",
                index=False,
                chunksize=5000,
            )

        connection.executescript(INDEX_SQL)

        # Small key/value table for provenance and caveats.
        connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT)")
        seasons = tables_for_db["seasons"]
        complete = seasons.loc[seasons["is_complete"] == 1, "season_label"].tolist()
        in_progress = seasons.loc[seasons["is_complete"] == 0, "season_label"].tolist()
        manifest = clean_data.manifest
        metadata_rows = [
            ("source_name", "MoneyPuck.com"),
            ("source_url", manifest.get("source_url", "https://moneypuck.com/data.htm")),
            (
                "source_credit",
                "Data source: MoneyPuck.com. Free to use for non-commercial purposes; "
                "clearly credit MoneyPuck.com in any output.",
            ),
            ("source_updated_at", manifest.get("source_updated_at") or "unknown"),
            ("downloaded_at_utc", manifest.get("downloaded_at_utc") or "unknown"),
            ("built_at_utc", built_at),
            ("schema_version", str(manifest.get("schema_version", 1))),
            (
                "seasons_covered",
                f"{seasons['season_label'].iloc[0]} to {seasons['season_label'].iloc[-1]} "
                f"({len(seasons)} season{'s' if len(seasons) != 1 else ''})",
            ),
            ("complete_seasons", ", ".join(complete)),
            ("in_progress_seasons", ", ".join(in_progress) or "none"),
            (
                "traded_player_note",
                "MoneyPuck season summaries assign one team per player-season; "
                "team splits and stints are not available in this table.",
            ),
        ]
        extras = getattr(clean_data, "extras", {}) or {}
        draft_meta = extras.get("draft_meta") or {}
        draft_report = extras.get("draft_match_report") or {}
        draft_bios = extras.get("draft_bios_report") or {}
        details_meta = extras.get("player_details_meta") or {}
        if draft_meta:
            metadata_rows.extend(
                [
                    ("draft_source_name", draft_meta.get("source_name") or "NHL.com"),
                    (
                        "draft_source_url",
                        draft_meta.get("source_url")
                        or "https://api-web.nhle.com/v1/draft/picks/{year}/all",
                    ),
                    (
                        "draft_years_covered",
                        f"{draft_meta.get('first_draft_year')} to "
                        f"{draft_meta.get('last_draft_year')} "
                        f"({len(draft_meta.get('draft_years', []))} draft classes)",
                    ),
                    ("draft_picks_total", str(draft_meta.get("picks", ""))),
                    (
                        "draft_picks_matched_players",
                        str(draft_report.get("picks_matched", "")),
                    ),
                    (
                        "draft_match_summary",
                        json.dumps(
                            {
                                "matches_by_method": draft_report.get("matches_by_method", {}),
                                "players_matched_to_pick": draft_report.get(
                                    "players_matched_to_pick"
                                ),
                                "verified_undrafted_players": draft_report.get(
                                    "verified_undrafted_players"
                                ),
                                "unreviewed_ambiguous_players": len(
                                    draft_report.get("needs_review_ids", [])
                                ),
                            },
                            sort_keys=True,
                        ),
                    ),
                    (
                        "nhl_player_details_source",
                        details_meta.get("source_url")
                        or "https://api-web.nhle.com/v1/player/{player_id}/landing",
                    ),
                    (
                        "nhl_player_details_count",
                        str(details_meta.get("players", "")),
                    ),
                    (
                        "draft_birth_date_source",
                        "NHL.com statistics bios (season-by-season), NHL.com player search "
                        "index and player landing pages (draftDetails-verified).",
                    ),
                    (
                        "draft_birth_date_summary",
                        json.dumps(
                            {
                                "picks_with_birth_date": draft_bios.get(
                                    "picks_with_birth_date"
                                ),
                                "picks_total": draft_bios.get("picks_total"),
                                "draftable_picks": draft_bios.get("draftable_picks"),
                                "placeholder_picks": draft_bios.get(
                                    "placeholder_picks"
                                ),
                                "birth_date_coverage_pct": draft_bios.get(
                                    "birth_date_coverage_pct"
                                ),
                                "first_round_with_birth_date": draft_bios.get(
                                    "first_round_with_birth_date"
                                ),
                                "first_round_picks": draft_bios.get(
                                    "first_round_picks"
                                ),
                                "first_round_coverage_pct": draft_bios.get(
                                    "first_round_coverage_pct"
                                ),
                                "sources": draft_bios.get("sources", {}),
                            },
                            sort_keys=True,
                        ),
                    ),
                    (
                        "rookie_definition",
                        "First season after 2008-09 in which a skater has >= 25 GP, "
                        "fewer than 25 GP in all prior seasons in this database, and is "
                        "age 26 or younger on Oct 1. Players first appearing in 2008-09 "
                        "are not flagged because pre-2008 games are outside the data.",
                    ),
                    (
                        "teammate_metric_definition",
                        "Ice-time-weighted scoring rates of the other members of the "
                        "player's tracked 5-on-5 forward line (forwards) or defence "
                        "pairing (defencemen), using MoneyPuck line rows. Coverage is "
                        "tracked_teammate_ice_time / the player's 5-on-5 ice time.",
                    ),
                ]
            )
        connection.executemany(
            "INSERT INTO metadata(key, value) VALUES (?, ?)", metadata_rows
        )

        connection.executescript(views_sql)
        connection.execute("ANALYZE")
        connection.commit()

        table_counts = {
            table_name: int(
                connection.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
            )
            for table_name in TABLE_WRITE_ORDER
        }
        view_names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master "
                "WHERE type = 'view' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
        ]
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            raise RuntimeError(f"SQLite integrity_check failed: {integrity}")
    finally:
        connection.close()

    os.replace(tmp_path, db_path)
    return {
        "db_path": str(db_path),
        "bytes": db_path.stat().st_size,
        "built_at_utc": built_at,
        "tables": table_counts,
        "views": view_names,
    }
