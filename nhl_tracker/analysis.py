"""Player-season analysis table: role, finishing, linemate context, draft, rookies."""

from __future__ import annotations

import numpy as np
import pandas as pd

from .clean import CleanData
from .nhl_draft import position_group

ANALYSIS_COLUMNS = [
    # identity / season
    "season",
    "season_label",
    "season_status",
    "is_season_complete",
    "player_id",
    "player_name",
    "team",
    "position",
    "age_at_season_start",
    "birth_year",
    # draft
    "is_drafted",
    "draft_year",
    "draft_round",
    "draft_overall_pick",
    "draft_team_abbrev",
    "draft_team_name",
    "draft_position_code",
    "draft_country_code",
    "draft_amateur_league",
    "draft_amateur_club",
    "draft_tier",
    "draft_label",
    "age_at_draft_year",
    "years_since_draft",
    # counting / individual
    "games_played",
    "goals",
    "assists",
    "primary_assists",
    "secondary_assists",
    "points",
    "shots_on_goal",
    "shooting_pct",
    "x_goals",
    "goals_above_expected",
    "game_score",
    "game_score_per_game",
    "ice_time_seconds",
    "ice_time_per_game",
    # rates
    "points_per_game",
    "goals_per_game",
    "assists_per_game",
    "points_per_60",
    "goals_per_60",
    "assists_per_60",
    "primary_points_per_60",
    "shots_per_60",
    "x_goals_per_60",
    "goals_above_expected_per_60",
    # power play / role
    "power_play_ice_time_seconds",
    "power_play_ice_time_per_game",
    "power_play_time_share",
    "power_play_points",
    "power_play_goals",
    "power_play_assists",
    "power_play_points_per_game",
    "power_play_points_per_60",
    "power_play_points_share",
    "non_power_play_points",
    "non_power_play_points_per_game",
    # on-ice context
    "on_ice_goals_for",
    "on_ice_goals_against",
    "on_ice_x_goals_for",
    "on_ice_x_goals_against",
    "on_ice_x_goals_pct",
    "on_ice_corsi_pct",
    "on_ice_fenwick_pct",
    "on_ice_shooting_pct",
    "on_ice_goals_for_per_60",
    "on_ice_goals_against_per_60",
    "on_ice_x_goals_for_per_60",
    "on_ice_x_goals_against_per_60",
    # teammate quality (5-on-5 lines / pairings)
    "teammate_unit",
    "teammate_ppg_weighted",
    "teammate_points_per_60_weighted",
    "teammate_pp_ppg_weighted",
    "top_teammate_name",
    "top_teammate_shared_minutes",
    "top_teammate_points_per_game",
    "tracked_teammate_5v5_minutes",
    "teammate_coverage_pct",
    # prior season / deltas
    "prev_season_label",
    "prev_games_played",
    "prev_points",
    "prev_points_per_game",
    "prev_points_per_60",
    "prev_power_play_ice_time_per_game",
    "prev_power_play_points_per_game",
    "prev_ice_time_per_game",
    "prev_shooting_pct",
    "prev_on_ice_x_goals_pct",
    "prev_teammate_ppg_weighted",
    "prev_teammate_coverage_pct",
    "points_change",
    "points_per_game_change",
    "points_per_60_change",
    "power_play_ice_time_per_game_change",
    "power_play_points_per_game_change",
    "ice_time_per_game_change",
    "shooting_pct_change",
    "on_ice_x_goals_pct_change",
    "teammate_ppg_change",
    "teammate_coverage_pct_change",
    # experience / rookie
    "career_season_index",
    "prior_games_played",
    "is_first_season_in_data",
    "is_rookie_season",
    "rookie_season",
    "rookie_season_label",
    "seasons_since_rookie",
]

