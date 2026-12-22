"""Generate the breakout / rookie Markdown report from the built SQLite database."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

DRAFT_TIER_ORDER = [
    "Top 3",
    "Top 10",
    "Rest of 1st",
    "2nd-3rd",
    "4th-7th",
    "8th+",
    "Undrafted",
]
ROOKIE_MIN_GP = 40
BREAKOUT_MIN_GP = 50
BREAKOUT_MIN_PREV_GP = 40
BREAKOUT_MAX_AGE = 25
BREAKOUT_AGE_CUTOFF = 25  # kept as a named constant for the methodology text


def _md(value) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)) or pd.isna(value):
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "_No rows matched the criteria._\n"
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    lines.extend("| " + " | ".join(row) + " |" for row in rows)
    return "\n".join(lines) + "\n"


def _f(value, digits: int = 2, suffix: str = "") -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):.{digits}f}{suffix}"


def _pct(value, digits: int = 1) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value) * 100:.{digits}f}%"


def _signed(value, digits: int = 2, suffix: str = "") -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):+.{digits}f}{suffix}"


def _transition(prev, cur, digits: int = 2, suffix: str = "") -> str:
    parts = []
    parts.append("—" if prev is None or pd.isna(prev) else f"{float(prev):.{digits}f}{suffix}")
    parts.append("—" if cur is None or pd.isna(cur) else f"{float(cur):.{digits}f}{suffix}")
    return " → ".join(parts)


def _get_metadata(con: sqlite3.Connection) -> dict[str, str]:
    return {
        str(row[0]): str(row[1])
        for row in con.execute("SELECT key, value FROM metadata").fetchall()
    }


def _latest_complete_season(con: sqlite3.Connection) -> tuple[int, str]:
    row = con.execute(
        "SELECT season, season_label FROM seasons WHERE is_complete = 1 "
        "ORDER BY season DESC LIMIT 1"
    ).fetchone()
    if row is None:
        raise RuntimeError("No complete seasons found in seasons table")
    return int(row[0]), str(row[1])


def _fmt_delta_seconds_per_game(value) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value) / 60.0:+.2f}"


def _tier_table(frame: pd.DataFrame, tier_col: str = "draft_tier") -> pd.DataFrame:
    rows = []
    for tier in DRAFT_TIER_ORDER:
        group = frame.loc[frame[tier_col] == tier]
        if group.empty:
            continue
        best = group.sort_values("points_per_game", ascending=False).iloc[0]
        rows.append(
            {
                "draft_tier": tier,
                "rookies": int(len(group)),
                "avg_gp": float(group["games_played"].mean()),
                "avg_age": float(group["age_at_season_start"].mean()),
                "avg_ppg": float(group["points_per_game"].mean()),
                "median_ppg": float(group["points_per_game"].median()),
                "avg_pp_toi": float(group["power_play_ice_time_per_game"].mean()),
                "best_ppg": float(best["points_per_game"]),
                "best_player": best["player_name"],
                "best_season": best["season_label"],
            }
        )
    return pd.DataFrame(rows)


def _mean_or_none(series: pd.Series):
    valid = series.dropna()
    return float(valid.mean()) if len(valid) else None


def build_insights_markdown(
    db_path: Path, *, season: int | None = None, top_n: int = 15
) -> tuple[str, dict]:
    """Return (markdown_text, summary) from an existing SQLite database."""
    con = sqlite3.connect(db_path)
    try:
        metadata = _get_metadata(con)
        latest_season, latest_label = _latest_complete_season(con)
        if season is None:
            use_season, use_label = latest_season, latest_label
        else:
            row = con.execute(
                "SELECT season, season_label FROM seasons WHERE season = ?", (int(season),)
            ).fetchone()
            if row is None:
                raise ValueError(f"Season {season} is not in the database")
            use_season, use_label = int(row[0]), str(row[1])

        in_progress = metadata.get("in_progress_seasons", "none")

        breakout_all = pd.read_sql_query(
            """
            SELECT *
            FROM player_season_analysis
            WHERE season = ?
              AND is_season_complete = 1
              AND games_played >= ?
              AND prev_games_played >= ?
              AND age_at_season_start <= ?
            ORDER BY points_per_game_change DESC, points DESC
            """,
            con,
            params=(use_season, BREAKOUT_MIN_GP, BREAKOUT_MIN_PREV_GP, BREAKOUT_MAX_AGE),
        )
        breakout_top = breakout_all.head(top_n)
        driver_cols = [
            ("PP ice time / GP", "power_play_ice_time_per_game_change"),
            ("Teammate PPG", "teammate_ppg_change"),
            ("Own shooting %", "shooting_pct_change"),
            ("On-ice xG%", "on_ice_x_goals_pct_change"),
            ("Ice time / GP", "ice_time_per_game_change"),
        ]
        correlations = []
        for label, column in driver_cols:
            subset = breakout_all[[column, "points_per_game_change"]].dropna()
            corr = (
                float(subset[column].corr(subset["points_per_game_change"]))
                if len(subset) >= 10 and subset[column].nunique() > 1
                else None
            )
            correlations.append({"driver": label, "correlation": corr, "n": int(len(subset))})

        tier_breakouts = []
        for tier in DRAFT_TIER_ORDER:
            group = breakout_all.loc[breakout_all["draft_tier"] == tier]
            if group.empty:
                continue
            tier_breakouts.append(
                {
                    "draft_tier": tier,
                    "count": int(len(group)),
                    "avg_ppg_change": float(group["points_per_game_change"].mean()),
                    "median_ppg_change": float(group["points_per_game_change"].median()),
                    "avg_pp_toi_change": _mean_or_none(
                        group["power_play_ice_time_per_game_change"]
                    ),
                    "avg_teammate_ppg_change": _mean_or_none(group["teammate_ppg_change"]),
                }
            )

        rookies_all = pd.read_sql_query(
            """
            SELECT *
            FROM rookie_seasons
            WHERE is_season_complete = 1
            ORDER BY points_per_game DESC, points DESC
            """,
            con,
        )
        rookies_qual = rookies_all.loc[
            rookies_all["games_played"] >= ROOKIE_MIN_GP
        ].copy()
        rookies_top = rookies_qual.sort_values(
            ["points_per_game", "points"], ascending=False
        ).head(top_n)
        rookie_tiers = _tier_table(rookies_qual)
        undrafted_rookies = (
            rookies_qual.loc[rookies_qual["draft_tier"] == "Undrafted"]
            .sort_values(["points_per_game", "points"], ascending=False)
            .head(8)
        )

        draft_summary = con.execute(
            """
            SELECT
                COUNT(*) AS picks,
                SUM(CASE WHEN player_id IS NOT NULL THEN 1 ELSE 0 END) AS matched_picks,
                MIN(draft_year) AS first_draft_year,
                MAX(draft_year) AS last_draft_year
            FROM draft_picks
            """
        ).fetchone()
        analysis_summary = con.execute(
            """
            SELECT
                COUNT(*) AS rows,
                SUM(CASE WHEN is_drafted = 1 THEN 1 ELSE 0 END) AS drafted_rows,
                SUM(CASE WHEN is_drafted = 0 THEN 1 ELSE 0 END) AS undrafted_rows
            FROM player_season_analysis
            """
        ).fetchone()
        rookie_count = int(len(rookies_all))
    finally:
        con.close()

    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines: list[str] = []
    lines.append(f"# Breakout & Rookie Report — through {use_label}")
    lines.append("")
    lines.append(
        f"Generated {now} from `data/nhl.db` (snapshot source: MoneyPuck.com, "
        f"updated {metadata.get('source_updated_at', 'unknown')}; draft picks: "
        f"NHL.com official API, {draft_summary[2]}–{draft_summary[3]}). "
        + (
            f"The in-progress season ({in_progress}) is excluded from full-season leaderboards."
            if in_progress != "none"
            else "All seasons in the database are complete."
        )
    )
    lines.append("")
    lines.append(
        "**Data credit:** MoneyPuck.com (season stats and 5-on-5 lines) and NHL.com "
        "(draft picks). This is descriptive analysis, not a projection model or causal claim."
    )
    lines.append("")

    # ---------------------------------------------------------------- breakouts
    lines.append(f"## 1. Breakout seasons — {use_label}")
    lines.append("")
    lines.append(
        f"**Qualifier:** age ≤ {BREAKOUT_AGE_CUTOFF} on Oct 1 of the season, at least "
        f"{BREAKOUT_MIN_GP} GP in {use_label}, and at least {BREAKOUT_MIN_PREV_GP} GP in the "
        f"prior season. Sorted by increase in points per game (PPG). "
        f"{len(breakout_all)} skaters qualified."
    )
    lines.append("")
    breakout_rows = []
    for row in breakout_top.itertuples(index=False):
        breakout_rows.append(
            [
                _md(row.player_name),
                _md(row.team),
                _md(row.age_at_season_start),
                _md(row.draft_label),
                _transition(row.prev_games_played, row.games_played, 0),
                _transition(row.prev_points, row.points, 0),
                f"{_transition(row.prev_points_per_game, row.points_per_game, 2)} "
                f"({_signed(row.points_per_game_change, 2)})",
                _transition(
                    row.prev_power_play_ice_time_per_game / 60.0,
                    row.power_play_ice_time_per_game / 60.0,
                    2,
                ),
                _transition(
                    row.prev_teammate_ppg_weighted,
                    row.teammate_ppg_weighted,
                    2,
                ),
                f"{_pct(row.prev_shooting_pct)} → {_pct(row.shooting_pct)}",
                f"{_pct(row.prev_on_ice_x_goals_pct)} → {_pct(row.on_ice_x_goals_pct)}",
            ]
        )
    lines.append(
        _table(
            [
                "Player",
                "Team",
                "Age",
                "Draft",
                "GP (prev → cur)",
                "Pts (prev → cur)",
                "PPG (prev → cur, Δ)",
                "PP TOI/GP (min)",
                "Teammate PPG",
                "Shooting %",
                "On-ice xG%",
            ],
            breakout_rows,
        )
    )
    lines.append("")
    lines.append("### What moved with the PPG jump?")
    lines.append("")
    lines.append(
        "Pearson correlation across all qualified skaters between each change variable "
        "and the change in points per game. Descriptive only — these drivers overlap "
        "(for example, more PP time and better linemates often arrive together)."
    )
    lines.append("")
    lines.append(
        _table(
            ["Change variable (current − prior)", "Correlation with ΔPPG", "n"],
            [
                [
                    _md(item["driver"]),
                    _signed(item["correlation"], 2) if item["correlation"] is not None else "—",
                    str(item["n"]),
                ]
                for item in correlations
            ],
        )
    )
    lines.append("")
    if len(breakout_all):
        lines.append(
            f"Across the {len(breakout_all)} qualifiers, average PPG change was "
            f"{_signed(float(breakout_all['points_per_game_change'].mean()), 3)}; "
            f"the top {len(breakout_top)} averaged "
            f"{_signed(float(breakout_top['points_per_game_change'].mean()), 3)}. "
            "Use the driver table above to see whether those jumps look opportunity-driven "
            "(PP time / linemates) or efficiency-driven (shooting / on-ice xG)."
        )
    lines.append("")
    lines.append("### Breakout qualifiers by draft tier")
    lines.append("")
    lines.append(
        _table(
            [
                "Draft tier",
                "Breakout qualifiers",
                "Avg ΔPPG",
                "Median ΔPPG",
                "Avg ΔPP TOI/GP (min)",
                "Avg ΔTeammate PPG",
            ],
            [
                [
                    _md(item["draft_tier"]),
                    str(item["count"]),
                    _signed(item["avg_ppg_change"], 3),
                    _signed(item["median_ppg_change"], 3),
                    _fmt_delta_seconds_per_game(item["avg_pp_toi_change"]),
                    _signed(item["avg_teammate_ppg_change"], 3),
                ]
                for item in tier_breakouts
            ],
        )
    )
    lines.append("")

    # ----------------------------------------------------------------- rookies
    lines.append("## 2. Rookie seasons since 2008-09")
    lines.append("")
    lines.append(
        "**Rookie proxy:** first season after 2008-09 with at least 25 GP, fewer than "
        "25 prior GP in this database, and age 26 or younger on Oct 1. Players already "
        "established in 2008-09 are not flagged; the age cap filters out veterans who "
        "first appear later in the data. Leaderboards below require at least "
        f"{ROOKIE_MIN_GP} GP in the rookie season for a fair comparison. "
        f"{rookie_count} rookie seasons are flagged in total; {len(rookies_qual)} meet the GP cutoff."
    )
    lines.append("")
    lines.append(f"### Top {len(rookies_top)} rookie scoring seasons (min {ROOKIE_MIN_GP} GP)")
    lines.append("")
    rookie_rows = []
    for row in rookies_top.itertuples(index=False):
        rookie_rows.append(
            [
                _md(row.player_name),
                _md(row.season_label),
                _md(row.team),
                _md(row.age_at_season_start),
                _md(row.draft_label),
                _md(int(row.games_played)),
                _md(int(row.points)),
                _f(row.points_per_game, 2),
                _md(int(row.power_play_points)),
                _f(row.power_play_ice_time_per_game / 60.0, 2),
                _f(row.teammate_ppg_weighted, 2),
            ]
        )
    lines.append(
        _table(
            [
                "Player",
                "Season",
                "Team",
                "Age",
                "Draft",
                "GP",
                "Pts",
                "PPG",
                "PP Pts",
                "PP TOI/GP (min)",
                "Teammate PPG",
            ],
            rookie_rows,
        )
    )
    lines.append("")
    lines.append(f"### Rookie seasons by draft tier (min {ROOKIE_MIN_GP} GP)")
    lines.append("")
    lines.append(
        "Draft tier compares where players were selected; it is not a projection. "
        "Later-round and undrafted rookies who make the NHL are already a selected group."
    )
    lines.append("")
    lines.append(
        _table(
            [
                "Draft tier",
                "Rookies",
                "Avg GP",
                "Avg age",
                "Avg PPG",
                "Median PPG",
                "Avg PP TOI/GP (min)",
                "Best rookie PPG",
            ],
            [
                [
                    _md(row.draft_tier),
                    str(row.rookies),
                    _f(row.avg_gp, 1),
                    _f(row.avg_age, 1),
                    _f(row.avg_ppg, 3),
                    _f(row.median_ppg, 3),
                    _f(row.avg_pp_toi / 60.0, 2),
                    f"{_md(row.best_player)} ({_md(row.best_season)}): {_f(row.best_ppg, 2)}",
                ]
                for row in rookie_tiers.itertuples(index=False)
            ],
        )
    )
    lines.append("")
    if not undrafted_rookies.empty:
        lines.append("### Best undrafted rookie seasons")
        lines.append("")
        lines.append(
            _table(
                ["Player", "Season", "Team", "Age", "GP", "Pts", "PPG", "PP TOI/GP (min)"],
                [
                    [
                        _md(r.player_name),
                        _md(r.season_label),
                        _md(r.team),
                        _md(r.age_at_season_start),
                        _md(int(r.games_played)),
                        _md(int(r.points)),
                        _f(r.points_per_game, 2),
                        _f(r.power_play_ice_time_per_game / 60.0, 2),
                    ]
                    for r in undrafted_rookies.itertuples(index=False)
                ],
            )
        )
        lines.append("")

    # ---------------------------------------------------------------- method
    lines.append("## Methodology & caveats")
    lines.append("")
    lines.append(
        f"- **Breakout sample:** latest complete season through {use_label}; age ≤ "
        f"{BREAKOUT_AGE_CUTOFF}; ≥ {BREAKOUT_MIN_GP} GP in the current season; ≥ "
        f"{BREAKOUT_MIN_PREV_GP} GP in the immediately preceding season. "
        "ΔPPG is current minus prior. No minimum threshold on the size of the jump is imposed."
    )
    lines.append(
        "- **Teammate PPG:** for forwards, the ice-time-weighted average points per game "
        "of the other two forwards on each tracked 5-on-5 line; for defencemen, the other "
        "defenceman on each tracked pairing. It is a context proxy, not a causal estimate. "
        "Coverage varies by season and player; check `teammate_coverage_pct` in "
        "`player_season_analysis` before trusting a large change."
    )
    lines.append(
        "- **Rookie flag:** first season after 2008-09 with ≥ 25 GP, < 25 prior GP in "
        "this database, and age ≤ 26 on Oct 1. This is a transparent proxy, not the "
        "official Calder eligibility determination; it cannot identify players who were "
        "already veterans in 2008-09, and a few late-blooming or returning players may "
        "differ from official rookie status."
    )
    lines.append(
        "- **Draft data:** NHL.com official API picks for "
        f"{draft_summary[2]}–{draft_summary[3]} ({draft_summary[0]:,} picks; "
        f"{draft_summary[1]:,} linked to a MoneyPuck player). Unlinked players are treated "
        "as undrafted. `match_method` on `draft_picks` shows how each link was made."
    )
    lines.append(
        "- **Season tables use one team per player-season.** Traded players' totals sit "
        "with one team; line rows can span teams. See the README's caveats before using "
        "team-level teammate conclusions for traded players."
    )
    lines.append(
        "- **No projection:** this report identifies historical breakouts and rookie "
        "comparisons. It does not forecast future points or account for injuries, role "
        "changes not captured by the data, or regression to the mean."
    )
    lines.append("")

    markdown = "\n".join(lines)
    summary = {
        "season": use_season,
        "season_label": use_label,
        "breakout_qualifiers": int(len(breakout_all)),
        "top_breakout": breakout_top["player_name"].iloc[0] if len(breakout_top) else None,
        "rookie_seasons_total": rookie_count,
        "rookie_qualifiers": int(len(rookies_qual)),
        "top_rookie": rookies_top["player_name"].iloc[0] if len(rookies_top) else None,
        "draft_picks": int(draft_summary[0]),
        "draft_matched_picks": int(draft_summary[1]),
        "analysis_rows": int(analysis_summary[0]),
    }
    return markdown, summary


def write_insights_report(
    db_path: Path, out_path: Path, *, season: int | None = None, top_n: int = 15
) -> dict:
    """Build the Markdown report and write it atomically."""
    markdown, summary = build_insights_markdown(Path(db_path), season=season, top_n=top_n)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_path.with_name(out_path.name + ".tmp")
    tmp.write_text(markdown)
    tmp.replace(out_path)
    summary["report_path"] = str(out_path)
    return summary
