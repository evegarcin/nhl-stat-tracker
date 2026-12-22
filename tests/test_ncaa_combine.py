import pandas as pd
import pytest

from nhl_tracker.combine import (
    build_combine_features,
    classify_test,
    parse_nhl_combine_pdf,
    parse_topsports_combine_page,
)
from nhl_tracker.ncaa import (
    _ncaa_name_keys,
    build_ncaa_features,
    normalize_school_name,
    parse_ncaa_page,
)


def test_ncaa_school_and_name_normalization():
    assert normalize_school_name("U. of Michigan") == "michigan"
    assert normalize_school_name("R.P.I.") == "rpi"
    assert normalize_school_name("U. Mass-Lowell") == "massachusetts lowell"
    assert normalize_school_name("Wisconsin") == "wisconsin"
    assert "tj tynan" in _ncaa_name_keys("T.J. Tynan")
    assert "tj tynan" in _ncaa_name_keys("T. J. Tynan")


def test_parse_ncaa_page_and_match_pre_draft_features():
    html = """
    <html><head><title>2017-18 NCAA Statistics - Scoring Leaders</title></head>
    <body><table>
      <tr><th colspan="18">Top 50 Ranked</th></tr>
      <tr><th>Rk</th><th>Name</th><th>Team</th><th>Pos</th><th>Yr</th><th>GP</th><th>G</th>
          <th>A</th><th>PTS</th><th>PtPG</th><th>PIM</th><th>Shots</th><th>Sh%</th>
          <th>GWG</th><th>PPG</th><th>SHG</th><th>+/-</th></tr>
      <tr><td>1</td><td>William&nbsp;Reilly</td><td>RPI</td><td>D</td><td>So</td><td>40</td>
          <td>5</td><td>20</td><td>25</td><td>0.625</td><td>20</td><td>100</td>
          <td>5.0</td><td>1</td><td>3</td><td>0</td><td>-2</td></tr>
      <tr><td>2</td><td>Other&nbsp;Player</td><td>Denver</td><td>F</td><td>Fr</td><td>38</td>
          <td>10</td><td>15</td><td>25</td><td>0.658</td><td>10</td><td>90</td>
          <td>11.1</td><td>2</td><td>4</td><td>0</td><td>5</td></tr>
    </table></body></html>
    """
    season = parse_ncaa_page(html, 2018)
    assert len(season) == 2
    assert season.loc[0, "player_name"] == "William Reilly"
    assert season.loc[0, "gp"] == 40
    assert season.loc[0, "class_code"] == 2

    ncaa = season.copy()
    ncaa["league_ppg"] = [0.5, 0.5]
    ncaa["ppg_rel"] = ncaa["points_per_game"] / 0.5
    ncaa["season_label"] = "2017-18"
    ncaa["source_url"] = "https://example.test"
    # Prior season for the same RPI player (to test multi-season aggregation).
    prior = ncaa.iloc[[0]].copy()
    prior["season_end"] = 2017
    prior["season_label"] = "2016-17"
    prior["gp"] = 30.0
    prior["points"] = 15.0
    prior["points_per_game"] = 0.5
    prior["ppg_rel"] = 1.0
    prior["class_code"] = 1
    ncaa = pd.concat([ncaa, prior], ignore_index=True)

    picks = pd.DataFrame(
        [
            {
                "draft_year": 2018,
                "overall_pick": 217,
                "player_name": "Will Reilly",
                "amateur_club": "R.P.I.",
                "amateur_league": "ECAC",
                "position_code": "D",
            },
            {
                "draft_year": 2018,
                "overall_pick": 100,
                "player_name": "Other Player",
                "amateur_club": "Boston College",
                "amateur_league": "H-EAST",
                "position_code": "F",
            },
        ]
    )
    features, report = build_ncaa_features(picks, ncaa)
    will = features.set_index("overall_pick").loc[217]
    assert will["has_ncaa_pre_draft"] == 1
    assert will["ncaa_pre_draft_seasons"] == 2
    assert will["ncaa_latest_season_end"] == 2018
    assert will["ncaa_draft_season_ppg_rel"] == 1.25
    expected_career_rel = (40 * 1.25 + 30 * 1.0) / 70
    assert will["ncaa_career_ppg_rel"] == pytest.approx(expected_career_rel)
    assert will["ncaa_draft_season_class_code"] == 2
    # Same name at a different school must not match.
    other = features.set_index("overall_pick").loc[100]
    assert other["has_ncaa_pre_draft"] == 0
    assert report["nickname_fallback_matches"][0]["player_name"] == "Will Reilly"


