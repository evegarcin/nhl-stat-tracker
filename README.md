# NHL Stat Tracker

A local, reproducible pipeline that turns [MoneyPuck.com's](https://moneypuck.com/data.htm) season-summary downloads into a clean SQLite database for fantasy-hockey research: player career arcs, team context, and 5-on-5 linemate exposure.

**This repo is being built in chunks. Chunk 1 — scrape, clean, validate, and load the season-level data — is complete.**

> **Data credit:** All statistics come from **MoneyPuck.com**. Their data page says the data is free to use for non-commercial purposes and by journalists for ad-hoc use, and asks that MoneyPuck.com be clearly credited wherever it is used. This project is not affiliated with MoneyPuck or the NHL. If you use these numbers publicly, credit MoneyPuck.com.

---

## What chunk 1 does

- **Discovers** the download links directly from `https://moneypuck.com/data.htm`; it does not crawl other pages.
- **Downloads politely** — only four historical ZIP bundles (2008-09 through 2024-25), the two seasons not covered by those bundles (2025-26 and 2026-27), the player bio lookup, the data dictionary, and the update timestamp. That is 16 requests total on a cold run, with 2+ seconds of spacing (default 2.0s), retries, and backoff.
- **Caches raw files** under `data/raw/` with a SHA-256 manifest. Re-running the build with a valid cache makes **zero network requests**. `--refresh` re-downloads.
- **Cleans and validates** every dataset: consistent snake_case names, normalized team codes, typed numeric columns, primary keys, season coverage, and data-identity checks.
- **Builds SQLite** with normalized base tables, indexes, seven analysis-ready views, source metadata, and a validation report.

### Snapshot from the first build (2026-12-22)

| Output | Size |
| --- | ---: |
| `seasons` | 19 seasons (2008-09 → 2026-27) |
| `players` (bios) | 3,459 |
| `skater_seasons` | 85,515 rows = 17,103 player-seasons × 5 situations |
| `goalie_seasons` | 8,930 rows = 1,786 goalie-seasons × 5 situations |
| `team_seasons` | 2,930 rows = 586 team-seasons × 5 situations |
| `line_seasons` | 160,041 5-on-5 forward lines / defence pairings |
| `line_members` | 458,569 decoded player-line links |
| `data/nhl.db` | ~186 MB |
| `data/raw/` | ~40 MB |

MoneyPuck reported its data updated at **2026-12-22 06:51 ET** when this snapshot was downloaded. `2008-09` through `2025-26` are treated as complete; `2026-27` is **in progress** (39 games max per team at the time of download).

**Not included yet:** game-by-game logs, play-by-play/shot data, playoff data, or NHL edge/skating data. Those are deliberate next chunks.

---

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Download (first run only), clean, validate, and build data/nhl.db
python -m nhl_tracker build

# Force fresh raw data from MoneyPuck
python -m nhl_tracker build --refresh

# Slower request spacing or a custom output path
python -m nhl_tracker build --refresh --delay 3.0 --db data/nhl.db
```

Run it from the repository root. The command writes:

```text
data/
├── raw/                      # cached source files + manifest.json (gitignored)
├── nhl.db                    # SQLite database (gitignored)
└── clean_report.json         # validation checks, row counts, caveats (gitignored)
```

The raw data dictionary is saved at `data/raw/data_dictionary.csv` and is also linked from MoneyPuck's download page.

### Query it

```bash
sqlite3 -header -column data/nhl.db
```

```sql
SELECT player_name, team, age_at_season_start, games_played, points,
       points_per_game, power_play_points, on_ice_x_goals_pct
FROM skater_season_totals
WHERE season = 2025 AND games_played >= 40
ORDER BY points DESC
LIMIT 10;
```

`sql/example_queries.sql` has ready-to-run explorations: scoring leaders, a player's career arc, year-over-year jumps, young forwards, a player's most-used linemates, forward-line results, an exploratory teammate-scoring context metric, team ratings, and goalie leaders:

```bash
sqlite3 -header -column data/nhl.db < sql/example_queries.sql
```

From Python:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect("data/nhl.db")
df = pd.read_sql_query(
    """
    SELECT season_label, age_at_season_start AS age, games_played, points,
           points_per_game, power_play_points
    FROM skater_season_totals
    WHERE player_name = ? AND is_season_complete = 1
    ORDER BY season
    """,
    con,
    params=("Connor McDavid",),
)
```

---

## Database map

### Base tables

| Table | Grain | Unique key |
| --- | --- | --- |
| `skater_seasons` | player × season × situation | `(season, player_id, situation)` |
| `goalie_seasons` | goalie × season × situation | `(season, player_id, situation)` |
| `team_seasons` | team × season × situation | `(season, team, situation)` |
| `line_seasons` | 5-on-5 forward line or defence pairing × season × team | `(season, team, line_id, position)` |
| `line_members` | decoded player on a line | `(season, team, line_id, player_id)` |
| `players` | one row per NHL player id | `player_id` |
| `seasons` | one row per season | `season` |
| `metadata` | key/value provenance, credit, and caveats | `key` |

`situation` is one of:

- `all` — every game state combined (this is the season-total row)
- `5on5` — normal 5-on-5 play
- `5on4` — power play
- `4on5` — penalty kill
- `other` — two-man advantages, 4-on-3, empty net, etc.

`line_seasons` has only `5on5` rows. `position` is `line` (three forwards) or `pairing` (two defencemen).

The base tables keep **all** source stat columns, with a few cleanups:

- Names are snake_case: `I_F_xGoals` → `i_f_x_goals`, `OnIce_F_goals` → `on_ice_f_goals`, `xGoalsPercentage` → `x_goals_percentage`, `icetime`/`iceTime` → `ice_time` (seconds).
- Typos are fixed: `penality*` → `penalty*`, `penalities*` → `penalties*`, and `...FromxRebounds...` → `...from_x_rebounds...`.
- Team abbreviations are normalized: `L.A` → `LAK`, `N.J` → `NJD`, `T.B` → `TBL`, `S.J` → `SJS`. Historical `ATL`, `ARI`, and `UTA` remain their own team codes.
- Each table gets `season_label` (e.g. `2025-26`). `season` is the starting year: `2025` means 2025-26, `2026` means 2026-27.
- The team table's duplicate `name` / `team.1` / constant `position` columns are dropped. The historical bundle's misspelled and corrected penalty columns are merged into one pair.
- `line_id` is stored as **TEXT**. It is a concatenation of 7-digit NHL player IDs (`lineId`), so a forward line can be 21 digits — too big for SQLite's signed 64-bit `INTEGER`.

The raw MoneyPuck data dictionary explains the underlying stats. A few naming notes:

- `i_f_*` = individual "for" stats credited to the player; `on_ice_f_*` / `on_ice_a_*` = team stats while the player is on the ice, for/against.
- `i_f_points` = goals + primary assists + secondary assists.
- `i_f_x_goals` = individual expected goals; `on_ice_f_x_goals` / `on_ice_a_x_goals` = expected goals for/against while on the ice.
- For goalies: `on_goal` is shots on goal against (renamed from `ongoal`); `goals` is goals against; `x_goals` is expected goals against. Saves are derived as `on_goal - goals`.
- `players.team` and `players.position` come from MoneyPuck's player lookup and are not a historical team/position record. Use the season tables for season-specific team and position. `height_inches`, `birth_year` are derived from the bio fields.

### Analysis-ready views

| View | Grain | What it gives you |
| --- | --- | --- |
| `skater_season_totals` | player-season | Season totals (`situation = 'all'`) with goals, assists, points, PPG, shooting %, xG, goals above expected, points/60, PP usage and PP points, game score, and on-ice context (goals and xG for/against, xG%, Corsi%, Fenwick%). Also exact `age_at_season_start` (age on October 1). |
| `goalie_season_totals` | goalie-season | Games, ice time, goals against, shots on goal against, saves, save %, GAA, xG against, goals saved above expected, and xG against/60. |
| `team_season_totals` | team-season | xG for/against and xG%, Corsi%, Fenwick%, goals for/against/diff, per-game rates, shot attempts, PP goals, PK goals against, faceoff %, penalties, hits, takeaways, giveaways. |
| `line_combos` | line/pairing-season | Each 5-on-5 line/pairing with decoded player names, player count, ice time, xG%, Corsi%, Fenwick%, goals for/against. |
| `line_member_names` | player-line | Decoded `line_id` → `player_id`/`player_name`, with ordinal. |
| `skater_linemates` | player-line | `line_combos` expanded to one row per member, ready to self-join for teammate queries. |
| `forward_line_pairs` | forward-line pair | Unordered teammate pairs from forward lines (three pairs per three-man line), with shared line ice time and results. |

Rate formulas used in views:

- `points_per_60 = points × 3600 / ice_time` (all-situations ice time in seconds).
- `shooting_pct = goals / shots_on_goal`; `on_ice_shooting_pct = on_ice_goals_for / on_ice_shots_on_goal_for`.
- `goalie save_pct = 1 − goals_against / shots_on_goal_against`; `GAA = goals_against × 3600 / ice_time`.
- `goals_above_expected = individual goals − individual xG`; goalie `goals_saved_above_expected = xG against − goals against` (positive is good).
- `age_at_season_start` is calculated from `birth_date` as of October 1 of the season's starting year.

`sql/views.sql` contains the full definitions.

---

## Read these caveats before modeling

1. **Traded players do not have stint splits in the season tables.** MoneyPuck's season summary assigns one team per player-season. For example, Mikko Rantanen's 2024-25 row is `DAL`, 82 GP, 88 points — even though he played for Colorado and Carolina that season. Do **not** sum skater rows by team to recreate team scoring; use `team_season_totals`. Line rows can span multiple teams for a traded player (`2024` Rantanen lines appear under `COL`, `CAR`, and `DAL`), so do not naively join a player's single season-team row to all of their line rows.
2. **Line data is 5-on-5 only and its coverage changes sharply.** From 2019 onward there are roughly 2,400–3,200 line/pairing rows per season versus roughly 10,000–13,000 before then; this is a source-side coverage change, not a pipeline filter. Linemate comparisons across eras need care. Also apply minimum-ice-time thresholds — a player can appear on many low-time line combinations.
3. **A few forward-line rows encode only two player IDs.** Four historical rows (three in 2020, one in 2022) have a `lineId` with two IDs even though `lineName` lists three forwards. `line_members` stores the IDs that are actually encoded and never guesses a missing player from the hyphenated `lineName` (which also breaks on names like `Stützle`/hyphenated surnames). The build report lists them.
4. **2026-27 is in progress.** Always filter `is_season_complete = 1` for full-season comparisons, or label partial-season rates clearly. Even "complete" seasons include shortened years (2012-13 lockout, 2019-20 COVID, 2020-21), so per-game counting stats are not perfectly comparable across every season.
5. **Goalie wins and shutouts are not in this dataset.** MoneyPuck's season summary has games, ice time, shots against, goals against, saves, and xG against, but not wins, losses, or shutouts. Standard fantasy goalie categories like W/SO need game-level data.
6. **No minimum-games filter is applied in views.** Small samples produce extreme rates. Filter on `games_played` and/or ice time in your queries.
7. **xG and related metrics are MoneyPuck's model outputs**, not ground truth. They are best used as process/context signals alongside actual points, not as a standalone forecast.

The same warnings are written to `data/clean_report.json` by each build.

---

## What we can investigate next

Chunk 1 gives us the variables; chunk 2 should choose the questions. Strong candidates:

- **Long-term player trends:** age curves for points/60 and PP points, with playing-time changes separated from efficiency changes (on-ice shooting %, individual shooting %, xG).
- **Do teammates drive point changes?** Use `forward_line_pairs` / `skater_linemates` to test whether year-over-year point jumps are associated with changes in linemate quality (teammate points/60, on-ice xG%, PP usage) versus the player's own shot generation and finishing.
- **Teammate-adjusted production:** an ice-time-weighted teammate scoring context, plus a residual "points above what linemates and PP time would predict" — a candidate fantasy buy-low/sell-high signal.
- **Role/opportunity features:** PP ice time per game, PP points share, on-ice xG share, offensive-zone starts (available in the full base table), game score.
- **Team stats:** which teams inflate or suppress skater production, and how stable that is year to year.
- **Fantasy scoring:** map league categories (G, A, PPP, SOG, hits, blocks/PIM, goalie cats) onto the available fields and identify gaps. Add game-by-game data when goalie wins/shutouts, streaks, or per-game consistency are needed.

Before building models, decide on a minimum-games threshold, how to handle shortened seasons, whether to include the in-progress season in trends, and how to treat traded players/linemate stints.

---

## Project layout

```text
nhl_tracker/
├── sources.py       # parse data.htm, choose bundles vs. per-season files
├── download.py      # polite cached downloader + content validation
├── clean.py         # schema normalization, typing, key checks, line decoding
├── validation.py    # checks + clean_report.json
├── database.py      # SQLite writer, indexes, metadata, atomic replace
└── cli.py           # python -m nhl_tracker build
sql/
├── views.sql        # analysis views
└── example_queries.sql
tests/               # offline unit + synthetic-database tests
```

### Tests

```bash
python -m pytest -q
```

The 20 tests are offline: they cover download-plan discovery, cleaning edge cases (including oversized `lineId` handling and the 5-situation rule), and all SQL views against a small synthetic database. They do not re-download MoneyPuck data; if `data/raw/data.htm` exists from a real build, one extra test also checks the saved page still parses.
