"""Team playoff odds, load-bearing players, and injury/IR context.

This module adds a team-level layer on top of the player projections:

* Current NHL standings are cached from the official NHL API.
* Current injuries/IR designations are cached from ESPN's public NHL injury feed.
* 5-on-5 on-ice vs. off-ice expected-goal performance is computed from the
  cached MoneyPuck skater game logs.
* A seeded Monte Carlo simulation estimates playoff odds, including an
  injury-adjusted lineup and per-player "with/without" scenarios.

The simulation is transparent and assumption-driven: remaining games are
treated as average-opponent games, team strength blends standings points
percentage with 5-on-5 xG share, and a player's on-ice vs. off-ice xG swing
is converted conservatively into a team-strength change. It is a decision aid,
not a guarantee.
"""

from __future__ import annotations

import json
import logging
import sqlite3
import time
import unicodedata
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .download import (
    PayloadError,
    PoliteDownloader,
    _atomic_write,
    _sha256,
    validate_payload,
)
from .game_logs import FULL_SEASON_GAMES, latest_game_date
from .nhl_draft import person_name_keys

LOGGER = logging.getLogger(__name__)

CONTEXT_SCHEMA_VERSION = 1
NHL_STANDINGS_URL = "https://api-web.nhle.com/v1/standings/now"
ESPN_INJURIES_URL = "https://site.api.espn.com/apis/site/v2/sports/hockey/nhl/injuries"
CONTEXT_USER_AGENT = (
    "nhl-stat-tracker/0.4 (personal, non-commercial research; "
    "polite cached team-context downloader)"
)
DEFAULT_SIMS = 4000
PLAYOFF_SIMS = 4000
OT_LOSS_RATE = 0.23
STRENGTH_SENSITIVITY = 0.18
PLAYOFF_TEAMS_PER_CONFERENCE = 8
TEAM_STRENGTH_BLEND = 0.65