UNIT_FOR_POSITION_GROUP = {"F": "forward_line", "D": "defense_pairing"}
UNIT_FOR_LINE_TYPE = {"line": "forward_line", "pairing": "defense_pairing"}
ROOKIE_GP_THRESHOLD = 25
ROOKIE_MAX_AGE = 26
COUNT_COLUMNS = [
    "games_played",
    "goals",
    "assists",
    "primary_assists",
    "secondary_assists",
    "points",
    "shots_on_goal",
    "power_play_points",
    "power_play_goals",
    "power_play_assists",
    "non_power_play_points",
    "on_ice_goals_for",
    "on_ice_goals_against",
]


def _num(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").astype(float)


def _div(numerator: pd.Series, denominator: pd.Series) -> pd.Series:
    den = _num(denominator)
    return _num(numerator) / den.where(den != 0)


def _r(series: pd.Series, digits: int) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").round(digits)


def _age_on_oct_1(season: pd.Series, birth_date: pd.Series) -> pd.Series:
    start = pd.to_datetime(season.astype(str) + "-10-01", errors="coerce")
    birth = pd.to_datetime(birth_date, errors="coerce")
    had_birthday = (start.dt.month * 100 + start.dt.day) >= (
        birth.dt.month * 100 + birth.dt.day
    )
    age = start.dt.year - birth.dt.year - (~had_birthday).astype("Int64")
    return pd.to_numeric(age, errors="coerce").astype("Int64")


def _draft_tier(row) -> str:
    if pd.isna(row["draft_overall_pick"]):
        return "Undrafted"
    overall = int(row["draft_overall_pick"])
    draft_round = int(row["draft_round"])
    if overall <= 3:
        return "Top 3"
    if overall <= 10:
        return "Top 10"
    if draft_round == 1:
        return "Rest of 1st"
    if draft_round <= 3:
        return "2nd-3rd"
    if draft_round <= 7:
        return "4th-7th"
    return "8th+"


def _weighted_group_mean(
    frame: pd.DataFrame, group_keys: list[str], value_cols: list[str], weight_col: str
) -> pd.DataFrame:
    """Ice-time weighted mean of value columns per group, ignoring missing values."""
    work = frame[group_keys + [weight_col] + value_cols].copy()
    work[weight_col] = _num(work[weight_col]).fillna(0.0)
    pieces = []
    for value_col in value_cols:
        value = _num(work[value_col])
        valid = value.notna() & (work[weight_col] > 0)
        weight = work[weight_col].where(valid, 0.0)
        pieces.append((weight * value.fillna(0.0)).rename(f"__wv_{value_col}"))
        pieces.append(weight.rename(f"__w_{value_col}"))
    work = pd.concat([work[group_keys], *pieces], axis=1)
    agg = work.groupby(group_keys, as_index=False).sum(numeric_only=True)
    for value_col in value_cols:
        agg[value_col] = agg[f"__wv_{value_col}"] / agg[f"__w_{value_col}"].replace(0, np.nan)
    return agg[group_keys + value_cols]


def _add_teammate_metrics(
    df: pd.DataFrame,
    lines: pd.DataFrame,
    line_members: pd.DataFrame,
) -> pd.DataFrame:
    """Attach 5-on-5 teammate-quality measures from tracked forward lines/pairings.

    Forwards use three-man forward lines; defencemen use defence pairings.
    For each union row, the other member(s)' season scoring rates are averaged
    and then weighted by the line/pairing's 5-on-5 ice time.
    """
    unit_stats = lines[["season", "team", "line_id", "position", "ice_time"]].rename(
        columns={"position": "line_type", "ice_time": "unit_ice_time"}
    )
    unit_stats["teammate_unit"] = unit_stats["line_type"].map(UNIT_FOR_LINE_TYPE)

    members = line_members[["season", "team", "line_id", "player_id"]].merge(
        unit_stats,
        on=["season", "team", "line_id"],
        how="inner",
        validate="many_to_one",
    )
    # Attach each member's season scoring context.
    stats = df[
        [
            "season",
            "player_id",
            "position",
            "points_per_game",
            "points_per_60",
            "power_play_points_per_game",
        ]
    ].copy()
    stats["pos_group"] = stats["position"].map(position_group)
    stats = stats.rename(
        columns={
            "player_id": "teammate_id",
            "position": "teammate_position",
            "points_per_game": "teammate_ppg",
            "points_per_60": "teammate_p60",
            "power_play_points_per_game": "teammate_pp_ppg",
        }
    )
    members = members.merge(
        stats,
        left_on=["season", "player_id"],
        right_on=["season", "teammate_id"],
        how="left",
        validate="many_to_one",
    )
    # Keep only units that match the focal member's position group.
    members["expected_unit"] = members["pos_group"].map(UNIT_FOR_POSITION_GROUP)
    members = members.loc[
        members["pos_group"].notna()
        & (members["teammate_unit"] == members["expected_unit"])
    ].copy()

    # Ordered focal -> teammate pairs within each tracked unit.
    pair_cols = [
        "season",
        "team",
        "line_id",
        "line_type",
        "teammate_unit",
        "unit_ice_time",
        "player_id",
        "teammate_id",
        "teammate_ppg",
        "teammate_p60",
        "teammate_pp_ppg",
    ]
    pairs = members[pair_cols].merge(
        members[pair_cols],
        on=["season", "team", "line_id", "line_type", "teammate_unit", "unit_ice_time"],
        suffixes=("", "_other"),
        how="inner",
        validate="many_to_many",
    )
    pairs = pairs.loc[pairs["player_id"] != pairs["teammate_id_other"]].copy()
    pair_cols_renamed = {
        "teammate_id_other": "other_player_id",
        "teammate_ppg_other": "other_ppg",
        "teammate_p60_other": "other_p60",
        "teammate_pp_ppg_other": "other_pp_ppg",
    }
    pairs = pairs.rename(columns=pair_cols_renamed)

    # Per focal player per line/pairing: average the other member(s).
    line_quality = (
        pairs.groupby(
            ["season", "team", "line_id", "line_type", "teammate_unit", "player_id"],
            as_index=False,
        )
        .agg(
            unit_ice_time=("unit_ice_time", "first"),
            line_other_ppg=("other_ppg", "mean"),
            line_other_p60=("other_p60", "mean"),
            line_other_pp_ppg=("other_pp_ppg", "mean"),
        )
    )
    quality = _weighted_group_mean(
        line_quality,
        ["season", "player_id"],
        ["line_other_ppg", "line_other_p60", "line_other_pp_ppg"],
        "unit_ice_time",
    ).rename(
        columns={
            "line_other_ppg": "teammate_ppg_weighted",
            "line_other_p60": "teammate_points_per_60_weighted",
            "line_other_pp_ppg": "teammate_pp_ppg_weighted",
        }
    )

    tracked = (
        line_quality.groupby(["season", "player_id"], as_index=False)["unit_ice_time"]
        .sum()
        .rename(columns={"unit_ice_time": "tracked_teammate_ice_time_seconds"})
    )
    tracked["tracked_teammate_5v5_minutes"] = tracked[
        "tracked_teammate_ice_time_seconds"
    ] / 60.0

    # Top teammate by total shared 5-on-5 ice time.
    teammate_totals = (
        pairs.groupby(
            ["season", "player_id", "other_player_id", "other_pp_ppg"],
            as_index=False,
        )
        .agg(
            shared_seconds=("unit_ice_time", "sum"),
            shared_ppg=("other_ppg", "first"),
        )
    )
    top = (
        teammate_totals.sort_values(
            ["season", "player_id", "shared_seconds", "other_player_id"],
            ascending=[True, True, False, True],
        )
        .drop_duplicates(["season", "player_id"], keep="first")
        .rename(
            columns={
                "other_player_id": "top_teammate_id",
                "shared_seconds": "top_teammate_shared_seconds",
                "shared_ppg": "top_teammate_points_per_game",
            }
        )
    )
    top["top_teammate_shared_minutes"] = top["top_teammate_shared_seconds"] / 60.0
    names = df[["season", "player_id", "player_name"]].rename(
        columns={"player_id": "top_teammate_id", "player_name": "top_teammate_name"}
    )
    top = top.merge(names, on=["season", "top_teammate_id"], how="left", validate="many_to_one")

    extra = quality.merge(tracked, on=["season", "player_id"], how="left", validate="one_to_one")
    extra = extra.merge(
        top[
            [
                "season",
                "player_id",
                "top_teammate_name",
                "top_teammate_shared_minutes",
                "top_teammate_points_per_game",
            ]
        ],
        on=["season", "player_id"],
        how="left",
        validate="one_to_one",
    )
    result = df.merge(extra, on=["season", "player_id"], how="left", validate="one_to_one")
    result["teammate_unit"] = result["position"].map(
        lambda pos: UNIT_FOR_POSITION_GROUP.get(position_group(pos))
    )
    result["teammate_coverage_pct"] = _div(
        result["tracked_teammate_ice_time_seconds"], result["five_on_five_ice_time"]
    )
    return result


def build_player_season_analysis(
    clean_data: CleanData,
    draft_picks: pd.DataFrame,
) -> pd.DataFrame:
    """Build one row per skater-season with teammate, draft, and rookie context."""
    tables = clean_data.tables
    skaters = tables["skaters"]

    all_rows = skaters.loc[skaters["situation"] == "all"].copy()
    pp_rows = skaters.loc[
        skaters["situation"] == "5on4",
        [
            "season",
            "player_id",
            "ice_time",
            "i_f_goals",
            "i_f_primary_assists",
            "i_f_secondary_assists",
            "i_f_points",
        ],
    ].rename(
        columns={
            "ice_time": "power_play_ice_time_seconds",
            "i_f_goals": "power_play_goals",
            "i_f_primary_assists": "power_play_primary_assists",
            "i_f_secondary_assists": "power_play_secondary_assists",
            "i_f_points": "power_play_points",
        }
    )
    ev_rows = skaters.loc[
        skaters["situation"] == "5on5", ["season", "player_id", "ice_time"]
    ].rename(columns={"ice_time": "five_on_five_ice_time"})
    team_pp = tables["teams"].loc[
        tables["teams"]["situation"] == "5on4", ["season", "team", "ice_time"]
    ].rename(columns={"ice_time": "team_power_play_ice_time"})

    df = all_rows[
        [
            "season",
            "player_id",
            "player_name",
            "team",
            "position",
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
        ]
    ].rename(
        columns={
            "ice_time": "ice_time_seconds",
            "i_f_goals": "goals",
            "i_f_primary_assists": "primary_assists",
            "i_f_secondary_assists": "secondary_assists",
            "i_f_points": "points",
            "i_f_shots_on_goal": "shots_on_goal",
            "i_f_x_goals": "x_goals",
            "on_ice_f_goals": "on_ice_goals_for",
            "on_ice_a_goals": "on_ice_goals_against",
            "on_ice_f_x_goals": "on_ice_x_goals_for",
            "on_ice_a_x_goals": "on_ice_x_goals_against",
            "on_ice_f_shots_on_goal": "on_ice_shots_on_goal_for",
            "on_ice_x_goals_percentage": "on_ice_x_goals_pct",
            "on_ice_corsi_percentage": "on_ice_corsi_pct",
            "on_ice_fenwick_percentage": "on_ice_fenwick_pct",
        }
    )
    df = df.merge(pp_rows, on=["season", "player_id"], how="left", validate="one_to_one")
    df = df.merge(ev_rows, on=["season", "player_id"], how="left", validate="one_to_one")
    df = df.merge(team_pp, on=["season", "team"], how="left", validate="many_to_one")
    for column in (
        "power_play_ice_time_seconds",
        "power_play_goals",
        "power_play_primary_assists",
        "power_play_secondary_assists",
        "power_play_points",
    ):
        df[column] = _num(df[column]).fillna(0.0)
    df["five_on_five_ice_time"] = _num(df["five_on_five_ice_time"])

    season_dim = tables["seasons"][
        ["season", "season_label", "status", "is_complete"]
    ].rename(columns={"status": "season_status", "is_complete": "is_season_complete"})
    df = df.merge(season_dim, on="season", how="left", validate="many_to_one")

    # Bios / age.
    bios = tables["players"][["player_id", "birth_date", "birth_year"]].copy()
    df = df.merge(bios, on="player_id", how="left", validate="many_to_one")
    df["age_at_season_start"] = _age_on_oct_1(df["season"], df["birth_date"])
    df["birth_year"] = pd.to_numeric(df["birth_year"], errors="coerce").astype("Int64")
    df["age_at_season_start"] = pd.to_numeric(df["age_at_season_start"], errors="coerce").astype("Int64")
    df = df.drop(columns=["birth_date"])

    # Draft mapping (one row per matched draft pick).
    draft = draft_picks.loc[draft_picks["player_id"].notna()].copy()
    draft["player_id"] = draft["player_id"].astype("int64")
    if draft["player_id"].duplicated().any():
        raise ValueError("A player is linked to multiple draft picks")
    draft = draft.rename(
        columns={
            "round": "draft_round",
            "overall_pick": "draft_overall_pick",
            "team_abbrev": "draft_team_abbrev",
            "team_name": "draft_team_name",
            "position_code": "draft_position_code",
            "country_code": "draft_country_code",
            "amateur_league": "draft_amateur_league",
            "amateur_club": "draft_amateur_club",
        }
    )
    draft_cols = [
        "player_id",
        "draft_year",
        "draft_round",
        "draft_overall_pick",
        "draft_team_abbrev",
        "draft_team_name",
        "draft_position_code",
        "draft_country_code",
        "draft_amateur_league",
        "draft_amateur_club",
    ]
    df = df.merge(draft[draft_cols], on="player_id", how="left", validate="many_to_one")
    for column in ("draft_year", "draft_round", "draft_overall_pick"):
        df[column] = pd.to_numeric(df[column], errors="coerce").astype("Int64")
    df["is_drafted"] = df["draft_year"].notna().astype(int)
    df["draft_tier"] = df.apply(_draft_tier, axis=1)
    df["draft_label"] = np.where(
        df["is_drafted"] == 1,
        "R"
        + df["draft_round"].astype("Int64").astype(str)
        + " #"
        + df["draft_overall_pick"].astype("Int64").astype(str),
        "Undrafted",
    )
    df["draft_label"] = np.where(
        df["is_drafted"] == 1,
        df["draft_year"].astype("Int64").astype(str) + " " + df["draft_label"],
        "Undrafted",
    )
    df["age_at_draft_year"] = (df["draft_year"] - df["birth_year"]).astype("Int64")
    df["years_since_draft"] = (df["season"] - df["draft_year"]).astype("Int64")

    # Individual / role / context metrics.
    df["assists"] = df["primary_assists"] + df["secondary_assists"]
    df["shooting_pct"] = _div(df["goals"], df["shots_on_goal"])
    df["goals_above_expected"] = df["goals"] - df["x_goals"]
    df["ice_time_per_game"] = _div(df["ice_time_seconds"], df["games_played"])
    df["points_per_game"] = _div(df["points"], df["games_played"])
    df["goals_per_game"] = _div(df["goals"], df["games_played"])
    df["assists_per_game"] = _div(df["assists"], df["games_played"])
    df["points_per_60"] = _div(df["points"] * 3600.0, df["ice_time_seconds"])
    df["goals_per_60"] = _div(df["goals"] * 3600.0, df["ice_time_seconds"])
    df["assists_per_60"] = _div(df["assists"] * 3600.0, df["ice_time_seconds"])
    df["primary_points_per_60"] = _div(
        (df["goals"] + df["primary_assists"]) * 3600.0, df["ice_time_seconds"]
    )
    df["shots_per_60"] = _div(df["shots_on_goal"] * 3600.0, df["ice_time_seconds"])
    df["x_goals_per_60"] = _div(df["x_goals"] * 3600.0, df["ice_time_seconds"])
    df["goals_above_expected_per_60"] = _div(
        df["goals_above_expected"] * 3600.0, df["ice_time_seconds"]
    )
    df["game_score_per_game"] = _div(df["game_score"], df["games_played"])

    df["power_play_assists"] = df["power_play_primary_assists"] + df["power_play_secondary_assists"]
    df["power_play_ice_time_per_game"] = _div(
        df["power_play_ice_time_seconds"], df["games_played"]
    )
    df["power_play_time_share"] = _div(
        df["power_play_ice_time_seconds"], df["team_power_play_ice_time"]
    )
    df["power_play_points_per_game"] = _div(df["power_play_points"], df["games_played"])
    df["power_play_points_per_60"] = _div(
        df["power_play_points"] * 3600.0, df["power_play_ice_time_seconds"]
    )
    df["power_play_points_share"] = _div(df["power_play_points"], df["points"])
    df["non_power_play_points"] = df["points"] - df["power_play_points"]
    df["non_power_play_points_per_game"] = _div(
        df["non_power_play_points"], df["games_played"]
    )

    df["on_ice_shooting_pct"] = _div(df["on_ice_goals_for"], df["on_ice_shots_on_goal_for"])
    df["on_ice_goals_for_per_60"] = _div(
        df["on_ice_goals_for"] * 3600.0, df["ice_time_seconds"]
    )
    df["on_ice_goals_against_per_60"] = _div(
        df["on_ice_goals_against"] * 3600.0, df["ice_time_seconds"]
    )
    df["on_ice_x_goals_for_per_60"] = _div(
        df["on_ice_x_goals_for"] * 3600.0, df["ice_time_seconds"]
    )
    df["on_ice_x_goals_against_per_60"] = _div(
        df["on_ice_x_goals_against"] * 3600.0, df["ice_time_seconds"]
    )

    # Teammate context.
    df = _add_teammate_metrics(df, tables["lines"], tables["line_members"])

    # Sort before prior-season and career calculations.
    df = df.sort_values(["player_id", "season"]).reset_index(drop=True)
    previous_season = df.groupby("player_id")["season"].shift(1)
    consecutive = previous_season == (df["season"] - 1)
    prev_labels = df.groupby("player_id")["season_label"].shift(1)

    lag_specs = {
        "prev_season_label": "season_label",
        "prev_games_played": "games_played",
        "prev_points": "points",
        "prev_points_per_game": "points_per_game",
        "prev_points_per_60": "points_per_60",
        "prev_power_play_ice_time_per_game": "power_play_ice_time_per_game",
        "prev_power_play_points_per_game": "power_play_points_per_game",
        "prev_ice_time_per_game": "ice_time_per_game",
        "prev_shooting_pct": "shooting_pct",
        "prev_on_ice_x_goals_pct": "on_ice_x_goals_pct",
        "prev_teammate_ppg_weighted": "teammate_ppg_weighted",
        "prev_teammate_coverage_pct": "teammate_coverage_pct",
    }
    for output_col, source_col in lag_specs.items():
        if output_col == "prev_season_label":
            df[output_col] = prev_labels.where(consecutive, None)
        else:
            lagged = df.groupby("player_id")[source_col].shift(1)
            df[output_col] = lagged.where(consecutive)
    for column in (
        "prev_games_played",
        "prev_power_play_ice_time_per_game",
        "prev_ice_time_per_game",
        "prev_teammate_coverage_pct",
    ):
        df[column] = _num(df[column])
    df["prev_games_played"] = df["prev_games_played"].round().astype("Int64")

    df["points_change"] = df["points"] - df["prev_points"]
    df["points_per_game_change"] = df["points_per_game"] - df["prev_points_per_game"]
    df["points_per_60_change"] = df["points_per_60"] - df["prev_points_per_60"]
    df["power_play_ice_time_per_game_change"] = (
        df["power_play_ice_time_per_game"] - df["prev_power_play_ice_time_per_game"]
    )
    df["power_play_points_per_game_change"] = (
        df["power_play_points_per_game"] - df["prev_power_play_points_per_game"]
    )
    df["ice_time_per_game_change"] = df["ice_time_per_game"] - df["prev_ice_time_per_game"]
    df["shooting_pct_change"] = df["shooting_pct"] - df["prev_shooting_pct"]
    df["on_ice_x_goals_pct_change"] = df["on_ice_x_goals_pct"] - df["prev_on_ice_x_goals_pct"]
    df["teammate_ppg_change"] = df["teammate_ppg_weighted"] - df["prev_teammate_ppg_weighted"]
    df["teammate_coverage_pct_change"] = (
        df["teammate_coverage_pct"] - df["prev_teammate_coverage_pct"]
    )

    # Experience / rookie proxy.
    df["career_season_index"] = df.groupby("player_id").cumcount() + 1
    df["prior_games_played"] = (
        df.groupby("player_id")["games_played"].cumsum() - df["games_played"]
    ).round().astype("Int64")
    first_season_year = int(df["season"].min())
    df["is_first_season_in_data"] = (df["career_season_index"] == 1).astype(int)
    df["is_rookie_season"] = (
        (df["season"] > first_season_year)
        & (df["prior_games_played"] < ROOKIE_GP_THRESHOLD)
        & (df["games_played"] >= ROOKIE_GP_THRESHOLD)
        & (df["age_at_season_start"] <= ROOKIE_MAX_AGE)
    ).astype(int)
    rookie_seasons = (
        df.loc[df["is_rookie_season"] == 1, ["player_id", "season", "season_label"]]
        .drop_duplicates("player_id")
        .set_index("player_id")
    )
    df["rookie_season"] = pd.to_numeric(
        df["player_id"].map(rookie_seasons["season"]), errors="coerce"
    ).astype("Int64")
    df["rookie_season_label"] = df["player_id"].map(rookie_seasons["season_label"])
    df["seasons_since_rookie"] = (df["season"] - df["rookie_season"]).astype("Int64")

    # Round display/rate columns after all derived calculations.
    for column in (
        "shooting_pct",
        "game_score",
        "game_score_per_game",
        "ice_time_per_game",
        "points_per_game",
        "goals_per_game",
        "assists_per_game",
        "points_per_60",
        "goals_per_60",
        "assists_per_60",
        "primary_points_per_60",
        "shots_per_60",
        "x_goals_per_60",
        "goals_above_expected_per_60",
        "power_play_ice_time_per_game",
        "power_play_time_share",
        "power_play_points_per_game",
        "power_play_points_per_60",
        "power_play_points_share",
        "non_power_play_points_per_game",
        "on_ice_shooting_pct",
        "on_ice_goals_for_per_60",
        "on_ice_goals_against_per_60",
        "on_ice_x_goals_for_per_60",
        "on_ice_x_goals_against_per_60",
        "teammate_ppg_weighted",
        "teammate_points_per_60_weighted",
        "teammate_pp_ppg_weighted",
        "top_teammate_shared_minutes",
        "top_teammate_points_per_game",
        "tracked_teammate_5v5_minutes",
        "teammate_coverage_pct",
        "prev_points_per_game",
        "prev_points_per_60",
        "prev_power_play_ice_time_per_game",
        "prev_power_play_points_per_game",
        "prev_ice_time_per_game",
        "prev_shooting_pct",
        "prev_on_ice_x_goals_pct",
        "prev_teammate_ppg_weighted",
        "prev_teammate_coverage_pct",
        "points_per_game_change",
        "points_per_60_change",
        "power_play_ice_time_per_game_change",
        "power_play_points_per_game_change",
        "ice_time_per_game_change",
        "shooting_pct_change",
        "on_ice_x_goals_pct_change",
        "teammate_ppg_change",
        "teammate_coverage_pct_change",
    ):
        digits = 4 if "pct" in column or "share" in column else 3
        df[column] = _r(df[column], digits)
    df["teammate_coverage_pct"] = _r(df["teammate_coverage_pct"], 3)
    df["teammate_coverage_pct_change"] = _r(df["teammate_coverage_pct_change"], 3)
    for column in COUNT_COLUMNS:
        df[column] = _num(df[column]).round().astype("Int64")

    missing = [c for c in ANALYSIS_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"player_season_analysis is missing columns: {missing}")
    df = df[ANALYSIS_COLUMNS].sort_values(["season", "player_id"]).reset_index(drop=True)
    return df
