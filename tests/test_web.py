"""Tests for the local read-only Flask dashboard and JSON API."""

import sqlite3
from pathlib import Path

import pytest

from nhl_tracker.cli import build_parser
from nhl_tracker.web import create_app

DB_PATH = Path("data/nhl.db")
pytestmark = pytest.mark.skipif(
    not DB_PATH.is_file(), reason="Run `python -m nhl_tracker build` and `model` first"
)


@pytest.fixture(scope="module")
def app():
    return create_app(db_path=DB_PATH, root_dir=Path(__file__).resolve().parent.parent)


@pytest.fixture(scope="module")
def client(app):
    return app.test_client()


def test_dashboard_page_and_favicon(client):
    response = client.get("/")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Puck Lab" in html
    assert "/static/styles.css" in html
    assert "/static/app.js" in html
    assert "global-search" in html
    assert client.get("/favicon.ico").status_code == 204


def test_meta_and_overview_endpoints(client):
    meta = client.get("/api/meta").get_json()
    assert meta["app"]["name"] == "Puck Lab"
    assert meta["counts"]["current_season_projections"] > 0
    assert meta["counts"]["draft_prospect_projections"] > 0
    assert "current" in meta["model"] and "prospect" in meta["model"]

    overview = client.get("/api/overview").get_json()
    assert len(overview["top_current"]) <= 8
    assert len(overview["top_prospects"]) <= 8
    assert overview["leader_metrics"]["prospect_probability"]["auc"] > 0.5


def test_current_and_player_endpoints(client):
    current = client.get("/api/current?page_size=5&sort=projected_ros_points&order=desc").get_json()
    with sqlite3.connect(DB_PATH) as connection:
        expected_current = connection.execute(
            "SELECT COUNT(*) FROM current_season_projections"
        ).fetchone()[0]
    assert current["total"] == expected_current
    assert len(current["rows"]) == 5
    assert current["rows"][0]["player_name"] == "Connor McDavid"
    assert current["rows"][0]["projected_ros_points"] >= current["rows"][1]["projected_ros_points"]

    filtered = client.get("/api/current?q=McDavid").get_json()
    assert filtered["total"] == 1
    assert filtered["rows"][0]["team"] == "EDM"

    players = client.get("/api/players?q=McDavid&active=1").get_json()
    assert players["total"] == 1
    assert players["rows"][0]["player_id"] == 8478402

    detail = client.get("/api/players/8478402").get_json()
    assert detail["bio"]["player_name"] == "Connor McDavid"
    assert detail["draft"]["draft_overall_pick"] == 1
    assert len(detail["seasons"]) >= 10
    assert detail["linemates"]
    assert detail["projection"]["projected_ros_points"] > 0

    by_season = client.get("/api/players/8478402?season=2025").get_json()
    assert by_season["linemate_season"] == 2025
    assert client.get("/api/players/999999999").status_code == 404


def test_prospect_endpoints(client):
    skaters = client.get("/api/prospects?group=skater&page_size=5").get_json()
    assert skaters["group"] == "skater"
    assert skaters["total"] == 191
    assert len(skaters["rows"]) == 5
    assert skaters["rows"][0]["skater_prospect_rank"] == 1
    assert skaters["context"]["top_combine"]
    assert skaters["context"]["top_ncaa"]

    goalies = client.get("/api/prospects?group=goalie&page_size=5").get_json()
    assert goalies["group"] == "goalie"
    assert goalies["total"] == 32
    assert goalies["rows"][0]["is_goalie_pick"] == 1

    ncaa_filtered = client.get("/api/prospects?group=skater&flag=ncaa").get_json()
    assert ncaa_filtered["total"] == 10
    combine_filtered = client.get("/api/prospects?group=skater&flag=combine").get_json()
    assert combine_filtered["total"] == 47

    detail = client.get("/api/prospects/1").get_json()
    assert detail["row"]["player_name"] == "Gavin McKenna"
    assert detail["combine_tests"]
    assert detail["ncaa_seasons"]
    assert detail["ncaa_seasons"][0]["team"] == "Penn State"
    assert client.get("/api/prospects/99999").status_code == 404


