"""Turn cached MoneyPuck CSV/ZIP files into typed, consistently named tables."""

from __future__ import annotations

import json
import logging
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from .sources import DATA_KINDS

LOGGER = logging.getLogger(__name__)

TEAM_ALIASES = {
    "L.A": "LAK",
    "N.J": "NJD",
    "T.B": "TBL",
    "S.J": "SJS",
}
ALL_SITUATIONS = {"all", "5on5", "5on4", "4on5", "other"}
SITUATIONS_BY_KIND = {
    "skaters": ALL_SITUATIONS,
    "goalies": ALL_SITUATIONS,
    "teams": ALL_SITUATIONS,
    "lines": {"5on5"},
}

KIND_DISPLAY = {
    "skaters": "skater",
    "goalies": "goalie",
    "lines": "line",
    "teams": "team",
}

# Columns the views and documentation rely on. If MoneyPuck renames one of
# these, fail loudly instead of silently producing nulls in the database.
REQUIRED_CLEANED = {
    "skaters": (
        "season",
        "player_id",
        "player_name",
        "team",
        "position",
        "situation",
        "games_played",
        "ice_time",
        "game_score",
        "i_f_goals",
        "i_f_primary_assists",
        "i_f_secondary_assists",
        "i_f_points",
        "i_f_shots_on_goal",
        "i_f_x_goals",
        "on_ice_f_goals",
        "on_ice_a_goals",
        "on_ice_f_x_goals",
        "on_ice_a_x_goals",
        "on_ice_f_shots_on_goal",
        "on_ice_x_goals_percentage",
        "on_ice_corsi_percentage",
        "on_ice_fenwick_percentage",
    ),
    "goalies": (
        "season",
        "player_id",
        "player_name",
        "team",
        "position",
        "situation",
        "games_played",
        "ice_time",
        "goals",
        "on_goal",
        "x_goals",
        "unblocked_shot_attempts",
    ),
    "teams": (
        "season",
        "team",
        "situation",
        "games_played",
        "x_goals_percentage",
        "corsi_percentage",
        "fenwick_percentage",
        "x_goals_for",
        "x_goals_against",
        "goals_for",
        "goals_against",
        "shots_on_goal_for",
        "shots_on_goal_against",
        "shot_attempts_for",
        "shot_attempts_against",
        "unblocked_shot_attempts_for",
        "unblocked_shot_attempts_against",
        "face_offs_won_for",
        "face_offs_won_against",
        "penalties_for",
        "penalty_minutes_for",
        "penalties_against",
        "penalty_minutes_against",
        "hits_for",
        "takeaways_for",
        "giveaways_for",
    ),
    "lines": (
        "season",
        "line_id",
        "line_name",
        "team",
        "position",
        "situation",
        "games_played",
        "ice_time",
        "x_goals_percentage",
        "corsi_percentage",
        "fenwick_percentage",
        "x_goals_for",
        "x_goals_against",
        "goals_for",
        "goals_against",
    ),
}

KEY_COLUMNS = {
    "skaters": ("season", "player_id", "situation"),
    "goalies": ("season", "player_id", "situation"),
    "teams": ("season", "team", "situation"),
    "lines": ("season", "team", "line_id", "position"),
}

ENTITY_KEYS = {
    "skaters": ("season", "player_id"),
    "goalies": ("season", "player_id"),
    "teams": ("season", "team"),
}
FRONT_COLUMNS = {
    "skaters": ["season", "season_label", "player_id", "player_name", "team", "position", "situation"],
    "goalies": ["season", "season_label", "player_id", "player_name", "team", "position", "situation"],
    "teams": ["season", "season_label", "team", "situation"],
    "lines": ["season", "season_label", "line_id", "line_name", "team", "position", "situation"],
}
DROP_RAW_COLUMNS = {
    "skaters": set(),
    "goalies": set(),
    "teams": {"name", "team.1", "position"},
    "lines": set(),
}
RENAME_RAW_COLUMNS = {
    "skaters": {"name": "player_name"},
    "goalies": {"name": "player_name"},
    "lines": {"name": "line_name"},
    "teams": {},
}
COLUMN_ALIASES = {
    "icetime": "ice_time",
    "ongoal": "on_goal",
}


class DataQualityError(RuntimeError):
    """Source data failed a structural or content check."""


@dataclass
class CleanData:
    tables: dict[str, pd.DataFrame]
    manifest: dict
    seasons: list[int]
    coercion_issues: dict[str, int] = field(default_factory=dict)
    schema_warnings: list[str] = field(default_factory=list)
    extras: dict = field(default_factory=dict)


