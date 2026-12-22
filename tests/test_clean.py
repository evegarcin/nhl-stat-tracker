import pandas as pd
import pytest

from nhl_tracker.clean import (
    DataQualityError,
    build_line_members,
    build_seasons,
    clean_bios,
    clean_season_frame,
    decode_line_id,
    normalize_team_code,
    season_label,
    to_snake_case,
)

SITUATIONS = ("all", "5on5", "5on4", "4on5", "other")


def _skater_rows():
    rows = []
    for situation in SITUATIONS:
        rows.append(
            {
                "playerId": 8478402,
                "season": 2025,
                "name": "Connor McDavid",
                "team": "L.A" if situation == "all" else "LAK",
                "position": "C",
                "situation": situation,
                "games_played": 82,
                "icetime": 7200.0,
                "gameScore": 150.0,
                "I_F_goals": 40,
                "I_F_primaryAssists": 60,
                "I_F_secondaryAssists": 30,
                "I_F_points": 130,
                "I_F_shotsOnGoal": 350,
                "I_F_xGoals": 42.5,
                "I_F_penalityMinutes": 24,
                "OnIce_F_goals": 100,
                "OnIce_A_goals": 70,
                "OnIce_F_xGoals": 95.0,
                "OnIce_A_xGoals": 75.0,
                "OnIce_F_shotsOnGoal": 800,
                "OnIce_xGoalsPercentage": 0.56,
                "onIce_corsiPercentage": 0.58,
                "onIce_fenwickPercentage": 0.57,
            }
        )
    return rows


def _lines_rows():
    # Three 7-digit IDs: 8478402, 8475786, 8476454 -> 21-digit line id.
    line_id = "847840284757868476454"
    pairing_id = "84757868476454"
    return [
        {
            "lineId": line_id,
            "season": 2025,
            "name": "Hyman-Mcdavid-Nugent-Hopkins",
            "team": "EDM",
            "position": "line",
            "situation": "5on5",
            "games_played": 50,
            "icetime": 23821.0,
            "xGoalsPercentage": 0.6,
            "corsiPercentage": 0.61,
            "fenwickPercentage": 0.59,
            "xGoalsFor": 40.0,
            "xGoalsAgainst": 26.0,
            "goalsFor": 45,
            "goalsAgainst": 25,
        },
        {
            "lineId": pairing_id,
            "season": 2025,
            "name": "Ekholm-Bouchard",
            "team": "EDM",
            "position": "pairing",
            "situation": "5on5",
            "games_played": 82,
            "icetime": 73000.0,
            "xGoalsPercentage": 0.55,
            "corsiPercentage": 0.54,
            "fenwickPercentage": 0.53,
            "xGoalsFor": 60.0,
            "xGoalsAgainst": 49.0,
            "goalsFor": 62,
            "goalsAgainst": 50,
        },
    ]


def test_snake_case_handles_moneypuck_quirks():
    assert to_snake_case("OnIce_F_xGoals") == "on_ice_f_x_goals"
    assert to_snake_case("I_F_xGoalsFromxReboundsOfShots") == "i_f_x_goals_from_x_rebounds_of_shots"
    assert to_snake_case("flurryScoreVenueAdjustedxGoals") == "flurry_score_venue_adjusted_x_goals"
    assert to_snake_case("penalitiesFor") == "penalties_for"
    assert to_snake_case("penalityMinutes") == "penalty_minutes"
    assert to_snake_case("icetime") == "ice_time"
    assert to_snake_case("team.1") == "team_1"


def test_team_and_season_helpers():
    assert normalize_team_code("N.J") == "NJD"
    assert normalize_team_code("L.A") == "LAK"
    assert normalize_team_code("T.B") == "TBL"
    assert normalize_team_code("S.J") == "SJS"
    assert normalize_team_code("EDM") == "EDM"
    assert season_label(2008) == "2008-09"
    assert season_label(2025) == "2025-26"


def test_clean_skater_frame_normalizes_names_team_and_types():
    out, issues = clean_season_frame(pd.DataFrame(_skater_rows()), "skaters", (2025,))
    assert issues == {}
    assert len(out) == 5
    assert set(out["team"]) == {"LAK"}
    assert out["season_label"].eq("2025-26").all()
    assert out["player_name"].eq("Connor McDavid").all()
    assert out["season"].dtype == "int64"
    assert out["player_id"].dtype == "int64"
    assert "i_f_penalty_minutes" in out.columns
    assert "penality_minutes" not in " ".join(out.columns)
    all_row = out[out["situation"] == "all"].iloc[0]
    assert all_row["i_f_points"] == 130
    assert all_row["i_f_primary_assists"] == 60