def test_combine_test_classification():
    assert classify_test("Bench Press Test @ 50% Body Weight") == "performance"
    assert classify_test("Wingspan") == "anthropometric"
    assert classify_test("Skinfolds / Body Fat") == "anthropometric"
    assert classify_test("Functional Movement Screen (FMS)") == "other"


def test_topsports_table_parser_takes_only_top_ten():
    html = """
    <html><head><title>2018 NHL Draft Combine Results</title></head><body>
      <h2>Top-10 Lists</h2>
      <h3>Wingspan</h3>
      <table>
        <tr><th>Rank</th><th>Result (inches)</th><th>Player</th></tr>
        <tr><td>1</td><td>81.75</td><td>Kevin Bahl</td></tr>
        <tr><td>2</td><td>81.25</td><td>Curtis Douglas</td></tr>
        <tr><td>11</td><td>70.0</td><td>Not Top Ten</td></tr>
      </table>
      <h3>Pull Ups</h3>
      <table>
        <tr><th>Rank</th><th>Score (reps)</th><th>Player</th></tr>
        <tr><td>1</td><td>20</td><td>Player One</td></tr>
      </table>
    </body></html>
    """
    frame, skipped = parse_topsports_combine_page(html, 2018)
    assert skipped == []
    assert set(frame["test_group"]) == {"anthropometric", "performance"}
    assert len(frame) == 3  # rank 11 row excluded
    assert not frame["player_name"].eq("Not Top Ten").any()
    assert frame["rank"].between(1, 10).all()


def test_official_2026_pdf_text_parser():
    text = """
    ### (6/6/26)
    Horizontal Jump
    PLAYER DISTANCE (INCHES)
    ZURAWSKI, COLE 112.5
    MCKENNA, GAVIN 108.0
    ...
    Wingspan
    PLAYERS Wing Span (in)
    HEMMING, OSCAR 80.3
    """
    frame = parse_nhl_combine_pdf(text, 2026, "https://example.test/combine.pdf")
    assert len(frame) == 3
    jump = frame[frame["test_name"] == "Horizontal Jump"].sort_values("rank")
    assert jump["player_name"].tolist() == ["Cole Zurawski", "Gavin Mckenna"]
    assert jump["value_numeric"].tolist() == [112.5, 108.0]
    assert frame.loc[frame["test_name"] == "Wingspan", "test_group"].iloc[0] == "anthropometric"


def test_combine_features_are_test_normalized():
    picks = pd.DataFrame(
        [
            {"draft_year": 2026, "overall_pick": 1, "player_name": "Gavin McKenna", "position_code": "LW"},
            {"draft_year": 2026, "overall_pick": 2, "player_name": "Other Player", "position_code": "C"},
        ]
    )
    rows = [
        {"draft_year": 2026, "test_name": "Test A", "test_group": "performance", "rank": 1, "player_name": "Gavin Mckenna", "name_keys": {"gavin mckenna"}, "name_key": "gavin mckenna"},
        {"draft_year": 2026, "test_name": "Test B", "test_group": "performance", "rank": 3, "player_name": "Gavin Mckenna", "name_keys": {"gavin mckenna"}, "name_key": "gavin mckenna"},
        {"draft_year": 2026, "test_name": "Test C", "test_group": "performance", "rank": 1, "player_name": "Other Player", "name_keys": {"other player"}, "name_key": "other player"},
        {"draft_year": 2026, "test_name": "Test D", "test_group": "performance", "rank": 1, "player_name": "Undrafted Guy", "name_keys": {"undrafted guy"}, "name_key": "undrafted guy"},
        {"draft_year": 2026, "test_name": "Wingspan", "test_group": "anthropometric", "rank": 1, "player_name": "Gavin Mckenna", "name_keys": {"gavin mckenna"}, "name_key": "gavin mckenna"},
    ]
    frame = pd.DataFrame(rows)
    features, report = build_combine_features(picks, frame)
    by_pick = features.set_index("overall_pick")
    gavin = by_pick.loc[1]
    # 4 performance tests exist in the year; Gavin scored (10/10) on Test A, (8/10) on Test B.
    assert gavin["combine_perf_top10_count"] == 2
    assert gavin["combine_perf_score"] == pytest.approx((1.0 + 0.8) / 4)
    assert gavin["combine_perf_best_rank"] == 1
    assert gavin["combine_any_perf_top10"] == 1
    other = by_pick.loc[2]
    assert other["combine_perf_top10_count"] == 1
    assert other["combine_perf_score"] == pytest.approx(1.0 / 4)
    assert report["unmatched_rows"] == 1
