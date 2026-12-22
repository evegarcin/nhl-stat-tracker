"""Tests for team playoff simulation, injuries, and load-bearing analysis."""

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from nhl_tracker.team_analysis import (
    classify_injury_status,
    match_injuries_to_players,
    parse_injuries,
    parse_standings,
    qualification_mask,
    simulate_playoff_odds,
)

DB_PATH = Path("data/nhl.db")


def _synthetic_teams() -> pd.DataFrame:
    rows = []
    specs = [
        ("E", "A"),
        ("E", "M"),
        ("W", "C"),
        ("W", "P"),
    ]
    for conf, div in specs:
        for i in range(8):
            rows.append(
                {
                    "team": f"{conf}{div}{i}",
                    "conference": conf,
                    "division": div,
                    "points": 60 - i,
                    "games_played": 60,
                    "strength": 0.62 - 0.01 * i,
                    "regulation_wins": 25 - i,
                }
            )
    return pd.DataFrame(rows)


def test_injury_status_classification():
    ir = classify_injury_status("Injured Reserve", "ir")
    assert ir == {
        "status_group": "IR",
        "is_ir": True,
        "is_out": True,
        "availability_factor": 0.0,
    }
    out = classify_injury_status("Out", "out")
    assert out["status_group"] == "Out" and out["is_out"] and not out["is_ir"]
    dtd = classify_injury_status("Day-To-Day", "day-to-day")
    assert dtd["status_group"] == "Day-To-Day"
    assert dtd["availability_factor"] == 0.5
    assert not dtd["is_out"]


def test_parse_standings_and_injuries_map_team_names():
    standings_payload = {
        "standingsDateTimeUtc": "2026-12-22T20:00:00Z",
        "standings": [
            {
                "teamAbbrev": {"default": "MTL"},
                "teamName": {"default": "Montréal Canadiens"},
                "conferenceAbbrev": "E",
                "conferenceName": "Eastern",
                "divisionAbbrev": "A",
                "divisionName": "Atlantic",
                "gamesPlayed": 36,
                "points": 43,
                "pointPctg": 0.597,
                "wins": 20,
                "losses": 13,
                "otLosses": 3,
                "regulationWins": 17,
                "regulationPlusOtWins": 20,
                "goalFor": 120,
                "goalAgainst": 110,
                "goalDifferential": 10,
                "l10Points": 12,
                "date": "2026-12-22",
            }
        ],
    }
    standings = parse_standings(standings_payload)
    assert standings.loc[0, "team"] == "MTL"
    assert standings.loc[0, "remaining_games"] == 46
    injuries_payload = {
        "injuries": [
            {
                "displayName": "Montreal Canadiens",
                "injuries": [
                    {
                        "status": "Injured Reserve",
                        "shortComment": "ir",
                        "longComment": "ir",
                        "date": "2026-12-20T18:00Z",
                        "athlete": {
                            "id": "123",
                            "displayName": "Ivan Demidov",
                            "position": {"abbreviation": "RW"},
                        },
                    }
                ],
            }
        ]
    }
    injuries = parse_injuries(injuries_payload, standings)
    assert len(injuries) == 1
    assert injuries.loc[0, "team"] == "MTL"
    assert injuries.loc[0, "status_group"] == "IR"
    assert injuries.loc[0, "is_ir"] == 1


def test_injury_name_matching_uses_team_and_respects_accents():
    players = pd.DataFrame(
        [
            {"player_id": 1, "player_name": "Juraj Slafkovsk", "team": "MTL"},
            {"player_id": 2, "player_name": "Cole Caufield", "team": "MTL"},
            {"player_id": 3, "player_name": "Nick Suzuki", "team": "MTL"},
        ]
    )
    injuries = pd.DataFrame(
        [
            {"team": "MTL", "player_name": "Juraj Slafkovský", "status": "Injured Reserve"},
            {"team": "BOS", "player_name": "Nick Suzuki", "status": "Out"},
        ]
    )
    matched = match_injuries_to_players(injuries, players)
    assert matched.loc[0, "player_id"] == 1
    assert matched.loc[0, "matched_player_name"] == "Juraj Slafkovsk"
    # Same name on a different team must not match across teams.
    assert pd.isna(matched.loc[1, "player_id"])


