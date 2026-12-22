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

    # 8. Season status and current-season caveat.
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
            for name in (
                "seasons",
                "players",
                "skaters",
                "goalies",
                "teams",
                "lines",
                "line_members",
            )
        },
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
