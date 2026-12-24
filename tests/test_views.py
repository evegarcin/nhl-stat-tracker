"""Build a tiny database and verify the SQL views and derived calculations."""

import sqlite3

import pandas as pd
import pytest

from nhl_tracker.clean import CleanData, build_line_members
from nhl_tracker.database import write_database

LINE_ID = "100000110000021000003"
PAIRING_ID = "10000041000005"


def _skater_rows(player_id, name, *, points, goals, primary, secondary, ice_time, gp):
    base = {
        "season": 2025,
        "season_label": "2025-26",
        "player_id": player_id,
        "player_name": name,
        "team": "EDM",
        "position": "C",
        "games_played": gp,
        "ice_time": ice_time,
        "game_score": 100.0,
        "i_f_goals": goals,
        "i_f_primary_assists": primary,
        "i_f_secondary_assists": secondary,
        "i_f_points": points,
        "i_f_shots_on_goal": 350,
        "i_f_x_goals": 42.5,
        "on_ice_f_goals": 100,
        "on_ice_a_goals": 70,
        "on_ice_f_x_goals": 95.0,
        "on_ice_a_x_goals": 75.0,
        "on_ice_f_shots_on_goal": 800,
        "on_ice_x_goals_percentage": 0.56,
        "on_ice_corsi_percentage": 0.58,
        "on_ice_fenwick_percentage": 0.57,
    }
    all_row = {**base, "situation": "all"}
    pp_row = {
        **base,
        "situation": "5on4",
        "ice_time": 30000,
        "i_f_goals": 20,
        "i_f_primary_assists": 20,
        "i_f_secondary_assists": 10,
        "i_f_points": 50,
    }
    return [all_row, pp_row]


def _team_row(situation, **values):
    base = {
        "season": 2025,
        "season_label": "2025-26",
        "team": "EDM",
        "situation": situation,
        "games_played": 82,
        "x_goals_percentage": 0.55,
        "corsi_percentage": 0.52,
        "fenwick_percentage": 0.51,
        "x_goals_for": 0.0,
        "x_goals_against": 0.0,
        "goals_for": 0,
        "goals_against": 0,
        "shots_on_goal_for": 0,
        "shots_on_goal_against": 0,
        "shot_attempts_for": 0,
        "shot_attempts_against": 0,
        "unblocked_shot_attempts_for": 0,
        "unblocked_shot_attempts_against": 0,
        "face_offs_won_for": 0,
        "face_offs_won_against": 0,
        "penalties_for": 0,
        "penalty_minutes_for": 0,
        "penalties_against": 0,
        "penalty_minutes_against": 0,
        "hits_for": 0,
        "takeaways_for": 0,
        "giveaways_for": 0,
    }
    base.update(values)
    return base


