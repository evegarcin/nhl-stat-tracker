# NHL Stat Tracker

A local, reproducible pipeline that turns [MoneyPuck.com](https://moneypuck.com/data.htm) season data and [NHL.com](https://www.nhl.com/) draft data into a clean SQLite database for fantasy-hockey research: player career arcs, teammate context, draft pedigree, breakouts, and rookie-season comparisons.

**Built in chunks. Chunks 1–2 are complete:**

1. **Chunk 1 — MoneyPuck pipeline:** scrape, clean, validate, and load season-level skater/goalie/team/line data.
2. **Chunk 2 — analysis + draft context:** NHL draft picks matched to MoneyPuck players, targeted NHL player-detail enrichment, a `player_season_analysis` table, and a generated breakout/rookie report.

> **Data credits:** Season stats, expected goals, and 5-on-5 line/pair data come from **MoneyPuck.com** (free for non-commercial use; credit MoneyPuck.com wherever the data is shown). Draft picks and player-detail enrichment come from the **official NHL.com API** (`api-web.nhle.com`). This project is not affiliated with MoneyPuck, NHL.com, or the NHL.

---

## What is included

### MoneyPuck season data

- Discovers download links directly from `https://moneypuck.com/data.htm`; it does not crawl other pages.
- Downloads four historical ZIP bundles (2008-09 → 2024-25), the two seasons not covered by them (2025-26 and 2026-27), bios, the data dictionary, and the update timestamp: **16 requests** on a cold run, with 2s spacing, retries, and backoff.
- Caches raw files under `data/raw/` with SHA-256 manifests. A repeat build with a valid cache makes **zero network requests**.

### NHL.com draft data + enrichment

- Downloads official NHL draft picks for **1979–2026** (48 draft classes, 11,291 picks) from `https://api-web.nhle.com/v1/draft/picks/{year}/all`, cached under `data/raw/nhl_draft/`.
- Matches picks to MoneyPuck's NHL player IDs. The draft feed has names but no player IDs, so matching uses name normalization (including MoneyPuck's dropped-accent spellings), position, draft age, country, and size, with the NHL player endpoint used as the authority for missing-bio and ambiguous cases.
- Fetches the official NHL player landing JSON for **134 targeted players**: the 113 MoneyPuck bios missing birth dates plus 21 ambiguous draft names. This fills every missing birth date (3,459 / 3,459 now have one) and gives an authoritative drafted/undrafted answer for hard cases. Cached under `data/raw/nhl_players/`.
- **2,721 MoneyPuck players** are linked to a draft pick (`name_exact`: 2,626; `nhl_api_player`: 83; `name_variant`: 9; `name_spelling`: 3); 51 of the enriched players were verified undrafted. Unlinked players are treated as undrafted.

### Analysis table and report

- **`player_season_analysis`**: 17,103 skater-seasons with age, draft pedigree, points/60, power-play usage/share, shooting/finishing, on-ice xG context, 5-on-5 teammate quality, prior-season changes, and rookie flags.
- **`reports/breakout_rookie_report.md`**: generated from SQLite. Covers breakout seasons in the latest complete season, what moved with those jumps, draft-tier comparisons, top rookie seasons, and rookie outcomes by draft tier.
- **31 validation checks**, including draft key uniqueness, one pick per player, analysis-table grain, draft consistency, and teammate coverage.

### Snapshot from the latest build (2026-12-22)

| Output | Rows / size |
| --- | ---: |
| `seasons` | 19 seasons (2008-09 → 2026-27) |
| `players` (bios) | 3,459 |
| `skater_seasons` | 85,515 (17,103 player-seasons × 5 situations) |
| `goalie_seasons` | 8,930 |
| `team_seasons` | 2,930 |
| `line_seasons` | 160,041 5-on-5 forward lines / defence pairings |
| `line_members` | 458,569 decoded player-line links |
| `draft_picks` | 11,291 picks (2,721 linked to MoneyPuck players) |
| `nhl_player_details` | 134 targeted player lookups |
| `player_season_analysis` | 17,103 |
| `data/nhl.db` | ~200 MB |
| `data/raw/` | ~51 MB |

