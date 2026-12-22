import zipfile

import pandas as pd
import pytest

from nhl_tracker.game_logs import (
    GAME_LOG_USECOLS,
    build_cutoff_snapshot,
    discover_game_log_urls,
)
from nhl_tracker.sources import SourceDiscoveryError


def _html():
    return """
    <html><body>
      <a href="https://peter-tanner.com/moneypuck/downloads/seasonPlayersSummary/skaters/2025.zip">x</a>
      <a href="https://peter-tanner.com/moneypuck/downloads/seasonPlayersSummary/skaters/2026.zip">x</a>
      <a href="https://peter-tanner.com/moneypuck/downloads/seasonPlayersSummary/goalies/2026.zip">g</a>
    </body></html>
    """


def test_discovers_skater_game_log_urls_and_rejects_missing():
    urls = discover_game_log_urls(_html(), [2026, 2025])
    assert urls[2025].endswith("/seasonPlayersSummary/skaters/2025.zip")
    assert urls[2026].endswith("/seasonPlayersSummary/skaters/2026.zip")
    assert set(urls) == {2025, 2026}
    with pytest.raises(SourceDiscoveryError, match="2024"):
        discover_game_log_urls(_html(), [2024])


def _game_row(player_id, name, team, game_id, date, situation, icetime, points, goals=0, pp_points=0):
    row = {col: 0.0 for col in GAME_LOG_USECOLS}
    row.update(
        {
            "playerId": player_id,
            "name": name,
            "gameId": game_id,
            "gameDate": date,
            "playerTeam": team,
            "position": "C",
            "situation": situation,
            "icetime": icetime,
            "I_F_points": pp_points if situation == "5on4" else points,
            "I_F_goals": goals,
            "I_F_shotsOnGoal": 3.0,
            "I_F_xGoals": 0.4,
            "gameScore": 1.5,
            "OnIce_F_goals": 2.0,
            "OnIce_A_goals": 1.0,
            "OnIce_F_xGoals": 1.5,
            "OnIce_A_xGoals": 1.2,
            "OnIce_F_shotsOnGoal": 6.0,
        }
    )
    return row


def test_build_cutoff_snapshot_aggregates_only_pre_cutoff_games(tmp_path):
    rows = [
        # Player 1 and 2: two EDM games on/before Dec 21; one after.
        _game_row(1, "Player One", "EDM", 1001, 20251201, "all", 900, 2, goals=1),
        _game_row(1, "Player One", "EDM", 1001, 20251201, "5on4", 180, 0, pp_points=1),
        _game_row(2, "Player Two", "EDM", 1001, 20251201, "all", 800, 0),
        _game_row(1, "Player One", "EDM", 1003, 20251210, "all", 950, 1, goals=1),
        _game_row(2, "Player Two", "EDM", 1003, 20251210, "all", 850, 1),
        _game_row(1, "Player One", "EDM", 1005, 20251222, "all", 900, 5, goals=4),  # after cutoff
        _game_row(2, "Player Two", "EDM", 1005, 20251222, "all", 900, 5),
    ]
    frame = pd.DataFrame(rows, columns=GAME_LOG_USECOLS)
    raw_dir = tmp_path
    with zipfile.ZipFile(raw_dir / "skaters_2025.zip", "w") as archive:
        archive.writestr("2025.csv", frame.to_csv(index=False))
    manifest = {
        "files": [
            {
                "season": 2025,
                "raw_path": "skaters_2025.zip",
                "zip_member": "2025.csv",
            }
        ]
    }
    snapshot, team_games = build_cutoff_snapshot(raw_dir, manifest, 2025, cutoff_mmdd=1221)
    by_id = snapshot.set_index("playerId")
    assert set(by_id.index) == {1, 2}
    assert by_id.loc[1, "games_played_to_date"] == 2
    assert by_id.loc[1, "points_to_date"] == 3
    assert by_id.loc[1, "goals_to_date"] == 2
    assert by_id.loc[1, "pp_ice_time_to_date"] == 180
    assert by_id.loc[1, "pp_points_to_date"] == 1
    assert by_id.loc[1, "team_games_played"] == 2
    assert 82 - by_id.loc[1, "team_games_played"] == 80
    assert by_id.loc[1, "cutoff_date"] == 20251221
    assert by_id.loc[2, "points_to_date"] == 1
    assert team_games.set_index("team").loc["EDM", "team_games_played"] == 2
    assert snapshot["team"].eq("EDM").all()