def test_team_analysis_endpoints(client):
    playoffs = client.get("/api/playoffs").get_json()
    assert len(playoffs["rows"]) == 32
    assert sum(r["playoff_odds"] for r in playoffs["rows"]) == pytest.approx(16.0, abs=0.02)
    assert playoffs["summary"]["teams"] == 32
    assert playoffs["summary"]["sims"] > 0
    assert playoffs["injury_count"] > 0
    assert playoffs["top_impact"]

    east = client.get("/api/playoffs?conference=E").get_json()
    assert len(east["rows"]) == 16

    impact = client.get("/api/team-analysis/players?page_size=5&label=Load-bearing").get_json()
    assert impact["total"] > 0
    assert len(impact["rows"]) <= 5
    assert all(r["load_bearing_label"] == "Load-bearing" for r in impact["rows"])
    assert impact["filters"]["teams"]
    assert impact["filters"]["labels"]

    team = client.get("/api/teams/COL").get_json()
    assert team["playoff"] is not None
    assert "playoff_odds" in team["playoff"]
    assert isinstance(team["injuries"], list)
    assert team["impact_players"]

    player = client.get("/api/players/8478402").get_json()
    assert "injuries" in player

    current = client.get("/api/current?sort=injury_adjusted_ros_points&order=desc&page_size=3").get_json()
    assert current["rows"]
    assert "injury_adjusted_ros_points" in current["rows"][0]

    status = client.get("/api/update/status").get_json()
    assert "running" in status
    assert "last_check_utc" in status

    predictor = client.get("/api/playoff-predictor").get_json()
    assert len(predictor["title_odds"]) == 32
    assert sum(r["title_odds"] for r in predictor["title_odds"]) == pytest.approx(1.0, abs=0.03)
    assert predictor["model"]["selected_model"]
    assert predictor["top_skaters"]
    assert predictor["recent_champions"]
    assert len(predictor["bracket"]) == 15
    assert {r["round"] for r in predictor["bracket"]} == {1, 2, 3, 4}
    assert "movement" in predictor
    assert predictor["summary"]["movement"]["current_snapshot_utc"]

    performers = client.get("/api/playoff-performers?type=skater&page_size=5").get_json()
    assert performers["total"] > 0
    assert len(performers["rows"]) <= 5
    goalies = client.get("/api/playoff-performers?type=goalie&page_size=5").get_json()
    assert goalies["total"] > 0
    assert all(r["player_type"] == "goalie" for r in goalies["rows"])

    overview = client.get("/api/overview").get_json()
    prospect0 = overview["top_prospects"][0]
    assert "amateur_club" in prospect0
    assert "current_team" in prospect0
    skaters = client.get("/api/prospects?group=skater&page_size=2").get_json()
    assert "current_team" in skaters["rows"][0]
    assert "amateur_club" in skaters["rows"][0]
    prospect_detail = client.get("/api/prospects/1").get_json()
    assert "current_player" in prospect_detail
    player = client.get("/api/players/8478402").get_json()
    assert "amateur_club" in player["draft"]
    assert "playoff_career" in player
    team_car = client.get("/api/teams/CAR").get_json()
    assert team_car["title"] is not None
    assert isinstance(team_car["playoff_history"], list)


def test_analysis_team_goalie_and_data_endpoints(client):
    breakouts = client.get("/api/breakouts").get_json()
    assert len(breakouts["breakouts"]) == 126
    assert len(breakouts["rookies"]) == 100
    assert breakouts["drivers"]

    teams = client.get("/api/teams").get_json()
    assert len(teams["rows"]) == 32
    assert teams["leaders"]["x_goals_pct"]["team"]
    team = client.get("/api/teams/COL").get_json()
    assert team["selected"]["team"] == "COL"
    assert team["skaters"]
    assert team["history"]
    assert client.get("/api/teams/XXX").status_code == 404

    goalies = client.get("/api/goalies").get_json()
    assert len(goalies["rows"]) > 50
    assert "goals_saved_above_expected" in goalies["rows"][0]

    data = client.get("/api/data").get_json()
    assert data["clean_report"]["checks"]
    assert data["manifests"]["ncaa"]["files"] == 21
    assert data["manifests"]["combine"]["files"] == 12
    assert data["reports"]


def test_file_preview_route_and_security(client):
    report = client.get("/files/reports/prediction_report.md")
    assert report.status_code == 200
    assert b"# Prediction Report" in report.data

    if Path("data/clean_report.json").is_file():
        assert client.get("/files/data/clean_report.json").status_code == 200

    assert client.get("/files/data/nhl.db").status_code == 404
    assert client.get("/files/reports/../data/nhl.db").status_code == 404
    assert client.get("/files/reports/%2e%2e/data/nhl.db").status_code == 404

    missing_api = client.get("/api/does-not-exist")
    assert missing_api.status_code == 404
    assert missing_api.get_json()["error"] == "Not found"


def test_ask_endpoints(client, monkeypatch):
    status = client.get("/api/ask/status")
    assert status.status_code == 200
    assert "available" in status.get_json()

    assert client.post("/api/ask", json={"question": "   "}).status_code == 400
    assert client.post("/api/ask", json={"question": "x" * 501}).status_code == 400

    def _fake_ask(_db_path, question):
        return {
            "status": "answered",
            "answer": f"Answer for: {question}",
            "reason": None,
            "queries": [{"sql": "SELECT 1", "columns": ["x"], "rows": [[1]], "row_count": 1, "truncated": False}],
            "provider": "fake",
            "provider_label": "Fake LLM",
            "model": "fake",
            "elapsed_ms": 12,
        }

    monkeypatch.setattr("nhl_tracker.web.ask_question", _fake_ask)
    response = client.post("/api/ask", json={"question": "How many teams?"})
    assert response.status_code == 200
    body = response.get_json()
    assert body["status"] == "answered"
    assert body["answer"] == "Answer for: How many teams?"
    assert body["queries"][0]["sql"] == "SELECT 1"


def test_serve_cli_parser():
    args = build_parser().parse_args(["serve", "--port", "5055", "--host", "127.0.0.1"])
    assert args.port == 5055
    assert args.host == "127.0.0.1"
    assert args.func.__name__ == "run_serve"


def test_dashboard_database_is_opened_read_only(app):
    """The web layer must not mutate the local snapshot."""
    with sqlite3.connect(DB_PATH) as connection:
        before = connection.execute(
            "SELECT COUNT(*) FROM current_season_projections"
        ).fetchone()[0]
    client = app.test_client()
    client.get("/api/current?page_size=1")
    client.get("/api/overview")
    with sqlite3.connect(DB_PATH) as connection:
        after = connection.execute(
            "SELECT COUNT(*) FROM current_season_projections"
        ).fetchone()[0]
    assert before == after
