"""Tests for historical playoff parsing, series model, and title odds."""

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from nhl_tracker.playoffs import (
    _series_probability,
    parse_bracket_payload,
    parse_team_playoff_stats_payload,
    season_id,
)

DB_PATH = Path("data/nhl.db")


def test_season_id_and_bracket_parsing():
    assert season_id(2025) == "20252026"
    payload = {
        "series": [
            {
                "playoffRound": 1,
                "seriesLetter": "A",
                "seriesTitle": "1st Round",
                "topSeedTeam": {"id": 1, "abbrev": "CAR", "name": {"default": "Carolina Hurricanes"}},
                "bottomSeedTeam": {"id": 2, "abbrev": "NYI", "name": {"default": "New York Islanders"}},
                "topSeedWins": 4,
                "bottomSeedWins": 2,
                "winningTeamId": 1,
                "topSeedRank": 1,
                "bottomSeedRank": 8,
            },
            {
                "playoffRound": 4,
                "seriesLetter": "O",
                "seriesTitle": "Stanley Cup Final",
                "topSeedTeam": {"id": 1, "abbrev": "CAR", "name": {"default": "Carolina Hurricanes"}},
                "bottomSeedTeam": {"id": 3, "abbrev": "COL", "name": {"default": "Colorado Avalanche"}},
                "topSeedWins": 4,
                "bottomSeedWins": 3,
                "winningTeamId": 1,
                "topSeedRank": 1,
                "bottomSeedRank": 2,
            },
        ]
    }
    series, teams = parse_bracket_payload(payload, 2025)
    assert teams == {"CAR", "NYI", "COL"}
    assert len(series) == 2
    assert series.loc[0, "winner"] == "CAR"
    assert series.loc[0, "games_played"] == 6
    assert series.loc[1, "top_won"] == 1
    assert series.loc[1, "loser"] == "COL"


def test_team_playoff_stats_parsing():
    payload = {
        "skaters": [
            {
                "playerId": 8478402,
                "firstName": {"default": "Connor"},
                "lastName": {"default": "McDavid"},
                "positionCode": "C",
                "gamesPlayed": 10,
                "goals": 5,
                "assists": 12,
                "points": 17,
                "plusMinus": 6,
                "shots": 40,
                "avgTimeOnIcePerGame": 1300.0,
            }
        ],
        "goalies": [
            {
                "playerId": 8479973,
                "firstName": {"default": "Test"},
                "lastName": {"default": "Goalie"},
                "gamesPlayed": 7,
                "wins": 4,
                "losses": 3,
                "savePercentage": 0.92,
                "shotsAgainst": 200,
                "saves": 184,
            }
        ],
    }
    frame = parse_team_playoff_stats_payload(payload, 2025, "EDM")
    assert len(frame) == 2
    assert frame.loc[0, "player_name"] == "Connor McDavid"
    assert frame.loc[0, "player_type"] == "skater"
    assert frame.loc[1, "player_type"] == "goalie"
    assert frame.loc[1, "save_pct"] == 0.92


def test_series_probability_is_sane_and_symmetric():
    even = _series_probability(0.5, 0.5)
    assert even == pytest.approx(0.5)
    stronger = _series_probability(0.6, 0.55)
    assert 0.5 < stronger < 1.0
    assert _series_probability(0.01, 0.01) > 0.0


@pytest.mark.skipif(not DB_PATH.is_file(), reason="Run build/model/team/playoffs first")
def test_playoff_tables_if_present():
    con = sqlite3.connect(DB_PATH)
    try:
        tables = {
            row[0]
            for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        needed = {"playoff_series", "playoff_team_seasons", "playoff_player_career", "playoff_title_odds"}
        if not needed.issubset(tables):
            pytest.skip("Run `python -m nhl_tracker playoffs` first")
        series = pd.read_sql_query("SELECT * FROM playoff_series", con)
        career = pd.read_sql_query("SELECT * FROM playoff_player_career", con)
        odds = pd.read_sql_query("SELECT * FROM playoff_title_odds", con)
        team_hist = pd.read_sql_query("SELECT * FROM playoff_team_seasons", con)
        bracket = pd.read_sql_query("SELECT * FROM playoff_projected_bracket", con) if "playoff_projected_bracket" in tables else pd.DataFrame()
        meta_row = con.execute(
            "SELECT value FROM metadata WHERE key = 'playoff_analysis_summary'"
        ).fetchone()
    finally:
        con.close()
    assert len(series) > 100
    assert len(career) > 500
    assert career["player_type"].nunique() == 2
    assert len(odds) == 32
    assert odds["title_odds"].sum() == pytest.approx(1.0, abs=0.02)
    assert odds["conference_odds"].sum() == pytest.approx(2.0, abs=0.02)
    assert odds["finals_odds"].sum() == pytest.approx(2.0, abs=0.02)
    assert team_hist["champion"].sum() >= 8
    if not bracket.empty:
        assert len(bracket) == 15
        assert set(bracket["round"].unique()) == {1, 2, 3, 4}
        assert bracket["team_a_prob"].between(0, 1).all()
    if meta_row is not None:
        import json

        summary = json.loads(meta_row[0])
        assert summary["series_model"]["selected_model"]
        assert summary["series_model"]["validation"]
        assert summary["favorite"]["team"]