def test_clean_requires_all_five_situations_per_player():
    rows = _skater_rows()[:-1]  # drop "other"
    with pytest.raises(DataQualityError, match="expected 5 situations"):
        clean_season_frame(pd.DataFrame(rows), "skaters", (2025,))


def test_clean_rejects_duplicate_keys():
    rows = _skater_rows() + [_skater_rows()[0]]  # duplicate "all" row
    with pytest.raises(DataQualityError, match="duplicate keys"):
        clean_season_frame(pd.DataFrame(rows), "skaters", (2025,))


def test_clean_rejects_wrong_season():
    with pytest.raises(DataQualityError, match="covers seasons"):
        clean_season_frame(pd.DataFrame(_skater_rows()), "skaters", (2026,))


def test_bad_numeric_value_is_coerced_and_reported():
    rows = _skater_rows()
    rows[0]["I_F_points"] = "not-a-number"
    out, issues = clean_season_frame(pd.DataFrame(rows), "skaters", (2025,))
    assert issues == {"i_f_points": 1}
    assert pd.isna(out.loc[out["situation"] == "all", "i_f_points"]).iloc[0]


def test_line_ids_are_text_and_decode_to_player_ids():
    out, issues = clean_season_frame(pd.DataFrame(_lines_rows()), "lines", (2025,))
    assert issues == {}
    assert out["line_id"].dtype == object
    big_line = out.loc[out["position"] == "line", "line_id"].iloc[0]
    assert big_line == "847840284757868476454"
    assert len(big_line) == 21
    assert decode_line_id(big_line) == [8478402, 8475786, 8476454]
    assert decode_line_id("84757868476454") == [8475786, 8476454]
    with pytest.raises(DataQualityError, match="14 or 21"):
        decode_line_id("84784028475786847645")


def test_build_line_members_preserves_encoded_order():
    lines, _ = clean_season_frame(pd.DataFrame(_lines_rows()), "lines", (2025,))
    members = build_line_members(lines)
    assert len(members) == 5  # 3 forward IDs + 2 defence IDs
    forward = members[members["line_id"] == "847840284757868476454"]
    assert forward["ordinal"].tolist() == [1, 2, 3]
    assert forward["player_id"].tolist() == [8478402, 8475786, 8476454]


def test_clean_bios_parses_height_and_birth_date():
    raw = pd.DataFrame(
        [
            {
                "playerId": 8478402,
                "name": "Connor McDavid",
                "position": "C",
                "team": "EDM",
                "birthDate": "1997-01-13",
                "weight": 193.0,
                "height": "6' 1\"",
                "nationality": "CAN",
                "shootsCatches": "L",
                "primaryNumber": 97.0,
                "primaryPosition": "C",
            },
            {
                "playerId": 8475786,
                "name": "Zach Hyman",
                "position": "L",
                "team": "EDM",
                "birthDate": None,
                "weight": None,
                "height": None,
                "nationality": None,
                "shootsCatches": None,
                "primaryNumber": None,
                "primaryPosition": None,
            },
        ]
    )
    out, issues = clean_bios(raw)
    assert issues == {}
    connor = out.set_index("player_id").loc[8478402]
    assert connor["height_inches"] == 73
    assert connor["birth_date"] == "1997-01-13"
    assert connor["birth_year"] == 1997
    zach = out.set_index("player_id").loc[8475786]
    assert pd.isna(zach["height_inches"])
    assert zach["birth_date"] is None or pd.isna(zach["birth_date"])


def test_build_seasons_uses_latest_min_games_heuristic():
    team_seasons = pd.DataFrame(
        {
            "season": [2024] * 2 + [2025] * 2 + [2026] * 2,
            "team": ["A", "B", "A", "B", "A", "B"],
            "situation": ["all"] * 6,
            "games_played": [82, 82, 82, 82, 34, 36],
        }
    )
    seasons = build_seasons([2024, 2025, 2026], team_seasons)
    assert seasons.set_index("season")["is_complete"].to_dict() == {
        2024: 1,
        2025: 1,
        2026: 0,
    }
    assert seasons.set_index("season").loc[2026, "status"] == "in_progress"
