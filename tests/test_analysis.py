import pandas as pd
import pytest

from nhl_tracker.analysis import (
    _add_teammate_metrics,
    _age_on_oct_1,
    _draft_tier,
)


def test_age_on_october_first_handles_birthdays_and_missing_dates():
    seasons = pd.Series([2025, 2025, 2025, 2025])
    births = pd.Series(["2000-01-15", "2000-12-01", "2000-10-01", None])
    ages = _age_on_oct_1(seasons, births)
    assert ages.iloc[0] == 25  # already had birthday
    assert ages.iloc[1] == 24  # birthday later in the year
    assert ages.iloc[2] == 25  # birthday on Oct 1 counts
    assert pd.isna(ages.iloc[3])


def test_draft_tiers():
    rows = pd.DataFrame(
        [
            {"draft_overall_pick": 1, "draft_round": 1},
            {"draft_overall_pick": 3, "draft_round": 1},
            {"draft_overall_pick": 8, "draft_round": 1},
            {"draft_overall_pick": 25, "draft_round": 1},
            {"draft_overall_pick": 40, "draft_round": 2},
            {"draft_overall_pick": 70, "draft_round": 3},
            {"draft_overall_pick": 110, "draft_round": 4},
            {"draft_overall_pick": 210, "draft_round": 7},
            {"draft_overall_pick": 240, "draft_round": 9},
            {"draft_overall_pick": pd.NA, "draft_round": pd.NA},
        ]
    )
    tiers = [row for _, row in rows.iterrows()]
    assert [_draft_tier(row) for row in tiers] == [
        "Top 3",
        "Top 3",
        "Top 10",
        "Rest of 1st",
        "2nd-3rd",
        "2nd-3rd",
        "4th-7th",
        "4th-7th",
        "8th+",
        "Undrafted",
    ]


def _teammate_fixture():
    df = pd.DataFrame(
        [
            # player_id, name, position, ppg, p60, pp_ppg, 5v5 ice
            (1, "Focal A", "C", 1.0, 2.0, 0.50, 1000.0),
            (2, "Mate B", "C", 0.8, 1.6, 0.40, 1000.0),
            (3, "Mate E", "L", 0.6, 1.2, 0.30, 600.0),
            (4, "Mate F", "R", 0.4, 0.8, 0.20, 300.0),
            (5, "D One", "D", 0.5, 1.0, 0.25, 600.0),
            (6, "D Two", "D", 0.3, 0.6, 0.15, 600.0),
        ],
        columns=[
            "player_id",
            "player_name",
            "position",
            "points_per_game",
            "points_per_60",
            "power_play_points_per_game",
            "five_on_five_ice_time",
        ],
    )
    df.insert(0, "season", 2025)
    lines = pd.DataFrame(
        [
            {"season": 2025, "team": "EDM", "line_id": "L1", "position": "line", "ice_time": 600.0},
            {"season": 2025, "team": "EDM", "line_id": "L2", "position": "line", "ice_time": 300.0},
            {"season": 2025, "team": "EDM", "line_id": "P1", "position": "pairing", "ice_time": 500.0},
        ]
    )
    members = pd.DataFrame(
        [
            {"season": 2025, "team": "EDM", "line_id": "L1", "player_id": 1},
            {"season": 2025, "team": "EDM", "line_id": "L1", "player_id": 2},
            {"season": 2025, "team": "EDM", "line_id": "L1", "player_id": 3},
            {"season": 2025, "team": "EDM", "line_id": "L2", "player_id": 1},
            {"season": 2025, "team": "EDM", "line_id": "L2", "player_id": 2},
            {"season": 2025, "team": "EDM", "line_id": "L2", "player_id": 4},
            {"season": 2025, "team": "EDM", "line_id": "P1", "player_id": 5},
            {"season": 2025, "team": "EDM", "line_id": "P1", "player_id": 6},
        ]
    )
    return df, lines, members


def test_teammate_quality_is_ice_time_weighted_and_has_coverage():
    df, lines, members = _teammate_fixture()
    result = _add_teammate_metrics(df, lines, members).set_index("player_id")

    a = result.loc[1]
    # Line 1 other-forwards mean PPG = (0.8 + 0.6) / 2 = 0.7 at 600s.
    # Line 2 other-forwards mean PPG = (0.8 + 0.4) / 2 = 0.6 at 300s.
    assert a["teammate_ppg_weighted"] == pytest.approx((600 * 0.7 + 300 * 0.6) / 900)
    assert a["teammate_points_per_60_weighted"] == pytest.approx(
        (600 * 1.4 + 300 * 1.2) / 900
    )
    assert a["teammate_pp_ppg_weighted"] == pytest.approx(
        (600 * 0.35 + 300 * 0.30) / 900
    )
    assert a["tracked_teammate_5v5_minutes"] == pytest.approx(15.0)
    assert a["teammate_coverage_pct"] == pytest.approx(0.9)
    assert a["teammate_unit"] == "forward_line"
    assert a["top_teammate_name"] == "Mate B"
    assert a["top_teammate_shared_minutes"] == pytest.approx(15.0)
    assert a["top_teammate_points_per_game"] == pytest.approx(0.8)

    # Defence uses pairings, not forward lines.
    d_one = result.loc[5]
    assert d_one["teammate_unit"] == "defense_pairing"
    assert d_one["teammate_ppg_weighted"] == pytest.approx(0.3)
    assert d_one["teammate_points_per_60_weighted"] == pytest.approx(0.6)
    assert d_one["tracked_teammate_5v5_minutes"] == pytest.approx(500 / 60)
    assert d_one["teammate_coverage_pct"] == pytest.approx(500 / 600)
    assert d_one["top_teammate_name"] == "D Two"
    assert d_one["top_teammate_shared_minutes"] == pytest.approx(500 / 60)