def _tables():
    seasons = pd.DataFrame(
        [{"season": 2025, "season_label": "2025-26", "status": "complete", "is_complete": 1}]
    )
    players = pd.DataFrame(
        [
            {"player_id": 1000001, "player_name": "Star Center", "birth_date": "2000-01-15", "birth_year": 2000},
            {"player_id": 1000002, "player_name": "Wing One", "birth_date": "1995-12-01", "birth_year": 1995},
            {"player_id": 1000003, "player_name": "Wing Two", "birth_date": "1998-06-01", "birth_year": 1998},
            {"player_id": 1000004, "player_name": "Def One", "birth_date": "1999-02-01", "birth_year": 1999},
            {"player_id": 1000005, "player_name": "Def Two", "birth_date": "1997-03-01", "birth_year": 1997},
            {"player_id": 2000001, "player_name": "Goal Tender", "birth_date": "1996-04-01", "birth_year": 1996},
        ]
    )
    skaters = pd.DataFrame(
        _skater_rows(
            1000001, "Star Center", points=130, goals=40, primary=60, secondary=30,
            ice_time=360000, gp=82,
        )
        + _skater_rows(
            1000002, "Wing One", points=30, goals=10, primary=15, secondary=5,
            ice_time=180000, gp=60,
        )
    )
    goalies = pd.DataFrame(
        [
            {
                "season": 2025,
                "season_label": "2025-26",
                "player_id": 2000001,
                "player_name": "Goal Tender",
                "team": "EDM",
                "position": "G",
                "situation": "all",
                "games_played": 60,
                "ice_time": 360000,
                "goals": 100,
                "on_goal": 1000,
                "x_goals": 110.5,
                "unblocked_shot_attempts": 1200,
            }
        ]
    )
    teams = pd.DataFrame(
        [
            _team_row(
                "all",
                x_goals_for=250.0,
                x_goals_against=210.0,
                goals_for=260,
                goals_against=220,
                shots_on_goal_for=2500,
                shots_on_goal_against=2400,
                face_offs_won_for=2600,
                face_offs_won_against=2400,
                penalties_for=300,
                penalty_minutes_for=650,
                penalties_against=280,
                penalty_minutes_against=600,
                hits_for=1800,
                takeaways_for=500,
                giveaways_for=700,
            ),
            _team_row("5on4", goals_for=60, x_goals_for=55.5),
            _team_row("4on5", goals_against=40, x_goals_against=38.0),
        ]
    )
    lines = pd.DataFrame(
        [
            {
                "season": 2025,
                "season_label": "2025-26",
                "team": "EDM",
                "line_id": LINE_ID,
                "line_name": "Star-Wing-One-Wing-Two",
                "position": "line",
                "situation": "5on5",
                "games_played": 50,
                "ice_time": 30000,
                "x_goals_percentage": 0.60,
                "corsi_percentage": 0.61,
                "fenwick_percentage": 0.59,
                "x_goals_for": 40.0,
                "x_goals_against": 26.0,
                "goals_for": 45,
                "goals_against": 25,
            },
            {
                "season": 2025,
                "season_label": "2025-26",
                "team": "EDM",
                "line_id": PAIRING_ID,
                "line_name": "Def-One-Def-Two",
                "position": "pairing",
                "situation": "5on5",
                "games_played": 70,
                "ice_time": 50000,
                "x_goals_percentage": 0.52,
                "corsi_percentage": 0.50,
                "fenwick_percentage": 0.51,
                "x_goals_for": 30.0,
                "x_goals_against": 28.0,
                "goals_for": 31,
                "goals_against": 29,
            },
        ]
    )
    members = build_line_members(lines)
    draft_picks = pd.DataFrame(
        [
            {
                "draft_year": 2018,
                "round": 1,
                "pick_in_round": 1,
                "overall_pick": 1,
                "team_abbrev": "EDM",
                "team_name": "Edmonton Oilers",
                "team_pick_history": "EDM",
                "player_name": "Star Center",
                "first_name": "Star",
                "last_name": "Center",
                "name_key": "star center",
                "position_code": "C",
                "country_code": "CAN",
                "height_inches": 73,
                "weight_lbs": 190,
                "amateur_league": "OHL",
                "amateur_club": "Erie",
                "player_id": 1000001,
                "match_method": "name_exact",
                "nhl_player_id": 1000001,
                "birth_date": "2000-01-01",
                "birth_year": 2000,
                "birth_date_source": "linked_player_bio",
            }
        ]
    )
    player_season_analysis = pd.DataFrame(
        [
            {
                "season": 2025,
                "player_id": 1000001,
                "player_name": "Star Center",
                "team": "EDM",
                "draft_year": 2018,
                "draft_overall_pick": 1,
                "is_rookie_season": 1,
                "points_per_game": 1.3,
            }
        ]
    )
    return {
        "seasons": seasons,
        "players": players,
        "skaters": skaters,
        "goalies": goalies,
        "teams": teams,
        "lines": lines,
        "line_members": members,
        "draft_picks": draft_picks,
        "nhl_player_details": pd.DataFrame(columns=["player_id"]),
        "player_season_analysis": player_season_analysis,
    }


@pytest.fixture(scope="module")
def db_path(tmp_path_factory):
    path = tmp_path_factory.mktemp("db") / "test.db"
    clean = CleanData(
        tables=_tables(),
        manifest={
            "source_url": "https://moneypuck.com/data.htm",
            "source_updated_at": "2025-06-01 12:00:00",
            "downloaded_at_utc": "2025-06-01T16:00:00+00:00",
            "schema_version": 1,
        },
        seasons=[2025],
    )
    write_database(clean, path)
    return path


@pytest.fixture()
def conn(db_path):
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    yield connection
    connection.close()