MoneyPuck's data timestamp at this snapshot was **2026-12-22 06:51 ET**. `2008-09` through `2025-26` are treated as complete; `2026-27` is **in progress** and is excluded from the report's full-season leaderboards.

**Still not included:** game-by-game logs, play-by-play/shot data, playoff data, or goalie wins/shutouts. Those are later chunks.

---

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Full build: cached sources -> SQLite -> reports/breakout_rookie_report.md
python -m nhl_tracker build

# Force fresh downloads (MoneyPuck + NHL draft + NHL player details)
python -m nhl_tracker build --refresh

# Regenerate only the Markdown report from the existing database
python -m nhl_tracker report
python -m nhl_tracker report --season 2024 --top 20

# Request spacing / custom paths
python -m nhl_tracker build --refresh --delay 2.5 --nhl-delay 1.5 --db data/nhl.db
```

Run from the repository root. A **cold** build makes about 200 small requests (16 MoneyPuck, 48 draft classes, 134 player details) and takes a few minutes with the default spacing; it is then cached. A cached rebuild takes roughly 15 seconds. Failed/rate-limited requests are retried with backoff, and NHL player lookups that repeatedly fail are recorded as unavailable rather than retried forever.

### Outputs

```text
data/
├── raw/                          # MoneyPuck, nhl_draft/, nhl_players/ caches (gitignored)
├── nhl.db                        # SQLite database (gitignored)
└── clean_report.json             # validation checks, counts, caveats (gitignored)
reports/
└── breakout_rookie_report.md     # generated analysis report
```

### Query it

```bash
sqlite3 -header -column data/nhl.db
```

```sql
SELECT player_name, team, age_at_season_start, draft_label, games_played, points,
       points_per_game, points_per_60, teammate_ppg_weighted, top_teammate_name
FROM player_season_analysis
WHERE season = 2025 AND games_played >= 50
ORDER BY points_per_game DESC
LIMIT 10;
```

`sql/example_queries.sql` now has 15 ready-to-run queries, including breakout seasons, rookie leaderboards, draft-tier comparisons, teammate context, team ratings, and goalie leaders:

```bash
sqlite3 -header -column data/nhl.db < sql/example_queries.sql
```

From Python:

```python
import sqlite3
import pandas as pd

