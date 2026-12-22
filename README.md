# NHL Stat Tracker

A local, reproducible pipeline that turns [MoneyPuck.com](https://moneypuck.com/data.htm) season and game-log data and [NHL.com](https://www.nhl.com/) draft data into a clean SQLite database and calibrated projections for fantasy-hockey research: player career arcs, teammate context, draft pedigree, breakouts, rookie-season comparisons, current-season projections, and draft-prospect projections.

**Built in chunks. Chunks 1–7 are complete:**

1. **Chunk 1 — MoneyPuck pipeline:** scrape, clean, validate, and load season-level skater/goalie/team/line data.
2. **Chunk 2 — analysis + draft context:** NHL draft picks matched to MoneyPuck players, targeted NHL player-detail enrichment, a `player_season_analysis` table, and a generated breakout/rookie report.
3. **Chunk 3 — prediction models:** cutoff-validated current-season projections from skater game logs, plus draft-prospect regular-status and career-scoring models with assumption checks, ANOVA/Wald block tests, and conformal intervals.
4. **Chunk 4 — NCAA + combine enrichment:** scraped/cached NCAA D-I men's hockey skater stats (2005-06 → 2025-26) and NHL Scouting Combine top-10 results (2008–2018 + official 2026 PDF), matched them to draft picks, and tested them as prospect features. They did **not** improve out-of-time validation, so the baseline models remain final; the data and features are kept as scouting context tables/columns.
5. **Chunk 5 — local dashboard:** a read-only Flask UI and JSON API over `data/nhl.db` with overview-first tabs for each section, searchable/sortable tables, player/prospect/team detail panels, model validation views, and report previews. No frontend build step and zero network requests while browsing.
6. **Chunk 6 — team analysis + live updates:** a rolling game cutoff that advances with each MoneyPuck game log update, NHL standings and ESPN injury/IR context, simulated playoff odds, load-bearing player impact (with/without scenarios), injury-adjusted projections, and a polite background updater plus manual Update data button.
7. **Chunk 7 — historical playoff performer + title predictor:** cached NHL.com playoff brackets and club playoff stats (2016–2025), historical playoff performers compared with regular-season production, a time-validated series-winner model using prior playoff experience, continuously updated title odds, and player headshots cached lazily from NHL.com. Drafted prospects now show both where they were drafted from and where they play now.

> **Data credits:** Season stats, expected goals, game logs, and 5-on-5 line/pair data come from **MoneyPuck.com** (free for non-commercial use; credit MoneyPuck.com wherever the data is shown). Draft picks, player-detail enrichment, and historical playoff brackets/club stats come from the **official NHL.com API** (`api-web.nhle.com`); player headshots come from NHL.com's asset host (`assets.nhle.com`); the 2026 combine results come from the official NHL media PDF. Historical combine top-10 lists are compiled from **Topend Sports**; NCAA D-I men's hockey stats come from the **College Hockey News** archive. This project is not affiliated with MoneyPuck, NHL.com, the NHL, Topend Sports, or College Hockey News.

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

### Prediction models (`python -m nhl_tracker model`)

- **Current-season projections (2026-27):** caches six MoneyPuck skater game-log ZIPs (2021-22 → 2026-27, ~123 MB). Historical training/validation uses the Dec 21 cutoff for each season; the live snapshot uses the latest game date in the refreshed game log so projections advance with every game played. Four seasons train, 2025-26 is held out, and the final models refit on five seasons. Targets rest-of-season points per remaining team game with separate returning-player and rookie/no-prior models.
- **Draft prospect projections (2026 class):** logistic regression for P(skater becomes a 100+ GP regular), OLS on log1p era-adjusted career scoring among regulars, and a separate P(goalie plays 50+ NHL games) model. Picks from 2008-2018 (at least eight seasons of follow-up) train/validate the models.
- **Assumption checks and validation:** linearity (RESET / Box-Tidwell), multicollinearity (VIF, condition number), homoskedasticity (Breusch-Pagan), residual normality (Jarque-Bera), dependence/clustering, influence (Cook's D + refit sensitivity), calibration, grouped out-of-time validation, leave-one-season-out CV, and conformal prediction intervals. Heteroskedasticity/non-normality are handled with robust covariance and conformal intervals, not ignored.
- **NCAA + combine research enrichment:** caches 21 NCAA D-I seasons (29,736 skater-seasons, 2005-06 → 2025-26) and 1,428 combine top-10 rows (2008–2018 top-10 pages + official 2026 results PDF). Pre-draft NCAA features match 85 of 2,081 skater picks in the 2008–2018 modeling window; combine performance top-10s match 460. Both blocks were tested as additions to the prospect probability and career-scoring models and **not retained** because holdout/CV metrics did not improve (details in report §2.5). The features remain in `draft_prospect_projections.csv` and SQLite tables `ncaa_skater_seasons` and `combine_top10_results`.
- **Outputs:** `reports/prediction_report.md`, `reports/predictions/*.csv`, `reports/model_diagnostics/*.png`, plus SQLite tables `current_season_projections`, `draft_prospect_projections`, `ncaa_skater_seasons`, and `combine_top10_results`.

### Local dashboard (`python app.py` or `python -m nhl_tracker serve`)

- **Overview-first tabs:** every section opens on a light overview (top leaders, key numbers, short explanation) with the full tables, filters, and diagnostics one tab away. Sections: Overview, Current season, Draft prospects, Players, Breakouts & rookies, Teams, Goalies, Models & validation, and Data & sources.
- **Detail panels:** click any player, prospect, or team to open a slide-over with career/season history, linemates, NCAA/combine context, or team profiles and underlying trends.
- **Built for exploration:** global player search, sortable and paginated tables, season selectors, breakout/rookie filters, model tab breakdowns, report/preview modal, and read-only access to the local database.
- **Player headshots:** player profiles show an NHL.com headshot fetched lazily from `https://assets.nhle.com/mugs/nhl/latest/{player_id}.png` on first view and cached under `data/raw/headshots/` with a manifest; subsequent views are served locally with no network request.
- **Live by construction:** the UI reads the SQLite tables and metadata JSON written by `build` and `model`. Re-run the pipeline and refresh the page; there is no separate frontend database or build step.
- **Local and read-only:** binds to `127.0.0.1` by default, opens SQLite with `query_only=ON`, and serves only generated report/validation artifacts through the preview route.

### Team analysis, playoff odds, injuries & load-bearing players (`python -m nhl_tracker team`)

- **Playoff odds:** 4,000 seeded Monte Carlo simulations of each team's remaining games. Team strength blends standings points percentage (65%) with 5-on-5 xG share from MoneyPuck game logs (35%); qualification uses top 3 per division + 2 wild cards per conference. Remaining opponents are treated as average (no strength-of-schedule term).
- **Injuries / IR:** the official NHL standings API and ESPN's public NHL injury feed are cached under `data/raw/nhl_context/`. IR/Out skaters are unavailable for current odds, Day-To-Day is 50% available. `current_season_projections` gains `injury_status`, `injury_group`, `injury_is_ir`, `injury_is_out`, `availability_factor`, `injury_adjusted_ros_points`, and `injury_adjusted_final_points`; raw model projections are preserved alongside the adjusted values.
- **Load-bearing players:** blends three signals — 5-on-5 on-ice vs. off-ice xG swing (0.18), actual 5-on-5 goal-difference swing (0.05), and team win% with vs. without the player (0.12 weight, shrunk by `eff_n/(eff_n+20)`) — into an estimated team-strength swing. Common-random-number with/without scenarios give `playoff_odds_with`, `playoff_odds_without`, `playoff_odds_delta`, and an estimated standings-points swing. The impact table also records `win_with`, `win_without`, `missed_games`, `win_swing`, `goal_swing_per_game`, `impact_driver`, and physical/energy context (hits, blocks, penalties drawn/taken per game). Labels: **Load-bearing**, **Important**, **Depth**, **Replaceable**. A large well-sampled win% swing can lift a low-event role player; physical stats are context, not part of the score.
- **Historical comparison (2021–2025):** before choosing weights, load-bearing signals were compared across historical seasons: split-half reliability of within-season win% with/without was near zero (~0.01), and out-of-time correlations of prior-season signals with next-season team underperformance when a player was out were modest overall (xG swing ≈ −0.115 was the most consistent; goal swing ≈ −0.06; win swing ≈ −0.03; energy ≈ −0.02). The current win/loss signal is therefore included at reduced weight with heavy shrinkage so it can catch subtle roles without letting small samples dominate; xG remains the primary signal. Details are cached in `data/raw/game_logs/load_bearing_validation.json` and summarised in `reports/team_analysis_report.md`.
- **Player + team views:** `team_playoff_odds`, `team_player_impact`, and `team_injuries` tables, plus `reports/team_analysis_report.md` and CSVs under `reports/predictions/`. The Team analysis dashboard view has Overview, Playoff odds, and Load-bearing players tabs; team drawers show the current playoff outlook, injuries, and top load-bearing skaters.
- **Injury-aware projections in the UI:** current-season leaderboards and player drawers flag IR/Out/DTD players and show injury-adjusted ROS/final points; the team simulation already excludes unavailable players.

### Live updates (`python -m nhl_tracker update` / background updater)

- **Incremental check:** one small MoneyPuck `update_date.txt` request, plus NHL standings and ESPN injuries. If MoneyPuck's timestamp changed, only the current-season skater game-log ZIP is refreshed; the model pipeline then recomputes with the latest game date. If only standings/injuries changed, only team analysis is rebuilt. If nothing changed, no model refit runs.
- **Dashboard:** `python app.py` / `python -m nhl_tracker serve` starts a background updater (default every 15 minutes; disable with `--no-auto-update`, change cadence with `--refresh-minutes`). The top bar has an **Update data** button that triggers an immediate forced check and reloads when finished. The UI polls local metadata and refreshes when a new build is available.
- **Manual one-shot:** `python -m nhl_tracker update` checks and updates only if needed; add `--force` to refresh the current game log and refit regardless of timestamp. Full `model` runs remain cached/offline by default.

### Playoff predictor (`python -m nhl_tracker playoffs`)

- **Historical playoff data:** caches NHL official playoff brackets and team playoff skater/goalie stats for 2016–2025 (10 playoff seasons, 158 series, 3,826 player-season rows, 1,196 career playoff profiles). Tables: `playoff_series`, `playoff_team_seasons`, `playoff_player_seasons`, `playoff_player_career`, `playoff_title_odds`.
- **Playoff performers:** compares each player's playoff production with their regular-season production in the same season (skater points/GP; goalie save%), shrinks for playoff games played, and aggregates career playoff GP, points/PPG, PPG delta, save% delta, clutch score, and championships. Player profiles include this history when available.
- **Series model:** logistic regression (L2-regularized, standardized features) fitted on historical series winners with a time holdout (2019–2022 train, 2023–2025 holdout). Candidate specifications compare team 5v5 xG, goal differential, prior playoff experience, prior playoff clutch, and goalie prior delta; the simplest model within 0.005 Brier of the best holdout score is retained. At the initial build, `xg_plus_experience` was selected (holdout n=45; Brier 0.218, AUC 0.828). Prior playoff GP is the validated player-history signal; individual clutch deltas are shown for context because their historical coefficient was unstable.
- **Title odds:** continuously recomputed from the Team-analysis season simulation (current injuries/IR included) plus a seeded best-of-7 bracket using the series model with common-random-number draws and a conservative per-game logit cap. Outputs: `playoff_title_odds`, `reports/playoff_report.md`, `reports/predictions/playoff_title_odds.csv`, and `playoff_player_career.csv`.
- **Dashboard:** new **Playoff predictor** section with a visual **projected bracket** on the Overview tab (current standings field, higher simulated series win probability advances, Stanley Cup Final card), plus full Title odds and Playoff performers tabs; team drawers show current title odds and recent playoff history. Title odds refresh automatically whenever games, standings, or injuries update.
- **Drafted prospects — drafted from vs now:** the 2026 draft board overview, full board, and prospect profiles show both **Drafted from** (amateur club + league) and **Now** (current NHL team and GP if the player is in the current-season data; otherwise “not yet in NHL”). Player profiles also show where established players were drafted from.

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
| `current_season_projections` (model output) | 690 skaters with ≥ 10 GP at Dec 21, 2026 |
| `draft_prospect_projections` (model output) | 223 projectable 2026 picks (191 skaters + 32 goalies), incl. NCAA/combine context |
| `ncaa_skater_seasons` (research input) | 29,736 NCAA D-I skater-seasons (2005-06 → 2025-26) |
| `combine_top10_results` (research input) | 1,428 combine top-10 rows (2008–2018 + 2026) |
| `team_playoff_odds` (team output) | 32 teams with injury-adjusted and healthy playoff odds + projections |
| `team_player_impact` (load-bearing output) | 690 projected skaters with xG swing, with/without odds, and labels |
| `team_injuries` (injury/IR context) | 108 listed injuries (83 IR) at the latest refresh |
| `playoff_series` (history) | 158 playoff series across 2016–2025 |
| `playoff_player_career` (history) | 1,196 career playoff profiles |
| `playoff_title_odds` (prediction) | 32 teams with continuously updated title/finals/conference odds |
| `data/nhl.db` | ~215 MB |
| `data/raw/` | ~194 MB (game logs ~123 MB, NCAA ~18 MB, combine ~1 MB) |

MoneyPuck's data timestamp at this snapshot was **2026-12-22 06:51 ET**. `2008-09` through `2025-26` are treated as complete; `2026-27` is **in progress** and is excluded from the breakout report's full-season leaderboards. The current-season model explicitly uses the in-progress 2026-27 snapshot through games of Dec 21, 2026.

**Still not included:** game-by-game goalie/team logs, play-by-play/shot data, playoff data, or goalie wins/shutouts. Skater game logs for 2021-22 → 2026-27 are cached and used by the prediction model.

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

# Fit/validate prediction models from cached DB + game logs -> reports/prediction_report.md + CSVs
python -m nhl_tracker model

# Re-download all model inputs (game logs, NCAA stats, combine data), then refit
python -m nhl_tracker model --refresh

# Build team analysis tables (downloads NHL standings + ESPN injuries if uncached)
python -m nhl_tracker team
python -m nhl_tracker team --refresh

# Build historical playoff performer tables + title odds (cached after first pull)
python -m nhl_tracker playoffs
python -m nhl_tracker playoffs --refresh

# Check MoneyPuck/NHL/ESPN; refit only if something changed (includes team + playoff pipeline)
python -m nhl_tracker update
python -m nhl_tracker update --force

# Launch the local read-only dashboard at http://127.0.0.1:5000
# (auto-update every 15 minutes by default)
python app.py
# or, equivalently
python -m nhl_tracker serve --port 5000
python app.py --no-auto-update --refresh-minutes 15

# Request spacing / custom paths
python -m nhl_tracker build --refresh --delay 2.5 --nhl-delay 1.5 --db data/nhl.db
python -m nhl_tracker model --report reports/prediction_report.md
```

Run from the repository root. A **cold** `build` makes about 200 small requests (16 MoneyPuck, 48 draft classes, 134 player details) and takes a few minutes with the default spacing; a cached rebuild takes roughly 15 seconds. The first `model` run adds six game-log ZIP requests (~123 MB), 21 NCAA season pages, and 12 combine result pages/PDF (39 requests total) and takes a couple of minutes with the default spacing; a cached model run takes roughly 35 seconds. Failed/rate-limited requests are retried with backoff, and NHL player lookups that repeatedly fail are recorded as unavailable rather than retried forever.

### Outputs

```text
data/
├── raw/                          # MoneyPuck, nhl_draft/, nhl_players/, game_logs/, ncaa/, combine/, nhl_context/, headshots/, playoffs/ caches (gitignored)
├── nhl.db                        # SQLite database incl. prediction tables (gitignored)
└── clean_report.json             # validation checks, counts, caveats (gitignored)
reports/
├── breakout_rookie_report.md     # generated descriptive analysis report
├── prediction_report.md          # generated model report: assumptions, validation, projections
├── team_analysis_report.md       # team playoff odds, injuries, load-bearing skaters
├── playoff_report.md             # historical playoff performers, series model, title odds
├── predictions/
│   ├── current_season_projections.csv
│   ├── draft_prospect_projections.csv
│   ├── team_playoff_odds.csv
│   ├── team_player_impact.csv
│   ├── playoff_title_odds.csv
│   └── playoff_player_career.csv
└── model_diagnostics/            # calibration and holdout plots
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

## Prediction models in detail

Run `python -m nhl_tracker model` after `build`. The full report is `reports/prediction_report.md`; this is the summary of what the models do and how they are checked.

### Current-season model (2026-27)

- **Target:** rest-of-season points per remaining team game, `(final points − points at cutoff) / (82 − team games at cutoff)`. It is not a projected 82-game total and does not include an injury model; projecting ROS points = predicted rate × the player's team's remaining games assumes the player is available for those team games.
- **Cutoffs:** Dec 21 for each historical training/validation season. The live 2026-27 snapshot uses the latest game date in the cached/refreshed MoneyPuck game log (at the initial build: Dec 21, 2026, 589 games, teams had played 34–39 games). Seasons 2021-22 → 2025-26 are all 82-game seasons; 2020-21 (56 games) is excluded.
- **Training / validation:** fit on 2021-22 → 2024-25, holdout 2025-26 (686 skaters with ≥ 10 GP at cutoff), leave-one-season-out CV over all five historical seasons, then refit on 2021-22 → 2025-26 for 2026-27.
- **Cohorts:** returning skaters (prior NHL season with ≥ 20 GP) and rookies/no-prior skaters. The returning model uses current PPG, prior-season PPG, GP at cutoff, a centered PPG×GP reliability interaction, power-play time share, on-ice xG%, age, and defenceman status. The rookie model uses current PPG, GP at cutoff, and their interaction. The response is `log1p` transformed; predictions use Duan smearing.
- **Why these variables:** PP time share and on-ice xG% were added only after robust nested block tests supported them. Current-season teammate quality was not used because MoneyPuck line rows are full-season (leaky at a midseason cutoff); prior-season teammate/role context was explored but not retained due to collinearity without meaningful out-of-time gain.
- **Validation (2025-26 holdout):** all-skaters rate RMSE 0.1605 vs 0.1973 for the current-pace baseline; R² 0.717 vs 0.572; Spearman 0.829 vs 0.774. The returning model beats both current pace and the 50/50 current+prior blend; the rookie model beats current pace and 0.8×current pace. Full metrics, baselines, CV, and intervals are in the report.

### Draft prospect models (2026 class)

- **Outcome window:** picks 2008–2018 (career outcomes through 2025-26; at least eight seasons of follow-up). Skater regular = 100+ NHL games; goalie regular = 50+ NHL games.
- **Skater P(regular):** logistic regression on `ln(overall pick)` only. Position/size terms improved in-sample fit but not out-of-time AUC/Brier and produced counterintuitive size signs, so the simpler model was kept. Holdout 2016–2018 AUC 0.853, Brier 0.134; grouped CV AUC 0.787. The holdout had a lower base rate than training, so probabilities may be a few points optimistic if that lower base rate persists.
- **Career scoring if regular:** OLS of `log1p(career_ppg_rel)` on centered `ln(overall pick)` plus its square, defenceman status, height, and weight; Duan smearing back-transforms to the original scale. `career_ppg_rel` is career points divided by points expected from league-average scoring in the seasons played, then converted to the 2025-26 scoring environment (league average 0.472 points per game). Holdout R² 0.260 vs 0.184 for a draft-slot-only baseline; grouped CV R² 0.324.
- **Prospect summary:** `P(regular) × projected career PPG if regular` is an unconditional expected career scoring rate. It is a prior based on draft slot and draft-time bio data; NCAA pre-draft scoring and combine top-10 finishes were tested and not retained (see below), so use it alongside scouting, not as a standalone board.
- **NCAA + combine enrichment (tested, not retained):** NCAA D-I stats (College Hockey News archive, 29,736 skater-seasons, 2005-06 → 2025-26) and combine top-10 results (Topend Sports 2008–2018 + official NHL 2026 PDF; 1,428 rows) were matched to picks. In the 2008–2018 modeling window, 85 / 2,081 skater picks have pre-draft NCAA seasons and 460 have combine performance top-10s. Candidate models adding combine score and/or NCAA features gave no meaningful out-of-time improvement — e.g., P(regular) holdout AUC 0.853 baseline vs 0.849 combine-only / 0.852 NCAA-only / 0.848 both; career-scoring holdout R² 0.260 baseline vs 0.259–0.263 enriched, while grouped CV R² slipped from 0.324 to 0.315–0.320 and extra-block F-tests were non-significant. Baseline models remain final; NCAA/combine values are included as scouting-context columns in the 2026 CSV and in database tables. Coverage, not concept, is the binding constraint: only ~4% of picks have pre-draft NCAA data, and combine data are top-10 lists rather than complete invitee results.
- **Goalies:** logistic regression on `ln(overall pick)` only for P(50+ NHL games); holdout AUC 0.772, Brier 0.145, grouped CV AUC 0.761. Small sample (67 regular events), regular-status prior only; no save-percentage or fantasy-points projection.
- **2026 leaders (skaters, expected career PPG):** Gavin McKenna (1.16), Ivar Stenberg (0.87), Caleb Malhotra (0.74), Viggo Bjorck (0.61), Wyatt Cullen (0.51). Full rankings are in the CSV and report.

### Regression assumptions and how they were handled

The prediction report contains the full diagnostics and remedies; the key points:

- **Linearity:** current-season RESET tests pass for both cohorts (`p ≈ 0.12`, `0.11`); the prospect career-scoring model passes RESET (`p ≈ 0.97`); logistic P(regular) passes the Box-Tidwell linearity-of-logit check (`p ≈ 0.58`). The returning PPG×GP interaction is retained as a reliability control even though it is not individually significant, because RESET rejects without it.
- **Multicollinearity:** all VIFs are below 5 (interactions/quadratics are centered). No problematic collinearity.
- **Heteroskedasticity and residual normality:** both are rejected in the current-season and prospect career-scoring residuals. Rather than relying on classical OLS assumptions, coefficient inference uses player-cluster robust SEs (returning current-season), HC3 (rookie current-season and prospect career-scoring), and all prediction intervals are empirical conformal intervals. No normal-theory prediction intervals are reported.
- **Dependence:** holdout and CV split by season/draft class; player-cluster covariance handles repeated players across training seasons.
- **Influence:** no observation has Cook's D > 1; refitting without the top 1% of Cook's D observations moves coefficients by about one robust SE or less; convergence checks pass.
- **ANOVA:** nested block tests are reported. Because classical ANOVA assumes homoskedastic normal errors, decisions rely on the robust Wald tests; classical F values are included for transparency.
- **Calibration:** current-season holdout calibration slopes are near 1; the prospect probability holdout is over-predicted in level because 2016–2018 had a lower regular rate than 2008–2015, and that caveat is carried into the report. The 2026 probability model refits on 2008–2018.

These checks are what "the drill" requires here: valid out-of-time evaluation, explicit treatment of violated assumptions, and no pretending that a projection is a certainty.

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
| `ncaa_skater_seasons` | NCAA D-I men's skater × season (from `model`; 2005-06 → 2025-26) | indexed on `(season_end, name_key)` |
| `combine_top10_results` | draft year × combine test × top-10 player (from `model`) | indexed on `(draft_year, test_group, name_key)` |
| `team_playoff_odds` | team × current season snapshot (from `team`) with simulated odds | replace on each team run |
| `team_player_impact` | projected skater × current season (load-bearing metrics/scenarios) | indexed on `(team, player_id)` |
| `team_injuries` | current ESPN injury/IR listing per team | indexed on `team` |
| `playoff_series` | playoff series result by season/round/letter | replace on each playoff run |
| `playoff_team_seasons` | team playoff history by season | replace on each playoff run |
| `playoff_player_seasons` | playoff player production vs regular season | replace on each playoff run |
| `playoff_player_career` | career playoff performer profile | indexed on `player_id` |
| `playoff_title_odds` | current season title/finals/conference odds | indexed on `team` |
| `playoff_projected_bracket` | projected 15-series bracket from current standings + series model | replace on each playoff run |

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
10. **Projection models have limits.** The raw current-season model is a pace projection with empirical intervals; injury/IR availability and team playoff odds are applied in the separate team analysis layer, not inside the player OLS coefficients. Trades, lineup changes, and opponent strength of schedule are not modeled; remaining games use average opponents. The prospect model is a draft-slot/bio prior without junior scoring; the goalie sample is small. Treat both as decision aids alongside scouting and news, not as certainties.

The same warnings are written to `data/clean_report.json` on every build.

---

## What to investigate next

Chunks 3–4 now have validated baselines plus an honest null result on sparse NCAA/combine enrichment. Good next improvements are:

- **Richer prospect inputs at scale:** full historical combine values for all invitees (not just top-10 lists), plus junior/CHL/USHL/SHL/Liiga scoring and age-adjusted production. The 85-pick pre-draft NCAA sample and sparse combine lists were too thin to move out-of-time validation; broader coverage is the unlock. Draft slot alone remains a strong prior but leaves most prospect variance unexplained.
- **More historical cutoff seasons:** the 2008-2024 combined game-log ZIP is large (~366 MB); pulling additional seasons would increase current-season training data and allow testing whether model coefficients are stable across eras.
- **Injury / availability modeling:** model games played after the cutoff (and goalie starts) so projections become expected ROS points rather than rate × team games.
- **Model comparison:** benchmark the final OLS/logit models against regularized regression and gradient boosting with grouped CV; adopt a more complex model only if it beats the validated baselines out of time.
- **Teammate effects / lineup context:** use current game logs and line data to estimate linemate effects without leakage, and add power-play unit/teammate quality at the cutoff.
- **Fantasy scoring:** map league categories (G, A, PPP, SOG, hits, PIM, blocks; goalie W/SV%/GAA/SO) onto available fields and add game-level goalie/team logs for wins and shutouts.

Before changing the models, keep the same discipline: season/draft-class-grouped validation, explicit assumption checks, and uncertainty intervals.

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
├── game_logs.py     # cached MoneyPuck skater game logs + Dec-21 cutoff snapshots
├── model_utils.py   # shared metrics, conformal quantiles, smearing, formatting
├── current_model.py # current-season projection model, diagnostics, validation, 2026 predictions
├── prospect_model.py# draft prospect logistic + career-scoring models, enrichment tests, 2026 ranks
├── ncaa.py          # NCAA D-I skater stats cache, parser, school/name matching, pre-draft features
├── combine.py       # combine top-10 cache/parsers (Topend Sports + official 2026 PDF) and features
├── model_report.py  # orchestrates model run, writes report/CSVs/plots/SQLite prediction/research tables
├── team_analysis.py # playoff Monte Carlo, injury/IR context, load-bearing player impact + historical validation
├── headshots.py     # lazy cached NHL.com player headshots
├── playoffs.py      # historical playoff data, performer careers, series model, title odds
├── update.py        # incremental MoneyPuck/NHL/ESPN updater + background UpdateManager
├── web.py           # read-only Flask dashboard, JSON API, detail/file preview routes
├── validation.py    # checks + clean_report.json
├── database.py      # SQLite writer, indexes, metadata, atomic replace
└── cli.py           # build, report, model, team, update, and serve commands
app.py               # run the local dashboard (`python app.py`)
templates/index.html # dashboard shell
static/              # dashboard CSS + JS (no build step)
sql/
├── views.sql        # analysis views (incl. player_draft, rookie_seasons)
└── example_queries.sql
reports/
├── breakout_rookie_report.md
├── prediction_report.md
├── predictions/     # current-season and draft-prospect CSV projections
└── model_diagnostics/ # calibration and holdout plots
tests/               # offline unit tests + synthetic DB tests + snapshot integration tests
```

### Tests

```bash
python -m pytest -q
```

67 tests pass. They cover download-plan discovery, MoneyPuck cleaning edge cases, draft name normalization/matching (namesakes, dropped accents, position changes, NHL-detail overrides), teammate-quality weighting, every SQL view against a synthetic database, game-log cutoff aggregation, model-helper functions, synthetic current-model fitting/diagnostics, prospect-model checks, NCAA school/name matching and feature construction, combine table/PDF parsing and feature scoring, playoff qualification/simulation, injury classification/name matching, historical load-bearing validation metadata, lazy headshot caching/image validation, playoff parsing/probability/title-odds integration, dashboard/team-analysis/playoff API routes, preview security, CLI parsing, and integration checks against the locally built snapshot and prediction artifacts (skipped automatically if the local data is absent).
