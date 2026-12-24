"""Tests for NHL historical bios and draft-pick birth-date enrichment."""

import pandas as pd

from nhl_tracker import draft_bios
from nhl_tracker.draft_bios import (
    enrich_draft_picks_with_bios,
    summarize_birth_coverage,
)


def _picks():
    return pd.DataFrame(
        [
            {
                "draft_year": 2015,
                "round": 1,
                "overall_pick": 1,
                "player_name": "Connor McDavid",
                "country_code": "CAN",
                "position_code": "C",
                "height_inches": 73,
                "weight_lbs": 193,
                "player_id": 8478402,
            },
            {
                "draft_year": 1998,
                "round": 1,
                "overall_pick": 1,
                "player_name": "Vincent Lecavalier",
                "country_code": "CAN",
                "position_code": "C",
                "height_inches": 76,
                "weight_lbs": 215,
                "player_id": None,
            },
            {
                "draft_year": 2026,
                "round": 1,
                "overall_pick": 3,
                "player_name": "Caleb Malhotra",
                "country_code": "CAN",
                "position_code": "C",
                "height_inches": 74,
                "weight_lbs": 182,
                "player_id": None,
            },
        ]
    )


def test_enrich_draft_picks_uses_linked_player_and_exact_bios():
    players = pd.DataFrame(
        [{"player_id": 8478402, "birth_date": "1997-01-13"}]
    )
    bios = pd.DataFrame(
        [
            {
                "player_id": 8467325,
                "birth_date": "1980-04-20",
                "draft_year": 1998,
                "draft_round": 1,
                "draft_overall_pick": 1,
            },
            {
                "player_id": 9999999,
                "birth_date": "1980-04-21",
                "draft_year": 2026,
                "draft_round": 1,
                "draft_overall_pick": 3,
            },
        ]
    )
    out, report = enrich_draft_picks_with_bios(_picks(), bios, players)
    assert out.loc[0, "birth_date"] == "1997-01-13"
    assert out.loc[0, "birth_date_source"] == "linked_player_bio"
    assert out.loc[0, "nhl_player_id"] == 8478402
    assert out.loc[1, "birth_date"] == "1980-04-20"
    assert out.loc[1, "birth_date_source"] == "nhl_stats_bios"
    assert out.loc[2, "birth_date"] == "1980-04-21"
    assert out.loc[2, "birth_date_source"] == "nhl_stats_bios"
    assert out.loc[0, "birth_year"] == 1997
    assert report["picks_with_birth_date"] == 3
    assert report["picks_missing_birth_date"] == 0
    assert report["first_round_coverage_pct"] == 100.0


def test_summarize_birth_coverage_reports_missing_and_first_round():
    picks = _picks()
    picks["birth_date"] = ["1997-01-13", None, None]
    picks["birth_date_source"] = ["linked_player_bio", None, None]
    report = summarize_birth_coverage(picks)
    assert report["picks_total"] == 3
    assert report["picks_with_birth_date"] == 1
    assert report["picks_missing_birth_date"] == 2
    assert report["first_round_with_birth_date"] == 1
    assert report["first_round_missing_birth_date"] == 2


def test_search_candidate_filters_name_position_country_and_size():
    rows = [
        {
            "playerId": "1",
            "name": "Caleb Malhotra",
            "positionCode": "C",
            "birthCountry": "CAN",
            "heightInInches": 74,
            "weightInPounds": 182,
        },
        {
            "playerId": "2",
            "name": "Caleb Malhotra",
            "positionCode": "D",
            "birthCountry": "CAN",
            "heightInInches": 74,
            "weightInPounds": 182,
        },
        {
            "playerId": "3",
            "name": "Caleb Malhotra",
            "positionCode": "C",
            "birthCountry": "USA",
            "heightInInches": 74,
            "weightInPounds": 182,
        },
    ]
    by_name = draft_bios._candidate_rows_by_name(rows)
    pick = _picks().iloc[2]
    assert draft_bios._pick_search_candidates(pick, by_name, strict=True) == {1}
    assert draft_bios._pick_search_candidates(pick, by_name, strict=False) == {1, 2, 3}


def test_resolve_remaining_uses_only_verified_draft_details(monkeypatch, tmp_path):
    picks = _picks()
    picks["nhl_player_id"] = pd.array([None, None, None], dtype="Int64")
    picks["birth_date"] = [None, None, None]
    picks["birth_year"] = pd.array([None, None, None], dtype="Int64")
    picks["birth_date_source"] = [None, None, None]
    search_rows = [
        {
            "playerId": "8486065",
            "name": "Caleb Malhotra",
            "positionCode": "C",
            "birthCountry": "CAN",
            "heightInInches": 74,
            "weightInPounds": 182,
        }
    ]

    def fake_bulk(_raw, ids, **kwargs):
        assert set(ids) == {8486065} or 8486065 in set(ids)
        return {"files": [], "unavailable": {}}

    def fake_load(_raw, _manifest=None):
        return (
            pd.DataFrame(
                [
                    {
                        "player_id": 8486065,
                        "birth_date": "2008-06-02",
                        "draft_year": 2026,
                        "draft_overall_pick": 3,
                    },
                    {
                        "player_id": 9999999,
                        "birth_date": "1998-01-01",
                        "draft_year": 1998,
                        "draft_overall_pick": 2,
                    },
                ]
            ),
            {"players": 2},
        )

    monkeypatch.setattr(
        draft_bios, "download_search_index", lambda *_a, **_k: (search_rows, {})
    )
    monkeypatch.setattr(draft_bios, "download_player_details_bulk", fake_bulk)
    monkeypatch.setattr(draft_bios, "load_player_details", fake_load)
    out, report = draft_bios.resolve_remaining_draft_birth_dates(
        picks, tmp_path / "bios", tmp_path / "players", delay=0.0
    )
    assert out.loc[2, "birth_date"] == "2008-06-02"
    assert out.loc[2, "birth_date_source"] == "nhl_search_landing"
    assert out.loc[2, "nhl_player_id"] == 8486065
    assert pd.isna(out.loc[1, "birth_date"])
    assert report["matched_from_search_landings"] == 1
