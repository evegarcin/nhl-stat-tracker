"""Validation checks and a human-readable clean-data report."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from .clean import CleanData, KEY_COLUMNS, TEAM_ALIASES
from .sources import DATA_KINDS

TABLE_ORDER = (
    "seasons",
    "players",
    "skater_seasons",
    "goalie_seasons",
    "team_seasons",
    "line_seasons",
    "line_members",
)
KIND_TO_TABLE = {
    "skaters": "skater_seasons",
    "goalies": "goalie_seasons",
    "teams": "team_seasons",
    "lines": "line_seasons",
    "players": "players",
    "line_members": "line_members",
    "seasons": "seasons",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _check(name: str, passed: bool, detail) -> dict:
    return {"name": name, "passed": bool(passed), "detail": detail}


def build_validation_report(clean_data: CleanData) -> dict:
    tables = clean_data.tables
    checks: list[dict] = []
    warnings: list[str] = []
    seasons = clean_data.seasons

    # 1. Coverage: every kind has exactly the expected seasons.
    for kind in DATA_KINDS:
        frame = tables[kind]
        got = sorted(frame["season"].unique().tolist())
        checks.append(
            _check(
                f"{kind}: season coverage",
                got == seasons,
                f"{len(got)} seasons ({got[0]}–{got[-1]})" if got else "none",
            )
        )

    # 2. Primary-key uniqueness.
    for kind in DATA_KINDS:
        frame = tables[kind]
        keys = list(KEY_COLUMNS[kind])
        duplicates = int(frame.duplicated(keys).sum())
        checks.append(
            _check(
                f"{KIND_TO_TABLE[kind]}: unique ({', '.join(keys)})",
                duplicates == 0,
                f"{duplicates} duplicates",
            )
        )
    for name, keys in (
        ("players", ["player_id"]),
        ("line_members", ["season", "team", "line_id", "player_id"]),
        ("seasons", ["season"]),
    ):
        duplicates = int(tables[name].duplicated(keys).sum())
        checks.append(
            _check(
                f"{name}: unique ({', '.join(keys)})",
                duplicates == 0,
                f"{duplicates} duplicates",
            )
        )

    # 3. No bad numeric coercions.
    checks.append(
        _check(
            "numeric conversions",
            not clean_data.coercion_issues,
            clean_data.coercion_issues or "no non-null values failed numeric conversion",
        )
    )

    # 4. Skater points identity on the 'all' rows.
    skaters_all = tables["skaters"].loc[tables["skaters"]["situation"] == "all"]
    points_diff = (
        skaters_all["i_f_points"]
        - (
            skaters_all["i_f_goals"]
            + skaters_all["i_f_primary_assists"]
            + skaters_all["i_f_secondary_assists"]
        )
    ).abs()
    checks.append(
        _check(
            "skaters: points = goals + primary assists + secondary assists",
            bool(points_diff.max() <= 1e-6),
            f"max difference {float(points_diff.max()):.6f}",
        )
    )

    # 5. Team codes are normalized and referenced teams exist in team_seasons.
    aliases_left = set()
    for kind in DATA_KINDS:
        aliases_left.update(set(tables[kind]["team"]) & set(TEAM_ALIASES))
    checks.append(
        _check(
            "teams: historical abbreviations normalized",
            not aliases_left,
            sorted(aliases_left) if aliases_left else "no L.A/N.J/T.B/S.J codes left",
        )
    )
    team_pairs = set(
        map(tuple, tables["teams"][["season", "team"]].drop_duplicates().to_numpy())
    )
    for kind in DATA_KINDS:
        pairs = set(
            map(tuple, tables[kind][["season", "team"]].drop_duplicates().to_numpy())
        )
        missing = sorted(pairs - team_pairs)
        checks.append(
            _check(
                f"{kind}: every (season, team) exists in team_seasons",
                not missing,
                f"{len(missing)} missing" + (f", e.g. {missing[:5]}" if missing else ""),
            )
        )

    # 6. Player bios coverage.
    season_player_ids = set(tables["skaters"]["player_id"]) | set(
        tables["goalies"]["player_id"]
    )
    bio_ids = set(tables["players"]["player_id"])
    missing_bios = sorted(season_player_ids - bio_ids)
    checks.append(
        _check(
            "players: every season skater/goalie has a bio row",
            not missing_bios,
            f"{len(missing_bios)} missing"
            + (f", e.g. {missing_bios[:10]}" if missing_bios else ""),
        )
    )
    missing_birth_dates = int(tables["players"]["birth_date"].isna().sum())
    checks.append(
        _check(
            "players: birth_date coverage after NHL enrichment",
            missing_birth_dates == 0,
            f"{len(bio_ids) - missing_birth_dates} of {len(bio_ids)} have a birth date"
            + (f"; missing player_ids {tables['players'].loc[tables['players']['birth_date'].isna(), 'player_id'].head(10).tolist()}" if missing_birth_dates else ""),
        )
    )
    member_ids = set(tables["line_members"]["player_id"])
    missing_member_bios = sorted(member_ids - bio_ids)
    checks.append(
        _check(
            "line_members: every decoded player id exists in players",
            not missing_member_bios,
            f"{len(missing_member_bios)} missing"
            + (f", e.g. {missing_member_bios[:10]}" if missing_member_bios else ""),
        )
    )

    # 7. Line member counts. MoneyPuck itself has a few forward-line rows whose
    # lineId encodes only two IDs; surface the count as a warning, not a failure.
    members = tables["line_members"]
    count_by_line = (
        members.groupby(["season", "team", "line_id"]).size().rename("decoded_players")
    )
    merged = tables["lines"][["season", "team", "line_id", "position", "line_name"]].merge(
        count_by_line.reset_index(),
        on=["season", "team", "line_id"],
        how="left",
    )
    valid_counts = merged["decoded_players"].notna()
    merged["expected"] = merged["position"].map({"line": 3, "pairing": 2})
    anomalies = merged.loc[
        valid_counts & (merged["decoded_players"] != merged["expected"])
    ]
    checks.append(
        _check(
            "line_members: each lineId decodes to 2 or 3 player ids",
            bool(
                merged.loc[valid_counts, "decoded_players"].isin([2, 3]).all()
            ),
            f"{int(valid_counts.sum())} lines decoded",
        )
    )
    if len(anomalies):
        examples = anomalies[["season", "team", "position", "line_name"]].head(5)
        warnings.append(
            f"{len(anomalies)} source forward-line rows have a lineId encoding only "
            "2 players instead of 3 (known MoneyPuck quirk; line_members keeps the "
            "encoded IDs and does not guess from line_name). Examples: "
            + "; ".join(
                f"{r.season} {r.team} {r.line_name}" for r in examples.itertuples()
            )
        )

    # 8. NHL draft picks and player-to-pick mapping.
    extras = getattr(clean_data, "extras", {}) or {}
    draft_meta = extras.get("draft_meta") or {}
    draft_match = extras.get("draft_match_report") or {}
    draft_bios = extras.get("draft_bios_report") or {}
    draft_bios_meta = extras.get("draft_bios_meta") or {}
    details_meta = extras.get("player_details_meta") or {}
    draft_report: dict = {}
    analysis_report: dict = {}
    tables_for_report = [
        "seasons",
        "players",
        "skaters",
        "goalies",
        "teams",
        "lines",
        "line_members",
    ]

    if "draft_picks" in tables:
        draft = tables["draft_picks"]
        tables_for_report.append("draft_picks")
        duplicate_picks = int(draft.duplicated(["draft_year", "overall_pick"]).sum())
        matched = draft["player_id"].notna()
        duplicate_players = int(draft.loc[matched, "player_id"].duplicated().sum())
        unknown_players = sorted(
            set(draft.loc[matched, "player_id"].astype("int64")) - bio_ids
        )
        checks.extend(
            [
                _check(
                    "draft_picks: unique (draft_year, overall_pick)",
                    duplicate_picks == 0,
                    f"{len(draft)} picks from {int(draft['draft_year'].min())}–{int(draft['draft_year'].max())}; {duplicate_picks} duplicates",
                ),
                _check(
                    "draft_picks: each MoneyPuck player is linked to at most one pick",
                    duplicate_players == 0,
                    f"{int(matched.sum())} picks mapped; {duplicate_players} duplicate player links",
                ),
                _check(
                    "draft_picks: every linked player_id exists in players",
                    not unknown_players,
                    f"{len(unknown_players)} unknown" + (f", e.g. {unknown_players[:5]}" if unknown_players else ""),
                ),
            ]
        )
        if draft_bios:
            missing_pick_dates = int(draft_bios.get("picks_missing_birth_date", 0))
            first_round_missing = int(
                draft_bios.get("first_round_missing_birth_date", 0)
            )
            coverage_pct = float(draft_bios.get("birth_date_coverage_pct", 0) or 0)
            checks.append(
                _check(
                    "draft_picks: birth_date coverage after NHL bios/search enrichment",
                    first_round_missing == 0 and coverage_pct >= 99.9,
                    (
                        f"{draft_bios.get('picks_with_birth_date', 0)} of "
                        f"{draft_bios.get('draftable_picks', len(draft))} draftable picks "
                        f"({coverage_pct:.2f}%) and "
                        f"{draft_bios.get('first_round_with_birth_date', 0)} of "
                        f"{draft_bios.get('first_round_picks', 0)} first-round picks have a "
                        f"birth date; sources {draft_bios.get('sources', {})}"
                    ),
                )
            )
            if missing_pick_dates:
                warnings.append(
                    f"{missing_pick_dates} draftable pick(s) still lack a birth date after "
                    "NHL historical bios and search/landing enrichment."
                )
        if draft_match.get("needs_review_ids"):
            unresolved = draft_match["needs_review_ids"]
            warnings.append(
                f"{len(unresolved)} player(s) still have an ambiguous same-name draft "
                "candidate because the NHL player lookup was unavailable. They are "
                "currently left without a draft pick in player_season_analysis: "
                + ", ".join(str(x) for x in unresolved[:10])
            )
        if draft_match.get("api_missing_pick"):
            warnings.append(
                f"{len(draft_match['api_missing_pick'])} NHL player draftDetails pick(s) "
                "were not found in the draft-pick JSON files (see report draft section)."
            )
        draft_report = {
            "source": draft_meta,
            "matching": {
                key: draft_match.get(key)
                for key in (
                    "players_total",
                    "players_matched_to_pick",
                    "players_not_matched",
                    "matches_by_method",
                    "enriched_players_checked",
                    "verified_undrafted_players",
                    "picks_total",
                    "picks_matched",
                    "picks_unmatched",
                    "api_missing_pick",
                )
            },
            "unresolved_needs_review": len(draft_match.get("needs_review_ids", [])),
            "unresolved_examples": draft_match.get("needs_review_examples", []),
            "birth_dates": draft_bios,
            "historical_bios": draft_bios_meta,
            "nhl_player_details": details_meta,
        }

    if "nhl_player_details" in tables:
        details_frame = tables["nhl_player_details"]
        tables_for_report.append("nhl_player_details")
        duplicate_details = int(details_frame.duplicated(["player_id"]).sum())
        checks.append(
            _check(
                "nhl_player_details: unique player_id",
                duplicate_details == 0 and len(details_frame) == len(set(details_frame["player_id"])),
                f"{len(details_frame)} fetched players; {duplicate_details} duplicates",
            )
        )

    # 9. Player-season analysis table.
    if "player_season_analysis" in tables:
        analysis = tables["player_season_analysis"]
        tables_for_report.append("player_season_analysis")
        duplicate_analysis = int(analysis.duplicated(["season", "player_id"]).sum())
        analysis_ids = set(analysis["player_id"].astype("int64"))
        unknown_analysis = sorted(analysis_ids - bio_ids)
        draft_consistency = int(
            ((analysis["is_drafted"] == 1) != analysis["draft_year"].notna()).sum()
        )
        rookie_counts = (
            analysis.loc[analysis["is_rookie_season"] == 1]
            .groupby("player_id")
            .size()
        )
        multi_rookie = int((rookie_counts > 1).sum())
        missing_age = int(analysis["age_at_season_start"].isna().sum())
        coverage = analysis["teammate_coverage_pct"].dropna().astype(float)
        teammate_missing = int(analysis["teammate_ppg_weighted"].isna().sum())
        teammate_coverage = (
            float((analysis["teammate_ppg_weighted"].notna()).mean())
            if len(analysis)
            else 0.0
        )
        checks.extend(
            [
                _check(
                    "player_season_analysis: one row per skater-season",
                    duplicate_analysis == 0 and len(analysis) == len(skaters_all),
                    f"{len(analysis)} rows vs {len(skaters_all)} skater-season all rows; {duplicate_analysis} duplicate keys",
                ),
                _check(
                    "player_season_analysis: every player_id exists in players",
                    not unknown_analysis,
                    f"{len(unknown_analysis)} unknown" + (f", e.g. {unknown_analysis[:5]}" if unknown_analysis else ""),
                ),
                _check(
                    "player_season_analysis: draft fields are internally consistent",
                    draft_consistency == 0,
                    f"{draft_consistency} rows where is_drafted disagrees with draft_year",
                ),
                _check(
                    "player_season_analysis: at most one rookie season per player",
                    multi_rookie == 0,
                    f"{int((analysis['is_rookie_season'] == 1).sum())} rookie seasons across {analysis.loc[analysis['is_rookie_season'] == 1, 'player_id'].nunique()} players; {multi_rookie} players with multiple",
                ),
                _check(
                    "player_season_analysis: teammate quality available for >= 95% of rows",
                    teammate_coverage >= 0.95,
                    f"{teammate_coverage:.1%} of rows have teammate quality; median tracked 5v5 coverage {float(coverage.median()):.1%}" if len(coverage) else "no teammate coverage values",
                ),
            ]
        )
        if missing_age:
            warnings.append(
                f"{missing_age} player-season rows still lack age_at_season_start after NHL enrichment."
            )
        if len(coverage):
            warnings.append(
                "Teammate quality uses MoneyPuck's tracked 5-on-5 lines/pairings. "
                f"Median player-season coverage is {float(coverage.median()):.1%} of the player's "
                f"5-on-5 ice time (5th–95th percentile {float(coverage.quantile(0.05)):.1%}–"
                f"{float(coverage.quantile(0.95)):.1%}); values slightly above 100% reflect "
                "source line ice-time overlap, and from 2019 onward line rows cover only a "
                "subset of actual lines, so low-coverage player-seasons should be treated as noisy."
            )
        analysis_report = {
            "rows": int(len(analysis)),
            "rookie_seasons": int((analysis["is_rookie_season"] == 1).sum()),
            "rookie_players": int(analysis.loc[analysis["is_rookie_season"] == 1, "player_id"].nunique()),
            "drafted_player_seasons": int((analysis["is_drafted"] == 1).sum()),
            "undrafted_player_seasons": int((analysis["is_drafted"] == 0).sum()),
            "missing_age_rows": missing_age,
            "teammate_quality_rows_missing": teammate_missing,
            "teammate_coverage_median": float(coverage.median()) if len(coverage) else None,
            "teammate_coverage_p05": float(coverage.quantile(0.05)) if len(coverage) else None,
            "teammate_coverage_p95": float(coverage.quantile(0.95)) if len(coverage) else None,
        }

    # 10. Season status and current-season caveat.
    season_dim = tables["seasons"]
    in_progress = season_dim.loc[season_dim["is_complete"] == 0, "season_label"].tolist()
    if in_progress:
        warnings.append(
            "In-progress season(s) included: "
            + ", ".join(in_progress)
            + ". Per-game and per-60 rates are based on partial-season samples."
        )

    # Informational summaries (useful when numbers look odd later).
    team_counts = (
        tables["teams"].loc[tables["teams"]["situation"] == "all"]
        .groupby("season")["team"].nunique().astype(int).to_dict()
    )
    line_rows = tables["lines"].groupby("season").size().astype(int).to_dict()
    complete_seasons = season_dim.loc[season_dim["is_complete"] == 1, "season_label"].tolist()

    warnings.extend(
        [
            "MoneyPuck assigns one team per player-season. Traded players have their "
            "full-season totals attached to one team (e.g. Mikko Rantanen 2024-25 is "
            "DAL with 82 GP); there are no team stints in this season-level data. "
            "Do not sum skater rows to recreate team scoring or infer in-season "
            "teammates for traded players.",
            "Line/pairing rows are 5-on-5 only. Coverage is much lower from 2019 onward "
            "than in earlier seasons, so linemate results are not comparable across "
            "all eras without accounting for the source's line-tracking threshold.",
            "Goalie wins and shutouts are not present in MoneyPuck's season summary; "
            "they require game-level data. Saves are derived as shots on goal against "
            "minus goals against.",
            "Rates are computed from totals without minimum-games filters. Apply your "
            "own games-played / ice-time threshold for any ranking or model.",
            "NHL draft picks are 1979-2026 from the official NHL.com API. Players not "
            "linked to a pick are treated as undrafted; this is usually correct, but a "
            "name/position/age edge case could be missed. "
            f"{details_meta.get('players', 0)} players were verified directly from NHL "
            "player landing data. Draft team is the drafting club "
            "and is not tied to modern franchise codes for historical picks.",
            "is_rookie_season is a proxy: first season after 2008-09 with >= 25 GP, "
            "fewer than 25 prior GP in this database, and age <= 26 on Oct 1. Players "
            "already established in 2008-09 are not flagged, and rare late-blooming or "
            "split-season cases may differ from the official Calder definition.",
        ]
    )
    for schema_warning in clean_data.schema_warnings:
        warnings.append(schema_warning)

    report = {
        "generated_at_utc": _utc_now(),
        "source": {
            "name": "MoneyPuck.com",
            "url": clean_data.manifest.get("source_url"),
            "updated_at": clean_data.manifest.get("source_updated_at"),
            "downloaded_at_utc": clean_data.manifest.get("downloaded_at_utc"),
            "credit": "Data source: MoneyPuck.com (free for non-commercial use).",
        },
        "seasons": {
            "covered": [int(s) for s in seasons],
            "first": seasons[0],
            "latest": seasons[-1],
            "complete": complete_seasons,
            "in_progress": in_progress,
        },
        "tables": {
            name: {
                "rows": int(len(tables[name])),
                "columns": int(len(tables[name].columns)),
            }
            for name in tables_for_report
        },
        "draft": draft_report,
        "analysis": analysis_report,
        "coercion_issues": clean_data.coercion_issues,
        "checks": checks,
        "warnings": warnings,
        "informational": {
            "teams_per_season": {str(k): v for k, v in team_counts.items()},
            "line_rows_per_season": {str(k): v for k, v in line_rows.items()},
            "line_member_count_anomalies": int(len(anomalies)),
        },
        "all_checks_passed": all(check["passed"] for check in checks),
    }
    return report


def write_report(report: dict, path: Path) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(report, indent=2) + "\n")
    tmp.replace(path)
