"""Cached MoneyPuck skater game logs for cutoff-based current-season modeling.

The season-level tables have no midseason splits. MoneyPuck's game-by-game
skater files let us recreate the information available on a cutoff date
(roughly Dec 21, mirroring the live 2026-27 snapshot) for 2021-22 through
2025-26, train on earlier seasons, and validate on a held-out season.
"""

from __future__ import annotations

import json
import logging
import re
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pandas as pd
from bs4 import BeautifulSoup

from .download import (
    PayloadError,
    PoliteDownloader,
    _atomic_write,
    _sha256,
    validate_payload,
)
from .sources import LANDING_URL, SourceDiscoveryError

LOGGER = logging.getLogger(__name__)

GAME_LOG_SCHEMA_VERSION = 1
DEFAULT_MODEL_SEASONS = (2021, 2022, 2023, 2024, 2025, 2026)
CUTOFF_MMDD = 1221
FULL_SEASON_GAMES = 82
GAME_LOG_RE = re.compile(
    r"/seasonPlayersSummary/skaters/(?P<season>\d{4})\.zip$"
)
GAME_LOG_USER_AGENT = (
    "nhl-stat-tracker/0.3 (personal, non-commercial research; "
    "polite cached downloader for linked MoneyPuck game-log files)"
)
# Only the columns needed for model features/targets; the raw zips have ~157.
GAME_LOG_USECOLS = [
    "playerId",
    "name",
    "gameId",
    "gameDate",
    "playerTeam",
    "opposingTeam",
    "home_or_away",
    "position",
    "situation",
    "icetime",
    "gameScore",
    "I_F_goals",
    "I_F_primaryAssists",
    "I_F_secondaryAssists",
    "I_F_points",
    "I_F_shotsOnGoal",
    "I_F_xGoals",
    "OnIce_F_goals",
    "OnIce_A_goals",
    "OnIce_F_xGoals",
    "OnIce_A_xGoals",
    "OffIce_F_xGoals",
    "OffIce_A_xGoals",
    "OnIce_F_shotsOnGoal",
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def discover_game_log_urls(
    html: str, seasons: list[int] | tuple[int, ...], page_url: str = LANDING_URL
) -> dict[int, str]:
    """Find the per-season game-by-game skater ZIP links on MoneyPuck's page."""
    soup = BeautifulSoup(html, "html.parser")
    urls: dict[int, str] = {}
    for anchor in soup.find_all("a", href=True):
        url = urljoin(page_url, anchor["href"])
        match = GAME_LOG_RE.search(urlparse(url).path)
        if match:
            urls.setdefault(int(match.group("season")), url)
    missing = [int(s) for s in seasons if int(s) not in urls]
    if missing:
        raise SourceDiscoveryError(
            f"MoneyPuck page has no game-log skater ZIP link for seasons {missing}"
        )
    return {int(s): urls[int(s)] for s in seasons}


def _read_manifest(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        manifest = json.loads(path.read_text())
        return manifest if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        return None


def _valid_zip(path: Path) -> str | None:
    try:
        return validate_payload(path.read_bytes(), "zip")
    except (OSError, PayloadError):
        return None


def _manifest_is_valid(manifest: dict, raw_dir: Path, seasons: list[int]) -> bool:
    try:
        if manifest.get("schema_version") != GAME_LOG_SCHEMA_VERSION:
            return False
        entries = {int(e["season"]): e for e in manifest.get("files", [])}
        if any(int(s) not in entries for s in seasons):
            return False
        for season in seasons:
            entry = entries[int(season)]
            path = raw_dir / entry["raw_path"]
            if not path.is_file():
                LOGGER.info("Cached game log missing: %s", path)
                return False
            content = path.read_bytes()
            if len(content) != entry.get("bytes") or _sha256(content) != entry.get("sha256"):
                LOGGER.info("Cached game log changed on disk: %s", path)
                return False
            member = validate_payload(content, "zip")
            if member != entry.get("zip_member"):
                LOGGER.info("Cached game log zip member changed: %s", path)
                return False
        return True
    except (KeyError, OSError, PayloadError, TypeError, ValueError) as exc:
        LOGGER.info("Cached game-log manifest is not usable: %s", exc)
        return False


def latest_game_date(
    raw_dir: Path, manifest: dict, season: int
) -> tuple[int, int]:
    """Return (max YYYYMMDD game date, number of distinct games) in a cached zip."""
    season = int(season)
    entry = next(e for e in manifest["files"] if int(e["season"]) == season)
    zip_path = Path(raw_dir) / entry["raw_path"]
    with zipfile.ZipFile(zip_path) as archive:
        with archive.open(entry["zip_member"]) as handle:
            dates = pd.read_csv(handle, usecols=["gameDate", "gameId"])
    dates["gameDate"] = pd.to_numeric(dates["gameDate"], errors="coerce")
    dates = dates.dropna(subset=["gameDate"])
    if dates.empty:
        raise PayloadError(f"{zip_path.name}: no dated games found")
    return int(dates["gameDate"].max()), int(dates["gameId"].nunique())


def refresh_current_game_log(
    raw_dir: Path,
    season: int,
    *,
    url: str | None = None,
    delay: float = 1.0,
    timeout: float = 240.0,
    session=None,
) -> tuple[dict, bool]:
    """Re-download one season's game-log ZIP (used by the incremental updater).

    Returns ``(manifest, changed)``. Other cached seasons are left untouched.
    """
    raw_dir = Path(raw_dir)
    season = int(season)
    manifest_path = raw_dir / "manifest.json"
    manifest = _read_manifest(manifest_path)
    if manifest is None:
        manifest = {
            "schema_version": GAME_LOG_SCHEMA_VERSION,
            "source_name": "MoneyPuck.com",
            "source_url": LANDING_URL,
            "seasons": [season],
            "cutoff_mmdd": CUTOFF_MMDD,
            "files": [],
        }
    entries = {int(e["season"]): e for e in manifest.get("files", []) if "season" in e}
    previous = entries.get(season, {})
    target_url = url or previous.get("url")
    if not target_url:
        raise ValueError(f"No cached game-log URL for season {season}")
    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        session=session,
        user_agent=GAME_LOG_USER_AGENT,
    )
    LOGGER.info("Checking MoneyPuck skater game log for season %s", season)
    content, headers = downloader.get(target_url, expect="zip")
    member = validate_payload(content, "zip")
    new_sha = _sha256(content)
    changed = new_sha != previous.get("sha256")
    path = raw_dir / f"skaters_{season}.zip"
    if changed:
        _atomic_write(path, content)
    entries[season] = {
        "logical_name": f"skaters_{season}.zip",
        "season": season,
        "kind": "skater_game_logs",
        "url": target_url,
        "raw_path": f"skaters_{season}.zip",
        "zip_member": member,
        "bytes": len(content),
        "sha256": new_sha,
        "content_type": headers.get("content_type"),
        "last_modified": headers.get("last_modified"),
        "downloaded_at_utc": _utc_now() if changed else previous.get("downloaded_at_utc", _utc_now()),
        "checked_at_utc": _utc_now(),
    }
    if changed or not manifest.get("files"):
        manifest = {
            **manifest,
            "schema_version": GAME_LOG_SCHEMA_VERSION,
            "source_name": "MoneyPuck.com",
            "source_url": LANDING_URL,
            "downloaded_at_utc": _utc_now(),
            "seasons": sorted({int(s) for s in manifest.get("seasons", [])} | {season}),
            "cutoff_mmdd": CUTOFF_MMDD,
            "files": [entries[s] for s in sorted(entries)],
        }
        _atomic_write(
            manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
        )
    else:
        manifest = {**manifest, "files": [entries[s] for s in sorted(entries)]}
    return manifest, bool(changed)


def download_game_logs(
    raw_dir: Path,
    html: str | None = None,
    *,
    seasons: list[int] | tuple[int, ...] = DEFAULT_MODEL_SEASONS,
    refresh: bool = False,
    delay: float = 2.0,
    timeout: float = 240.0,
    max_retries: int = 4,
    session=None,
    sleep=time.sleep,
) -> dict:
    """Cache the requested per-season skater game-log ZIPs.

    ``html`` should be the saved MoneyPuck data page (``data/raw/data.htm``).
    If it is missing, the page is fetched (and saved under the game-log cache).
    """
    raw_dir = Path(raw_dir)
    seasons = [int(s) for s in seasons]
    manifest_path = raw_dir / "manifest.json"
    old = _read_manifest(manifest_path)
    if not refresh and old and _manifest_is_valid(old, raw_dir, seasons):
        LOGGER.info("Using cached skater game logs in %s (no network requests)", raw_dir)
        return old

    downloader = PoliteDownloader(
        delay=delay,
        timeout=timeout,
        max_retries=max_retries,
        session=session,
        user_agent=GAME_LOG_USER_AGENT,
        sleep=sleep,
    )
    if html is None:
        page_path = raw_dir / "data.htm"
        if page_path.is_file():
            html = page_path.read_text(errors="replace")
        else:
            LOGGER.info("Fetching MoneyPuck page to discover game-log links")
            content, _ = downloader.get(LANDING_URL, expect="html")
            _atomic_write(page_path, content)
            html = content.decode("utf-8", errors="replace")
    urls = discover_game_log_urls(html, seasons)

    old_entries = {
        int(e["season"]): e for e in (old or {}).get("files", []) if "season" in e
    }
    entries_by_season: dict[int, dict] = {}
    for season in seasons:
        path = raw_dir / f"skaters_{season}.zip"
        rel_path = f"skaters_{season}.zip"
        previous = old_entries.get(season)
        cached_member = None
        if not refresh and previous and _valid_zip(path):
            cached_member = _valid_zip(path)
        if cached_member is not None:
            LOGGER.info("Using cached game log %s", rel_path)
            entries_by_season[season] = {
                **previous,
                "url": urls[season],
                "raw_path": rel_path,
                "zip_member": cached_member,
            }
            continue
        LOGGER.info("Downloading MoneyPuck skater game log %s", season)
        content, headers = downloader.get(urls[season], expect="zip")
        member = validate_payload(content, "zip")
        _atomic_write(path, content)
        entries_by_season[season] = {
            "logical_name": rel_path,
            "season": season,
            "kind": "skater_game_logs",
            "url": urls[season],
            "raw_path": rel_path,
            "zip_member": member,
            "bytes": len(content),
            "sha256": _sha256(content),
            "content_type": headers.get("content_type"),
            "last_modified": headers.get("last_modified"),
            "downloaded_at_utc": _utc_now(),
        }

    manifest = {
        "schema_version": GAME_LOG_SCHEMA_VERSION,
        "source_name": "MoneyPuck.com",
        "source_url": LANDING_URL,
        "downloaded_at_utc": _utc_now(),
        "seasons": seasons,
        "cutoff_mmdd": CUTOFF_MMDD,
        "files": [entries_by_season[s] for s in seasons],
    }
    _atomic_write(
        manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    )
    LOGGER.info(
        "Saved game-log manifest to %s (%d seasons)", manifest_path, len(seasons)
    )
    return manifest


def read_game_log_season(
    zip_path: Path, zip_member: str, *, cutoff_date: int
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Read one season's game log through ``cutoff_date`` (YYYYMMDD).

    Returns (all_situation_rows_with_nonzero_icetime, power_play_rows).
    Also validates that the expected columns exist.
    """
    with zipfile.ZipFile(zip_path) as archive:
        with archive.open(zip_member) as handle:
            frame = pd.read_csv(
                handle,
                usecols=GAME_LOG_USECOLS,
                low_memory=False,
            )
    missing = [c for c in GAME_LOG_USECOLS if c not in frame.columns]
    if missing:
        raise PayloadError(f"{zip_path.name}: game log is missing columns {missing}")
    frame["gameDate"] = pd.to_numeric(frame["gameDate"], errors="coerce")
    frame = frame.loc[frame["gameDate"] <= int(cutoff_date)].copy()
    if frame.empty:
        raise PayloadError(f"{zip_path.name}: no games on/before cutoff {cutoff_date}")
    situation = frame["situation"].astype(str).str.lower()
    all_rows = frame.loc[
        (situation == "all") & (pd.to_numeric(frame["icetime"], errors="coerce") > 0)
    ].copy()
    pp_rows = frame.loc[
        (situation == "5on4") & (pd.to_numeric(frame["icetime"], errors="coerce") > 0)
    ].copy()
    return all_rows, pp_rows


def build_cutoff_snapshot(
    raw_dir: Path,
    manifest: dict,
    season: int,
    *,
    cutoff_mmdd: int = CUTOFF_MMDD,
    cutoff_date: int | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Aggregate one season's game log into a cutoff-date player snapshot.

    Returns ``(player_snapshot, team_games)``. Snapshot rows are one per skater
    with at least one game on/before the cutoff. ``team_games`` is one row per
    team with its games played on/before the cutoff. Pass ``cutoff_date``
    (YYYYMMDD) to use an explicit rolling cutoff; otherwise ``cutoff_mmdd`` is
    applied to the season.
    """
    season = int(season)
    entry = next(
        e for e in manifest["files"] if int(e["season"]) == season
    )
    if cutoff_date is None:
        cutoff_date = int(f"{season}{int(cutoff_mmdd):04d}")
    zip_path = Path(raw_dir) / entry["raw_path"]
    all_rows, pp_rows = read_game_log_season(
        zip_path, entry["zip_member"], cutoff_date=cutoff_date
    )

    team_games = (
        all_rows.groupby("playerTeam")["gameId"]
        .nunique()
        .rename("team_games_played")
        .reset_index()
        .rename(columns={"playerTeam": "team"})
    )
    team_pp_seconds = (
        pp_rows.groupby("playerTeam")["icetime"].sum() / 5.0
    ).rename("team_pp_seconds")
    # Latest team for each player (most recent game on/before the cutoff).
    latest = (
        all_rows.sort_values(["playerId", "gameDate", "gameId"])
        .groupby("playerId")
        .tail(1)[["playerId", "playerTeam", "gameDate"]]
        .rename(columns={"playerTeam": "team", "gameDate": "last_game_date"})
    )

    all_rows["icetime"] = pd.to_numeric(all_rows["icetime"], errors="coerce")
    pp_rows["icetime"] = pd.to_numeric(pp_rows["icetime"], errors="coerce")
    player = (
        all_rows.groupby("playerId", as_index=False)
        .agg(
            player_name=("name", "first"),
            position=("position", "first"),
            games_played_to_date=("gameId", "nunique"),
            points_to_date=("I_F_points", "sum"),
            goals_to_date=("I_F_goals", "sum"),
            primary_assists_to_date=("I_F_primaryAssists", "sum"),
            secondary_assists_to_date=("I_F_secondaryAssists", "sum"),
            shots_on_goal_to_date=("I_F_shotsOnGoal", "sum"),
            x_goals_to_date=("I_F_xGoals", "sum"),
            ice_time_to_date=("icetime", "sum"),
            game_score_to_date=("gameScore", "sum"),
            on_ice_goals_for_to_date=("OnIce_F_goals", "sum"),
            on_ice_goals_against_to_date=("OnIce_A_goals", "sum"),
            on_ice_x_goals_for_to_date=("OnIce_F_xGoals", "sum"),
            on_ice_x_goals_against_to_date=("OnIce_A_xGoals", "sum"),
            on_ice_shots_on_goal_for_to_date=("OnIce_F_shotsOnGoal", "sum"),
        )
    )
    pp = (
        pp_rows.groupby("playerId", as_index=False)
        .agg(
            pp_ice_time_to_date=("icetime", "sum"),
            pp_points_to_date=("I_F_points", "sum"),
            pp_goals_to_date=("I_F_goals", "sum"),
            pp_primary_assists_to_date=("I_F_primaryAssists", "sum"),
            pp_secondary_assists_to_date=("I_F_secondaryAssists", "sum"),
        )
    )
    snapshot = player.merge(pp, on="playerId", how="left", validate="one_to_one")
    for column in (
        "pp_ice_time_to_date",
        "pp_points_to_date",
        "pp_goals_to_date",
        "pp_primary_assists_to_date",
        "pp_secondary_assists_to_date",
    ):
        snapshot[column] = snapshot[column].fillna(0.0)
    snapshot = snapshot.merge(latest, on="playerId", how="left", validate="one_to_one")
    snapshot = snapshot.merge(
        team_games, on="team", how="left", validate="many_to_one"
    )
    snapshot["team_pp_seconds_to_date"] = snapshot["team"].map(team_pp_seconds)
    snapshot["season"] = season
    snapshot["cutoff_date"] = cutoff_date
    snapshot["cutoff_date_iso"] = pd.to_datetime(
        str(cutoff_date), format="%Y%m%d"
    ).strftime("%Y-%m-%d")
    snapshot = snapshot.sort_values("playerId").reset_index(drop=True)
    return snapshot, team_games