def test_qualification_mask_takes_top_three_per_division_and_two_wildcards():
    frame = _synthetic_teams()
    # One deterministic score row with clear rankings.
    scores = frame["points"].to_numpy(dtype=float).reshape(1, -1)
    # Shuffle one strong team down and one weaker up to exercise wildcards.
    mask = qualification_mask(scores, frame, playoff_teams_per_conference=8)
    assert mask.shape == (1, 32)
    assert int(mask.sum()) == 16
    qualified = frame.loc[mask[0], "team"].tolist()
    for conf in ("E", "W"):
        conf_qualified = [t for t in qualified if t.startswith(conf)]
        assert len(conf_qualified) == 8
    # Every division's top 3 qualify.
    for (conf, div), group in frame.groupby(["conference", "division"]):
        top3 = set(group.nlargest(3, "points")["team"])
        assert top3.issubset(set(qualified))


def test_simulate_playoff_odds_sums_to_sixteen():
    result = simulate_playoff_odds(_synthetic_teams(), sims=800, seed=7)
    assert len(result) == 32
    assert result["playoff_odds"].between(0, 1).all()
    assert result["playoff_odds"].sum() == pytest.approx(16.0, abs=1e-9)
    assert result["projected_points"].notna().all()


@pytest.mark.skipif(
    not DB_PATH.is_file(), reason="Run `python -m nhl_tracker build/model/team` first"
)
def test_team_analysis_tables_if_present():
    con = sqlite3.connect(DB_PATH)
    try:
        tables = {
            row[0]
            for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if not {"team_playoff_odds", "team_player_impact", "team_injuries"}.issubset(tables):
            pytest.skip("Run `python -m nhl_tracker team` to build team analysis tables")
        teams = pd.read_sql_query("SELECT * FROM team_playoff_odds", con)
        impact = pd.read_sql_query("SELECT * FROM team_player_impact", con)
        injuries = pd.read_sql_query("SELECT * FROM team_injuries", con)
        current_cols = {
            row[1] for row in con.execute("PRAGMA table_info(current_season_projections)")
        }
    finally:
        con.close()
    assert len(teams) == 32
    assert teams["playoff_odds"].sum() == pytest.approx(16.0, abs=0.01)
    assert teams["playoff_odds"].between(0, 1).all()
    assert teams["playoff_odds_healthy"].between(0, 1).all()
    assert len(injuries) > 0
    assert int(injuries["is_ir"].sum()) > 0
    assert len(impact) >= 600
    assert {"Load-bearing", "Important", "Depth", "Replaceable"}.intersection(
        set(impact["load_bearing_label"])
    )
    assert {"injury_status", "availability_factor", "injury_adjusted_ros_points"}.issubset(
        current_cols
    )
    assert {"win_with", "win_without", "missed_games", "win_swing", "goal_swing_per_game", "impact_driver"}.issubset(
        impact.columns
    )
    with sqlite3.connect(DB_PATH) as con:
        validation_meta = con.execute(
            "SELECT value FROM metadata WHERE key = 'load_bearing_validation'"
        ).fetchone()
    if validation_meta is not None:
        import json

        validation = json.loads(validation_meta[0])
        assert "split_half_win_swing_corr" in validation
        assert "out_of_time_corr" in validation
        assert "xg_swing" in validation["out_of_time_corr"]
    # Injured players have adjusted ROS below raw ROS.
    injured = impact.loc[impact["availability_factor"] < 1]
    if len(injured):
        assert (injured["injury_adjusted_ros_points"] <= injured["projected_ros_points"] + 1e-6).all()
