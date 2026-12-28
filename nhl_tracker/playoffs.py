"""Historical playoff data, playoff performer scoring, and title odds.

Data sources (cached under ``data/raw/playoffs/``):
* NHL official playoff brackets: ``/v1/playoff-bracket/{year}``
* NHL club playoff skater/goalie stats: ``/v1/club-stats/{team}/{season}/{gameType}``

The module builds historical playoff tables, compares playoff production to
regular-season production for player performers, validates a series-winner
model out of time, and projects current title odds from the team simulation.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import roc_auc_score
from sklearn.preprocessing import StandardScaler

from .download import (
    PayloadError,
    PoliteDownloader,
    _atomic_write,
    _sha256,
    validate_payload,
)

LOGGER = logging.getLogger(__name__)

PLAYOFF_SCHEMA_VERSION = 1
PLAYOFF_START_SEASONS = tuple(range(2016, 2026))
PLAYOFF_BRACKET_URL = "https://api-web.nhle.com/v1/playoff-bracket/{year}"
PLAYOFF_TEAM_STATS_URL = "https://api-web.nhle.com/v1/club-stats/{team}/{season_id}/3"
PLAYOFF_USER_AGENT = (
    "nhl-stat-tracker/0.6 (personal, non-commercial research; "
    "polite cached NHL playoff data)"
)
PRIOR_PLAYOFF_SEASONS = 3
PLAYOFF_SIMS = 3000
SERIES_MODEL_C = 0.1
SERIES_LOGIT_CAP = 0.5


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def season_id(season: int) -> str:
    start = int(season)
    return f"{start}{start + 1}"


def _read_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _write_manifest(path: Path, manifest: dict) -> None:
    _atomic_write(path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))


def download_playoff_data(
    raw_dir: Path,
    *,
    seasons: tuple[int, ...] = PLAYOFF_START_SEASONS,
    refresh: bool = False,
    delay: float = 0.35,
    timeout: float = 45.0,
    session=None,
    sleep=time.sleep,
) -> dict:
    """Cache historical playoff brackets and team playoff stats."""
    raw_dir = Path(raw_dir)
    manifest_path = raw_dir / "manifest.json"
    manifest = _read_manifest(manifest_path) or {}
    entries: dict[str, dict] = {
        e["logical_name"]: e
        for e in manifest.get("files", [])
        if isinstance(e, dict) and e.get("logical_name")
    }
    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=3,
        session=session,
        user_agent=PLAYOFF_USER_AGENT,
        sleep=sleep,
    )

    def _fetch(logical_name: str, url: str) -> dict:
        path = raw_dir / logical_name
        previous = entries.get(logical_name)
        if not refresh and path.is_file() and previous:
            try:
                content = path.read_bytes()
                validate_payload(content, "json")
                if len(content) == previous.get("bytes") and _sha256(content) == previous.get("sha256"):
                    return previous
            except (OSError, PayloadError):
                pass
        LOGGER.info("Downloading playoff cache %s", logical_name)
        content, headers = downloader.get(url, expect="json")
        validate_payload(content, "json")
        _atomic_write(path, content)
        entry = {
            "logical_name": logical_name,
            "url": url,
            "raw_path": logical_name,
            "bytes": len(content),
            "sha256": _sha256(content),
            "content_type": headers.get("content_type"),
            "last_modified": headers.get("last_modified"),
            "downloaded_at_utc": _utc_now(),
        }
        entries[logical_name] = entry
        # Persist progress so an interrupted run can resume without refetching.
        current_manifest = {
            "schema_version": PLAYOFF_SCHEMA_VERSION,
            "source_name": "NHL.com official API",
            "source_url": "https://api-web.nhle.com/",
            "downloaded_at_utc": _utc_now(),
            "files": [entries[k] for k in sorted(entries)],
        }
        _write_manifest(manifest_path, current_manifest)
        return entry

    for season in seasons:
        year = int(season) + 1
        bracket_name = f"brackets/{year}.json"
        bracket_entry = _fetch(
            bracket_name, PLAYOFF_BRACKET_URL.format(year=year)
        )
        bracket = json.loads((raw_dir / bracket_entry["raw_path"]).read_text())
        teams = sorted(
            {
                team
                for series in bracket.get("series", [])
                for team in (
                    (series.get("topSeedTeam") or {}).get("abbrev"),
                    (series.get("bottomSeedTeam") or {}).get("abbrev"),
                )
                if team
            }
        )
        for team in teams:
            logical = f"teams/{season}/{team}.json"
            _fetch(
                logical,
                PLAYOFF_TEAM_STATS_URL.format(team=team, season_id=season_id(season)),
            )

    manifest = {
        "schema_version": PLAYOFF_SCHEMA_VERSION,
        "source_name": "NHL.com official API",
        "source_url": "https://api-web.nhle.com/",
        "downloaded_at_utc": _utc_now(),
        "seasons": [int(s) for s in seasons],
        "files": [entries[k] for k in sorted(entries)],
    }
    _write_manifest(manifest_path, manifest)
    return manifest


def parse_bracket_payload(payload: dict, season: int) -> tuple[pd.DataFrame, set[str]]:
    rows = []
    teams: set[str] = set()
    for series in payload.get("series", []) or []:
        top = series.get("topSeedTeam") or {}
        bottom = series.get("bottomSeedTeam") or {}
        top_team = top.get("abbrev")
        bottom_team = bottom.get("abbrev")
        if not top_team or not bottom_team:
            continue
        teams.update([top_team, bottom_team])
        top_wins = int(series.get("topSeedWins") or 0)
        bottom_wins = int(series.get("bottomSeedWins") or 0)
        winning_id = series.get("winningTeamId")
        if winning_id is not None and top.get("id") == winning_id:
            winner = top_team
        elif winning_id is not None and bottom.get("id") == winning_id:
            winner = bottom_team
        else:
            winner = top_team if top_wins > bottom_wins else bottom_team
        rows.append(
            {
                "season": int(season),
                "season_label": f"{int(season)}-{str(int(season) + 1)[-2:]}",
                "playoff_round": int(series.get("playoffRound") or 0),
                "series_letter": series.get("seriesLetter"),
                "series_title": series.get("seriesTitle"),
                "top_team": top_team,
                "bottom_team": bottom_team,
                "top_team_name": (top.get("name") or {}).get("default") if isinstance(top.get("name"), dict) else top.get("name"),
                "bottom_team_name": (bottom.get("name") or {}).get("default") if isinstance(bottom.get("name"), dict) else bottom.get("name"),
                "top_seed_rank": series.get("topSeedRank"),
                "top_seed_abbrev": series.get("topSeedRankAbbrev"),
                "bottom_seed_rank": series.get("bottomSeedRank"),
                "bottom_seed_abbrev": series.get("bottomSeedRankAbbrev"),
                "top_wins": top_wins,
                "bottom_wins": bottom_wins,
                "games_played": top_wins + bottom_wins,
                "winner": winner,
                "loser": bottom_team if winner == top_team else top_team,
                "top_won": int(winner == top_team),
            }
        )
    return pd.DataFrame(rows), teams


def _player_name(row: dict) -> str:
    first = row.get("firstName") or {}
    last = row.get("lastName") or {}
    first = first.get("default") if isinstance(first, dict) else first
    last = last.get("default") if isinstance(last, dict) else last
    if first or last:
        return f"{first or ''} {last or ''}".strip()
    return str(row.get("playerId") or "")


def parse_team_playoff_stats_payload(
    payload: dict, season: int, team: str
) -> pd.DataFrame:
    rows = []
    for skater in payload.get("skaters", []) or []:
        rows.append(
            {
                "season": int(season),
                "season_label": f"{int(season)}-{str(int(season) + 1)[-2:]}",
                "team": team,
                "player_id": skater.get("playerId"),
                "player_name": _player_name(skater),
                "position": skater.get("positionCode"),
                "player_type": "skater",
                "is_goalie": 0,
                "games_played": skater.get("gamesPlayed"),
                "goals": skater.get("goals"),
                "assists": skater.get("assists"),
                "points": skater.get("points"),
                "plus_minus": skater.get("plusMinus"),
                "penalty_minutes": skater.get("penaltyMinutes"),
                "pp_goals": skater.get("powerPlayGoals"),
                "sh_goals": skater.get("shorthandedGoals"),
                "game_winning_goals": skater.get("gameWinningGoals"),
                "overtime_goals": skater.get("overtimeGoals"),
                "shots": skater.get("shots"),
                "shooting_pct": skater.get("shootingPctg"),
                "avg_toi_seconds": skater.get("avgTimeOnIcePerGame"),
                "avg_shifts": skater.get("avgShiftsPerGame"),
                "faceoff_win_pct": skater.get("faceoffWinPctg"),
                "goalie_wins": np.nan,
                "goalie_losses": np.nan,
                "goalie_ot_losses": np.nan,
                "goals_against_average": np.nan,
                "save_pct": np.nan,
                "shots_against": np.nan,
                "saves": np.nan,
                "goals_against": np.nan,
                "shutouts": np.nan,
            }
        )
    for goalie in payload.get("goalies", []) or []:
        rows.append(
            {
                "season": int(season),
                "season_label": f"{int(season)}-{str(int(season) + 1)[-2:]}",
                "team": team,
                "player_id": goalie.get("playerId"),
                "player_name": _player_name(goalie),
                "position": "G",
                "player_type": "goalie",
                "is_goalie": 1,
                "games_played": goalie.get("gamesPlayed"),
                "goals": 0.0,
                "assists": 0.0,
                "points": 0.0,
                "plus_minus": np.nan,
                "penalty_minutes": np.nan,
                "pp_goals": np.nan,
                "sh_goals": np.nan,
                "game_winning_goals": np.nan,
                "overtime_goals": np.nan,
                "shots": np.nan,
                "shooting_pct": np.nan,
                "avg_toi_seconds": np.nan,
                "avg_shifts": np.nan,
                "faceoff_win_pct": np.nan,
                "goalie_wins": goalie.get("wins"),
                "goalie_losses": goalie.get("losses"),
                "goalie_ot_losses": goalie.get("overtimeLosses"),
                "goals_against_average": goalie.get("goalsAgainstAverage"),
                "save_pct": goalie.get("savePercentage"),
                "shots_against": goalie.get("shotsAgainst"),
                "saves": goalie.get("saves"),
                "goals_against": goalie.get("goalsAgainst"),
                "shutouts": goalie.get("shutouts"),
            }
        )
    numeric = [
        "games_played",
        "goals",
        "assists",
        "points",
        "plus_minus",
        "penalty_minutes",
        "pp_goals",
        "sh_goals",
        "game_winning_goals",
        "overtime_goals",
        "shots",
        "shooting_pct",
        "avg_toi_seconds",
        "avg_shifts",
        "faceoff_win_pct",
        "goalie_wins",
        "goalie_losses",
        "goalie_ot_losses",
        "goals_against_average",
        "save_pct",
        "shots_against",
        "saves",
        "goals_against",
        "shutouts",
    ]
    frame = pd.DataFrame(rows)
    for col in numeric:
        if col in frame:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    return frame


def build_playoff_season_tables(
    raw_dir: Path, seasons: tuple[int, ...] = PLAYOFF_START_SEASONS
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Read cached playoff JSON and return series, team-season, player-season tables."""
    raw_dir = Path(raw_dir)
    series_frames = []
    team_rows = []
    player_frames = []
    for season in seasons:
        bracket_path = raw_dir / "brackets" / f"{int(season) + 1}.json"
        if not bracket_path.is_file():
            continue
        bracket = json.loads(bracket_path.read_text())
        series_df, teams = parse_bracket_payload(bracket, int(season))
        if series_df.empty:
            continue
        series_frames.append(series_df)
        max_round = int(series_df["playoff_round"].max())
        final_series = series_df.loc[series_df["playoff_round"] == max_round]
        champion = final_series.iloc[-1]["winner"] if len(final_series) else None
        team_lookup = {}
        for row in series_df.itertuples(index=False):
            team_lookup[row.top_team] = row.top_team_name
            team_lookup[row.bottom_team] = row.bottom_team_name
        for team in sorted(teams):
            team_series = series_df.loc[
                (series_df["top_team"] == team) | (series_df["bottom_team"] == team)
            ]
            wins = 0
            losses = 0
            games = 0
            series_won = 0
            for s in team_series.itertuples(index=False):
                is_top = s.top_team == team
                team_wins = s.top_wins if is_top else s.bottom_wins
                team_losses = s.bottom_wins if is_top else s.top_wins
                wins += team_wins
                losses += team_losses
                games += team_wins + team_losses
                if s.winner == team:
                    series_won += 1
            team_rows.append(
                {
                    "season": int(season),
                    "season_label": f"{int(season)}-{str(int(season) + 1)[-2:]}",
                    "team": team,
                    "team_name": team_lookup.get(team),
                    "series_played": int(len(team_series)),
                    "series_won": int(series_won),
                    "rounds_won": int(series_won),
                    "playoff_gp": int(games),
                    "playoff_wins": int(wins),
                    "playoff_losses": int(losses),
                    "champion": int(team == champion),
                }
            )
            team_path = raw_dir / "teams" / str(int(season)) / f"{team}.json"
            if team_path.is_file():
                payload = json.loads(team_path.read_text())
                player_frames.append(parse_team_playoff_stats_payload(payload, int(season), team))
    series = pd.concat(series_frames, ignore_index=True) if series_frames else pd.DataFrame()
    team_seasons = pd.DataFrame(team_rows)
    players = pd.concat(player_frames, ignore_index=True) if player_frames else pd.DataFrame()
    return series, team_seasons, players