def season_label(season: int) -> str:
    """Starting year -> NHL season label, e.g. 2008 -> 2008-09."""
    return f"{season}-{str(season + 1)[-2:].zfill(2)}"


def normalize_team_code(code: str) -> str:
    """Normalize MoneyPuck's older punctuated abbreviations (N.J -> NJD)."""
    if pd.isna(code):
        return code
    cleaned = str(code).strip()
    return TEAM_ALIASES.get(cleaned, cleaned)


def to_snake_case(name: str) -> str:
    """Convert MoneyPuck's mixed column names to consistent snake_case."""
    value = str(name).strip()
    value = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", value)
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    value = re.sub(r"[^0-9A-Za-z]+", "_", value).strip("_").lower()
    value = value.replace("penality", "penalty").replace("penalities", "penalties")
    value = (
        value.replace("fromx_", "from_x_")
        .replace("reboundx_", "rebound_x_")
        .replace("adjustedx_", "adjusted_x_")
    )
    return COLUMN_ALIASES.get(value, value)


def _coalesce_duplicate_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """Merge duplicate columns that arise after aliases (e.g. typo variants)."""
    if not frame.columns.duplicated().any():
        return frame
    merged: dict[str, pd.Series] = {}
    for position, column in enumerate(frame.columns):
        series = frame.iloc[:, position].reset_index(drop=True)
        if column in merged:
            merged[column] = merged[column].combine_first(series)
        else:
            merged[column] = series
    return pd.DataFrame(merged, index=frame.index)


def _normalize_season_frame(frame: pd.DataFrame, kind: str) -> pd.DataFrame:
    drop = DROP_RAW_COLUMNS[kind]
    keep = [c for c in frame.columns if c not in drop]
    renamed_raw = RENAME_RAW_COLUMNS[kind]
    new_columns = [
        renamed_raw.get(column, to_snake_case(column)) for column in keep
    ]
    if len(set(new_columns)) != len(new_columns):
        duplicates = sorted({c for c in new_columns if new_columns.count(c) > 1})
        # Only the historical team bundle has a known collision: it contains
        # both the misspelled and corrected penalty columns.
        if not (kind == "teams" and set(duplicates) <= {"penalties_for", "penalties_against"}):
            raise DataQualityError(
                f"{kind}: column normalization produced unexpected collisions {duplicates}"
            )
    result = frame[keep].copy()
    result.columns = new_columns
    return _coalesce_duplicate_columns(result)


def _clean_required_text(series: pd.Series, label: str) -> pd.Series:
    if series.isna().any():
        raise DataQualityError(f"{label}: contains {int(series.isna().sum())} null values")
    return series.astype(str).str.strip()