con = sqlite3.connect("data/nhl.db")
arc = pd.read_sql_query(
    """
    SELECT season_label, age_at_season_start AS age, team, draft_label, games_played AS gp,
           points, points_per_game AS ppg, points_per_60,
           power_play_ice_time_per_game / 60.0 AS pp_min,
           teammate_ppg_weighted, top_teammate_name, teammate_coverage_pct
    FROM player_season_analysis
    WHERE player_name = ? AND is_season_complete = 1
    ORDER BY season
    """,
    con,
    params=("Connor McDavid",),
)
```

---

## What the report currently says (2025-26 snapshot)

The report is generated from the database; these are the headline numbers from the 2026-12-22 build. They are **descriptive**, not projections.

- **Breakout qualifiers:** 126 skaters were age ≤ 25 on Oct 1, played ≥ 50 GP in 2025-26, and had ≥ 40 GP in 2024-25.
- **Biggest PPG jumps:** Macklin Celebrini (0.90 → 1.40, +0.50), Cutter Gauthier (+0.38), Leo Carlsson (+0.38), Evan Bouchard (+0.34), Mattias Samuelsson (+0.30).
- **What moved with ΔPPG across those 126 qualifiers:** ice time/GP (+0.56 correlation), own shooting % (+0.54), teammate PPG (+0.47), PP ice time/GP (+0.46), on-ice xG% (+0.32). These drivers overlap; the report shows each player's specific mix.
- **Top rookie scoring seasons (min 40 GP, 2008-09 → 2025-26):** Connor McDavid 2015-16 (1.07 PPG), Mathew Barzal 2017-18 (1.04), Artemi Panarin 2015-16 (0.96), Elias Pettersson 2018-19 (0.93), Kirill Kaprizov 2020-21 (0.93).
- **Rookie seasons by draft tier (min 40 GP):** Top 3 picks averaged 0.547 PPG (49 rookies); Top 10 0.439 (85); rest of 1st round 0.371 (171); 2nd–3rd 0.305 (235); 4th–7th 0.297 (204); undrafted 0.292 (112). Later-round/undrafted players who reach the NHL are already a selected group, so this is not a draft-hit-rate study.

The full tables, including each player's prior season, PP role, teammate quality, shooting, and on-ice xG changes, are in `reports/breakout_rookie_report.md`.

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
| `players` | one row per NHL player id (bios) | `player_id` |
| `draft_picks` | one row per NHL draft pick (1979–2026) | `(draft_year, overall_pick)`; `player_id` nullable/unique |
| `nhl_player_details` | targeted NHL.com player lookups | `player_id` |
| `player_season_analysis` | one row per skater-season | `(season, player_id)` |
| `seasons` | one row per season | `season` |
| `metadata` | key/value provenance, credit, definitions, and caveats | `key` |

`situation` is `all`, `5on5`, `5on4` (power play), `4on5` (penalty kill), or `other`. `line_seasons` has only `5on5` rows; `position` is `line` (three forwards) or `pairing` (two defencemen).

The MoneyPuck tables keep all source stat columns with cleanups:

- Snake_case names: `I_F_xGoals` → `i_f_x_goals`, `OnIce_F_goals` → `on_ice_f_goals`, `xGoalsPercentage` → `x_goals_percentage`, `icetime`/`iceTime` → `ice_time` (seconds).
- Typos fixed: `penality*` → `penalty*`, `penalities*` → `penalties*`, `...FromxRebounds...` → `...from_x_rebounds...`.
- Team abbreviations normalized: `L.A` → `LAK`, `N.J` → `NJD`, `T.B` → `TBL`, `S.J` → `SJS`. Historical `ATL`, `ARI`, `UTA` remain their own codes.
- `season` is the starting year (`2025` = 2025-26; `2026` = 2026-27); each table gets `season_label`, and `seasons` carries `status` / `is_complete`.
- `line_id` is **TEXT**: it is a concatenation of 7-digit NHL player IDs (21 digits for a forward line, 14 for a pairing), larger than SQLite's signed 64-bit integer.
- For goalies, `on_goal` is shots on goal against (raw `ongoal`); saves are derived as `on_goal - goals`.

#### Draft tables

`draft_picks` columns: `draft_year`, `round`, `pick_in_round`, `overall_pick`, `team_abbrev`, `team_name`, `team_pick_history`, `player_name`, `first_name`, `last_name`, `name_key`, `position_code`, `country_code`, `height_inches`, `weight_lbs`, `amateur_league`, `amateur_club`, `player_id`, `match_method`.

`match_method` is one of:

- `nhl_api_player` — linked from the NHL player endpoint's own `draftDetails` (83 players, authoritative).
- `name_exact` — unique/scored full-name match after accent normalization, including MoneyPuck's dropped-letter spellings (e.g. `Juraj Slafkovsk` ↔ `Juraj Slafkovský`).
- `name_variant` — conservative nickname/spelling match (e.g. Mitch ↔ Mitchell, Mathew ↔ Matthew).
- `name_spelling` — transliteration/dropped-vowel surname match (e.g. `Jesse Ylnen` ↔ `Jesse Ylonen`, `Anton Silaev` ↔ `Anton Silayev`).

Ambiguous same-name cases are never guessed: they are fetched from the NHL player endpoint, which either links the player or confirms undrafted status. `draft_picks.player_id` is NULL for picks that do not correspond to a MoneyPuck player. `player_draft` is the compact view of linked players.

`nhl_player_details` is a targeted set, not a full player dimension: it contains the players looked up from `https://api-web.nhle.com/v1/player/{player_id}/landing` (missing bios + ambiguous draft matches), with birth date/country, position, height, weight, handedness, and draft details.