def attach_regular_and_build_careers(
    db_path: Path,
    players: pd.DataFrame,
    playoff_team_seasons: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Add regular-season context to playoff rows and build career performer table."""
    if players.empty:
        return players, pd.DataFrame()
    con = sqlite3.connect(db_path)
    try:
        regular_skaters = pd.read_sql_query(
            """
            SELECT player_id, season, games_played, points, points_per_game, position
            FROM player_season_analysis
            """,
            con,
        )
        regular_goalies = pd.read_sql_query(
            """
            SELECT player_id, season, games_played, save_pct, goals_against_avg,
                   goals_against, shots_on_goal_against, saves
            FROM goalie_season_totals
            """,
            con,
        )
    finally:
        con.close()
    regular_skaters = regular_skaters.drop_duplicates(["player_id", "season"], keep="first")
    regular_goalies["games_played"] = pd.to_numeric(regular_goalies["games_played"], errors="coerce")
    regular_goalies = regular_goalies.sort_values(["player_id", "season", "games_played"], ascending=[True, True, False]).drop_duplicates(["player_id", "season"], keep="first")

    out = players.copy()
    out["player_id"] = pd.to_numeric(out["player_id"], errors="coerce")
    out["season"] = pd.to_numeric(out["season"], errors="coerce")
    out["games_played"] = pd.to_numeric(out["games_played"], errors="coerce").fillna(0.0)
    for col in ("goals", "assists", "points", "save_pct", "shots_against", "saves", "goals_against", "goals_against_average"):
        out[col] = pd.to_numeric(out.get(col), errors="coerce")

    skater_reg = regular_skaters.rename(
        columns={"games_played": "regular_gp", "points": "regular_points", "points_per_game": "regular_ppg"}
    )
    out = out.merge(
        skater_reg[["player_id", "season", "regular_gp", "regular_points", "regular_ppg"]],
        on=["player_id", "season"],
        how="left",
    )
    goalie_reg = regular_goalies.rename(
        columns={
            "games_played": "regular_gp",
            "save_pct": "regular_save_pct",
            "goals_against_avg": "regular_gaa",
            "shots_on_goal_against": "regular_shots_against",
            "saves": "regular_saves",
        }
    )
    # Avoid duplicate regular_gp columns for goalies.
    goalie_reg_cols = goalie_reg[["player_id", "season", "regular_gp", "regular_save_pct", "regular_gaa", "regular_shots_against", "regular_saves"]].copy()
    out = out.merge(
        goalie_reg_cols,
        on=["player_id", "season"],
        how="left",
        suffixes=("", "_g"),
    )
    # For merged regular_gp, fill NaNs from the goalie merge if needed.
    if "regular_gp_g" in out.columns:
        out["regular_gp"] = out["regular_gp"].fillna(out["regular_gp_g"])
        out = out.drop(columns=["regular_gp_g"])
    out["regular_ppg"] = pd.to_numeric(out["regular_ppg"], errors="coerce")
    out["regular_save_pct"] = pd.to_numeric(out["regular_save_pct"], errors="coerce")
    out["playoff_ppg"] = np.where(
        (out["is_goalie"] == 0) & (out["games_played"] > 0),
        out["points"] / out["games_played"],
        np.nan,
    )
    out["ppg_delta"] = out["playoff_ppg"] - out["regular_ppg"]
    out["skater_clutch"] = (out["ppg_delta"] * out["games_played"] / (out["games_played"] + 10.0)).where(out["is_goalie"] == 0)
    out["goalie_sv_delta"] = (out["save_pct"] - out["regular_save_pct"]).where(out["is_goalie"] == 1)
    out["goalie_clutch"] = (out["goalie_sv_delta"] * out["games_played"] / (out["games_played"] + 10.0)).where(out["is_goalie"] == 1)
    out["clutch_score"] = out["skater_clutch"].fillna(out["goalie_clutch"]).fillna(0.0)

    # Championships per player-season/team.
    champs = playoff_team_seasons.loc[playoff_team_seasons["champion"] == 1, ["season", "team"]].drop_duplicates()
    out = out.merge(champs.assign(champion_season=1), on=["season", "team"], how="left")
    out["champion_season"] = out["champion_season"].fillna(0).astype(int)

    # Career aggregation.
    career_rows = []
    for pid, group in out.sort_values("season").groupby("player_id"):
        if pd.isna(pid):
            continue
        latest = group.iloc[-1]
        is_goalie = int(latest["is_goalie"])
        champ = int(group.groupby("season")["champion_season"].max().sum()) if len(group) else 0
        if is_goalie:
            shots = float(group["shots_against"].fillna(0).sum())
            saves = float(group["saves"].fillna(0).sum())
            gp = int(group["games_played"].fillna(0).sum())
            sv_pct = saves / shots if shots > 0 else np.nan
            reg_gp = float(group["regular_gp"].fillna(0).sum())
            reg_weights = group["regular_gp"].fillna(0)
            reg_sv = (
                (group["regular_save_pct"] * reg_weights).sum() / reg_weights.sum()
                if reg_weights.sum() > 0 and group["regular_save_pct"].notna().any()
                else np.nan
            )
            delta = sv_pct - reg_sv if pd.notna(sv_pct) and pd.notna(reg_sv) else np.nan
            clutch = delta * gp / (gp + 20.0) if pd.notna(delta) else 0.0
            career_rows.append(
                {
                    "player_id": int(pid),
                    "player_name": latest["player_name"],
                    "position": "G",
                    "player_type": "goalie",
                    "last_team": latest["team"],
                    "last_season": int(latest["season"]),
                    "last_season_label": latest["season_label"],
                    "playoff_seasons": int(group["season"].nunique()),
                    "playoff_gp": gp,
                    "goals": 0,
                    "assists": 0,
                    "points": 0,
                    "playoff_ppg": np.nan,
                    "regular_gp": int(reg_gp) if pd.notna(reg_gp) else 0,
                    "regular_ppg": np.nan,
                    "ppg_delta": np.nan,
                    "playoff_sv_pct": sv_pct,
                    "regular_save_pct": reg_sv,
                    "sv_pct_delta": delta,
                    "playoff_gaa": float(
                        (group["goals_against"].fillna(0).sum() * 60.0 / max(float(group["games_played"].fillna(0).sum()) * 60.0, 1.0))
                    ) if False else np.nan,
                    "clutch_score": clutch,
                    "championships": champ,
                }
            )
        else:
            gp = int(group["games_played"].fillna(0).sum())
            goals = int(group["goals"].fillna(0).sum())
            assists = int(group["assists"].fillna(0).sum())
            points = int(group["points"].fillna(0).sum())
            playoff_ppg = points / gp if gp > 0 else np.nan
            reg_gp = float(group["regular_gp"].fillna(0).sum())
            reg_weights = group["regular_gp"].fillna(0)
            reg_ppg = (
                (group["regular_ppg"] * reg_weights).sum() / reg_weights.sum()
                if reg_weights.sum() > 0 and group["regular_ppg"].notna().any()
                else np.nan
            )
            delta = playoff_ppg - reg_ppg if pd.notna(playoff_ppg) and pd.notna(reg_ppg) else np.nan
            clutch = delta * gp / (gp + 20.0) if pd.notna(delta) else 0.0
            career_rows.append(
                {
                    "player_id": int(pid),
                    "player_name": latest["player_name"],
                    "position": latest["position"],
                    "player_type": "skater",
                    "last_team": latest["team"],
                    "last_season": int(latest["season"]),
                    "last_season_label": latest["season_label"],
                    "playoff_seasons": int(group["season"].nunique()),
                    "playoff_gp": gp,
                    "goals": goals,
                    "assists": assists,
                    "points": points,
                    "playoff_ppg": playoff_ppg,
                    "regular_gp": int(reg_gp) if pd.notna(reg_gp) else 0,
                    "regular_ppg": reg_ppg,
                    "ppg_delta": delta,
                    "playoff_sv_pct": np.nan,
                    "regular_save_pct": np.nan,
                    "sv_pct_delta": np.nan,
                    "playoff_gaa": np.nan,
                    "clutch_score": clutch,
                    "championships": champ,
                }
            )
    career = pd.DataFrame(career_rows)
    if not career.empty:
        career = career.sort_values(["clutch_score", "playoff_gp"], ascending=False).reset_index(drop=True)
    return out, career


def _prior_playoff_window(player_seasons: pd.DataFrame, season: int, years: int = PRIOR_PLAYOFF_SEASONS) -> pd.DataFrame:
    if player_seasons.empty:
        return pd.DataFrame()
    prior = player_seasons.loc[
        (player_seasons["season"] < season) & (player_seasons["season"] >= season - years)
    ].copy()
    if prior.empty:
        return pd.DataFrame()
    prior["player_id"] = pd.to_numeric(prior["player_id"], errors="coerce")
    rows = []
    for pid, group in prior.groupby("player_id"):
        if pd.isna(pid):
            continue
        is_goalie = int(group["is_goalie"].max())
        gp = float(group["games_played"].fillna(0).sum())
        if is_goalie:
            shots = float(group["shots_against"].fillna(0).sum())
            saves = float(group["saves"].fillna(0).sum())
            sv = saves / shots if shots > 0 else np.nan
            reg_w = group["regular_gp"].fillna(0)
            reg_sv = (
                (group["regular_save_pct"] * reg_w).sum() / reg_w.sum()
                if reg_w.sum() > 0 and group["regular_save_pct"].notna().any()
                else np.nan
            )
            delta = sv - reg_sv if pd.notna(sv) and pd.notna(reg_sv) else 0.0
            clutch = delta * gp / (gp + 10.0) if pd.notna(delta) else 0.0
            rows.append({"player_id": int(pid), "is_goalie": 1, "prior_gp": gp, "prior_clutch": clutch})
        else:
            pts = float(group["points"].fillna(0).sum())
            reg_w = group["regular_gp"].fillna(0)
            reg_ppg = (
                (group["regular_ppg"] * reg_w).sum() / reg_w.sum()
                if reg_w.sum() > 0 and group["regular_ppg"].notna().any()
                else 0.0
            )
            ppg = pts / gp if gp > 0 else np.nan
            delta = ppg - reg_ppg if pd.notna(ppg) else 0.0
            clutch = delta * gp / (gp + 10.0) if pd.notna(delta) else 0.0
            rows.append({"player_id": int(pid), "is_goalie": 0, "prior_gp": gp, "prior_clutch": clutch})
    return pd.DataFrame(rows)


def build_team_playoff_features(
    db_path: Path,
    player_seasons: pd.DataFrame,
    team_seasons: pd.DataFrame,
) -> pd.DataFrame:
    """Team-season features used in the historical series model."""
    con = sqlite3.connect(db_path)
    try:
        reg_players = pd.read_sql_query(
            """
            SELECT season, team, player_id, player_name, games_played, points, points_per_game
            FROM player_season_analysis
            """,
            con,
        )
        goalies = pd.read_sql_query(
            """
            SELECT season, team, player_id, player_name, games_played, save_pct
            FROM goalie_season_totals
            """,
            con,
        )
        team_totals = pd.read_sql_query(
            """
            SELECT season, team, x_goals_pct, goals_for, goals_against, games_played
            FROM team_season_totals
            """,
            con,
        )
    finally:
        con.close()
    goalies["games_played"] = pd.to_numeric(goalies["games_played"], errors="coerce")
    top_goalies = (
        goalies.sort_values(["season", "team", "games_played"], ascending=[True, True, False])
        .drop_duplicates(["season", "team"], keep="first")
    )
    team_feature_rows = []
    for season in sorted(team_seasons["season"].unique()):
        prior = _prior_playoff_window(player_seasons, int(season))
        prior_index = prior.set_index("player_id") if not prior.empty else pd.DataFrame()
        prior_goalie = prior.loc[prior["is_goalie"] == 1] if not prior.empty else pd.DataFrame()
        prior_goalie_index = prior_goalie.set_index("player_id") if not prior_goalie.empty else pd.DataFrame()
        season_teams = team_seasons.loc[team_seasons["season"] == season, "team"].unique()
        for team in season_teams:
            roster = reg_players.loc[
                (reg_players["season"] == season)
                & (reg_players["team"] == team)
                & (pd.to_numeric(reg_players["games_played"], errors="coerce") >= 20)
            ].copy()
            if not roster.empty:
                weights = pd.to_numeric(roster["points"], errors="coerce").fillna(0.0).clip(lower=0.1)
                gp_vals = []
                clutch_vals = []
                for pid in roster["player_id"]:
                    if not prior_index.empty and pid in prior_index.index:
                        prow = prior_index.loc[pid]
                        gp_vals.append(float(prow["prior_gp"]))
                        clutch_vals.append(float(prow["prior_clutch"]))
                    else:
                        gp_vals.append(0.0)
                        clutch_vals.append(0.0)
                roster["prior_gp"] = gp_vals
                roster["prior_clutch"] = clutch_vals
                prior_gp = float((roster["prior_gp"] * weights).sum() / weights.sum())
                prior_clutch = float((roster["prior_clutch"] * weights).sum() / weights.sum())
            else:
                prior_gp = 0.0
                prior_clutch = 0.0
            goalie_row = top_goalies.loc[(top_goalies["season"] == season) & (top_goalies["team"] == team)]
            goalie_delta = 0.0
            if len(goalie_row):
                gid = goalie_row.iloc[0]["player_id"]
                if not prior_goalie_index.empty and gid in prior_goalie_index.index:
                    goalie_delta = float(prior_goalie_index.loc[gid, "prior_clutch"])
            tt = team_totals.loc[(team_totals["season"] == season) & (team_totals["team"] == team)]
            xg_pct = float(tt.iloc[0]["x_goals_pct"]) if len(tt) else np.nan
            gd_pg = (
                (float(tt.iloc[0]["goals_for"]) - float(tt.iloc[0]["goals_against"]))
                / max(float(tt.iloc[0]["games_played"]), 1.0)
                if len(tt)
                else np.nan
            )
            team_feature_rows.append(
                {
                    "season": int(season),
                    "team": team,
                    "reg_xg_pct": xg_pct,
                    "reg_goal_diff_pg": gd_pg,
                    "prior_playoff_gp": prior_gp,
                    "prior_playoff_clutch": prior_clutch,
                    "goalie_prior_delta": goalie_delta,
                }
            )
    return pd.DataFrame(team_feature_rows)


def build_series_model_dataset(
    series: pd.DataFrame, team_features: pd.DataFrame
) -> pd.DataFrame:
    rows = []
    features = team_features.set_index(["season", "team"])
    for s in series.itertuples(index=False):
        key_top = (s.season, s.top_team)
        key_bottom = (s.season, s.bottom_team)
        if key_top not in features.index or key_bottom not in features.index:
            continue
        top = features.loc[key_top]
        bottom = features.loc[key_bottom]
        row = {
            "season": int(s.season),
            "playoff_round": int(s.playoff_round),
            "top_team": s.top_team,
            "bottom_team": s.bottom_team,
            "top_won": int(s.top_won),
            "games_played": int(s.games_played),
        }
        for col in ("reg_xg_pct", "reg_goal_diff_pg", "prior_playoff_gp", "prior_playoff_clutch", "goalie_prior_delta"):
            row[f"{col}_diff"] = float(top[col]) - float(bottom[col]) if pd.notna(top[col]) and pd.notna(bottom[col]) else 0.0
        rows.append(row)
    return pd.DataFrame(rows)


def fit_playoff_series_model(
    dataset: pd.DataFrame,
) -> dict:
    """Fit and time-validate the historical series winner model."""
    if dataset.empty:
        raise ValueError("No historical playoff series dataset available")
    dataset = dataset.loc[dataset["season"] >= 2019].copy()
    candidates = {
        "xg_only": ["reg_xg_pct_diff"],
        "xg_plus_experience": ["reg_xg_pct_diff", "prior_playoff_gp_diff"],
        "xg_experience_clutch": [
            "reg_xg_pct_diff",
            "prior_playoff_gp_diff",
            "prior_playoff_clutch_diff",
        ],
        "xg_plus_goal_diff": ["reg_xg_pct_diff", "reg_goal_diff_pg_diff"],
        "xg_goal_experience": [
            "reg_xg_pct_diff",
            "reg_goal_diff_pg_diff",
            "prior_playoff_gp_diff",
        ],
        "full": [
            "reg_xg_pct_diff",
            "reg_goal_diff_pg_diff",
            "prior_playoff_gp_diff",
            "prior_playoff_clutch_diff",
            "goalie_prior_delta_diff",
        ],
    }
    train = dataset.loc[dataset["season"] <= 2022].copy()
    holdout = dataset.loc[dataset["season"] >= 2023].copy()
    validation = {}

    def _fit_l2(train_frame: pd.DataFrame, features: list[str]):
        scaler = StandardScaler().fit(train_frame[features].to_numpy(dtype=float))
        model = LogisticRegression(
            C=SERIES_MODEL_C, penalty="l2", solver="lbfgs", max_iter=2000
        ).fit(
            scaler.transform(train_frame[features].to_numpy(dtype=float)),
            train_frame["top_won"].to_numpy(dtype=float),
        )
        raw = model.coef_[0] / scaler.scale_
        intercept = float(model.intercept_[0] - np.sum(raw * scaler.mean_))
        coefs = {"intercept": intercept, **{f: float(c) for f, c in zip(features, raw)}}
        return scaler, model, coefs

    def _predict(scaler, model, frame: pd.DataFrame, features: list[str]) -> np.ndarray:
        return model.predict_proba(scaler.transform(frame[features].to_numpy(dtype=float)))[:, 1]

    for name, features in candidates.items():
        if len(train) < 20 or len(holdout) < 10:
            continue
        scaler, model, raw_coefs = _fit_l2(train, features)
        p = _predict(scaler, model, holdout, features)
        y = holdout["top_won"].to_numpy(dtype=float)
        brier = float(np.mean((y - p) ** 2))
        ll = float(np.mean(-(y * np.log(np.clip(p, 1e-9, 1)) + (1 - y) * np.log(np.clip(1 - p, 1e-9, 1)))))
        auc = float(roc_auc_score(y, p)) if len(np.unique(y)) > 1 else None
        validation[name] = {
            "features": features,
            "train_n": int(len(train)),
            "holdout_n": int(len(holdout)),
            "holdout_auc": auc,
            "holdout_brier": brier,
            "holdout_log_loss": ll,
            "coefficients": raw_coefs,
        }
    if not validation:
        raise ValueError("Not enough historical series to validate the playoff model")
    # Select the simplest model within 0.005 Brier of the best holdout score.
    best_brier = min(v["holdout_brier"] for v in validation.values())
    near_best = [
        (name, val)
        for name, val in validation.items()
        if val["holdout_brier"] <= best_brier + 0.005
    ]
    selected_name, selected = min(
        near_best, key=lambda kv: (len(kv[1]["features"]), kv[1]["holdout_brier"])
    )
    final_features = selected["features"]
    _, _, final_coefs = _fit_l2(dataset, final_features)
    return {
        "selected_model": selected_name,
        "features": final_features,
        "coefficients": final_coefs,
        "validation": validation,
        "all_series_n": int(len(dataset)),
        "train_seasons": sorted(int(x) for x in dataset.loc[dataset["season"] <= 2022, "season"].unique()),
        "holdout_seasons": sorted(int(x) for x in dataset.loc[dataset["season"] >= 2023, "season"].unique()),
    }


def current_team_features(
    db_path: Path,
    player_seasons: pd.DataFrame,
    current_season: int,
) -> pd.DataFrame:
    con = sqlite3.connect(db_path)
    try:
        team_odds = pd.read_sql_query(
            "SELECT * FROM team_playoff_odds WHERE season = ? OR (season IS NULL AND 1=1)",
            con,
            params=(int(current_season),),
        )
        projections = pd.read_sql_query(
            "SELECT * FROM current_season_projections", con
        )
        goalies = pd.read_sql_query(
            "SELECT * FROM goalie_season_totals WHERE season = ?", con, params=(int(current_season),)
        )
    finally:
        con.close()
    prior = _prior_playoff_window(player_seasons, int(current_season))
    prior_index = prior.set_index("player_id") if not prior.empty else pd.DataFrame()
    prior_goalie = prior.loc[prior["is_goalie"] == 1] if not prior.empty else pd.DataFrame()
    prior_goalie_index = prior_goalie.set_index("player_id") if not prior_goalie.empty else pd.DataFrame()
    if team_odds.empty:
        raise FileNotFoundError("team_playoff_odds is empty; run `python -m nhl_tracker team` first")
    team_odds = team_odds.drop_duplicates("team", keep="first")
    goalies["games_played"] = pd.to_numeric(goalies["games_played"], errors="coerce")
    top_goalies = (
        goalies.sort_values(["team", "games_played"], ascending=[True, False])
        .drop_duplicates("team", keep="first")
        .set_index("team")
    )
    rows = []
    for row in team_odds.itertuples(index=False):
        team = row.team
        roster = projections.loc[projections["team"] == team].copy()
        weights = pd.to_numeric(roster["projected_ros_points"], errors="coerce").fillna(0.0).clip(lower=0.1)
        gp_vals = []
        clutch_vals = []
        for pid in roster["player_id"]:
            if not prior_index.empty and pid in prior_index.index:
                prow = prior_index.loc[pid]
                gp_vals.append(float(prow["prior_gp"]))
                clutch_vals.append(float(prow["prior_clutch"]))
            else:
                gp_vals.append(0.0)
                clutch_vals.append(0.0)
        roster["prior_gp"] = gp_vals
        roster["prior_clutch"] = clutch_vals
        prior_gp = float((roster["prior_gp"] * weights).sum() / weights.sum()) if weights.sum() > 0 else 0.0
        prior_clutch = float((roster["prior_clutch"] * weights).sum() / weights.sum()) if weights.sum() > 0 else 0.0
        goalie_delta = 0.0
        if team in top_goalies.index:
            gid = top_goalies.loc[team, "player_id"]
            if not prior_goalie_index.empty and gid in prior_goalie_index.index:
                goalie_delta = float(prior_goalie_index.loc[gid, "prior_clutch"])
        xg_pct = float(getattr(row, "team_xg_pct", np.nan)) if pd.notna(getattr(row, "team_xg_pct", np.nan)) else 0.5
        gd_pg = float(row.goal_differential) / max(float(row.games_played), 1.0)
        rows.append(
            {
                "team": team,
                "season": int(current_season),
                "reg_xg_pct": xg_pct,
                "reg_goal_diff_pg": gd_pg,
                "prior_playoff_gp": prior_gp,
                "prior_playoff_clutch": prior_clutch,
                "goalie_prior_delta": goalie_delta,
                "playoff_odds_table": float(getattr(row, "playoff_odds", np.nan)),
                "playoff_odds_healthy": float(getattr(row, "playoff_odds_healthy", np.nan)),
                "points": float(getattr(row, "points", np.nan)),
                "games_played": float(getattr(row, "games_played", np.nan)),
                "regulation_wins": float(getattr(row, "regulation_wins", np.nan)),
                "conference": getattr(row, "conference", None),
                "division": getattr(row, "division", None),
                "strength": float(getattr(row, "strength", np.nan)),
            }
        )
    return pd.DataFrame(rows)


def _series_probability(p_home: float, p_away: float | None = None) -> float:
    """Exact best-of-7 probability for team A with home games 1,2,5,7."""
    p_home = float(np.clip(p_home, 0.01, 0.99))
    p_away = float(np.clip(1.0 - p_home if p_away is None else p_away, 0.01, 0.99))
    probs = [p_home, p_home, p_away, p_away, p_home, p_away, p_home]
    dp = {(0, 0): 1.0}
    for game_p in probs:
        new_dp = {}
        for (wa, wb), prob in dp.items():
            if wa == 4 or wb == 4:
                new_dp[(wa, wb)] = new_dp.get((wa, wb), 0.0) + prob
                continue
            new_dp[(wa + 1, wb)] = new_dp.get((wa + 1, wb), 0.0) + prob * game_p
            new_dp[(wa, wb + 1)] = new_dp.get((wa, wb + 1), 0.0) + prob * (1.0 - game_p)
        dp = new_dp
    return float(sum(prob for (wa, wb), prob in dp.items() if wa == 4))


def _series_win_matrix(
    team_features: pd.DataFrame, coefficients: dict, features: list[str]
) -> np.ndarray:
    teams = team_features["team"].tolist()
    n = len(teams)
    matrix = np.zeros((n, n), dtype=float)
    feat = team_features.set_index("team")
    intercept = float(coefficients["intercept"])
    for i, team_a in enumerate(teams):
        for j, team_b in enumerate(teams):
            if i == j:
                continue
            diff = 0.0
            for feature in features:
                base = feature[:-5] if feature.endswith("_diff") else feature
                if feature in coefficients:
                    diff += float(coefficients[feature]) * (
                        float(feat.loc[team_a, base]) - float(feat.loc[team_b, base])
                    )
            logit_home = float(np.clip(intercept + diff, -SERIES_LOGIT_CAP, SERIES_LOGIT_CAP))
            logit_away = float(np.clip(diff - intercept, -SERIES_LOGIT_CAP, SERIES_LOGIT_CAP))
            p_a_home_game = float(1.0 / (1.0 + np.exp(-logit_home)))
            p_a_away_game = float(1.0 / (1.0 + np.exp(-logit_away)))
            matrix[i, j] = _series_probability(p_a_home_game, p_a_away_game)
    return matrix


def simulate_title_odds(
    db_path: Path,
    team_features: pd.DataFrame,
    model: dict,
    *,
    sims: int = PLAYOFF_SIMS,
    seed: int = 42,
) -> pd.DataFrame:
    from .team_analysis import (
        _prepare_sim_teams,
        _team_outcome_draws,
        build_simulation_scores,
        qualification_mask,
    )

    con = sqlite3.connect(db_path)
    try:
        team_odds = pd.read_sql_query("SELECT * FROM team_playoff_odds", con)
    finally:
        con.close()
    frame, _ = _prepare_sim_teams(team_odds)
    draws = _team_outcome_draws(frame, sims, seed)
    points, scores = build_simulation_scores(
        frame, frame["strength"].to_numpy(), draws, sims, seed=seed
    )
    mask = qualification_mask(scores, frame)
    series_matrix = _series_win_matrix(
        team_features, model["coefficients"], model["features"]
    )
    team_index = {team: i for i, team in enumerate(team_features["team"])}

    rng = np.random.default_rng(seed + 7)
    title_counts = np.zeros(len(frame), dtype=float)
    finals_counts = np.zeros(len(frame), dtype=float)
    conf_counts = np.zeros(len(frame), dtype=float)
    team_pos = {team: i for i, team in enumerate(frame["team"])}

    def _play_series(idx_a: int, idx_b: int, score_row: np.ndarray) -> int:
        """Return winning team frame index; higher score gets home ice."""
        ta = frame.iloc[idx_a]["team"]
        tb = frame.iloc[idx_b]["team"]
        ia = team_index[ta]
        ib = team_index[tb]
        if score_row[idx_a] >= score_row[idx_b]:
            p = series_matrix[ia, ib]
        else:
            p = 1.0 - series_matrix[ib, ia]
        return idx_a if rng.random() < p else idx_b

    conf_teams = {
        conf: sorted(
            {
                team_pos[t]
                for t in frame.loc[frame["conference"] == conf, "team"]
                if t in team_index
            }
        )
        for conf in ("E", "W")
    }
    for sim in range(sims):
        conference_champs = {}
        for conf in ("E", "W"):
            qualified = [
                int(i)
                for i in conf_teams[conf]
                if mask[sim, i]
            ]
            if len(qualified) < 8:
                continue
            qualified = sorted(
                qualified, key=lambda i: scores[sim, i], reverse=True
            )[:8]
            r1 = [
                _play_series(qualified[0], qualified[7], scores[sim]),
                _play_series(qualified[3], qualified[4], scores[sim]),
                _play_series(qualified[1], qualified[6], scores[sim]),
                _play_series(qualified[2], qualified[5], scores[sim]),
            ]
            semis = [
                _play_series(r1[0], r1[1], scores[sim]),
                _play_series(r1[2], r1[3], scores[sim]),
            ]
            champ = _play_series(semis[0], semis[1], scores[sim])
            conf_counts[champ] += 1
            conference_champs[conf] = champ
            finals_counts[champ] += 1
        if "E" in conference_champs and "W" in conference_champs:
            winner = _play_series(
                conference_champs["E"], conference_champs["W"], scores[sim]
            )
            title_counts[winner] += 1

    out = team_features.copy()
    out["playoff_odds"] = mask.mean(axis=0)[
        [team_pos[t] for t in out["team"]]
    ]
    out["conference_odds"] = conf_counts[
        [team_pos[t] for t in out["team"]]
    ] / sims
    out["finals_odds"] = finals_counts[
        [team_pos[t] for t in out["team"]]
    ] / sims
    out["title_odds"] = title_counts[
        [team_pos[t] for t in out["team"]]
    ] / sims
    out["champion"] = out["title_odds"].rank(ascending=False, method="min").eq(1)
    out = out.sort_values(["title_odds", "finals_odds", "conference_odds"], ascending=False).reset_index(drop=True)
    out["power_rank"] = np.arange(1, len(out) + 1)
    return out


def project_bracket(
    db_path: Path,
    team_features: pd.DataFrame,
    model: dict,
    title_odds: pd.DataFrame,
    season: int,
) -> pd.DataFrame:
    """Build the most likely current standings bracket for visual display."""
    con = sqlite3.connect(db_path)
    try:
        team_odds = pd.read_sql_query(
            "SELECT * FROM team_playoff_odds WHERE season = ?", con, params=(int(season),)
        )
    finally:
        con.close()
    if team_odds.empty:
        raise FileNotFoundError("team_playoff_odds is empty; run `python -m nhl_tracker team` first")
    team_odds = team_odds.drop_duplicates("team", keep="first").set_index("team")
    title_lookup = title_odds.set_index("team").to_dict("index") if len(title_odds) else {}
    series_matrix = _series_win_matrix(team_features, model["coefficients"], model["features"])
    feature_index = {team: i for i, team in enumerate(team_features["team"])}
    team_points = team_odds["points"].astype(float).to_dict()

    def _p(team_a: str, team_b: str) -> float:
        if team_a not in feature_index or team_b not in feature_index:
            return 0.5
        home = team_a if team_points.get(team_a, 0) >= team_points.get(team_b, 0) else team_b
        if home == team_a:
            return float(series_matrix[feature_index[team_a], feature_index[team_b]])
        return float(1.0 - series_matrix[feature_index[team_b], feature_index[team_a]])

    def _sort_key(team: str):
        row = team_odds.loc[team]
        return (
            float(row.get("points", 0)),
            float(row.get("regulation_wins", 0)),
            float(row.get("goal_differential", 0)),
        )

    def _make_series(round_no: int, round_label: str, conference: str, slot: int, a: dict, b: dict) -> dict:
        a_team, b_team = a["team"], b["team"]
        p_a = _p(a_team, b_team)
        p_b = 1.0 - p_a
        winner = a_team if p_a >= p_b else b_team
        a_title = float(title_lookup.get(a_team, {}).get("title_odds", np.nan))
        b_title = float(title_lookup.get(b_team, {}).get("title_odds", np.nan))
        return {
            "season": int(season),
            "round": int(round_no),
            "round_label": round_label,
            "conference": conference,
            "slot": int(slot),
            "team_a": a_team,
            "team_a_name": str(team_odds.loc[a_team].get("team_name", a_team)),
            "team_a_seed": a.get("seed", ""),
            "team_a_points": team_points.get(a_team, 0),
            "team_a_title_odds": a_title,
            "team_a_prob": round(p_a, 4),
            "team_b": b_team,
            "team_b_name": str(team_odds.loc[b_team].get("team_name", b_team)),
            "team_b_seed": b.get("seed", ""),
            "team_b_points": team_points.get(b_team, 0),
            "team_b_title_odds": b_title,
            "team_b_prob": round(p_b, 4),
            "winner": winner,
            "winner_prob": round(max(p_a, p_b), 4),
        }

    rows = []
    conference_champs = {}
    for conference in ("E", "W"):
        conf_frame = team_odds.loc[team_odds["conference"] == conference]
        if conf_frame.empty:
            continue
        divisions = sorted(conf_frame["division"].dropna().unique())
        div_entries = []
        wildcard_candidates = []
        for division in divisions:
            div_teams = list(conf_frame.loc[conf_frame["division"] == division].index)
            div_teams.sort(key=_sort_key, reverse=True)
            top3 = div_teams[:3]
            wildcard_candidates.extend(div_teams[3:])
            if len(top3) >= 3:
                entries = [
                    {"team": top3[0], "seed": f"1{division}"},
                    {"team": top3[1], "seed": f"2{division}"},
                    {"team": top3[2], "seed": f"3{division}"},
                ]
            else:
                entries = [{"team": t, "seed": f"{i + 1}{division}"} for i, t in enumerate(top3)]
            div_entries.append((division, entries))
        wildcard_candidates.sort(key=_sort_key, reverse=True)
        wildcards = [
            {"team": team, "seed": f"WC{i + 1}"}
            for i, team in enumerate(wildcard_candidates[:2])
        ]
        if len(div_entries) < 2 or len(wildcards) < 2:
            continue
        # Higher-ranked division winner gets WC2; lower gets WC1.
        div_entries.sort(key=lambda item: _sort_key(item[1][0]["team"]), reverse=True)
        high_div, high_entries = div_entries[0]
        low_div, low_entries = div_entries[1]
        r1_series = [
            _make_series(1, "1st Round", conference, 1, high_entries[0], wildcards[1]),
            _make_series(1, "1st Round", conference, 2, high_entries[1], high_entries[2]),
            _make_series(1, "1st Round", conference, 3, low_entries[0], wildcards[0]),
            _make_series(1, "1st Round", conference, 4, low_entries[1], low_entries[2]),
        ]
        # Seed lookup for winners so their original seed label carries forward.
        seed_by_team = {
            e["team"]: e["seed"]
            for _, entries in div_entries
            for e in entries
        }
        seed_by_team.update({w["team"]: w["seed"] for w in wildcards})
        for series in r1_series:
            rows.append(series)
        winners_r1 = [
            {
                "team": s["winner"],
                "seed": seed_by_team.get(s["winner"], ""),
            }
            for s in r1_series
        ]
        r2_series = [
            _make_series(2, "2nd Round", conference, 1, winners_r1[0], winners_r1[1]),
            _make_series(2, "2nd Round", conference, 2, winners_r1[2], winners_r1[3]),
        ]
        for series in r2_series:
            rows.append(series)
        winners_r2 = [
            {"team": s["winner"], "seed": seed_by_team.get(s["winner"], "")}
            for s in r2_series
        ]
        final_series = _make_series(3, "Conference Final", conference, 1, winners_r2[0], winners_r2[1])
        rows.append(final_series)
        conference_champs[conference] = {
            "team": final_series["winner"],
            "seed": seed_by_team.get(final_series["winner"], ""),
        }
    if "E" in conference_champs and "W" in conference_champs:
        row = _make_series(
            4, "Stanley Cup Final", "Final", 1, conference_champs["E"], conference_champs["W"]
        )
        rows.append(row)
    return pd.DataFrame(rows)


MOVEMENT_HISTORY_SCHEMA_VERSION = 1
MOVEMENT_HISTORY_LIMIT = 1000
MOVEMENT_WINDOW_DAYS = 7
MOVEMENT_THRESHOLDS = {
    "playoff_odds": 0.01,
    "finals_odds": 0.005,
    "title_odds": 0.005,
}


def _finite_float(value) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if pd.isna(result):
        return None
    return round(result, 6)


def build_playoff_snapshot(
    title_odds: pd.DataFrame,
    bracket: pd.DataFrame,
    *,
    snapshot_utc: str,
    season: int,
    as_of_date=None,
    team_names: dict[str, str] | None = None,
) -> dict:
    """Serialize a compact snapshot of title odds and the projected bracket."""
    names = team_names or {}
    odds: dict[str, dict] = {}
    if title_odds is not None and not title_odds.empty:
        for row in title_odds.to_dict("records"):
            team = str(row.get("team") or "").strip().upper()
            if not team:
                continue
            odds[team] = {
                "team_name": names.get(team),
                "playoff_odds": _finite_float(row.get("playoff_odds")) or 0.0,
                "conference_odds": _finite_float(row.get("conference_odds")) or 0.0,
                "finals_odds": _finite_float(row.get("finals_odds")) or 0.0,
                "title_odds": _finite_float(row.get("title_odds")) or 0.0,
                "points": _finite_float(row.get("points")),
                "power_rank": _finite_float(row.get("power_rank")),
            }
    bracket_rows: list[dict] = []
    if bracket is not None and not bracket.empty:
        for row in bracket.to_dict("records"):
            bracket_rows.append(
                {
                    "season": int(row.get("season") or season),
                    "round": int(row.get("round") or 0),
                    "round_label": str(row.get("round_label") or ""),
                    "conference": str(row.get("conference") or ""),
                    "slot": int(row.get("slot") or 0),
                    "team_a": str(row.get("team_a") or ""),
                    "team_b": str(row.get("team_b") or ""),
                    "team_a_name": row.get("team_a_name"),
                    "team_b_name": row.get("team_b_name"),
                    "team_a_seed": row.get("team_a_seed"),
                    "team_b_seed": row.get("team_b_seed"),
                    "team_a_prob": _finite_float(row.get("team_a_prob")) or 0.0,
                    "team_b_prob": _finite_float(row.get("team_b_prob")) or 0.0,
                    "winner": row.get("winner"),
                    "winner_prob": _finite_float(row.get("winner_prob")) or 0.0,
                }
            )
    final_rows = [row for row in bracket_rows if int(row["round"]) == 4]
    return {
        "schema_version": MOVEMENT_HISTORY_SCHEMA_VERSION,
        "snapshot_utc": snapshot_utc,
        "season": int(season),
        "as_of_date": str(as_of_date) if as_of_date not in (None, "") else None,
        "odds": odds,
        "bracket": bracket_rows,
        "projected_champion": final_rows[0].get("winner") if final_rows else None,
    }


def load_playoff_history(path: Path) -> list[dict]:
    path = Path(path)
    if not path.is_file():
        return []
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):
        snapshots = data.get("snapshots")
        return [s for s in snapshots if isinstance(s, dict)] if isinstance(snapshots, list) else []
    if isinstance(data, list):
        return [s for s in data if isinstance(s, dict)]
    return []


def save_playoff_history(path: Path, snapshots: list[dict]) -> None:
    path = Path(path)
    payload = {
        "schema_version": MOVEMENT_HISTORY_SCHEMA_VERSION,
        "snapshots": snapshots[-MOVEMENT_HISTORY_LIMIT:],
    }
    _atomic_write(path, (json.dumps(payload, indent=2) + "\n").encode("utf-8"))


def select_movement_baseline(
    history: list[dict],
    current_utc: str,
    *,
    window_days: int = MOVEMENT_WINDOW_DAYS,
) -> tuple[dict | None, dict]:
    """Pick the snapshot closest to one week ago (or oldest available)."""
    parsed: list[tuple[datetime, dict]] = []
    for snapshot in history:
        try:
            dt = datetime.fromisoformat(str(snapshot.get("snapshot_utc")).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            continue
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        parsed.append((dt, snapshot))
    if not parsed:
        return None, {
            "window_days": int(window_days),
            "window_complete": False,
            "baseline_age_days": None,
        }
    try:
        current_dt = datetime.fromisoformat(str(current_utc).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        current_dt = max(dt for dt, _ in parsed)
    if current_dt.tzinfo is None:
        current_dt = current_dt.replace(tzinfo=timezone.utc)
    target = current_dt - timedelta(days=int(window_days))
    candidates = [(dt, snap) for dt, snap in parsed if dt < current_dt] or parsed
    baseline_dt, baseline = min(
        candidates,
        key=lambda item: abs((item[0] - target).total_seconds()),
    )
    age_days = max(0.0, (current_dt - baseline_dt).total_seconds() / 86400.0)
    return baseline, {
        "window_days": int(window_days),
        "window_complete": baseline_dt <= target,
        "baseline_age_days": round(age_days, 2),
    }


def _movement_team_name(
    team: str,
    current: dict,
    team_names: dict[str, str] | None = None,
) -> str | None:
    if team_names and team in team_names:
        return team_names[team]
    row = (current.get("odds") or {}).get(team) or {}
    return row.get("team_name")


def _odds_movers(
    previous: dict,
    current: dict,
    fields: tuple[str, ...],
    *,
    threshold: float,
    limit: int,
    team_names: dict[str, str] | None = None,
    one_per_team: bool = False,
) -> list[dict]:
    prev_odds = previous.get("odds") or {}
    cur_odds = current.get("odds") or {}
    items: list[dict] = []
    for team, cur in cur_odds.items():
        prev = prev_odds.get(team)
        if not prev:
            continue
        best = None
        for field in fields:
            before = _finite_float(prev.get(field)) or 0.0
            after = _finite_float(cur.get(field)) or 0.0
            delta = round(after - before, 6)
            if abs(delta) < threshold:
                continue
            item = {
                "team": team,
                "team_name": _movement_team_name(team, current, team_names),
                "field": field,
                "previous": before,
                "current": after,
                "delta": delta,
            }
            if not one_per_team:
                items.append(item)
            elif best is None or abs(item["delta"]) > abs(best["delta"]):
                best = item
        if one_per_team and best is not None:
            items.append(best)
    items.sort(key=lambda item: abs(item["delta"]), reverse=True)
    return items[:limit]


def _field_teams(snapshot: dict) -> set[str]:
    rows = snapshot.get("bracket") or []
    round_one = [row for row in rows if int(row.get("round") or 0) == 1]
    source = round_one or rows
    teams = set()
    for row in source:
        for key in ("team_a", "team_b"):
            team = row.get(key)
            if team:
                teams.add(str(team).upper())
    return teams


def compute_playoff_movement(
    previous: dict | None,
    current: dict,
    *,
    team_names: dict[str, str] | None = None,
) -> dict:
    """Compare the latest playoff snapshot with the previous one."""
    base = {
        "has_previous": bool(previous),
        "previous_snapshot_utc": previous.get("snapshot_utc") if previous else None,
        "current_snapshot_utc": current.get("snapshot_utc"),
        "previous_as_of_date": previous.get("as_of_date") if previous else None,
        "current_as_of_date": current.get("as_of_date"),
        "notable": False,
        "field_in": [],
        "field_out": [],
        "playoff_movers": [],
        "advancement_movers": [],
        "series_changes": [],
        "projected_champion": {
            "previous": previous.get("projected_champion") if previous else None,
            "current": current.get("projected_champion"),
        },
        "thresholds": dict(MOVEMENT_THRESHOLDS),
    }
    if not previous:
        return base

    prev_odds = previous.get("odds") or {}
    cur_odds = current.get("odds") or {}
    prev_teams = _field_teams(previous)
    cur_teams = _field_teams(current)
    for team in sorted(cur_teams - prev_teams):
        row = cur_odds.get(team) or {}
        base["field_in"].append(
            {
                "team": team,
                "team_name": _movement_team_name(team, current, team_names),
                "current_playoff_odds": _finite_float(row.get("playoff_odds")),
                "previous_playoff_odds": _finite_float(
                    (prev_odds.get(team) or {}).get("playoff_odds")
                ),
            }
        )
    for team in sorted(prev_teams - cur_teams):
        row = prev_odds.get(team) or {}
        base["field_out"].append(
            {
                "team": team,
                "team_name": _movement_team_name(team, current, team_names),
                "previous_playoff_odds": _finite_float(row.get("playoff_odds")),
                "current_playoff_odds": _finite_float(
                    (cur_odds.get(team) or {}).get("playoff_odds")
                ),
            }
        )

    base["playoff_movers"] = _odds_movers(
        previous,
        current,
        ("playoff_odds",),
        threshold=MOVEMENT_THRESHOLDS["playoff_odds"],
        limit=5,
        team_names=team_names,
    )
    base["advancement_movers"] = _odds_movers(
        previous,
        current,
        ("finals_odds", "title_odds"),
        threshold=min(
            MOVEMENT_THRESHOLDS["finals_odds"], MOVEMENT_THRESHOLDS["title_odds"]
        ),
        limit=4,
        team_names=team_names,
        one_per_team=True,
    )

    prev_bracket = {
        (int(row.get("round") or 0), str(row.get("conference") or ""), int(row.get("slot") or 0)): row
        for row in (previous.get("bracket") or [])
    }
    cur_bracket = {
        (int(row.get("round") or 0), str(row.get("conference") or ""), int(row.get("slot") or 0)): row
        for row in (current.get("bracket") or [])
    }
    changes: list[dict] = []
    for key in sorted(cur_bracket):
        cur = cur_bracket[key]
        prev = prev_bracket.get(key)
        if not prev:
            continue
        prev_pair = sorted(
            [str(prev.get("team_a") or "").upper(), str(prev.get("team_b") or "").upper()]
        )
        cur_pair = sorted(
            [str(cur.get("team_a") or "").upper(), str(cur.get("team_b") or "").upper()]
        )
        prev_winner = prev.get("winner")
        cur_winner = cur.get("winner")
        change_type = None
        if prev_pair != cur_pair:
            change_type = "matchup"
        elif prev_winner != cur_winner:
            change_type = "winner"
        if not change_type:
            continue
        changes.append(
            {
                "type": change_type,
                "round": int(cur.get("round") or 0),
                "round_label": cur.get("round_label") or prev.get("round_label"),
                "conference": cur.get("conference") or prev.get("conference"),
                "slot": int(cur.get("slot") or 0),
                "previous_matchup": [prev.get("team_a"), prev.get("team_b")],
                "current_matchup": [cur.get("team_a"), cur.get("team_b")],
                "previous_winner": prev_winner,
                "current_winner": cur_winner,
                "winner_prob": cur.get("winner_prob"),
                "previous_winner_prob": prev.get("winner_prob"),
            }
        )
    # Show the earliest round changes first; they explain downstream movement.
    changes.sort(key=lambda item: (int(item.get("round") or 0), str(item.get("conference") or ""), int(item.get("slot") or 0)))
    base["series_changes"] = changes
    base["notable"] = bool(
        base["field_in"]
        or base["field_out"]
        or base["playoff_movers"]
        or base["advancement_movers"]
        or base["series_changes"]
    )
    return base


def run_playoff_pipeline(
    db_path: Path,
    data_dir: Path,
    *,
    refresh_playoffs: bool = False,
    delay: float = 0.35,
    sims: int = PLAYOFF_SIMS,
    seed: int = 42,
) -> dict:
    """Build historical playoff tables, validate series model, and update title odds."""
    db_path = Path(db_path)
    data_dir = Path(data_dir)
    raw_dir = data_dir / "raw" / "playoffs"
    manifest = download_playoff_data(
        raw_dir,
        refresh=refresh_playoffs,
        delay=delay,
    )
    series, team_seasons, players = build_playoff_season_tables(
        raw_dir,
        tuple(manifest.get("seasons", PLAYOFF_START_SEASONS)),
    )
    if series.empty:
        raise FileNotFoundError("No cached historical playoff data available")
    players, career = attach_regular_and_build_careers(db_path, players, team_seasons)
    team_features = build_team_playoff_features(db_path, players, team_seasons)
    dataset = build_series_model_dataset(series, team_features)
    model = fit_playoff_series_model(dataset)

    con = sqlite3.connect(db_path)
    try:
        current_season_row = con.execute(
            "SELECT MAX(season) FROM team_playoff_odds"
        ).fetchone()
        current_season = int(current_season_row[0]) if current_season_row and current_season_row[0] else 2026
    finally:
        con.close()
    current_features = current_team_features(db_path, players, current_season)
    title_odds = simulate_title_odds(
        db_path, current_features, model, sims=sims, seed=seed
    )
    bracket = project_bracket(
        db_path, current_features, model, title_odds, current_season
    )

    history_path = raw_dir / "movement_history.json"
    con = sqlite3.connect(db_path)
    try:
        existing_tables = {
            row[0]
            for row in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        old_summary = {}
        old_summary_row = con.execute(
            "SELECT value FROM metadata WHERE key = 'playoff_analysis_summary'"
        ).fetchone()
        if old_summary_row and old_summary_row[0]:
            try:
                old_summary = json.loads(old_summary_row[0])
            except ValueError:
                old_summary = {}
        old_title = (
            pd.read_sql_query("SELECT * FROM playoff_title_odds", con)
            if "playoff_title_odds" in existing_tables
            else pd.DataFrame()
        )
        old_bracket = (
            pd.read_sql_query("SELECT * FROM playoff_projected_bracket", con)
            if "playoff_projected_bracket" in existing_tables
            else pd.DataFrame()
        )
        team_meta = pd.read_sql_query(
            "SELECT team, team_name, as_of_date FROM team_playoff_odds WHERE season = ?",
            con,
            params=(int(current_season),),
        )
        team_names = {
            str(row.team).strip().upper(): row.team_name
            for row in team_meta.itertuples(index=False)
            if getattr(row, "team", None) and getattr(row, "team_name", None)
        }
        as_of_dates = [
            str(value)
            for value in team_meta.get("as_of_date", pd.Series(dtype=object)).dropna().tolist()
            if str(value).strip()
        ]
        as_of_date = as_of_dates[0] if as_of_dates else None

        history = load_playoff_history(history_path)
        built_at = _utc_now()
        previous_snapshot, window_meta = select_movement_baseline(
            history, built_at, window_days=MOVEMENT_WINDOW_DAYS
        )
        if (
            previous_snapshot is None
            and not old_title.empty
            and not old_bracket.empty
        ):
            old_built = old_summary.get("built_at_utc")
            if not old_built:
                built_row = con.execute(
                    "SELECT value FROM metadata WHERE key = 'playoff_built_at_utc'"
                ).fetchone()
                old_built = built_row[0] if built_row else None
            previous_snapshot = build_playoff_snapshot(
                old_title,
                old_bracket,
                snapshot_utc=old_built or built_at,
                season=current_season,
                as_of_date=old_summary.get("as_of_date"),
                team_names=team_names,
            )
            window_meta = {
                "window_days": int(MOVEMENT_WINDOW_DAYS),
                "window_complete": False,
                "baseline_age_days": None,
            }
        current_snapshot = build_playoff_snapshot(
            title_odds,
            bracket,
            snapshot_utc=built_at,
            season=current_season,
            as_of_date=as_of_date,
            team_names=team_names,
        )
        movement = compute_playoff_movement(
            previous_snapshot,
            current_snapshot,
            team_names=team_names,
        )
        movement.update(window_meta)
        history.append(current_snapshot)
        save_playoff_history(history_path, history)

        for table, frame in (
            ("playoff_series", series),
            ("playoff_team_seasons", team_seasons),
            ("playoff_player_seasons", players),
            ("playoff_player_career", career),
            ("playoff_title_odds", title_odds),
            ("playoff_projected_bracket", bracket),
        ):
            frame.to_sql(table, con, if_exists="replace", index=False)
        con.execute("CREATE INDEX IF NOT EXISTS ix_playoff_series_season ON playoff_series(season, series_letter)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_playoff_player_career_player ON playoff_player_career(player_id)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_playoff_title_odds_team ON playoff_title_odds(team)")
        recent_champions = (
            team_seasons.loc[team_seasons["champion"] == 1]
            .sort_values("season", ascending=False)
            .head(10)[["season", "season_label", "team", "team_name"]]
            .to_dict("records")
        )
        summary = {
            "season": int(current_season),
            "season_label": f"{int(current_season)}-{str(int(current_season) + 1)[-2:]}",
            "built_at_utc": built_at,
            "as_of_date": as_of_date,
            "sims": int(sims),
            "movement": movement,
            "historical_seasons": [int(s) for s in sorted(series["season"].unique())],
            "historical_series": int(len(series)),
            "historical_player_rows": int(len(players)),
            "historical_player_career_rows": int(len(career)),
            "series_model": {
                "selected_model": model["selected_model"],
                "features": model["features"],
                "coefficients": model["coefficients"],
                "validation": model["validation"],
                "all_series_n": model["all_series_n"],
            },
            "recent_champions": recent_champions,
            "favorite": title_odds.iloc[0][
                ["team", "title_odds", "finals_odds", "conference_odds", "playoff_odds"]
            ].to_dict()
            if len(title_odds)
            else None,
            "projected_champion": bracket.loc[bracket["round"] == 4, "winner"].iloc[0]
            if len(bracket.loc[bracket["round"] == 4])
            else None,
        }
        con.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            ("playoff_analysis_summary", json.dumps(summary)),
        )
        con.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            ("playoff_built_at_utc", summary["built_at_utc"]),
        )
        con.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            ("playoff_source", "NHL.com official API playoff brackets and club playoff stats"),
        )
        con.commit()
    finally:
        con.close()

    out_dir = data_dir.parent / "reports" / "predictions"
    out_dir.mkdir(parents=True, exist_ok=True)
    title_odds.to_csv(out_dir / "playoff_title_odds.csv", index=False)
    career.to_csv(out_dir / "playoff_player_career.csv", index=False)
    bracket.to_csv(out_dir / "playoff_projected_bracket.csv", index=False)

    report_path = data_dir.parent / "reports" / "playoff_report.md"
    report = [
        "# Playoff Predictor — Historical Performers and Title Odds",
        "",
        f"Generated {_utc_now()} from NHL.com playoff brackets and club playoff stats.",
        "",
        "## Method",
        "",
        "- **Historical data:** NHL official playoff brackets and team playoff skater/goalie stats across cached seasons.",
        "- **Playoff performers:** each player's playoff production is compared with their regular-season production in the same season (skater points/GP; goalie save%). Career clutch scores are shrunk for playoff games played.",
        "- **Series model:** out-of-time validated logistic regression of historical series winners using regular-season team strength and prior playoff performer features. The selected specification is reported below.",
        "- **Title odds:** simulated remaining season with the same team-strength model as Team analysis, then a seeded best-of-7 bracket using the series model.",
        "",
    ]
    report.extend(
        [
            "",
            "## Playoff picture changes",
            "",
            (
                f"Movement window: last {movement.get('window_days', MOVEMENT_WINDOW_DAYS)} days "
                f"(complete={movement.get('window_complete', False)}); baseline snapshot: "
                f"{movement.get('previous_snapshot_utc') or 'none (baseline)'}."
            ),
            "",
        ]
    )
    if not movement.get("has_previous"):
        report.append("- Baseline snapshot saved; future runs will report bracket and odds movement.")
    elif not movement.get("notable"):
        report.append("- No notable bracket or odds changes since the previous update.")
    else:
        if movement.get("field_in"):
            report.append(
                "- **Projected field in:** "
                + ", ".join(item["team"] for item in movement["field_in"])
            )
        if movement.get("field_out"):
            report.append(
                "- **Projected field out:** "
                + ", ".join(item["team"] for item in movement["field_out"])
            )
        if movement.get("series_changes"):
            bits = []
            for change in movement["series_changes"][:6]:
                previous_pair = "/".join(str(x) for x in change.get("previous_matchup", []))
                current_pair = "/".join(str(x) for x in change.get("current_matchup", []))
                if change.get("type") == "matchup":
                    bits.append(f"{previous_pair} → {current_pair}")
                else:
                    bits.append(
                        f"{current_pair}: winner {change.get('previous_winner')} → {change.get('current_winner')}"
                    )
            report.append("- **Bracket changes:** " + "; ".join(bits))
        if movement.get("playoff_movers"):
            report.append(
                "- **Playoff odds moves:** "
                + "; ".join(
                    f"{item['team']} {item['delta'] * 100:+.1f} pp"
                    for item in movement["playoff_movers"]
                )
            )
        if movement.get("advancement_movers"):
            report.append(
                "- **Finals/title odds moves:** "
                + "; ".join(
                    f"{item['team']} {item['field'].replace('_odds', '')} {item['delta'] * 100:+.1f} pp"
                    for item in movement["advancement_movers"]
                )
            )
    report.extend(
        [
            "",
            "## Series model validation",
            "",
            f"Selected: **{model['selected_model']}** with features `{', '.join(model['features'])}`.",
            "",
            "| Candidate | Holdout n | AUC | Brier | Log loss |",
            "| --- | ---: | ---: | ---: | ---: |",
        ]
    )
    for name, val in model["validation"].items():
        report.append(
            f"| {name} | {val['holdout_n']} | {val['holdout_auc'] if val['holdout_auc'] is not None else '—'} | "
            f"{val['holdout_brier']:.4f} | {val['holdout_log_loss']:.4f} |"
        )
    report.extend(
        [
            "",
            "## Current title odds",
            "",
            "| Team | Conf | Playoff odds | Conf title | Finals | Title | Prior playoff GP | Clutch | Goalie delta |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    for row in title_odds.itertuples(index=False):
        report.append(
            f"| {row.team} | {row.conference} | {row.playoff_odds:.1%} | {row.conference_odds:.1%} | "
            f"{row.finals_odds:.1%} | {row.title_odds:.1%} | {row.prior_playoff_gp:.1f} | "
            f"{row.prior_playoff_clutch:+.3f} | {row.goalie_prior_delta:+.4f} |"
        )
    report.extend(
        [
            "",
            "## Recent champions",
            "",
            "| Season | Champion |",
            "| --- | --- |",
        ]
    )
    for champ in recent_champions:
        report.append(f"| {champ['season_label']} | {champ['team_name'] or champ['team']} |")
    report.extend(
        [
            "",
            "## Top historical playoff performers (skaters, min 10 playoff GP)",
            "",
            "| Player | Last team | Playoff GP | Goals | Assists | Points | Playoff PPG | Regular PPG | Delta | Clutch |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    top_skaters = career.loc[
        (career["player_type"] == "skater") & (career["playoff_gp"] >= 10)
    ].head(25)
    for row in top_skaters.itertuples(index=False):
        report.append(
            f"| {row.player_name} | {row.last_team} | {int(row.playoff_gp)} | {int(row.goals)} | {int(row.assists)} | {int(row.points)} | "
            f"{row.playoff_ppg:.3f} | {row.regular_ppg:.3f} | {row.ppg_delta:+.3f} | {row.clutch_score:+.3f} |"
        )
    report_path.write_text("\n".join(report) + "\n")

    return summary