def clean_season_frame(
    frame: pd.DataFrame,
    kind: str,
    expected_seasons: tuple[int, ...] | list[int] | None = None,
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Clean one skater/goalie/team/line season frame.

    Returns the cleaned frame and a mapping of columns where non-null raw values
    could not be converted to numbers.
    """
    if kind not in DATA_KINDS:
        raise ValueError(f"unknown data kind: {kind}")

    out = _normalize_season_frame(frame, kind)
    required = REQUIRED_CLEANED[kind]
    missing = [c for c in required if c not in out.columns]
    if missing:
        raise DataQualityError(
            f"{kind}: cleaned data is missing required columns {missing}. "
            "MoneyPuck may have changed its schema; update clean.py before loading."
        )

    text_columns = {"team", "situation"}
    if kind in ("skaters", "goalies"):
        text_columns.update({"player_name", "position"})
    elif kind == "lines":
        text_columns.update({"line_name", "position", "line_id"})

    for column in sorted(text_columns):
        if column == "line_id":
            # lineId is a concatenation of 7-digit player IDs (up to 21 digits),
            # which is larger than SQLite's signed 64-bit INTEGER. Keep it TEXT.
            if out["line_id"].isna().any():
                raise DataQualityError("lines: line_id has missing values")
            out["line_id"] = out["line_id"].map(
                lambda value: str(value).strip()
                if isinstance(value, str)
                else str(int(value))
            )
        else:
            out[column] = _clean_required_text(out[column], f"{kind}.{column}")
    out["situation"] = out["situation"].str.lower()
    out["team"] = out["team"].map(normalize_team_code)
    if kind == "lines":
        out["position"] = out["position"].str.lower()

    allowed_situations = SITUATIONS_BY_KIND[kind]
    unexpected = sorted(set(out["situation"].unique()) - allowed_situations)
    if unexpected:
        raise DataQualityError(f"{kind}: unexpected situation values {unexpected}")

    numeric_columns = [c for c in out.columns if c not in text_columns]
    coercion_issues: dict[str, int] = {}
    for column in numeric_columns:
        raw = out[column]
        converted = pd.to_numeric(raw, errors="coerce")
        bad = raw.notna() & converted.isna()
        if bad.any():
            coercion_issues[column] = int(bad.sum())
        out[column] = converted

    if out["season"].isna().any():
        raise DataQualityError(f"{kind}: season contains null/non-numeric values")
    if not (out["season"] == out["season"].round()).all():
        raise DataQualityError(f"{kind}: season contains fractional years")
    out["season"] = out["season"].astype(int)

    if kind == "lines":
        valid_line_ids = out["line_id"].str.fullmatch(r"\d{14}|\d{21}")
        if not valid_line_ids.all():
            examples = out.loc[~valid_line_ids, "line_id"].head(5).tolist()
            raise DataQualityError(f"lines: invalid line_id values {examples}")

    integer_id_columns = ["player_id"] if kind in ("skaters", "goalies") else []
    for column in integer_id_columns:
        if out[column].isna().any():
            raise DataQualityError(f"{kind}: {column} has missing/non-numeric values")
        if not (out[column] == out[column].round()).all():
            raise DataQualityError(f"{kind}: {column} has fractional values")
        out[column] = out[column].astype("int64")

    if expected_seasons is not None:
        wanted = {int(s) for s in expected_seasons}
        got = set(out["season"].unique().tolist())
        if got != wanted:
            raise DataQualityError(
                f"{kind}: file covers seasons {sorted(got)}, expected {sorted(wanted)}"
            )

    for column in text_columns:
        if out[column].eq("").any():
            raise DataQualityError(f"{kind}: {column} has blank strings after trimming")

    entity_keys = ENTITY_KEYS.get(kind)
    if entity_keys:
        situation_counts = out.groupby(list(entity_keys))["situation"].nunique()
        if not (situation_counts == len(allowed_situations)).all():
            bad = situation_counts[situation_counts != len(allowed_situations)].head(5)
            raise DataQualityError(
                f"{kind}: expected {len(allowed_situations)} situations per "
                f"{'/'.join(entity_keys)}; bad examples: {bad.to_dict()}"
            )

    duplicates = out.duplicated(list(KEY_COLUMNS[kind]))
    if duplicates.any():
        examples = out.loc[duplicates, list(KEY_COLUMNS[kind])].head(5).to_dict("records")
        raise DataQualityError(f"{kind}: duplicate keys, examples: {examples}")

    out = out.copy()
    out["season_label"] = out["season"].map(season_label)
    front = FRONT_COLUMNS[kind]
    rest = [c for c in out.columns if c not in front]
    out = out[front + rest]

    sort_keys = {"skaters": ["season", "player_id"], "goalies": ["season", "player_id"],
                 "teams": ["season", "team"], "lines": ["season", "team", "line_id", "position"]}[kind]
    out = out.sort_values(sort_keys + ["situation"]).reset_index(drop=True)
    return out, coercion_issues


def _parse_height_inches(value) -> float:
    if pd.isna(value):
        return float("nan")
    match = re.search(r"(\d+)\s*'\s*(\d+)", str(value))
    if not match:
        return float("nan")
    return float(int(match.group(1)) * 12 + int(match.group(2)))


def clean_bios(frame: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, int]]:
    """Clean the all-players lookup (bio dimension)."""
    raw_rename = {
        "playerId": "player_id",
        "name": "player_name",
        "position": "position",
        "team": "team",
        "birthDate": "birth_date",
        "weight": "weight_lbs",
        "height": "height_text",
        "nationality": "nationality",
        "shootsCatches": "shoots_catches",
        "primaryNumber": "primary_number",
        "primaryPosition": "primary_position",
    }
    missing = [c for c in raw_rename if c not in frame.columns]
    if missing:
        raise DataQualityError(f"bios: missing expected columns {missing}")
    out = frame[list(raw_rename)].rename(columns=raw_rename).copy()

    for column in ("player_name", "position", "team"):
        out[column] = _clean_required_text(out[column], f"bios.{column}")
    out["team"] = out["team"].map(normalize_team_code)
    out["player_id"] = pd.to_numeric(out["player_id"], errors="coerce")
    if out["player_id"].isna().any():
        raise DataQualityError("bios: player_id has missing/non-numeric values")
    out["player_id"] = out["player_id"].astype("int64")
    if out["player_id"].duplicated().any():
        raise DataQualityError("bios: duplicate player_id values")

    issues: dict[str, int] = {}
    birth = pd.to_datetime(out["birth_date"], errors="coerce")
    bad_birth = out["birth_date"].notna() & birth.isna()
    if bad_birth.any():
        issues["birth_date"] = int(bad_birth.sum())
    out["birth_date"] = birth.dt.strftime("%Y-%m-%d").astype(object)
    out["birth_year"] = birth.dt.year.astype("Int64")

    out["height_inches"] = out["height_text"].map(_parse_height_inches).round().astype("Int64")
    bad_height = out["height_text"].notna() & out["height_inches"].isna()
    if bad_height.any():
        issues["height"] = int(bad_height.sum())

    for column in ("weight_lbs", "primary_number"):
        raw = out[column]
        converted = pd.to_numeric(raw, errors="coerce")
        bad = raw.notna() & converted.isna()
        if bad.any():
            issues[column] = int(bad.sum())
        out[column] = converted.round().astype("Int64")

    for column in (
        "nationality",
        "shoots_catches",
        "primary_position",
        "height_text",
    ):
        cleaned = out[column].astype("string").str.strip().replace({"": pd.NA})
        out[column] = cleaned.astype(object).where(cleaned.notna(), None)

    front = [
        "player_id",
        "player_name",
        "position",
        "primary_position",
        "team",
        "birth_date",
        "birth_year",
        "nationality",
        "height_text",
        "height_inches",
        "weight_lbs",
        "shoots_catches",
        "primary_number",
    ]
    out = out[front].sort_values("player_id").reset_index(drop=True)
    return out, issues


def decode_line_id(line_id: str | int) -> list[int]:
    """Decode MoneyPuck's lineId into NHL player IDs.

    A lineId is the concatenation of 7-digit player IDs: 21 digits for a
    forward line (3 players), 14 digits for a defence pairing (2 players).
    The encoded order is not the same as the order shown in ``lineName``.
    """
    value = str(line_id).strip()
    if len(value) not in (14, 21) or len(value) % 7 != 0:
        raise DataQualityError(
            f"line_id {line_id!r} is not 14 or 21 digits (2 or 3 player IDs)"
        )
    if not value.isdigit():
        raise DataQualityError(f"line_id {line_id!r} contains non-digit characters")
    ids = [int(value[i : i + 7]) for i in range(0, len(value), 7)]
    if any(player_id <= 0 for player_id in ids):
        raise DataQualityError(f"line_id {line_id!r} contains a non-positive player id")
    return ids


def build_line_members(lines: pd.DataFrame) -> pd.DataFrame:
    records = []
    for row in lines[["season", "team", "line_id", "position"]].itertuples(index=False):
        line_id = str(row.line_id)
        player_ids = decode_line_id(line_id)
        # Four historical forward-line rows encode only two IDs even though their
        # lineName lists three players. Keep the IDs that are actually encoded;
        # do not guess the missing player from the hyphen-delimited display name.
        for ordinal, player_id in enumerate(player_ids, start=1):
            records.append(
                {
                    "season": int(row.season),
                    "team": row.team,
                    "line_id": line_id,
                    "ordinal": ordinal,
                    "player_id": int(player_id),
                }
            )
    members = pd.DataFrame(
        records,
        columns=["season", "team", "line_id", "ordinal", "player_id"],
    )
    duplicates = members.duplicated(["season", "team", "line_id", "player_id"])
    if duplicates.any():
        raise DataQualityError("line_members: duplicate player within a line/season/team")
    return members.sort_values(["season", "team", "line_id", "ordinal"]).reset_index(drop=True)


def build_seasons(seasons: list[int], team_seasons: pd.DataFrame) -> pd.DataFrame:
    """Season dimension. The latest season is complete only if every team has 82 GP."""
    if not seasons:
        raise DataQualityError("No seasons found")
    latest = max(seasons)
    latest_team_games = team_seasons.loc[
        (team_seasons["season"] == latest) & (team_seasons["situation"] == "all"),
        "games_played",
    ]
    latest_complete = bool(
        len(latest_team_games) > 0 and latest_team_games.min() >= 82
    )
    rows = []
    for season in sorted(seasons):
        is_complete = season < latest or latest_complete
        rows.append(
            {
                "season": int(season),
                "season_label": season_label(season),
                "status": "complete" if is_complete else "in_progress",
                "is_complete": int(is_complete),
            }
        )
    return pd.DataFrame(rows)


def _read_bundle(path: Path, member: str | None) -> pd.DataFrame:
    with zipfile.ZipFile(path) as archive:
        if member is None:
            csv_names = [n for n in archive.namelist() if n.lower().endswith(".csv")]
            if len(csv_names) != 1:
                raise DataQualityError(f"{path}: expected exactly one CSV member")
            member = csv_names[0]
        with archive.open(member) as handle:
            return pd.read_csv(handle, low_memory=False)


def load_clean_data(raw_dir: Path, manifest: dict | None = None) -> CleanData:
    """Read all cached raw files specified by the manifest and clean them."""
    raw_dir = Path(raw_dir)
    if manifest is None:
        manifest_path = raw_dir / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(
                f"{manifest_path} not found; run `python -m nhl_tracker build` first"
            )
        manifest = json.loads(manifest_path.read_text())

    entries = manifest["files"]
    expected_seasons = [int(s) for s in manifest["seasons"]]
    tables: dict[str, pd.DataFrame] = {}
    schema_warnings: list[str] = []
    coercion_issues: dict[str, int] = {}

    for kind in DATA_KINDS:
        kind_entries = [e for e in entries if e.get("kind") == kind]
        if not kind_entries:
            raise DataQualityError(f"No raw files found for kind {kind!r}")

        bundle_entries = [e for e in kind_entries if e["role"] == "historical_bundle"]
        season_entries = [e for e in kind_entries if e["role"] == "season_file"]
        covered: set[int] = set()
        for entry in bundle_entries:
            if entry.get("coverage"):
                start, end = entry["coverage"]
                covered.update(range(int(start), int(end) + 1))

        frames: list[pd.DataFrame] = []
        column_orders: list[tuple[str, ...]] = []

        for entry in bundle_entries:
            path = raw_dir / entry["raw_path"]
            raw = _read_bundle(path, entry.get("zip_member"))
            frame, issues = clean_season_frame(raw, kind, entry.get("seasons"))
            frames.append(frame)
            column_orders.append(tuple(frame.columns))
            for column, count in issues.items():
                coercion_issues[f"{kind}.{column}"] = (
                    coercion_issues.get(f"{kind}.{column}", 0) + count
                )

        for entry in season_entries:
            season = int(entry["seasons"][0])
            if season in covered:
                continue
            path = raw_dir / entry["raw_path"]
            raw = pd.read_csv(path, low_memory=False)
            frame, issues = clean_season_frame(raw, kind, (season,))
            frames.append(frame)
            column_orders.append(tuple(frame.columns))
            for column, count in issues.items():
                coercion_issues[f"{kind}.{column}"] = (
                    coercion_issues.get(f"{kind}.{column}", 0) + count
                )

        if not frames:
            raise DataQualityError(f"No usable frames loaded for {kind}")
        if len(set(column_orders)) > 1:
            schema_warnings.append(
                f"{kind}: source files have differing column sets; using their union"
            )
        combined = pd.concat(frames, sort=False, ignore_index=True)
        if combined["season"].duplicated().any():
            seasons_present = sorted(combined["season"].unique().tolist())
            if seasons_present != expected_seasons:
                raise DataQualityError(
                    f"{kind}: seasons {seasons_present} do not match manifest "
                    f"{expected_seasons}"
                )
        tables[kind] = combined

    bios_entries = [e for e in entries if e.get("kind") == "bios"]
    if not bios_entries:
        raise DataQualityError("No player bios file in manifest")
    bios_raw = pd.read_csv(raw_dir / bios_entries[0]["raw_path"], low_memory=False)
    players, bio_issues = clean_bios(bios_raw)
    for column, count in bio_issues.items():
        coercion_issues[f"bios.{column}"] = coercion_issues.get(f"bios.{column}", 0) + count

    tables["players"] = players
    tables["line_members"] = build_line_members(tables["lines"])
    tables["seasons"] = build_seasons(expected_seasons, tables["teams"])

    LOGGER.info(
        "Cleaned rows: %s",
        ", ".join(f"{name}={len(frame):,}" for name, frame in tables.items()),
    )
    return CleanData(
        tables=tables,
        manifest=manifest,
        seasons=expected_seasons,
        coercion_issues=coercion_issues,
        schema_warnings=schema_warnings,
    )