### `player_season_analysis` (skaters only, one row per player-season)

Built by Python (`nhl_tracker/analysis.py`) and stored as a table for fast SQL.

- **Identity / season:** `season`, `season_label`, `season_status`, `is_season_complete`, `player_id`, `player_name`, `team`, `position`, `age_at_season_start` (exact age on Oct 1), `birth_year`.
- **Draft:** `is_drafted`, `draft_year`, `draft_round`, `draft_overall_pick`, `draft_team_abbrev`, `draft_team_name`, `draft_position_code`, `draft_country_code`, `draft_amateur_league`, `draft_amateur_club`, `draft_tier` (`Top 3`, `Top 10`, `Rest of 1st`, `2nd-3rd`, `4th-7th`, `8th+`, `Undrafted`), `draft_label` (e.g. `2015 R1 #1`), `age_at_draft_year`, `years_since_draft`.
- **Scoring / individual:** `games_played`, `goals`, `assists`, `primary_assists`, `secondary_assists`, `points`, `shots_on_goal`, `shooting_pct`, `x_goals`, `goals_above_expected`, `game_score`, `game_score_per_game`, `ice_time_seconds`, `ice_time_per_game`.
- **Rates:** `points_per_game`, `goals_per_game`, `assists_per_game`, `points_per_60`, `goals_per_60`, `assists_per_60`, `primary_points_per_60`, `shots_per_60`, `x_goals_per_60`, `goals_above_expected_per_60`.
- **Power play / role:** `power_play_ice_time_seconds`, `power_play_ice_time_per_game`, `power_play_time_share` (player's 5-on-4 ice time / team's 5-on-4 ice time), `power_play_points`, `power_play_goals`, `power_play_assists`, `power_play_points_per_game`, `power_play_points_per_60`, `power_play_points_share`, `non_power_play_points`, `non_power_play_points_per_game`.
- **On-ice context:** `on_ice_goals_for`, `on_ice_goals_against`, `on_ice_x_goals_for`, `on_ice_x_goals_against`, `on_ice_x_goals_pct`, `on_ice_corsi_pct`, `on_ice_fenwick_pct`, `on_ice_shooting_pct`, and per-60 versions.
- **Teammate quality (5-on-5):** `teammate_unit` (`forward_line` or `defense_pairing`), `teammate_ppg_weighted`, `teammate_points_per_60_weighted`, `teammate_pp_ppg_weighted`, `top_teammate_name`, `top_teammate_shared_minutes`, `top_teammate_points_per_game`, `tracked_teammate_5v5_minutes`, `teammate_coverage_pct`.
- **Prior season / changes (only when the immediately previous season exists):** `prev_season_label`, `prev_games_played`, `prev_points`, `prev_points_per_game`, `prev_points_per_60`, `prev_power_play_ice_time_per_game`, `prev_power_play_points_per_game`, `prev_ice_time_per_game`, `prev_shooting_pct`, `prev_on_ice_x_goals_pct`, `prev_teammate_ppg_weighted`, `prev_teammate_coverage_pct`, `points_change`, `points_per_game_change`, `points_per_60_change`, `power_play_ice_time_per_game_change`, `power_play_points_per_game_change`, `ice_time_per_game_change`, `shooting_pct_change`, `on_ice_x_goals_pct_change`, `teammate_ppg_change`, `teammate_coverage_pct_change`.
- **Experience / rookie:** `career_season_index`, `prior_games_played`, `is_first_season_in_data`, `is_rookie_season`, `rookie_season`, `rookie_season_label`, `seasons_since_rookie`.

#### How teammate quality is calculated

For every tracked 5-on-5 unit the player appears on:

1. Forwards use `line` rows (other two forwards); defencemen use `pairing` rows (the other defenceman).
2. For each unit, average the other member(s)' season points per game (and points/60, PP points per game).
3. Average across the player's units, weighted by the unit's 5-on-5 ice time.

