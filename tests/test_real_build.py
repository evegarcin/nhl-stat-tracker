"""Integration checks against the locally built snapshot (skipped until built)."""

import sqlite3
from pathlib import Path

import pytest

DB_PATH = Path("data/nhl.db")
pytestmark = pytest.mark.skipif(
    not DB_PATH.is_file(), reason="Run `python -m nhl_tracker build` to create data/nhl.db"
)


@pytest.fixture(scope="module")
def con():
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    yield connection
    connection.close()


def _draft(con, overall, year):
    row = con.execute(
        """
        SELECT dp.draft_year, dp.overall_pick, dp.player_id, dp.match_method,
               p.player_name
        FROM draft_picks dp
        LEFT JOIN players p ON p.player_id = dp.player_id
        WHERE dp.draft_year = ? AND dp.overall_pick = ?
        """,
        (year, overall),
    ).fetchone()
    return dict(row)


def test_draft_join_key_cases(con):
    mcdavid = _draft(con, 1, 2015)
    assert mcdavid["player_name"] == "Connor McDavid"
    assert mcdavid["player_id"] == 8478402

    first_round_coverage = con.execute(
        """
        SELECT COUNT(*), SUM(birth_date IS NOT NULL)
        FROM draft_picks
        WHERE round = 1 AND UPPER(player_name) NOT IN ('VOID', 'FORFEITED')
        """
    ).fetchone()
    assert tuple(first_round_coverage) == (1301, 1301)
    birth_coverage = con.execute(
        """
        SELECT COUNT(*), SUM(birth_date IS NOT NULL)
        FROM draft_picks
        WHERE UPPER(player_name) NOT IN ('VOID', 'FORFEITED')
        """
    ).fetchone()
    assert birth_coverage[0] == 11281
    assert birth_coverage[1] >= 11278

    # MoneyPuck drops accented letters ("Juraj Slafkovsk"); still matched.
    slafkovsky = _draft(con, 1, 2022)
    assert slafkovsky["player_id"] == 8483515

    # Position changed after draft: verified from the NHL player endpoint.
    burns = _draft(con, 20, 2003)
    assert burns["player_id"] == 8470613
    assert burns["match_method"] == "nhl_api_player"

    # Sean Collins D was never drafted; the 2002 LW pick is a different person.
    collins_d = con.execute(
        "SELECT draft_year, overall_pick FROM draft_picks WHERE player_id = 8473913"
    ).fetchone()
    assert collins_d is None
    collins_c = con.execute(
        "SELECT draft_year, overall_pick FROM draft_picks WHERE player_id = 8474744"
    ).fetchone()
    assert tuple(collins_c) == (2008, 187)

    # Missing MoneyPuck birth date was enriched from the NHL player endpoint.
    roy = con.execute(
        """
        SELECT dp.draft_year, dp.overall_pick, p.birth_date
        FROM players p
        JOIN draft_picks dp ON dp.player_id = p.player_id
        WHERE p.player_id = 8478911
        """
    ).fetchone()
    assert tuple(roy) == (2015, 194, "1995-03-01")


def test_rookie_proxy_excludes_established_veterans(con):
    gaborik = con.execute(
        "SELECT is_rookie_season FROM player_season_analysis "
        "WHERE player_name = 'Marian Gaborik' AND season = 2009"
    ).fetchone()
    assert gaborik[0] == 0
    mcdavid = dict(
        con.execute(
            "SELECT season, is_rookie_season, rookie_season_label FROM player_season_analysis "
            "WHERE player_name = 'Connor McDavid' AND season = 2015"
        ).fetchone()
    )
    assert mcdavid == {
        "season": 2015,
        "is_rookie_season": 1,
        "rookie_season_label": "2015-16",
    }
    later = con.execute(
        "SELECT is_rookie_season FROM player_season_analysis "
        "WHERE player_name = 'Connor McDavid' AND season = 2016"
    ).fetchone()
    assert later[0] == 0


def test_analysis_table_teammate_context_and_report(con):
    row = dict(
        con.execute(
            "SELECT * FROM player_season_analysis "
            "WHERE player_name = 'Connor McDavid' AND season = 2025"
        ).fetchone()
    )
    assert row["draft_label"] == "2015 R1 #1"
    assert row["teammate_unit"] == "forward_line"
    assert row["top_teammate_name"] == "Zach Hyman"
    assert row["teammate_ppg_weighted"] is not None
    assert 0.5 <= row["teammate_coverage_pct"] <= 1.2
    assert row["is_season_complete"] == 1
    assert row["is_rookie_season"] == 0

    report = Path("reports/breakout_rookie_report.md")
    if report.is_file():
        text = report.read_text()
        assert "# Breakout & Rookie Report" in text
        assert "Macklin Celebrini" in text
        assert "Marian Gaborik" not in text


def test_prediction_artifacts_if_present(con):
    report = Path("reports/prediction_report.md")
    current_csv = Path("reports/predictions/current_season_projections.csv")
    prospect_csv = Path("reports/predictions/draft_prospect_projections.csv")
    if not (report.is_file() and current_csv.is_file() and prospect_csv.is_file()):
        pytest.skip("Run `python -m nhl_tracker model` to generate prediction artifacts")
    import pandas as pd

    text = report.read_text()
    assert "# Prediction Report" in text
    assert "Regression assumption checks" in text
    assert "ANOVA-style incremental block tests" in text
    current = pd.read_csv(current_csv)
    prospect = pd.read_csv(prospect_csv)
    assert len(current) == con.execute(
        "SELECT COUNT(*) FROM current_season_projections"
    ).fetchone()[0]
    assert {"projected_ros_points", "projected_final_points", "pi95_low_ros_points"}.issubset(current.columns)
    assert (current["projected_ros_pts_per_team_game"] >= 0).all()
    assert (current["pi80_low_ros_points"] <= current["projected_ros_points"]).all()
    assert (current["projected_ros_points"] <= current["pi80_high_ros_points"]).all()
    assert len(prospect) == 223
    assert {"p_nhl_regular_100gp", "expected_career_ppg_unconditional", "p_goalie_50gp"}.issubset(prospect.columns)
    assert {"has_ncaa_pre_draft", "ncaa_career_ppg_rel", "combine_perf_score"}.issubset(prospect.columns)
    assert "NCAA and NHL Combine enrichment" in text
    assert con.execute("SELECT COUNT(*) FROM current_season_projections").fetchone()[0] == len(current)
    assert con.execute("SELECT COUNT(*) FROM draft_prospect_projections").fetchone()[0] == len(prospect)
    tables = {
        row[0]
        for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if "ncaa_skater_seasons" in tables:
        assert con.execute("SELECT COUNT(*) FROM ncaa_skater_seasons").fetchone()[0] > 25000
    if "combine_top10_results" in tables:
        assert con.execute("SELECT COUNT(*) FROM combine_top10_results").fetchone()[0] > 1000