def _one(conn, sql, params=()):
    return dict(conn.execute(sql, params).fetchone())


def test_skater_totals_view_rates_age_and_power_play(conn):
    rows = conn.execute(
        "SELECT * FROM skater_season_totals ORDER BY player_id"
    ).fetchall()
    assert len(rows) == 2
    star = dict(rows[0])
    assert star["player_name"] == "Star Center"
    assert star["age_at_season_start"] == 25
    assert star["points"] == 130
    assert star["assists"] == 90
    assert star["power_play_points"] == 50
    assert star["power_play_ice_time_seconds"] == 30000
    assert star["power_play_ice_time_per_game"] == pytest.approx(365.9, abs=0.05)
    assert star["points_per_60"] == pytest.approx(1.3)
    assert star["on_ice_goals_for_per_60"] == pytest.approx(1.0)
    assert star["on_ice_shooting_pct"] == pytest.approx(0.125)
    # Born December 1995: still 29 on 1 October 2025.
    assert dict(rows[1])["age_at_season_start"] == 29


def test_goalie_totals_view(conn):
    row = _one(conn, "SELECT * FROM goalie_season_totals")
    assert row["saves"] == 900
    assert row["save_pct"] == pytest.approx(0.9)
    assert row["goals_against_avg"] == pytest.approx(1.0)
    assert row["goals_saved_above_expected"] == pytest.approx(10.5)
    assert row["age_at_season_start"] == 29


def test_team_totals_view(conn):
    row = _one(conn, "SELECT * FROM team_season_totals")
    assert row["goals_for"] == 260
    assert row["goal_diff"] == 40
    assert row["shooting_pct"] == pytest.approx(0.104)
    assert row["power_play_goals_for"] == 60
    assert row["penalty_kill_goals_against"] == 40
    assert row["faceoff_win_pct"] == pytest.approx(0.52)
    assert row["x_goals_pct"] == pytest.approx(0.55)


def test_line_views_decode_ids_and_make_unordered_forward_pairs(conn):
    combos = {
        row["line_id"]: dict(row)
        for row in conn.execute("SELECT * FROM line_combos").fetchall()
    }
    forward = combos[LINE_ID]
    assert forward["line_unit"] == "forward_line"
    assert forward["player_count"] == 3
    for name in ("Star Center", "Wing One", "Wing Two"):
        assert name in forward["players"]
    pairing = combos[PAIRING_ID]
    assert pairing["line_unit"] == "defense_pairing"
    assert pairing["player_count"] == 2

    assert conn.execute("SELECT COUNT(*) FROM skater_linemates").fetchone()[0] == 5
    pairs = conn.execute(
        "SELECT player_1, player_2, line_ice_time FROM forward_line_pairs"
    ).fetchall()
    assert len(pairs) == 3
    assert {frozenset((p["player_1"], p["player_2"])) for p in pairs} == {
        frozenset(("Star Center", "Wing One")),
        frozenset(("Star Center", "Wing Two")),
        frozenset(("Wing One", "Wing Two")),
    }
    assert all(p["line_ice_time"] == 30000 for p in pairs)


def test_metadata_and_integrity(conn):
    metadata = {
        row["key"]: row["value"]
        for row in conn.execute("SELECT key, value FROM metadata").fetchall()
    }
    assert metadata["source_name"] == "MoneyPuck.com"
    assert metadata["seasons_covered"] == "2025-26 to 2025-26 (1 season)"
    assert metadata["in_progress_seasons"] == "none"
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("SELECT COUNT(*) FROM forward_line_pairs").fetchone()[0] == 3


def test_draft_and_rookie_views(conn):
    draft = _one(conn, "SELECT * FROM player_draft WHERE player_id = 1000001")
    assert draft["draft_year"] == 2018
    assert draft["draft_round"] == 1
    assert draft["draft_overall_pick"] == 1
    assert draft["draft_team_abbrev"] == "EDM"
    assert draft["draft_birth_date"] == "2000-01-01"
    assert draft["match_method"] == "name_exact"

    rookies = conn.execute("SELECT * FROM rookie_seasons").fetchall()
    assert len(rookies) == 1
    assert dict(rookies[0])["player_name"] == "Star Center"
