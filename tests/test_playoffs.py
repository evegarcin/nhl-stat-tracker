"""Tests for historical playoff parsing, series model, and title odds."""

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from nhl_tracker.playoffs import (
    _series_probability,
    build_playoff_snapshot,
    compute_playoff_movement,
    load_playoff_history,
    parse_bracket_payload,
    parse_team_playoff_stats_payload,
    save_playoff_history,
    season_id,
    select_movement_baseline,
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


def _movement_fixtures():
    prev_odds = pd.DataFrame(
        [
            {"team": "CAR", "playoff_odds": 1.0, "conference_odds": 0.40, "finals_odds": 0.40, "title_odds": 0.30, "points": 50, "power_rank": 1},
            {"team": "EDM", "playoff_odds": 0.95, "conference_odds": 0.35, "finals_odds": 0.35, "title_odds": 0.22, "points": 48, "power_rank": 2},
            {"team": "STL", "playoff_odds": 0.60, "conference_odds": 0.05, "finals_odds": 0.05, "title_odds": 0.01, "points": 42, "power_rank": 17},
            {"team": "UTA", "playoff_odds": 0.12, "conference_odds": 0.01, "finals_odds": 0.01, "title_odds": 0.005, "points": 36, "power_rank": 24},
        ]
    )
    cur_odds = prev_odds.copy()
    cur_odds.loc[cur_odds["team"] == "STL", "playoff_odds"] = 0.10
    cur_odds.loc[cur_odds["team"] == "UTA", ["playoff_odds", "conference_odds", "finals_odds"]] = [0.72, 0.03, 0.03]
    cur_odds.loc[cur_odds["team"] == "CAR", ["conference_odds", "finals_odds", "title_odds"]] = [0.44, 0.44, 0.34]
    cur_odds.loc[cur_odds["team"] == "EDM", "playoff_odds"] = 0.92
    prev_bracket = pd.DataFrame(
        [
            {
                "season": 2026, "round": 1, "round_label": "1st Round", "conference": "W", "slot": 1,
                "team_a": "EDM", "team_b": "STL", "team_a_name": "Edmonton Oilers", "team_b_name": "St. Louis Blues",
                "team_a_seed": "1P", "team_b_seed": "WC2", "team_a_prob": 0.7, "team_b_prob": 0.3,
                "winner": "EDM", "winner_prob": 0.7,
            },
            {
                "season": 2026, "round": 1, "round_label": "1st Round", "conference": "E", "slot": 1,
                "team_a": "CAR", "team_b": "BUF", "team_a_name": "Carolina Hurricanes", "team_b_name": "Buffalo Sabres",
                "team_a_seed": "1M", "team_b_seed": "WC2", "team_a_prob": 0.72, "team_b_prob": 0.28,
                "winner": "CAR", "winner_prob": 0.72,
            },
            {
                "season": 2026, "round": 4, "round_label": "Stanley Cup Final", "conference": "Final", "slot": 1,
                "team_a": "CAR", "team_b": "EDM", "team_a_name": "Carolina Hurricanes", "team_b_name": "Edmonton Oilers",
                "team_a_seed": "1M", "team_b_seed": "1P", "team_a_prob": 0.55, "team_b_prob": 0.45,
                "winner": "CAR", "winner_prob": 0.55,
            },
        ]
    )
    cur_bracket = prev_bracket.copy()
    cur_bracket.loc[0, "team_b"] = "UTA"
    cur_bracket.loc[0, "team_b_name"] = "Utah Hockey Club"
    cur_bracket.loc[1, "winner"] = "BUF"
    cur_bracket.loc[1, "winner_prob"] = 0.51
    prev = build_playoff_snapshot(
        prev_odds, prev_bracket, snapshot_utc="2026-12-26T12:00:00+00:00", season=2026, as_of_date="20261226"
    )
    cur = build_playoff_snapshot(
        cur_odds, cur_bracket, snapshot_utc="2026-12-27T12:00:00+00:00", season=2026, as_of_date="20261227"
    )
    return prev, cur


def test_playoff_movement_identifies_field_bracket_and_odds_changes():
    prev, cur = _movement_fixtures()
    movement = compute_playoff_movement(prev, cur)
    assert movement["has_previous"] is True
    assert movement["notable"] is True
    assert [item["team"] for item in movement["field_in"]] == ["UTA"]
    assert [item["team"] for item in movement["field_out"]] == ["STL"]
    types = {change["type"] for change in movement["series_changes"]}
    assert types == {"matchup", "winner"}
    assert movement["playoff_movers"][0]["team"] in {"UTA", "STL"}
    assert any(
        item["team"] == "CAR" and item["field"] in {"finals_odds", "title_odds"}
        for item in movement["advancement_movers"]
    )
    assert movement["previous_as_of_date"] == "20261226"
    assert movement["current_as_of_date"] == "20261227"


def test_playoff_movement_baseline_and_history_round_trip(tmp_path):
    prev, cur = _movement_fixtures()
    baseline = compute_playoff_movement(None, prev)
    assert baseline["has_previous"] is False
    assert baseline["notable"] is False
    unchanged = compute_playoff_movement(prev, prev)
    assert unchanged["notable"] is False
    path = tmp_path / "movement_history.json"
    save_playoff_history(path, [prev, cur])
    loaded = load_playoff_history(path)
    assert len(loaded) == 2
    assert loaded[-1]["snapshot_utc"] == cur["snapshot_utc"]


def test_week_movement_selects_snapshot_closest_to_seven_days_ago():
    history = [
        {"snapshot_utc": "2026-12-17T12:00:00+00:00", "label": "10d"},
        {"snapshot_utc": "2026-12-19T12:00:00+00:00", "label": "8d"},
        {"snapshot_utc": "2026-12-25T12:00:00+00:00", "label": "2d"},
        {"snapshot_utc": "2026-12-26T12:00:00+00:00", "label": "1d"},
    ]
    baseline, meta = select_movement_baseline(
        history, "2026-12-27T12:00:00+00:00", window_days=7
    )
    assert baseline["label"] == "8d"
    assert meta["window_days"] == 7
    assert meta["window_complete"] is True
    assert meta["baseline_age_days"] == pytest.approx(8.0)

    recent_only = history[2:]
    baseline_recent, meta_recent = select_movement_baseline(
        recent_only, "2026-12-27T12:00:00+00:00", window_days=7
    )
    assert baseline_recent["label"] == "2d"
    assert meta_recent["window_complete"] is False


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
