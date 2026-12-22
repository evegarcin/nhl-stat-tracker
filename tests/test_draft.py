import json

import pandas as pd
import pytest

from nhl_tracker.download import PayloadError
from nhl_tracker.nhl_draft import (
    DRAFT_COLUMNS,
    first_name_equivalent,
    match_draft_picks,
    normalize_person_name,
    normalize_person_name_dropped,
    person_name_keys,
    position_group,
    validate_draft_data,
)


def _pick(
    draft_year,
    overall,
    first,
    last,
    position,
    country,
    *,
    round_no=1,
    team="EDM",
):
    name = f"{first} {last}"
    return {
        "draft_year": draft_year,
        "round": round_no,
        "pick_in_round": overall,
        "overall_pick": overall,
        "team_abbrev": team,
        "team_name": "Test Team",
        "team_pick_history": team,
        "player_name": name,
        "first_name": first,
        "last_name": last,
        "name_key": normalize_person_name(name),
        "position_code": position,
        "country_code": country,
        "height_inches": 72,
        "weight_lbs": 190,
        "amateur_league": "OHL",
        "amateur_club": "Test",
    }


def _player(player_id, name, position, birth_year, country):
    return {
        "player_id": player_id,
        "player_name": name,
        "position": position,
        "birth_year": birth_year,
        "nationality": country,
        "height_inches": 72,
        "weight_lbs": 190,
    }


def _fixture():
    players = pd.DataFrame(
        [
            _player(1, "Connor McDavid", "C", 1997, "CAN"),
            _player(2, "Juraj Slafkovsk", "L", 2004, "SVK"),
            _player(3, "Jesse Ylnen", "R", 1999, "USA"),
            _player(4, "Brent Burns", "D", 1985, "CAN"),
            _player(5, "Erik Gustafsson", "D", 1988, "SWE"),
            _player(6, "Erik Gustafsson", "D", 1992, "SWE"),
            _player(7, "Sean Collins", "D", 1983, "USA"),
            _player(8, "Sean Collins", "C", 1988, "CAN"),
            _player(9, "Tyler Johnson", "C", 1990, "USA"),
            _player(10, "Mitch Marner", "R", 1997, "CAN"),
        ]
    )
    picks = pd.DataFrame(
        [
            _pick(2015, 1, "Connor", "McDavid", "C", "CAN"),
            _pick(2022, 1, "Juraj", "Slafkovský", "LW", "SVK"),
            _pick(2018, 35, "Jesse", "Ylonen", "RW", "USA"),
            _pick(2003, 20, "Brent", "Burns", "RW", "CAN"),
            _pick(2012, 93, "Erik", "Gustafsson", "D", "SWE", round_no=4),
            _pick(2002, 289, "Sean", "Collins", "LW", "USA", round_no=9),
            _pick(2008, 187, "Sean", "Collins", "C", "CAN", round_no=7),
            _pick(2003, 173, "Tyler", "Johnson", "C", "CAN", round_no=6),
            _pick(2015, 4, "Mitchell", "Marner", "C/RW", "CAN"),
        ],
        columns=DRAFT_COLUMNS,
    )
    return players, picks


def test_name_normalization_handles_accents_and_dropped_letters():
    assert normalize_person_name("Juraj Slafkovský") == "juraj slafkovsky"
    assert normalize_person_name_dropped("Juraj Slafkovský") == "juraj slafkovsk"
    assert normalize_person_name("Tim Stützle") == "tim stutzle"
    assert normalize_person_name_dropped("Tim Stützle") == "tim sttzle"
    assert normalize_person_name("Daniel Brière") == "daniel briere"
    assert normalize_person_name_dropped("Daniel Brière") == "daniel brire"
    assert normalize_person_name("Ryan O'Reilly") == "ryan oreilly"
    assert normalize_person_name("J.T. Miller") == "jt miller"
    assert person_name_keys("Juraj Slafkovský") == {
        "juraj slafkovsky",
        "juraj slafkovsk",
    }
    assert first_name_equivalent("Mitch", "Mitchell")
    assert first_name_equivalent("Mathew", "Matthew")
    assert first_name_equivalent("Zach", "Zachary")
    assert not first_name_equivalent("Todd", "Tom")
    assert position_group("C/LW") == "F"
    assert position_group("LW/D") == "F"
    assert position_group("D") == "D"
    assert position_group("G") == "G"