GAME_LOG_TEAM_COLUMNS = [
    "playerId",
    "name",
    "gameId",
    "gameDate",
    "playerTeam",
    "position",
    "situation",
    "icetime",
    "OnIce_F_xGoals",
    "OnIce_A_xGoals",
    "OffIce_F_xGoals",
    "OffIce_A_xGoals",
    "I_F_points",
    "I_F_goals",
    "I_F_primaryAssists",
    "I_F_secondaryAssists",
    "gameScore",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def normalize_team_name(value: str | None) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    text = unicodedata.normalize("NFKD", str(value))
    text = "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def _manifest_path(context_dir: Path) -> Path:
    return context_dir / "manifest.json"


def _read_context_manifest(context_dir: Path) -> dict | None:
    path = _manifest_path(context_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def _context_manifest_valid(manifest: dict | None, context_dir: Path) -> bool:
    if not manifest or manifest.get("schema_version") != CONTEXT_SCHEMA_VERSION:
        return False
    files = manifest.get("files", [])
    names = {entry.get("logical_name") for entry in files}
    if not {"standings.json", "injuries.json"}.issubset(names):
        return False
    for entry in files:
        path = context_dir / entry["raw_path"]
        if not path.is_file():
            return False
        content = path.read_bytes()
        if len(content) != entry.get("bytes") or _sha256(content) != entry.get("sha256"):
            return False
    return True


def _semantic_standings_fingerprint(payload: dict) -> str:
    rows = []
    for row in payload.get("standings", []) or []:
        rows.append(
            {
                "team": (row.get("teamAbbrev") or {}).get("default"),
                "conference": row.get("conferenceAbbrev"),
                "division": row.get("divisionAbbrev"),
                "gamesPlayed": row.get("gamesPlayed"),
                "points": row.get("points"),
                "pointPctg": row.get("pointPctg"),
                "wins": row.get("wins"),
                "losses": row.get("losses"),
                "otLosses": row.get("otLosses"),
                "regulationWins": row.get("regulationWins"),
                "goalFor": row.get("goalFor"),
                "goalAgainst": row.get("goalAgainst"),
            }
        )
    rows.sort(key=lambda r: (str(r["team"]),))
    return json.dumps(rows, sort_keys=True, separators=(",", ":"))


def _semantic_injuries_fingerprint(payload: dict) -> str:
    rows = []
    for team_block in payload.get("injuries", []) or []:
        team = team_block.get("displayName")
        for injury in team_block.get("injuries", []) or []:
            athlete = injury.get("athlete") or {}
            rows.append(
                {
                    "team": team,
                    "player": athlete.get("displayName"),
                    "status": injury.get("status"),
                    "shortComment": injury.get("shortComment"),
                    "date": injury.get("date"),
                }
            )
    rows.sort(key=lambda r: (str(r["team"]), str(r["player"]), str(r["status"])))
    return json.dumps(rows, sort_keys=True, separators=(",", ":"))


def context_semantic_hashes(context_dir: Path) -> dict[str, str]:
    """Hash only meaningful standings/injury fields (ignores feed timestamps)."""
    context_dir = Path(context_dir)
    out = {}
    standings_path = context_dir / "standings.json"
    injuries_path = context_dir / "injuries.json"
    if standings_path.is_file():
        try:
            payload = json.loads(standings_path.read_text())
            out["standings.json"] = _sha256(
                _semantic_standings_fingerprint(payload).encode("utf-8")
            )
        except (OSError, ValueError):
            pass
    if injuries_path.is_file():
        try:
            payload = json.loads(injuries_path.read_text())
            out["injuries.json"] = _sha256(
                _semantic_injuries_fingerprint(payload).encode("utf-8")
            )
        except (OSError, ValueError):
            pass
    return out


def download_nhl_context(
    context_dir: Path,
    *,
    refresh: bool = False,
    delay: float = 1.0,
    timeout: float = 60.0,
    session=None,
    sleep=time.sleep,
) -> dict:
    """Cache current NHL standings and ESPN injuries JSON with provenance."""
    context_dir = Path(context_dir)
    manifest_path = _manifest_path(context_dir)
    old = _read_context_manifest(context_dir)
    if not refresh and _context_manifest_valid(old, context_dir):
        LOGGER.info("Using cached NHL context in %s (no network requests)", context_dir)
        return old

    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        session=session,
        user_agent=CONTEXT_USER_AGENT,
        sleep=sleep,
    )
    sources = [
        ("standings.json", NHL_STANDINGS_URL, "nhl_standings"),
        ("injuries.json", ESPN_INJURIES_URL, "espn_injuries"),
    ]
    previous = {
        entry.get("logical_name"): entry
        for entry in (old or {}).get("files", [])
        if isinstance(entry, dict)
    }
    entries = []
    for logical_name, url, kind in sources:
        LOGGER.info("Refreshing %s from %s", logical_name, url)
        content, headers = downloader.get(url, expect="json")
        validate_payload(content, "json")
        path = context_dir / logical_name
        _atomic_write(path, content)
        payload = json.loads(content.decode("utf-8-sig"))
        semantic = (
            _semantic_standings_fingerprint(payload)
            if logical_name == "standings.json"
            else _semantic_injuries_fingerprint(payload)
        )
        entries.append(
            {
                "logical_name": logical_name,
                "kind": kind,
                "url": url,
                "raw_path": logical_name,
                "bytes": len(content),
                "sha256": _sha256(content),
                "semantic_sha256": _sha256(semantic.encode("utf-8")),
                "content_type": headers.get("content_type"),
                "last_modified": headers.get("last_modified"),
                "downloaded_at_utc": _utc_now(),
                "previous_sha256": (previous.get(logical_name) or {}).get("sha256"),
            }
        )
    changed = any(
        entry["previous_sha256"] not in (None, entry["sha256"]) for entry in entries
    )
    manifest = {
        "schema_version": CONTEXT_SCHEMA_VERSION,
        "source_name": "NHL.com official API + ESPN public injuries feed",
        "source_urls": {"standings": NHL_STANDINGS_URL, "injuries": ESPN_INJURIES_URL},
        "downloaded_at_utc": _utc_now(),
        "files": entries,
    }
    manifest["changed_on_refresh"] = bool(changed) if old is not None else True
    _atomic_write(
        manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    )
    LOGGER.info("Saved NHL context cache to %s", context_dir)
    return manifest


def load_nhl_context(context_dir: Path) -> tuple[dict, dict, dict]:
    context_dir = Path(context_dir)
    manifest = _read_context_manifest(context_dir)
    if manifest is None:
        raise FileNotFoundError(
            f"NHL context cache not found in {context_dir}; run `python -m nhl_tracker team`"
        )
    standings_payload = json.loads((context_dir / "standings.json").read_text())
    injuries_payload = json.loads((context_dir / "injuries.json").read_text())
    return standings_payload, injuries_payload, manifest


def parse_standings(payload: dict) -> pd.DataFrame:
    rows = payload.get("standings", [])
    if not rows:
        raise ValueError("NHL standings payload contains no standings rows")
    out = []
    for row in rows:
        out.append(
            {
                "team": row.get("teamAbbrev", {}).get("default")
                or row.get("teamAbbrev"),
                "team_name": row.get("teamName", {}).get("default")
                or row.get("teamName"),
                "conference": row.get("conferenceAbbrev"),
                "conference_name": row.get("conferenceName"),
                "division": row.get("divisionAbbrev"),
                "division_name": row.get("divisionName"),
                "games_played": row.get("gamesPlayed"),
                "points": row.get("points"),
                "point_pct": row.get("pointPctg"),
                "wins": row.get("wins"),
                "losses": row.get("losses"),
                "ot_losses": row.get("otLosses"),
                "regulation_wins": row.get("regulationWins"),
                "regulation_plus_ot_wins": row.get("regulationPlusOtWins"),
                "goals_for": row.get("goalFor"),
                "goals_against": row.get("goalAgainst"),
                "goal_differential": row.get("goalDifferential"),
                "l10_points": row.get("l10Points"),
                "standings_date": row.get("date"),
            }
        )
    frame = pd.DataFrame(out)
    for col in (
        "games_played",
        "points",
        "wins",
        "losses",
        "ot_losses",
        "regulation_wins",
        "regulation_plus_ot_wins",
        "goals_for",
        "goals_against",
        "goal_differential",
        "l10_points",
    ):
        if col in frame:
            frame[col] = pd.to_numeric(frame[col], errors="coerce")
    frame["point_pct"] = pd.to_numeric(frame["point_pct"], errors="coerce")
    frame["remaining_games"] = (FULL_SEASON_GAMES - frame["games_played"]).clip(lower=0)
    frame["standings_datetime_utc"] = payload.get("standingsDateTimeUtc")
    return frame.sort_values(["conference", "points", "team"], ascending=[True, False, True]).reset_index(drop=True)


def classify_injury_status(status: str | None, short_comment: str | None = None) -> dict:
    status_text = str(status or "").strip()
    short_text = str(short_comment or "").strip().lower()
    lower = status_text.casefold()
    if "injured reserve" in lower or short_text.startswith("ir") or "ltir" in lower:
        group, is_ir, is_out, avail = "IR", True, True, 0.0
    elif "out" in lower:
        group, is_ir, is_out, avail = "Out", False, True, 0.0
    elif "day-to-day" in lower or "day to day" in lower:
        group, is_ir, is_out, avail = "Day-To-Day", False, False, 0.5
    elif "doubtful" in lower:
        group, is_ir, is_out, avail = "Doubtful", False, False, 0.25
    elif "questionable" in lower:
        group, is_ir, is_out, avail = "Questionable", False, False, 0.5
    elif "probable" in lower:
        group, is_ir, is_out, avail = "Probable", False, False, 0.75
    else:
        group, is_ir, is_out, avail = status_text or "Other", False, False, 0.5
    return {
        "status_group": group,
        "is_ir": bool(is_ir),
        "is_out": bool(is_out),
        "availability_factor": float(avail),
    }


def parse_injuries(payload: dict, standings: pd.DataFrame) -> pd.DataFrame:
    name_to_team = {
        normalize_team_name(row.team_name): row.team
        for row in standings.itertuples(index=False)
        if getattr(row, "team_name", None)
    }
    rows = []
    for team_block in payload.get("injuries", []) or []:
        display = team_block.get("displayName")
        team = name_to_team.get(normalize_team_name(display)) or team_block.get("abbreviation")
        if not team:
            continue
        for injury in team_block.get("injuries", []) or []:
            athlete = injury.get("athlete") or {}
            status = injury.get("status")
            short_comment = injury.get("shortComment")
            details = classify_injury_status(status, short_comment)
            rows.append(
                {
                    "team": str(team).upper(),
                    "player_name": athlete.get("displayName")
                    or f"{athlete.get('firstName', '')} {athlete.get('lastName', '')}".strip(),
                    "status": status,
                    "status_group": details["status_group"],
                    "is_ir": int(details["is_ir"]),
                    "is_out": int(details["is_out"]),
                    "availability_factor": details["availability_factor"],
                    "injury_date": injury.get("date"),
                    "short_comment": short_comment,
                    "long_comment": injury.get("longComment"),
                    "espn_athlete_id": athlete.get("id"),
                    "position": (athlete.get("position") or {}).get("abbreviation")
                    or (athlete.get("position") or {}).get("name"),
                }
            )
    if not rows:
        return pd.DataFrame(
            columns=[
                "team",
                "player_name",
                "status",
                "status_group",
                "is_ir",
                "is_out",
                "availability_factor",
                "injury_date",
                "short_comment",
                "long_comment",
                "espn_athlete_id",
                "position",
            ]
        )
    return pd.DataFrame(rows).drop_duplicates(
        subset=["team", "player_name", "status"], keep="first"
    ).reset_index(drop=True)


def match_injuries_to_players(injuries: pd.DataFrame, players: pd.DataFrame) -> pd.DataFrame:
    """Attach player_id from the projections/players table using name keys + team."""
    if injuries.empty:
        return injuries.assign(player_id=pd.Series(dtype="float64"), matched_player_name=pd.Series(dtype="object"))
    lookup_team: dict[tuple[str, str], list[int]] = {}
    names: dict[int, str] = {}
    for row in players.itertuples(index=False):
        player_id = getattr(row, "player_id")
        name = getattr(row, "player_name", None)
        team = str(getattr(row, "team", "") or "").upper()
        if pd.isna(player_id) or not name:
            continue
        pid = int(player_id)
        names.setdefault(pid, str(name))
        for key in person_name_keys(name):
            lookup_team.setdefault((team, key), []).append(pid)
    matched_ids = []
    matched_names = []
    used = set()
    for row in injuries.itertuples(index=False):
        keys = person_name_keys(row.player_name)
        candidates = []
        for key in keys:
            candidates.extend(lookup_team.get((str(row.team).upper(), key), []))
        candidates = [pid for pid in dict.fromkeys(candidates) if pid not in used]
        if len(candidates) == 1:
            pid = candidates[0]
            used.add(pid)
            matched_ids.append(pid)
            matched_names.append(names.get(pid))
        else:
            matched_ids.append(np.nan)
            matched_names.append(np.nan)
    out = injuries.copy()
    out["player_id"] = pd.Series(matched_ids, dtype="float64").values
    out["matched_player_name"] = matched_names
    return out


def _read_game_log(
    raw_game_log_dir: Path,
    game_manifest: dict,
    season: int,
    cutoff_date: int,
) -> pd.DataFrame:
    entry = next(e for e in game_manifest["files"] if int(e["season"]) == int(season))
    path = Path(raw_game_log_dir) / entry["raw_path"]
    with zipfile.ZipFile(path) as archive:
        with archive.open(entry["zip_member"]) as handle:
            frame = pd.read_csv(
                handle, usecols=GAME_LOG_TEAM_COLUMNS, low_memory=False
            )
    missing = [c for c in GAME_LOG_TEAM_COLUMNS if c not in frame.columns]
    if missing:
        raise PayloadError(f"{path.name}: missing game-log columns {missing}")
    frame["gameDate"] = pd.to_numeric(frame["gameDate"], errors="coerce")
    frame = frame.loc[frame["gameDate"] <= int(cutoff_date)].copy()
    frame["icetime"] = pd.to_numeric(frame["icetime"], errors="coerce").fillna(0.0)
    return frame


def build_team_and_player_metrics(
    raw_game_log_dir: Path,
    game_manifest: dict,
    season: int,
    cutoff_date: int | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame, int]:
    """Compute team 5-on-5 xG and skater on-ice/off-ice impact from game logs."""
    raw_game_log_dir = Path(raw_game_log_dir)
    if cutoff_date is None:
        cutoff_date, _ = latest_game_date(raw_game_log_dir, game_manifest, season)
    frame = _read_game_log(raw_game_log_dir, game_manifest, season, cutoff_date)
    all_rows = frame.loc[
        (frame["situation"].astype(str).str.lower() == "all") & (frame["icetime"] > 0)
    ].copy()
    d5 = frame.loc[
        (frame["situation"].astype(str).str.lower() == "5on5") & (frame["icetime"] > 0)
    ].copy()
    if d5.empty:
        raise ValueError("No 5-on-5 rows available for team analysis")

    team_game = (
        d5.groupby(["playerTeam", "gameId"], as_index=False)
        .agg(team_5v5_sec=("icetime", "sum"), on_f=("OnIce_F_xGoals", "sum"), on_a=("OnIce_A_xGoals", "sum"))
        .assign(
            team_5v5_sec=lambda x: x["team_5v5_sec"] / 5.0,
            xgf=lambda x: x["on_f"] / 5.0,
            xga=lambda x: x["on_a"] / 5.0,
        )
    )
    team_totals = (
        team_game.groupby("playerTeam", as_index=False)
        .agg(
            team_games=("gameId", "nunique"),
            team_5v5_sec=("team_5v5_sec", "sum"),
            team_xgf=("xgf", "sum"),
            team_xga=("xga", "sum"),
        )
        .rename(columns={"playerTeam": "team"})
    )
    team_totals["team_xg_pct"] = team_totals["team_xgf"] / (
        team_totals["team_xgf"] + team_totals["team_xga"]
    ).replace(0, np.nan)
    team_totals["team_xg_diff_per60"] = (
        (team_totals["team_xgf"] - team_totals["team_xga"])
        / team_totals["team_5v5_sec"].replace(0, np.nan)
        * 3600.0
    )

    latest = (
        all_rows.sort_values(["playerId", "gameDate", "gameId"])
        .groupby("playerId")
        .tail(1)[["playerId", "playerTeam", "name", "position"]]
        .rename(
            columns={
                "playerTeam": "team",
                "name": "metric_player_name",
                "position": "metric_position",
            }
        )
    )
    points = (
        all_rows.groupby("playerId", as_index=False)
        .agg(
            games_played=("gameId", "nunique"),
            points_to_date=("I_F_points", "sum"),
            goals_to_date=("I_F_goals", "sum"),
            assists_to_date=("I_F_primaryAssists", "sum"),
            game_score_to_date=("gameScore", "sum"),
            icetime_all_to_date=("icetime", "sum"),
        )
        .rename(columns={"I_F_secondaryAssists": "secondary_assists"})
    )
    # add secondary assists separately (agg above kept primary only)
    secondary = all_rows.groupby("playerId", as_index=False)["I_F_secondaryAssists"].sum()
    points = points.merge(secondary, on="playerId", how="left")
    points["assists_to_date"] = points["assists_to_date"] + points["I_F_secondaryAssists"]
    points = points.drop(columns=["I_F_secondaryAssists"])

    p5 = (
        d5.groupby("playerId", as_index=False)
        .agg(
            games_5v5=("gameId", "nunique"),
            toi_5v5=("icetime", "sum"),
            on_xgf=("OnIce_F_xGoals", "sum"),
            on_xga=("OnIce_A_xGoals", "sum"),
            off_xgf=("OffIce_F_xGoals", "sum"),
            off_xga=("OffIce_A_xGoals", "sum"),
        )
    )
    metrics = points.merge(p5, on="playerId", how="left").merge(latest, on="playerId", how="left")
    metrics = metrics.merge(team_totals, on="team", how="left")
    metrics["games_played"] = pd.to_numeric(metrics["games_played"], errors="coerce").fillna(0)
    metrics["games_5v5"] = pd.to_numeric(metrics["games_5v5"], errors="coerce").fillna(0)
    metrics["toi_5v5"] = pd.to_numeric(metrics["toi_5v5"], errors="coerce").fillna(0.0)
    team_avg_5v5 = metrics["team_5v5_sec"] / metrics["team_games"].replace(0, np.nan)
    metrics["team_5v5_sec_per_game"] = team_avg_5v5
    metrics["toi5v5_per_game_min"] = metrics["toi_5v5"] / metrics["games_5v5"].replace(0, np.nan) / 60.0
    metrics["toi_5v5_share"] = metrics["toi_5v5"] / (
        metrics["games_5v5"] * team_avg_5v5
    ).replace(0, np.nan)
    metrics["off_toi"] = metrics["games_5v5"] * team_avg_5v5 - metrics["toi_5v5"]
    metrics["on_xgf60"] = metrics["on_xgf"] / metrics["toi_5v5"].replace(0, np.nan) * 3600.0
    metrics["on_xga60"] = metrics["on_xga"] / metrics["toi_5v5"].replace(0, np.nan) * 3600.0
    metrics["on_ice_xg_diff60"] = metrics["on_xgf60"] - metrics["on_xga60"]
    team_xgf_in_games = metrics["team_xgf"] / metrics["team_games"].replace(0, np.nan) * metrics["games_5v5"]
    team_xga_in_games = metrics["team_xga"] / metrics["team_games"].replace(0, np.nan) * metrics["games_5v5"]
    metrics["off_xgf_est"] = team_xgf_in_games - metrics["on_xgf"]
    metrics["off_xga_est"] = team_xga_in_games - metrics["on_xga"]
    metrics["off_xg_diff60"] = (
        (metrics["off_xgf_est"] - metrics["off_xga_est"])
        / metrics["off_toi"].replace(0, np.nan)
        * 3600.0
    )
    metrics["xg_impact_per60"] = metrics["on_ice_xg_diff60"] - metrics["off_xg_diff60"]
    toi_per_game = metrics["toi_5v5"] / metrics["games_5v5"].replace(0, np.nan)
    metrics["xg_swing_per_game_raw"] = metrics["xg_impact_per60"] * (toi_per_game / 3600.0)
    toi_minutes = metrics["toi_5v5"] / 60.0
    metrics["reliability"] = (toi_minutes / (toi_minutes + 300.0)).clip(0.0, 1.0)
    metrics["xg_swing_per_game"] = (
        metrics["xg_swing_per_game_raw"] * metrics["reliability"]
    ).clip(-0.75, 0.75).fillna(0.0)
    for col in (
        "on_ice_xg_diff60",
        "off_xg_diff60",
        "xg_impact_per60",
        "xg_swing_per_game_raw",
        "toi5v5_per_game_min",
        "toi_5v5_share",
    ):
        metrics[col] = pd.to_numeric(metrics[col], errors="coerce").fillna(0.0)
    return team_totals, metrics, int(cutoff_date)


def compute_strengths(
    standings: pd.DataFrame,
    team_totals: pd.DataFrame,
    strengths_health: dict[str, float] | None = None,
) -> pd.Series:
    """Expected points% blend of standings points% and 5-on-5 xG share."""
    xg = team_totals.set_index("team")["team_xg_pct"]
    frame = standings.set_index("team").copy()
    frame["xg_pct"] = frame["point_pct"].copy()
    frame["xg_pct"] = xg.reindex(frame.index).fillna(0.5)
    frame["strength"] = (
        TEAM_STRENGTH_BLEND * frame["point_pct"].astype(float)
        + (1.0 - TEAM_STRENGTH_BLEND) * frame["xg_pct"].astype(float)
    ).clip(0.15, 0.85)
    if strengths_health is not None:
        frame["strength"] = frame.index.map(strengths_health).astype(float)
    return frame["strength"]


def _prepare_sim_teams(
    team_params: pd.DataFrame,
) -> tuple[pd.DataFrame, np.ndarray]:
    required = {"team", "conference", "division", "points", "games_played", "strength", "regulation_wins"}
    missing = required - set(team_params.columns)
    if missing:
        raise ValueError(f"team_params missing columns: {sorted(missing)}")
    frame = team_params.copy().reset_index(drop=True)
    frame["team"] = frame["team"].astype(str).str.upper()
    frame["strength"] = frame["strength"].astype(float).clip(0.12, 0.88)
    frame["remaining_games"] = (FULL_SEASON_GAMES - frame["games_played"].astype(float)).clip(lower=0).astype(int)
    frame["points"] = frame["points"].astype(float)
    frame["regulation_wins"] = frame["regulation_wins"].astype(float)
    return frame, np.arange(len(frame))


def _team_outcome_draws(frame: pd.DataFrame, sims: int, seed: int) -> dict[int, np.ndarray]:
    rng = np.random.default_rng(seed)
    draws = {}
    for idx, row in frame.iterrows():
        remaining = int(row["remaining_games"])
        draws[int(idx)] = rng.random((sims, remaining)) if remaining > 0 else np.zeros((sims, 0))
    return draws


def _team_score_for_strength(
    row: pd.Series,
    strength: float,
    draws: np.ndarray,
    sims: int,
    tie_rng: np.random.Generator | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    strength = float(np.clip(strength, 0.12, 0.88))
    remaining = int(row["remaining_games"])
    if remaining <= 0:
        pts = np.full(sims, float(row["points"]))
        wins = np.zeros(sims)
    else:
        win_prob = float(np.clip((2.0 * strength - OT_LOSS_RATE) / (2.0 - OT_LOSS_RATE), 0.03, 0.97))
        ot_loss_prob = float(OT_LOSS_RATE * (1.0 - win_prob))
        d = draws[:, :remaining]
        game_points = np.where(d < win_prob, 2.0, np.where(d < win_prob + ot_loss_prob, 1.0, 0.0))
        pts = float(row["points"]) + game_points.sum(axis=1)
        wins = (d < win_prob).sum(axis=1).astype(float)
    tiebreak = float(row["regulation_wins"]) + 0.55 * wins
    score = pts + 1e-4 * tiebreak
    if tie_rng is not None:
        score = score + tie_rng.normal(0.0, 1e-7, size=sims)
    return pts, score


def build_simulation_scores(
    frame: pd.DataFrame,
    strengths: pd.Series | dict[str, float] | np.ndarray,
    draws: dict[int, np.ndarray],
    sims: int,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    if isinstance(strengths, dict):
        strength_values = frame["team"].map(strengths).astype(float).to_numpy()
    elif isinstance(strengths, pd.Series):
        strength_values = frame["team"].map(strengths).astype(float).to_numpy()
    else:
        strength_values = np.asarray(strengths, dtype=float)
    rng = np.random.default_rng(seed + 1)
    points = np.zeros((sims, len(frame)), dtype=float)
    scores = np.zeros((sims, len(frame)), dtype=float)
    for idx, row in frame.iterrows():
        pts, score = _team_score_for_strength(
            row,
            strength_values[int(idx)],
            draws[int(idx)],
            sims,
            tie_rng=rng,
        )
        points[:, int(idx)] = pts
        scores[:, int(idx)] = score
    return points, scores


def qualification_mask(
    scores: np.ndarray,
    frame: pd.DataFrame,
    playoff_teams_per_conference: int = PLAYOFF_TEAMS_PER_CONFERENCE,
) -> np.ndarray:
    """Return boolean (sims, teams) mask: top 3 per division + 2 wild cards."""
    sims, n_teams = scores.shape
    mask = np.zeros((sims, n_teams), dtype=bool)
    rows = np.arange(sims)
    for conference in sorted(frame["conference"].dropna().unique()):
        conf_mask = (frame["conference"] == conference).to_numpy()
        conf_idx = np.where(conf_mask)[0]
        # top 3 in each division
        conf_qualified = np.zeros((sims, len(conf_idx)), dtype=bool)
        for division in sorted(frame.loc[conf_mask, "division"].dropna().unique()):
            div_idx = np.where((frame["conference"] == conference) & (frame["division"] == division))[0]
            if len(div_idx) == 0:
                continue
            div_scores = scores[:, div_idx]
            order = np.argsort(-div_scores, axis=1)[:, :3]
            for k in range(order.shape[1]):
                picked = div_idx[order[:, k]]
                mask[rows, picked] = True
                pos = np.searchsorted(conf_idx, picked)
                conf_qualified[rows, pos] = True
        # two wild cards from remaining conference teams
        conf_scores = scores[:, conf_idx]
        wild_scores = np.where(conf_qualified, -np.inf, conf_scores)
        order = np.argsort(-wild_scores, axis=1)
        wildcard_slots = max(0, playoff_teams_per_conference - (len(conf_idx) - 4))
        # each division has 8 teams and 3 qualify, so 8 - 6 = 2 wild cards; compute generally
        div_counts = (
            frame.loc[conf_mask]
            .groupby("division")["team"]
            .count()
            .reindex(sorted(frame.loc[conf_mask, "division"].dropna().unique()))
            .fillna(0)
            .astype(int)
        )
        automatic = int(np.minimum(div_counts, 3).sum())
        wildcard_slots = max(0, playoff_teams_per_conference - automatic)
        for k in range(min(wildcard_slots, order.shape[1])):
            picked_conf = order[:, k]
            picked = conf_idx[picked_conf]
            mask[rows, picked] = True
    return mask


def simulate_playoff_odds(
    team_params: pd.DataFrame,
    *,
    sims: int = PLAYOFF_SIMS,
    seed: int = 42,
) -> pd.DataFrame:
    """Monte Carlo playoff odds for a preview/synthetic team table."""
    frame, _ = _prepare_sim_teams(team_params)
    draws = _team_outcome_draws(frame, sims, seed)
    strengths = frame["strength"].to_numpy()
    points, scores = build_simulation_scores(frame, strengths, draws, sims, seed=seed)
    mask = qualification_mask(scores, frame)
    return (
        frame.assign(
            playoff_odds=mask.mean(axis=0),
            projected_points=points.mean(axis=0),
            p10_points=np.quantile(points, 0.10, axis=0),
            p90_points=np.quantile(points, 0.90, axis=0),
        )
        .loc[:, ["team", "conference", "division", "playoff_odds", "projected_points", "p10_points", "p90_points"]]
        .reset_index(drop=True)
    )


def load_current_projections(db_path: Path) -> pd.DataFrame:
    con = sqlite3.connect(db_path)
    try:
        return pd.read_sql_query("SELECT * FROM current_season_projections", con)
    finally:
        con.close()


def _apply_injury_columns(
    projections: pd.DataFrame,
    injuries: pd.DataFrame,
) -> pd.DataFrame:
    out = projections.copy()
    out["injury_status"] = ""
    out["injury_group"] = ""
    out["injury_is_ir"] = 0
    out["injury_is_out"] = 0
    out["availability_factor"] = 1.0
    if injuries.empty:
        out["injury_adjusted_ros_points"] = out["projected_ros_points"].astype(float)
        out["injury_adjusted_final_points"] = out["projected_final_points"].astype(float)
        return out
    matched = injuries.loc[injuries["player_id"].notna()].copy()
    matched["player_id"] = matched["player_id"].astype(int)
    # Prefer IR/Out over Day-to-Day if a player appears twice.
    severity = {"IR": 0, "Out": 1, "Doubtful": 2, "Day-To-Day": 3, "Questionable": 4, "Probable": 5}
    matched["severity"] = matched["status_group"].map(severity).fillna(9)
    matched = matched.sort_values(["player_id", "severity"]).drop_duplicates("player_id", keep="first")
    by_player = matched.set_index("player_id")
    for idx, row in out.iterrows():
        pid = row.get("player_id")
        if pd.notna(pid) and int(pid) in by_player.index:
            inj = by_player.loc[int(pid)]
            out.at[idx, "injury_status"] = inj["status"]
            out.at[idx, "injury_group"] = inj["status_group"]
            out.at[idx, "injury_is_ir"] = int(inj["is_ir"])
            out.at[idx, "injury_is_out"] = int(inj["is_out"])
            out.at[idx, "availability_factor"] = float(inj["availability_factor"])
    out["availability_factor"] = pd.to_numeric(out["availability_factor"], errors="coerce").fillna(1.0)
    out["injury_adjusted_ros_points"] = (
        out["projected_ros_points"].astype(float) * out["availability_factor"]
    ).round(4)
    out["injury_adjusted_final_points"] = (
        out["points_to_date"].astype(float) + out["injury_adjusted_ros_points"]
    ).round(4)
    return out


def _write_table(con: sqlite3.Connection, table: str, frame: pd.DataFrame) -> None:
    frame.to_sql(table, con, if_exists="replace", index=False)


def _ensure_current_projection_columns(
    db_path: Path, projections: pd.DataFrame
) -> None:
    con = sqlite3.connect(db_path)
    try:
        existing = [r[1] for r in con.execute("PRAGMA table_info(current_season_projections)")]
        if not existing:
            projections.to_sql("current_season_projections", con, if_exists="replace", index=False)
        else:
            projections.to_sql("current_season_projections", con, if_exists="replace", index=False)
        con.execute(
            "CREATE INDEX IF NOT EXISTS ix_current_projections_player "
            "ON current_season_projections(player_id)"
        )
        con.commit()
    finally:
        con.close()


def _load_team_analysis_inputs(
    db_path: Path, data_dir: Path, refresh_context: bool, delay: float
):
    context_dir = Path(data_dir) / "raw" / "nhl_context"
    if refresh_context or not _context_manifest_valid(_read_context_manifest(context_dir), context_dir):
        download_nhl_context(context_dir, refresh=refresh_context or not _context_manifest_valid(_read_context_manifest(context_dir), context_dir), delay=delay)
    standings_payload, injuries_payload, context_manifest = load_nhl_context(context_dir)
    standings = parse_standings(standings_payload)
    injuries = parse_injuries(injuries_payload, standings)

    game_dir = Path(data_dir) / "raw" / "game_logs"
    game_manifest_path = game_dir / "manifest.json"
    if not game_manifest_path.is_file():
        raise FileNotFoundError(f"Game-log manifest not found in {game_dir}")
    game_manifest = json.loads(game_manifest_path.read_text())
    season = int(pd.to_numeric(game_manifest["files"][-1]["season"]))
    cutoff_date, games_played = latest_game_date(game_dir, game_manifest, season)
    team_totals, player_metrics, cutoff_date = build_team_and_player_metrics(
        game_dir, game_manifest, season, cutoff_date=cutoff_date
    )
    projections = load_current_projections(db_path)
    return (
        standings,
        injuries,
        context_manifest,
        team_totals,
        player_metrics,
        projections,
        season,
        cutoff_date,
        games_played,
    )


def run_team_analysis_pipeline(
    db_path: Path,
    data_dir: Path,
    *,
    refresh_context: bool = False,
    delay: float = 1.0,
    sims: int = PLAYOFF_SIMS,
    seed: int = 42,
) -> dict:
    """Build playoff odds, injury adjustments, and load-bearing player tables."""
    db_path = Path(db_path)
    data_dir = Path(data_dir)
    (
        standings,
        injuries,
        context_manifest,
        team_totals,
        player_metrics,
        projections,
        season,
        cutoff_date,
        games_played,
    ) = _load_team_analysis_inputs(db_path, data_dir, refresh_context, delay)

    # Match injuries to projections first, then to the broader players table
    # (goalies/depth players not in the skater projection table).
    players_for_match = projections[["player_id", "player_name", "team"]].copy()
    con_players = sqlite3.connect(db_path)
    try:
        all_players = pd.read_sql_query(
            "SELECT player_id, player_name, team FROM players", con_players
        )
    finally:
        con_players.close()
    if not all_players.empty:
        players_for_match = pd.concat([players_for_match, all_players], ignore_index=True).drop_duplicates("player_id")
    injuries = match_injuries_to_players(injuries, players_for_match)

    # Apply injury status/adjusted columns to player projections.
    projections = _apply_injury_columns(projections, injuries)
    out_columns = [
        c
        for c in projections.columns
        if c not in (
            "injury_status",
            "injury_group",
            "injury_is_ir",
            "injury_is_out",
            "availability_factor",
            "injury_adjusted_ros_points",
            "injury_adjusted_final_points",
        )
    ] + [
        "injury_status",
        "injury_group",
        "injury_is_ir",
        "injury_is_out",
        "availability_factor",
        "injury_adjusted_ros_points",
        "injury_adjusted_final_points",
    ]
    projections = projections[out_columns]
    _ensure_current_projection_columns(db_path, projections)
    csv_dir = data_dir.parent / "reports" / "predictions"
    csv_dir.mkdir(parents=True, exist_ok=True)
    projections.to_csv(csv_dir / "current_season_projections.csv", index=False)

    # Build player impact table from projection players + game-log metrics.
    impact = projections[
        [
            "season",
            "season_label",
            "player_id",
            "player_name",
            "team",
            "position",
            "cohort",
            "games_played_to_date",
            "points_to_date",
            "projected_ros_points",
            "projected_final_points",
            "injury_status",
            "injury_group",
            "injury_is_ir",
            "injury_is_out",
            "availability_factor",
            "injury_adjusted_ros_points",
            "injury_adjusted_final_points",
        ]
    ].merge(
        player_metrics[
            [
                "playerId",
                "games_5v5",
                "toi_5v5",
                "toi5v5_per_game_min",
                "toi_5v5_share",
                "on_ice_xg_diff60",
                "off_xg_diff60",
                "xg_impact_per60",
                "xg_swing_per_game_raw",
                "xg_swing_per_game",
                "reliability",
                "team_xg_pct",
            ]
        ].rename(columns={"playerId": "player_id"}),
        on="player_id",
        how="left",
    )
    impact["points_share"] = impact["projected_ros_points"] / (
        impact.groupby("team")["projected_ros_points"].transform("sum").replace(0, np.nan)
    )
    impact["points_share"] = impact["points_share"].fillna(0.0)
    for col in (
        "toi5v5_per_game_min",
        "toi_5v5_share",
        "on_ice_xg_diff60",
        "off_xg_diff60",
        "xg_impact_per60",
        "xg_swing_per_game_raw",
        "xg_swing_per_game",
        "reliability",
    ):
        impact[col] = pd.to_numeric(impact.get(col), errors="coerce").fillna(0.0)
    impact["strength_delta"] = (STRENGTH_SENSITIVITY * impact["xg_swing_per_game"]).clip(-0.15, 0.15)

    # Team-level simulation parameters.
    team_params = standings[
        [
            "team",
            "team_name",
            "conference",
            "conference_name",
            "division",
            "division_name",
            "games_played",
            "points",
            "point_pct",
            "wins",
            "losses",
            "ot_losses",
            "regulation_wins",
            "goals_for",
            "goals_against",
            "goal_differential",
            "remaining_games",
        ]
    ].merge(
        team_totals[["team", "team_xg_pct", "team_xgf", "team_xga"]],
        on="team",
        how="left",
    )
    team_params["team_xg_pct"] = team_params["team_xg_pct"].fillna(0.5)
    team_params["season"] = int(season)
    team_params["season_label"] = f"{int(season)}-{str(int(season) + 1)[-2:]}"
    team_params["as_of_date"] = str(cutoff_date)
    health_strength = compute_strengths(standings, team_totals)
    team_health = dict(zip(standings["team"], health_strength.astype(float)))
    strength_injury_delta = (
        impact.assign(missing=(1.0 - impact["availability_factor"]) * impact["strength_delta"])
        .groupby("team")["missing"]
        .sum()
        .to_dict()
    )
    current_strength = {
        team: float(np.clip(strength - strength_injury_delta.get(team, 0.0), 0.12, 0.88))
        for team, strength in team_health.items()
    }
    team_params["strength_healthy"] = team_params["team"].map(team_health).astype(float)
    team_params["strength"] = team_params["team"].map(current_strength).astype(float)
    team_params["injury_strength_lost"] = (
        team_params["strength_healthy"] - team_params["strength"]
    )
    team_params["strength_healthy"] = team_params["strength_healthy"].round(4)
    team_params["strength"] = team_params["strength"].round(4)

    # Simulation: base (current injuries), healthy, and per-player scenarios.
    sim_frame, _ = _prepare_sim_teams(team_params)
    draws = _team_outcome_draws(sim_frame, sims, seed)
    base_points, base_scores = build_simulation_scores(
        sim_frame, sim_frame["strength"].to_numpy(), draws, sims, seed=seed
    )
    base_mask = qualification_mask(base_scores, sim_frame)
    healthy_points, healthy_scores = build_simulation_scores(
        sim_frame, sim_frame["strength_healthy"].to_numpy(), draws, sims, seed=seed
    )
    healthy_mask = qualification_mask(healthy_scores, sim_frame)
    current_odds = pd.Series(base_mask.mean(axis=0), index=sim_frame["team"])
    healthy_odds = pd.Series(healthy_mask.mean(axis=0), index=sim_frame["team"])
    team_index = {team: idx for idx, team in enumerate(sim_frame["team"])}

    # Seed current ranks for display.
    current_rank_frame = standings.sort_values(
        ["conference", "points", "regulation_wins", "goal_differential"],
        ascending=[True, False, False, False],
    )
    rank_lookup = {}
    for conf_frame in current_rank_frame.groupby("conference"):
        for i, row in enumerate(conf_frame[1].itertuples(index=False), start=1):
            rank_lookup[row.team] = i

    # Scenario helper (common random numbers; only target team's scores change).
    tie_rng = np.random.default_rng(seed + 2)

    def scenario_odds(team: str, strength_value: float) -> float:
        idx = team_index[team]
        row = sim_frame.loc[idx]
        _, new_score = _team_score_for_strength(
            row,
            float(np.clip(strength_value, 0.12, 0.88)),
            draws[int(idx)],
            sims,
            tie_rng=tie_rng,
        )
        scenario_scores = base_scores.copy()
        scenario_scores[:, idx] = new_score
        mask = qualification_mask(scenario_scores, sim_frame)
        return float(mask[:, idx].mean())

    # Compute with/without scenarios for players with enough signal or scoring.
    impact = impact.sort_values(
        ["team", "projected_ros_points"], ascending=[True, False]
    ).reset_index(drop=True)
    impact["playoff_odds_with"] = np.nan
    impact["playoff_odds_without"] = np.nan
    impact["playoff_odds_delta"] = np.nan
    impact["est_points_swing"] = impact["strength_delta"] * 2.0 * impact["team"].map(
        standings.set_index("team")["remaining_games"]
    ).fillna(0.0)
    # Limit expensive scenarios to players with meaningful minutes or scoring.
    scenario_mask = (
        (impact["games_played_to_date"].fillna(0) >= 10)
        | (impact["projected_ros_points"].fillna(0) >= 5.0)
        | (impact["availability_factor"] < 1.0)
    )
    for idx, row in impact.loc[scenario_mask].iterrows():
        team = row["team"]
        if team not in team_index:
            continue
        avail = float(row["availability_factor"])
        delta = float(row["strength_delta"])
        base_strength = float(current_strength.get(team, 0.5))
        strength_with = float(np.clip(base_strength + (1.0 - avail) * delta, 0.12, 0.88))
        strength_without = float(np.clip(base_strength - avail * delta, 0.12, 0.88))
        with_odds = scenario_odds(team, strength_with)
        without_odds = scenario_odds(team, strength_without)
        impact.at[idx, "playoff_odds_with"] = round(with_odds, 4)
        impact.at[idx, "playoff_odds_without"] = round(without_odds, 4)
        impact.at[idx, "playoff_odds_delta"] = round(with_odds - without_odds, 4)

    def _label(row) -> str:
        delta_odds = row["playoff_odds_delta"]
        points_swing = row["est_points_swing"]
        if (pd.notna(delta_odds) and delta_odds >= 0.05) or points_swing >= 3.0:
            return "Load-bearing"
        if (pd.notna(delta_odds) and delta_odds >= 0.015) or points_swing >= 1.0:
            return "Important"
        if (pd.notna(delta_odds) and delta_odds >= 0.003) or points_swing >= 0.25:
            return "Depth"
        return "Replaceable"

    impact["load_bearing_label"] = impact.apply(_label, axis=1)
    impact["playoff_odds_team"] = impact["team"].map(current_odds).round(4)
    impact["playoff_odds_team_healthy"] = impact["team"].map(healthy_odds).round(4)
    for col in (
        "toi5v5_per_game_min",
        "toi_5v5_share",
        "on_ice_xg_diff60",
        "off_xg_diff60",
        "xg_impact_per60",
        "xg_swing_per_game",
        "points_share",
        "strength_delta",
        "est_points_swing",
    ):
        impact[col] = pd.to_numeric(impact[col], errors="coerce").round(4)
    impact = impact.rename(
        columns={
            "season_label": "season_label",
            "games_played_to_date": "games_played",
            "toi5v5_per_game_min": "toi5v5_per_game",
        }
    )

    # Team table.
    top_scorer = (
        impact.sort_values("projected_ros_points", ascending=False)
        .groupby("team")
        .head(1)
        .set_index("team")
    )
    top_load = (
        impact.sort_values("est_points_swing", ascending=False)
        .groupby("team")
        .head(1)
        .set_index("team")
    )
    injury_counts = (
        injuries.groupby("team")
        .agg(
            injured_count=("player_name", "count"),
            ir_count=("is_ir", "sum"),
            out_count=("is_out", "sum"),
        )
        .reset_index()
    )
    playoff_frame = pd.DataFrame(
        {
            "team": sim_frame["team"],
            "playoff_odds": [round(float(x), 4) for x in current_odds.reindex(sim_frame["team"])],
            "playoff_odds_healthy": [round(float(x), 4) for x in healthy_odds.reindex(sim_frame["team"])],
            "projected_points": base_points.mean(axis=0).round(2),
            "p10_points": np.quantile(base_points, 0.10, axis=0).round(1),
            "p90_points": np.quantile(base_points, 0.90, axis=0).round(1),
        }
    )
    team_playoffs = team_params.merge(playoff_frame, on="team", how="left")
    team_playoffs["injury_odds_impact"] = (
        team_playoffs["playoff_odds_healthy"] - team_playoffs["playoff_odds"]
    ).round(4)
    team_playoffs["conference_rank"] = team_playoffs["team"].map(rank_lookup)
    team_playoffs["top_scorer"] = team_playoffs["team"].map(top_scorer["player_name"])
    team_playoffs["top_scorer_projected_ros"] = team_playoffs["team"].map(
        top_scorer["injury_adjusted_ros_points"]
    )
    team_playoffs["load_bearing_player"] = team_playoffs["team"].map(top_load["player_name"])
    team_playoffs["load_bearing_swing"] = team_playoffs["team"].map(
        top_load["est_points_swing"]
    )
    team_playoffs = team_playoffs.merge(injury_counts, on="team", how="left")
    for col in ("injured_count", "ir_count", "out_count"):
        team_playoffs[col] = team_playoffs[col].fillna(0).astype(int)
    team_playoffs["as_of_date"] = str(cutoff_date)
    team_playoffs["games_played_at_cutoff"] = int(games_played)

    # Clean injury table for storage.
    injury_table = injuries.copy()
    if "player_id" in injury_table:
        injury_table["player_id"] = pd.to_numeric(injury_table["player_id"], errors="coerce")
    injury_cols = [
        c
        for c in (
            "team",
            "player_name",
            "player_id",
            "matched_player_name",
            "status",
            "status_group",
            "is_ir",
            "is_out",
            "availability_factor",
            "injury_date",
            "position",
            "short_comment",
            "long_comment",
            "espn_athlete_id",
        )
        if c in injury_table.columns
    ]
    injury_table = injury_table[injury_cols].sort_values(["team", "is_ir", "player_name"], ascending=[True, False, True])

    # Persist tables and artifacts.
    con = sqlite3.connect(db_path)
    try:
        _write_table(con, "team_playoff_odds", team_playoffs)
        _write_table(con, "team_player_impact", impact)
        _write_table(con, "team_injuries", injury_table)
        con.execute("CREATE INDEX IF NOT EXISTS ix_team_playoff_odds_team ON team_playoff_odds(team)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_team_player_impact_team ON team_player_impact(team, player_id)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_team_injuries_team ON team_injuries(team)")
        summary = {
            "season": int(season),
            "as_of_date": int(cutoff_date),
            "games_played": int(games_played),
            "teams": int(len(team_playoffs)),
            "players": int(len(impact)),
            "injuries": int(len(injury_table)),
            "ir_count": int(injury_table["is_ir"].sum()) if len(injury_table) else 0,
            "sims": int(sims),
            "top_playoff_odds": team_playoffs.sort_values("playoff_odds", ascending=False)
            .head(5)[["team", "playoff_odds"]]
            .to_dict("records"),
            "context_downloaded_at_utc": context_manifest.get("downloaded_at_utc"),
            "built_at_utc": _utc_now(),
        }
        con.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            ("team_analysis_summary", json.dumps(summary)),
        )
        con.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            ("team_analysis_built_at_utc", summary["built_at_utc"]),
        )
        con.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            ("team_context_source", "NHL.com official API standings + ESPN public injuries feed"),
        )
        con.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            ("team_analysis_method", "Monte Carlo: team strength = 0.65*points% + 0.35*5v5 xG%; 0.18 win-prob sensitivity per xG/game; avg opponent"),
        )
        con.commit()
    finally:
        con.close()

    # Write CSV artifacts and a concise report.
    out_dir = data_dir.parent / "reports" / "predictions"
    out_dir.mkdir(parents=True, exist_ok=True)
    team_playoffs.to_csv(out_dir / "team_playoff_odds.csv", index=False)
    impact.to_csv(out_dir / "team_player_impact.csv", index=False)
    report_path = data_dir.parent / "reports" / "team_analysis_report.md"
    report_lines = [
        "# Team Analysis — Playoff Odds, Load-Bearing Players, and Injuries",
        "",
        f"Generated {_utc_now()} from NHL standings, ESPN injuries, and cached MoneyPuck game logs through **{cutoff_date}**.",
        "",
        "## Method",
        "",
        "- **Team strength:** 65% standings points percentage + 35% 5-on-5 xG share from MoneyPuck game logs.",
        "- **Simulation:** 4,000 seeded Monte Carlo seasons of the remaining games; top 3 per division + 2 wild cards per conference qualify.",
        "- **Injuries:** ESPN injury feed; IR/Out = unavailable for the current projection, Day-To-Day = 50% available. Adjusted player ROS points are in `current_season_projections`.",
        "- **Load-bearing:** player on-ice vs. off-ice 5-on-5 xG swing, shrunk for sample size, converted to team strength with a conservative 0.18 win-probability sensitivity per xG/game. With/without scenario odds use common random numbers.",
        "",
        "## Playoff odds",
        "",
        "| Team | Conf | Pts | GP | xG% | Playoff odds | Healthy odds | Injury impact | Top scorer | Load-bearing player |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
    ]
    for row in team_playoffs.sort_values("playoff_odds", ascending=False).itertuples(index=False):
        report_lines.append(
            f"| {row.team} | {row.conference} | {int(row.points)} | {int(row.games_played)} | {row.team_xg_pct:.3f} | "
            f"{row.playoff_odds:.1%} | {row.playoff_odds_healthy:.1%} | {row.injury_odds_impact:+.1%} | "
            f"{row.top_scorer or '—'} | {row.load_bearing_player or '—'} |"
        )
    report_lines.extend(
        [
            "",
            "## Top load-bearing skaters",
            "",
            "| Player | Team | GP | TOI/GP | xG swing/game | Est. pts swing | Playoff odds delta | Label |",
            "| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for row in impact.sort_values("est_points_swing", ascending=False).head(20).itertuples(index=False):
        odds_delta = "—" if pd.isna(row.playoff_odds_delta) else f"{row.playoff_odds_delta:+.1%}"
        report_lines.append(
            f"| {row.player_name} | {row.team} | {int(row.games_played)} | {row.toi5v5_per_game:.1f} | "
            f"{row.xg_swing_per_game:+.2f} | {row.est_points_swing:+.1f} | {odds_delta} | {row.load_bearing_label} |"
        )
    report_lines.extend(
        [
            "",
            "## Current injuries / IR",
            "",
            f"{len(injury_table)} listed injuries, {int(injury_table['is_ir'].sum()) if len(injury_table) else 0} on IR.",
            "",
        ]
    )
    report_path.write_text("\n".join(report_lines) + "\n")

    # Update metadata with artifacts.
    con = sqlite3.connect(db_path)
    try:
        con.execute(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)",
            ("team_analysis_report", str(report_path)),
        )
        con.commit()
    finally:
        con.close()

    return summary