`teammate_coverage_pct` is tracked unit ice time divided by the player's total 5-on-5 ice time. Median coverage is **94.2%** of 5-on-5 ice time (5th–95th percentile 61.5%–99.9%); 97.7% of player-seasons have a teammate-quality value. Values above 100% can occur because MoneyPuck line rows overlap slightly; low-coverage rows should be treated as noisy.

### Views

| View | Grain | What it gives you |
| --- | --- | --- |
| `skater_season_totals` | player-season | Core MoneyPuck season totals and rates with age and PP/on-ice context (no draft/teammate columns). |
| `goalie_season_totals` | goalie-season | Games, saves, save %, GAA, xG against, goals saved above expected. |
| `team_season_totals` | team-season | xG%, Corsi%, Fenwick%, goals, special teams, faceoffs, penalties, hits/takeaways/giveaways. |
| `line_combos` | line/pairing-season | Decoded names, ice time, xG%/Corsi%/Fenwick%, goals for/against. |
| `line_member_names` | player-line | Decoded `line_id` → player name/ordinal. |
| `skater_linemates` | player-line | Line stats expanded per member, ready to self-join for teammates. |
| `forward_line_pairs` | forward-line pair | Unordered forward teammate pairs (3 per three-man line) with shared ice time. |
| `player_draft` | linked draft pick | Compact draft-pick mapping per player. |
| `rookie_seasons` | rookie player-season | `player_season_analysis` filtered to `is_rookie_season = 1`. |

`sql/views.sql` contains the full definitions; `sql/example_queries.sql` has 15 explorations.

---

## Report methodology

`python -m nhl_tracker report` regenerates `reports/breakout_rookie_report.md` (the build does this automatically). Defaults:

- **Breakout qualifier:** latest complete season, age ≤ 25 on Oct 1, ≥ 50 GP in that season, ≥ 40 GP in the immediately preceding season. Ranked by `points_per_game_change`. No minimum jump is imposed.
- **Driver correlations:** Pearson correlation across all qualifiers between ΔPPG and changes in PP ice time/GP, teammate PPG, own shooting %, on-ice xG%, and ice time/GP. Descriptive only.
- **Breakout by draft tier:** counts and average changes among qualifiers by `draft_tier`.
- **Rookie leaderboards and tier table:** `is_rookie_season = 1`, complete seasons, ≥ 40 GP. Undrafted rookies are shown separately.
- **Draft tiers:** `Top 3` (picks 1–3), `Top 10` (4–10), `Rest of 1st`, `2nd-3rd`, `4th-7th`, `8th+` (historical drafts), `Undrafted`.

Override with `python -m nhl_tracker report --season 2024 --top 20 --out reports/my_report.md`.

---

## Read these caveats before modeling

1. **Traded players do not have stint splits in the season tables.** MoneyPuck's season summary assigns one team per player-season. Mikko Rantanen's 2024-25 row is `DAL`, 82 GP, 88 points despite playing for Colorado and Carolina that season. Do not sum skater rows by team to recreate team scoring; use `team_season_totals`. Line rows can span multiple teams for a traded player, so teammate metrics for traded players mix units across teams and should be treated as approximate.
2. **Teammate quality is context, not causation.** Good players play together; linemate quality, PP time, and ice time move together. Coverage varies heavily by season and player, especially from 2019 onward when MoneyPuck's line rows drop sharply. Always check `teammate_coverage_pct`; a large teammate change on 15% coverage is mostly noise.
3. **Line data is 5-on-5 only and changes coverage in 2019.** Roughly 10,000–13,000 line/pairing rows per season before 2019 versus roughly 2,400–3,200 after. Four historical forward-line rows encode only two player IDs; `line_members` stores what is encoded and never guesses from the hyphenated `line_name`.
4. **2026-27 is in progress.** Filter `is_season_complete = 1` for full-season work; the report does. Even complete seasons include shortened years (2012-13, 2019-20, 2020-21), so per-game counting totals are not perfectly comparable across every season.
5. **Rookie status is a proxy, not official Calder eligibility.** `is_rookie_season = 1` means: first season after 2008-09 with ≥ 25 GP, fewer than 25 prior GP in this database, and age ≤ 26 on Oct 1. Players established before 2008-09 are not flagged; a few returning veterans or late bloomers can differ from official status. About 1,325 rookie seasons are flagged including 2026-27 (1,300 in complete seasons).
6. **Draft links are high-confidence, not omniscient.** 83 links come directly from NHL player `draftDetails`; the rest use conservative name/position/age matching with review of ambiguous cases. Unlinked players are treated as undrafted. A missed edge case would show up as undrafted; `match_method` and `data/clean_report.json` expose how links were made. Draft team is the drafting club and historical picks use historical codes.
7. **No minimum-games filter is applied in the views/table.** Small samples produce extreme rates. Filter on `games_played`, prior GP, and/or ice time.
8. **Goalie wins and shutouts are not in MoneyPuck's season summary.** They require game-level data. `player_season_analysis` covers skaters only.
9. **xG and related metrics are MoneyPuck's model outputs**, not ground truth. `goals_above_expected` and on-ice xG% are useful process signals, not guaranteed forecasts.
10. **No projection model yet.** The report identifies historical breakouts and compares rookie seasons; it does not forecast future points or adjust for injuries, linemate changes not captured, or regression to the mean.