def test_matching_handles_accents_nicknames_namesakes_and_position_changes():
    players, picks = _fixture()
    matched, report = match_draft_picks(players, picks)

    # Direct, dropped-accent, spelling, and nickname matches.
    mcdavid = matched.loc[(matched["draft_year"] == 2015) & (matched["overall_pick"] == 1)].iloc[0]
    assert mcdavid["player_id"] == 1
    assert mcdavid["match_method"] == "name_exact"
    slaf = matched.loc[(matched["draft_year"] == 2022) & (matched["overall_pick"] == 1)].iloc[0]
    assert slaf["player_id"] == 2
    ylonen = matched.loc[matched["overall_pick"] == 35].iloc[0]
    assert ylonen["player_id"] == 3
    assert ylonen["match_method"] == "name_spelling"
    marner = matched.loc[matched["overall_pick"] == 4].iloc[0]
    assert marner["player_id"] == 10
    assert marner["match_method"] == "name_variant"

    # Namesakes: the younger Erik Gustafsson gets 2012 #93; the older one is
    # not guessed from a same-name pick and goes to review.
    erik = matched.loc[matched["overall_pick"] == 93].iloc[0]
    assert erik["player_id"] == 6
    # Sean Collins C gets 2008 #187; Sean Collins D is NOT mapped to the 2002
    # left-winger despite identical names, and goes to review.
    sean = matched.loc[matched["overall_pick"] == 187].iloc[0]
    assert sean["player_id"] == 8
    assert pd.isna(matched.loc[matched["overall_pick"] == 289, "player_id"].iloc[0])
    # Brent Burns was drafted as a RW but is a D; do not auto-match.
    assert pd.isna(matched.loc[matched["overall_pick"] == 20, "player_id"].iloc[0])
    # Tyler Johnson's only same-name pick is a different, older player.
    assert pd.isna(matched.loc[matched["overall_pick"] == 173, "player_id"].iloc[0])

    assert matched.loc[matched["player_id"].notna(), "player_id"].is_unique
    assert set(report["needs_review_ids"]) == {4, 5, 7, 9}
    assert report["matches_by_method"]["name_exact"] == 4
    assert report["matches_by_method"]["name_variant"] == 1
    assert report["matches_by_method"]["name_spelling"] == 1
    assert report["picks_matched"] == 6


def test_nhl_player_details_resolve_ambiguous_cases_authoritatively():
    players, picks = _fixture()
    _, first_report = match_draft_picks(players, picks)
    details = pd.DataFrame(
        [
            {"player_id": 4, "draft_year": 2003, "draft_overall_pick": 20},
            {"player_id": 5, "draft_year": pd.NA, "draft_overall_pick": pd.NA},
            {"player_id": 7, "draft_year": pd.NA, "draft_overall_pick": pd.NA},
            {"player_id": 9, "draft_year": pd.NA, "draft_overall_pick": pd.NA},
        ]
    )
    matched, report = match_draft_picks(players, picks, details)
    burns = matched.loc[matched["overall_pick"] == 20].iloc[0]
    assert burns["player_id"] == 4
    assert burns["match_method"] == "nhl_api_player"
    assert report["needs_review_ids"] == []
    assert report["verified_undrafted_players"] == 3
    assert report["picks_matched"] == 7
    assert set(first_report["needs_review_ids"]) == {4, 5, 7, 9}
    assert matched.loc[matched["player_id"].notna(), "player_id"].is_unique


def test_validate_draft_data_checks_year_and_picks():
    good = json.dumps({"draftYear": 2024, "picks": [], "draftYears": [2024]}).encode()
    assert validate_draft_data(good, 2024)["draftYear"] == 2024
    with pytest.raises(PayloadError, match="draftYear"):
        validate_draft_data(good, 2025)
    with pytest.raises(PayloadError, match="picks"):
        validate_draft_data(json.dumps({"draftYear": 2024}).encode(), 2024)
    with pytest.raises(PayloadError, match="invalid JSON"):
        validate_draft_data(b"<html>blocked</html>", 2024)