The same warnings are written to `data/clean_report.json` on every build.

---

## What to investigate next

Now that draft pedigree, role, finishing, on-ice context, and teammate quality sit in one row per player-season, strong next questions are:

- **Opportunity vs. talent:** how much of a breakout is explained by PP ice time and linemate quality versus the player's own shot generation and finishing? Build a simple expected-PPG baseline from prior season + role changes and look at residuals.
- **Repeatability:** which signals persist year to year (PP share, individual shot rate, on-ice xG%) and which regress (shooting %, on-ice shooting %)? That determines which "breakout" indicators are actually predictive.
- **Draft-adjusted aging curves:** compare career arcs for draft tiers and undrafted players after controlling for age and games played; identify players who beat their cohort.
- **Teammate effects:** use `forward_line_pairs` and `player_season_analysis` to estimate whether a player's PPG rises when a higher-scoring linemate joins, while accounting for the fact that good players are paired together.
- **Fantasy scoring:** map league categories (G, A, PPP, SOG, hits, PIM, blocks; goalie W/SV%/GAA/SO) onto available fields and decide which extra data (game logs for goalie wins/shutouts; game-by-game data for streaks and per-game consistency) is worth adding next.

Before modeling, decide on minimum-GP thresholds, how to treat shortened seasons, whether to include the in-progress season, and how to handle traded players/linemate stints.

---

## Project layout

```text
nhl_tracker/
├── sources.py       # parse MoneyPuck data.htm, choose bundles vs. per-season files
├── download.py      # polite cached downloader + payload validation (CSV/ZIP/HTML/JSON)
├── clean.py         # MoneyPuck normalization, typing, key checks, line decoding
├── nhl_draft.py     # NHL draft pick download, flattening, name normalization, matching
├── nhl_players.py   # targeted NHL player-detail enrichment (missing/ambiguous players)
├── analysis.py      # player_season_analysis table (teammate quality, draft, rookies)
├── insights.py      # breakout/rookie Markdown report from SQLite
├── validation.py    # checks + clean_report.json
├── database.py      # SQLite writer, indexes, metadata, atomic replace
└── cli.py           # build and report commands
sql/
├── views.sql        # analysis views (incl. player_draft, rookie_seasons)
└── example_queries.sql
reports/
└── breakout_rookie_report.md
tests/               # offline unit tests + synthetic DB tests + snapshot integration tests
```

### Tests

```bash
python -m pytest -q
```

31 tests pass. They cover download-plan discovery, MoneyPuck cleaning edge cases, draft name normalization/matching (namesakes, dropped accents, position changes, NHL-detail overrides), teammate-quality weighting, every SQL view against a synthetic database, and integration checks against the locally built snapshot (skipped automatically if `data/nhl.db` is absent).
