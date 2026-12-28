# NHL Stat Tracker

A local, continuously updating NHL analytics dashboard and reproducible data pipeline. It combines MoneyPuck season and game-log data, official NHL draft and playoff data, standings, injuries, and historical results into a single SQLite database with validated projections, team/playoff odds, historical playoff performer profiles, and a clean browser UI.

The dashboard is designed for current-season and historical research: player career arcs, linemate context, draft pedigree, breakouts, rookie outcomes, current-season and draft-prospect projections, load-bearing player analysis, injury/IR adjustments, playoff odds, a projected bracket, Stanley Cup title odds, and historical playoff performance.

**Data credits:** Season stats, expected goals, game logs, and 5-on-5 line/pair data come from **MoneyPuck.com** (free for non-commercial use; credit MoneyPuck.com wherever the data is shown). Draft picks, player-detail enrichment, standings, and historical playoff brackets/club stats come from the **official NHL.com API** (`api-web.nhle.com`); player headshots come from NHL.com's asset host (`assets.nhle.com`); injuries come from ESPN's public NHL injury feed; the 2026 combine results come from the official NHL media PDF. Historical combine top-10 lists are compiled from **Topend Sports**; NCAA D-I men's hockey stats come from the **College Hockey News** archive. This project is not affiliated with MoneyPuck, NHL.com, the NHL, ESPN, Topend Sports, or College Hockey News.

---

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Build the SQLite database from cached/downloaded MoneyPuck + NHL sources
python -m nhl_tracker build

# Fit and validate prediction models (uses cached game logs / NCAA / combine data)
python -m nhl_tracker model

# Build team analysis: injuries, load-bearing players, playoff odds, current projections
python -m nhl_tracker team

# Build historical playoff performer tables, projected bracket, and title odds
python -m nhl_tracker playoffs

# Launch the dashboard (auto-updates every 15 minutes by default)
python app.py
# or: python -m nhl_tracker serve --port 5000
```

Open `http://127.0.0.1:5000`.

Useful variants:

```bash
# Force fresh source downloads
python -m nhl_tracker build --refresh
python -m nhl_tracker model --refresh
python -m nhl_tracker team --refresh
python -m nhl_tracker playoffs --refresh

# Regenerate only the breakout/rookie Markdown report
python -m nhl_tracker report --season 2024 --top 20

# One-shot incremental update (MoneyPuck timestamp + standings + injuries)
python -m nhl_tracker update
python -m nhl_tracker update --force

# Run without the background updater, or change its cadence
python app.py --no-auto-update
python app.py --refresh-minutes 30

# Request spacing / custom paths
python -m nhl_tracker build --refresh --delay 2.5 --nhl-delay 1.5 --db data/nhl.db
```

Run from the repository root. A **cold** `build` makes about 200 small requests for MoneyPuck, draft, and targeted player details, plus a one-time historical NHL birth-date enrichment (~550 stats-bio pages, one player-search index, and ~6.4k cached landing lookups) with polite spacing. That first build takes several minutes; a cached rebuild takes roughly 20 seconds, and repeat builds with valid caches make zero network requests. The first `model` run adds six game-log ZIP requests (~123 MB), 21 NCAA season pages, and 12 combine result pages/PDF (39 requests total). Failed or rate-limited requests are retried with backoff, and failed NHL player lookups are recorded as unavailable rather than retried forever.

---

## Dashboard

The local dashboard is a read-only Flask UI and JSON API over `data/nhl.db`. It has no frontend build step and makes no network requests while browsing (except a lazy NHL.com headshot fetch the first time an uncached player profile is opened).

Every section opens on a light overview with key numbers, leaders, and explanations, and keeps full tables, filters, and diagnostics one tab away.

| Section | What it shows |
| --- | --- |
| **Overview** | Ask-the-data question box, league-wide snapshot, current-season leaders, top draft prospects with **Now** and **Drafted from** context, title favorite |
| **Current season** | Cutoff-validated rest-of-season player projections, injury/IR status, injury-adjusted points, filters, and player drawers |
| **Draft prospects** | 2026 draft board, skater and goalie prospect models, expected career scoring, current NHL team vs. amateur origin, NCAA/combine scouting context |
| **Players** | Searchable career totals, draft pedigree, season-by-season profiles, linemates, scoring arcs, headshots, and historical playoff performance |
| **Breakouts & rookies** | Age-≤-25 breakout seasons, draft-tier comparisons, top rookie seasons, and driver correlations |
| **Team analysis** | Playoff odds, injury/IR context, load-bearing player impact, with/without scenarios, and historical validation |
| **Playoff predictor** | Visual projected bracket, full title/finals/conference odds, and historical playoff performer leaderboards |
| **Teams** | Team profiles with underlying 5-on-5 trends, season results, injuries, playoff odds, and recent playoff history |
| **Goalies** | Goalie season totals, save percentage, goals saved above expected, and team/season context |
| **Models & validation** | Model summaries, holdout/CV metrics, assumption checks, calibration, and report links |
| **Data & sources** | Cached source inventory, database table counts, provenance, update status, and report previews |

### Dashboard details

- **Overview-first navigation:** top leaders and short explanations up front; full searchable, sortable, paginated tables and filters on tabs.
- **Lazy detail drawers:** click any player, prospect, or team for a slide-over with career/season history, linemates, draft origin, NCAA/combine context, injury status, load-bearing role, team playoff outlook, title odds, and historical playoff results.
- **Player headshots:** profiles fetch NHL.com headshots lazily from `https://assets.nhle.com/mugs/nhl/latest/{player_id}.png` and cache them under `data/raw/headshots/` with a manifest. Later views serve the cached file locally.
- **Prospect origin vs. current team:** the 2026 draft board, full prospect board, and prospect profiles show both **Drafted from** (amateur club + league) and **Now** (current NHL team and GP if in current-season data; otherwise “not yet in NHL”). Player profiles also show where established players were drafted from.
- **Playoff predictor:** the Overview tab shows a visual East/West bracket built from the current standings field, with simulated series win probabilities and a projected Stanley Cup Final. Above the bracket, **Playoff picture changes** compares the latest snapshot with a baseline from roughly a week earlier to flag projected field entries/exits, significant playoff/finals/title odds moves, and bracket matchup or series-winner changes. Winners advance by highest series win probability; click any team to open its profile. The **Title odds** tab shows the full 32-team table using fractional odds (profit:stake, e.g. `2:1`, `5:1`, `100:1`), with `Lock` for near-certain playoff spots and longshot values for low-probability teams. The **Playoff performers** tab ranks historical playoff producers against regular-season production.
- **Ask the data:** the Overview page has a natural-language question box. The LLM proposes read-only SQLite queries, the server executes them with a guarded read-only connection, and the answer is built only from returned rows. Each result shows the SQL and query evidence; if the database cannot support an accurate answer (for example, missing coverage), it returns **Unable to determine** instead of guessing.
- **Data freshness in Model check:** the Overview **Model check** block shows when data was last pulled, the MoneyPuck source timestamp, and the games-through date used by the current projections.
- **Local and read-only:** binds to `127.0.0.1` by default, opens SQLite in `query_only` mode, and only serves generated artifacts through the preview route. The Ask feature is the only part that may contact an external LLM provider; all other browsing is local.

### Ask the data (Overview Q&A)

- **How it works:** the question is sent to an LLM together with the database schema and row counts. The LLM can request up to five read-only SELECT/WITH queries; the server rejects writes, multiple statements, PRAGMAs, file access, and recursive CTEs, enforces a time limit and row cap, then returns query results to the LLM. The final answer is shown with its SQL evidence.
- **Accuracy guardrails:** the prompt requires all numbers to come from executed query results, requires at least one SQL query before answering, and tells the model to return **unable** when the requested population has incomplete coverage, required columns are missing, or the question is ambiguous. A query that times out or fails is surfaced as an error, not papered over.
- **Provider configuration:**
  - **OpenCode CLI fallback (automatic):** if no API settings are present, the app auto-detects an installed OpenCode CLI (`opencode` / `opencode-cli` or the macOS desktop CLI path) and runs each turn with a temporary tool-free JSON-only agent using the CLI’s configured model. Override the binary with `PUCKLAB_OPENCODE_BIN` or the model with `PUCKLAB_LLM_MODEL`.
  - **OpenAI-compatible API:** set `PUCKLAB_LLM_API_KEY` and `PUCKLAB_LLM_MODEL` (and optionally `PUCKLAB_LLM_BASE_URL`, default `https://api.openai.com/v1`). `OPENAI_API_KEY` / `OPENROUTER_API_KEY` are also detected automatically.
  - **Explicit controls:** `PUCKLAB_LLM_PROVIDER=auto|openai|opencode|none`, `PUCKLAB_LLM_TIMEOUT` (default 90s). With `none` or no available provider, the API returns an explicit unable response instead of inventing an answer.
- **Privacy/network note:** the question, schema summary, and query results are sent to the configured LLM provider (or local OpenCode CLI, which forwards to its configured provider). The database is never exposed for direct LLM access.
- **Example:** *“What percentage of first-round draft picks have birthdays in the first half of the year?”* returns **61.57% (801 of 1,301)** with SQL evidence. A question about all draftable picks still returns **Unable to determine** when 3 historical picks lack birth dates in NHL.com's data; the UI shows the coverage counts and SQL that established the gap instead of estimating.

---

## Live updates

Run the dashboard with auto-update enabled (default) or trigger **Update data** in the top bar.

- **Incremental check:** one small MoneyPuck `update_date.txt` request, plus NHL standings and ESPN injuries.
- **If MoneyPuck's timestamp changed:** the current-season `skaters.csv`, `goalies.csv`, `lines.csv`, `teams.csv`, and `bios.csv` are validated and refreshed when their hashes change, and the current-season game-log ZIP is refreshed. Changed base files trigger an atomic rebuild of the SQLite base tables in a side database file, then the prediction, team-analysis, and playoff pipelines rerun and the finished database is swapped into place, so the dashboard never sees missing tables during a rebuild.
- **If only standings/injuries changed:** only team analysis and playoff/title odds are rebuilt.
- **If nothing changed:** no model refit runs; the Model check timestamp still advances to show the latest pull/check.
- **Background cadence:** every 15 minutes by default (`--refresh-minutes` to change), and `python app.py` starts it automatically unless `--no-auto-update` is passed. The UI polls local metadata and refreshes when a new build is available.
- **Manual one-shot:** `python -m nhl_tracker update` updates only if needed; `--force` refreshes the current-season summary/bios files and game log, rebuilds/refits as needed regardless of timestamp. Full `model` runs remain cached/offline by default.

---

## Data and analysis pipeline

### MoneyPuck season data

- Discovers download links from `https://moneypuck.com/data.htm` only; it does not crawl other pages.
- Downloads four historical ZIP bundles (2008-09 → 2024-25), the two seasons not covered by them (2025-26 and 2026-27), bios, the data dictionary, and the update timestamp: 16 requests on a cold run with 2s spacing, retries, and backoff.
- Caches raw files under `data/raw/` with SHA-256 manifests.

### NHL.com draft data and player enrichment

- Official NHL draft picks for **1979–2026** (48 draft classes, 11,291 picks), cached under `data/raw/nhl_draft/`.
- Picks are matched to MoneyPuck player IDs using name normalization (including dropped accents), position, draft age, country, and size, with the NHL player endpoint used as the authority for missing-bio and ambiguous cases.
- **Historical birth dates:** NHL Stats API skater/goalie bios are cached season-by-season for 1967-68 → 2026-27 (120 season/group files, 7,552 unique players, 5,627 with draft details) under `data/raw/nhl_bios/` and matched to picks on exact `(draft_year, overall_pick)`. Picks who never appeared in an NHL game are resolved through NHL.com's player search index plus player landing pages, where `draftDetails` must match the exact pick before a birth date is attached. Cached landing lookups live under `data/raw/nhl_players/` (6,597 files).
- **Draft birth-date coverage:** `draft_picks` gains `nhl_player_id`, `birth_date`, `birth_year`, and `birth_date_source` (`linked_player_bio` 2,721, `nhl_stats_bios` 2,124, `nhl_search_landing` 6,433). Coverage is **11,278 of 11,281 draftable picks (99.97%)** and **1,301 of 1,301 first-round picks (100%)**; 10 `Void`/`Forfeited` placeholder rows are not players. The three remaining picks (John Bader 1980, Marco Kallas 1982, Nikita Susuyev 2023) have no birth date in NHL.com's stats bios or search/landing data.
- Official NHL player landing JSON is also fetched for targeted MoneyPuck players missing bios and ambiguous draft names; it fills every MoneyPuck birth date and gives an authoritative drafted/undrafted answer for hard cases.
- **2,721 MoneyPuck players** are linked to a draft pick (`name_exact`: 2,622; `nhl_api_player`: 87; `name_variant`: 9; `name_spelling`: 3); 52 enriched players were verified undrafted. Unlinked players are treated as undrafted.

### Analysis and reports

- **`player_season_analysis`**: 17,105 skater-seasons with age, draft pedigree, points/60, power-play usage/share, shooting/finishing, on-ice xG context, 5-on-5 teammate quality, prior-season changes, and rookie flags.
- **`reports/breakout_rookie_report.md`**: breakout seasons in the latest complete season, what moved with those jumps, draft-tier comparisons, top rookie seasons, and rookie outcomes by draft tier.
- **Validation checks** cover draft key uniqueness, one pick per player, analysis-table grain, draft consistency, teammate coverage, and source integrity; results are written to `data/clean_report.json`.

### Current-season projections (`python -m nhl_tracker model`)

- **Target:** rest-of-season points per remaining team game. It is a rate projection, not a projected 82-game total; projecting ROS points = predicted rate × the player's team's remaining games assumes availability.
- **Cutoffs:** Dec 21 for each historical training/validation season. The live 2026-27 snapshot uses the latest game date in the cached/refreshed MoneyPuck game log so projections advance with every game played. Seasons 2021-22 → 2025-26 are 82-game seasons; 2020-21 (56 games) is excluded.
- **Training / validation:** fit on 2021-22 → 2024-25, holdout 2025-26, leave-one-season-out CV over all five historical seasons, then refit on 2021-22 → 2025-26 for 2026-27.
- **Cohorts:** returning skaters (prior NHL season with ≥ 20 GP) and rookies/no-prior skaters. The returning model uses current PPG, prior-season PPG, GP at cutoff, a centered PPG×GP reliability interaction, power-play time share, on-ice xG%, age, and defenceman status. The rookie model uses current PPG, GP at cutoff, and their interaction. The response is `log1p` transformed; predictions use Duan smearing.
- **Variable selection:** PP time share and on-ice xG% were added only after robust nested block tests supported them. Current-season teammate quality was not used because MoneyPuck line rows are full-season and leaky at a midseason cutoff.
- **Validation (2025-26 holdout):** all-skaters rate RMSE 0.1605 vs 0.1973 for the current-pace baseline; R² 0.717 vs 0.572; Spearman 0.829 vs 0.774. The returning model beats current pace and the 50/50 current+prior blend; the rookie model beats current pace and 0.8×current pace.
- **Injury-adjusted outputs:** `current_season_projections` keeps raw projections alongside `injury_status`, `injury_group`, `injury_is_ir`, `injury_is_out`, `availability_factor`, `injury_adjusted_ros_points`, and `injury_adjusted_final_points`. IR/Out players are unavailable; Day-To-Day is 50% available.

### Draft prospect models (2026 class)

- **Outcome window:** picks 2008–2018 (career outcomes through 2025-26; at least eight seasons of follow-up). Skater regular = 100+ NHL games; goalie regular = 50+ NHL games.
- **Skater P(regular):** logistic regression on `ln(overall pick)` only. Position/size terms improved in-sample fit but not out-of-time AUC/Brier and produced counterintuitive size signs, so the simpler model was kept. Holdout 2016–2018 AUC 0.853, Brier 0.134; grouped CV AUC 0.787. The holdout had a lower base rate than training, so probabilities may be a few points optimistic if that lower base rate persists.
- **Career scoring if regular:** OLS of `log1p(career_ppg_rel)` on centered `ln(overall pick)` plus its square, defenceman status, height, and weight; Duan smearing back-transforms to the original scale. `career_ppg_rel` is career points divided by points expected from league-average scoring in the seasons played, then converted to the 2025-26 scoring environment (league average 0.472 points per game). Holdout R² 0.260 vs 0.184 for a draft-slot-only baseline; grouped CV R² 0.324.
- **Prospect summary:** `P(regular) × projected career PPG if regular` is an unconditional expected career scoring rate. It is a prior based on draft slot and draft-time bio data; use it alongside scouting, not as a standalone board.
- **Goalies:** logistic regression on `ln(overall pick)` only for P(50+ NHL games); holdout AUC 0.772, Brier 0.145, grouped CV AUC 0.761. Small sample (67 regular events); regular-status prior only, with no save-percentage or fantasy-points projection.
- **NCAA + combine enrichment (tested, not retained):** NCAA D-I stats (29,736 skater-seasons, 2005-06 → 2025-26) and combine top-10 results (1,428 rows) were matched to picks. In the 2008–2018 modeling window, 85 / 2,081 skater picks have pre-draft NCAA seasons and 460 have combine performance top-10s. Candidate models adding combine score and/or NCAA features gave no meaningful out-of-time improvement — e.g., P(regular) holdout AUC 0.853 baseline vs 0.849 combine-only / 0.852 NCAA-only / 0.848 both; career-scoring holdout R² 0.260 baseline vs 0.259–0.263 enriched, while grouped CV R² slipped from 0.324 to 0.315–0.320 and extra-block F-tests were non-significant. Baseline models remain final; NCAA/combine values are included as scouting-context columns in the 2026 CSV and database tables. Coverage, not concept, is the binding constraint.
- **2026 leaders (skaters, expected career PPG):** Gavin McKenna (1.16), Ivar Stenberg (0.87), Caleb Malhotra (0.74), Viggo Bjorck (0.61), Wyatt Cullen (0.51).

### Regression assumptions and diagnostics

The full diagnostics are in `reports/prediction_report.md`; key points:

- **Linearity:** current-season RESET tests pass for both cohorts (`p ≈ 0.12`, `0.11`); the prospect career-scoring model passes RESET (`p ≈ 0.97`); logistic P(regular) passes the Box-Tidwell linearity-of-logit check (`p ≈ 0.58`). The returning PPG×GP interaction is retained as a reliability control because RESET rejects without it.
- **Multicollinearity:** all VIFs are below 5 (interactions/quadratics centered).
- **Heteroskedasticity and residual normality:** both are rejected in current-season and prospect career-scoring residuals. Coefficient inference uses player-cluster robust SEs (returning current-season), HC3 (rookie current-season and prospect career-scoring), and empirical conformal prediction intervals. No normal-theory prediction intervals are reported.
- **Dependence:** holdout and CV split by season/draft class; player-cluster covariance handles repeated players across training seasons.
- **Influence:** no observation has Cook's D > 1; refitting without the top 1% of Cook's D observations moves coefficients by about one robust SE or less; convergence checks pass.
- **ANOVA:** nested block tests are reported. Decisions rely on robust Wald tests because classical ANOVA assumes homoskedastic normal errors; classical F values are included for transparency.
- **Calibration:** current-season holdout calibration slopes are near 1; the prospect probability holdout is over-predicted in level because 2016–2018 had a lower regular rate than 2008–2015, and that caveat is carried into the report.

### Team analysis, injuries, and load-bearing players (`python -m nhl_tracker team`)

- **Playoff odds:** 4,000 seeded Monte Carlo simulations of each team's remaining games. Team strength blends standings points percentage (65%) with 5-on-5 xG share from MoneyPuck game logs (35%); qualification uses top 3 per division + 2 wild cards per conference. Remaining opponents are treated as average (no strength-of-schedule term).
- **Injuries / IR:** the official NHL standings API and ESPN's public NHL injury feed are cached under `data/raw/nhl_context/`. IR/Out skaters are unavailable for current odds; Day-To-Day is 50% available. The team simulation excludes unavailable players.
- **Load-bearing players:** blends three signals — 5-on-5 on-ice vs. off-ice xG swing (0.18), actual 5-on-5 goal-difference swing (0.05), and team win% with vs. without the player (0.12 weight, shrunk by `eff_n/(eff_n+20)`) — into an estimated team-strength swing. Common-random-number with/without scenarios give `playoff_odds_with`, `playoff_odds_without`, `playoff_odds_delta`, and an estimated standings-points swing. The impact table also records `win_with`, `win_without`, `missed_games`, `win_swing`, `goal_swing_per_game`, `impact_driver`, and physical/energy context (hits, blocks, penalties drawn/taken per game). Labels: **Load-bearing**, **Important**, **Depth**, **Replaceable**.
- **Historical comparison (2021–2025):** before choosing weights, load-bearing signals were compared across historical seasons. Split-half reliability of within-season win% with/without was near zero (~0.01), and out-of-time correlations of prior-season signals with next-season team underperformance when a player was out were modest overall (xG swing ≈ −0.115 was the most consistent; goal swing ≈ −0.06; win swing ≈ −0.03; energy ≈ −0.02). The win/loss signal is therefore included at reduced weight with heavy shrinkage so it can catch subtle roles without letting small samples dominate; xG remains the primary signal. Details are in `data/raw/game_logs/load_bearing_validation.json` and `reports/team_analysis_report.md`.
- **Outputs:** `team_playoff_odds`, `team_player_impact`, and `team_injuries` tables, plus `reports/team_analysis_report.md` and CSVs under `reports/predictions/`. Team drawers show the current playoff outlook, injuries, title odds, historical playoff results, and top load-bearing players.

### Historical playoff performers and title predictor (`python -m nhl_tracker playoffs`)

- **Historical data:** caches NHL official playoff brackets and team playoff skater/goalie stats for 2016–2025 (10 playoff seasons, 158 series, 3,826 player-season rows, 1,196 career playoff profiles). Tables: `playoff_series`, `playoff_team_seasons`, `playoff_player_seasons`, `playoff_player_career`, `playoff_title_odds`, and `playoff_projected_bracket`.
- **Playoff performers:** compares each player's playoff production with their regular-season production in the same season (skater points/GP; goalie save%), shrinks for playoff games played, and aggregates career playoff GP, points/PPG, PPG delta, save% delta, clutch score, and championships. Player profiles include this history when available.
- **Series model:** logistic regression (L2-regularized, standardized features) fitted on historical series winners with a time holdout (2019–2022 train, 2023–2025 holdout). Candidate specifications compare team 5v5 xG, goal differential, prior playoff experience, prior playoff clutch, and goalie prior delta; the simplest model within 0.005 Brier of the best holdout score is retained. The selected model is `xg_plus_experience` (holdout n=45; Brier 0.218, AUC 0.828), using regular-season 5v5 xG differential plus prior playoff GP. Prior playoff clutch is shown for context because its historical coefficient was unstable.
- **Title odds and bracket:** continuously recomputed from the Team-analysis season simulation (current injuries/IR included) plus a seeded best-of-7 bracket using the series model with common-random-number draws and a conservative per-game logit cap. The projected bracket is the most likely current-standings field with simulated series win probabilities. Outputs: `playoff_title_odds`, `playoff_projected_bracket`, `reports/playoff_report.md`, and the playoff CSVs under `reports/predictions/`.
- **Bracket movement (rolling week):** each playoff run appends a compact odds/bracket snapshot to `data/raw/playoffs/movement_history.json` (kept separate from SQLite so atomic base rebuilds do not wipe it; up to 1,000 snapshots retained) and compares the current state with the snapshot closest to seven days earlier, falling back to the oldest available history until a week has accumulated. The Overview flags projected field changes, playoff odds moves ≥ 1 percentage point, finals/title odds moves ≥ 0.5 percentage points, and series matchup/winner flips; if nothing notable changed it says so. Baseline snapshots report that changes will appear once history accumulates.
- **Refresh behavior:** the background updater runs the playoff pipeline after team analysis whenever games, standings, or injuries change, so the bracket, movement history, title odds, and performers stay current.

---

## Snapshot from the latest build (2026-12-27)

| Output | Rows / size |
| --- | ---: |
| `seasons` | 19 seasons (2008-09 → 2026-27) |
| `players` (bios) | 3,460 |
| `skater_seasons` | 85,525 (17,105 player-seasons × 5 situations) |
| `goalie_seasons` | 8,935 |
| `team_seasons` | 2,930 |
| `line_seasons` | 160,085 5-on-5 forward lines / defence pairings |
| `line_members` | 458,687 decoded player-line links |
| `draft_picks` | 11,291 picks (2,721 linked to MoneyPuck; 11,278 of 11,281 real picks have birth dates) |
| `nhl_player_details` | 6,597 NHL.com landing lookups (targeted MoneyPuck + draft candidates) |
| `player_season_analysis` | 17,105 |
| `current_season_projections` (model output) | 695 players with ≥ 10 GP at the Dec 26, 2026 cutoff |
| `draft_prospect_projections` (model output) | 223 projectable 2026 picks (191 skaters + 32 goalies), incl. NCAA/combine context |
| `ncaa_skater_seasons` (research input) | 29,736 NCAA D-I skater-seasons (2005-06 → 2025-26) |
| `combine_top10_results` (research input) | 1,428 combine top-10 rows (2008–2018 + 2026) |
| `team_playoff_odds` (team output) | 32 teams with injury-adjusted and healthy playoff odds + projections |
| `team_player_impact` (load-bearing output) | 695 projected players with xG swing, with/without odds, and labels |
| `team_injuries` (injury/IR context) | 119 listed injuries (87 IR) at the latest refresh |
| `playoff_series` (history) | 158 playoff series across 2016–2025 |
| `playoff_player_career` (history) | 1,196 career playoff profiles |
| `playoff_title_odds` (prediction) | 32 teams with continuously updated title/finals/conference odds |
| `playoff_projected_bracket` (prediction) | 15 projected series (East/West + Stanley Cup Final) |
| `data/nhl.db` | ~210 MB |
| `data/raw/` | ~281 MB (game logs ~123 MB, NHL player landings ~53 MB, bios ~31 MB, NCAA ~18 MB) |

MoneyPuck's data timestamp at this snapshot was **2026-12-27 16:21 ET**; the model was rebuilt at **2026-12-27 19:44 ET**. `2008-09` through `2025-26` are treated as complete; `2026-27` is **in progress** and is excluded from the breakout report's full-season leaderboards. The current-season model uses the in-progress 2026-27 snapshot through games of Dec 26, 2026 (611 games). Current title favorite: **CAR** (~31.6% title, ~42.2% finals).

**Not included:** game-by-game goalie/team logs, play-by-play/shot data, or goalie wins/shutouts. Skater game logs for 2021-22 → 2026-27 are cached and used by the prediction model.

---

## Headline findings

These are descriptive, not projections; full tables are in `reports/breakout_rookie_report.md`.

- **Breakout qualifiers:** 126 skaters were age ≤ 25 on Oct 1, played ≥ 50 GP in 2025-26, and had ≥ 40 GP in 2024-25.
- **Biggest PPG jumps:** Macklin Celebrini (0.90 → 1.40, +0.50), Cutter Gauthier (+0.38), Leo Carlsson (+0.38), Evan Bouchard (+0.34), Mattias Samuelsson (+0.30).
- **What moved with ΔPPG across those 126 qualifiers:** ice time/GP (+0.56 correlation), own shooting % (+0.54), teammate PPG (+0.47), PP ice time/GP (+0.46), on-ice xG% (+0.32). These drivers overlap; the report shows each player's specific mix.
- **Top rookie scoring seasons (min 40 GP, 2008-09 → 2025-26):** Connor McDavid 2015-16 (1.07 PPG), Mathew Barzal 2017-18 (1.04), Artemi Panarin 2015-16 (0.96), Elias Pettersson 2018-19 (0.93), Kirill Kaprizov 2020-21 (0.93).
- **Rookie seasons by draft tier (min 40 GP):** Top 3 picks averaged 0.547 PPG (49 rookies); Top 10 0.439 (85); rest of 1st round 0.371 (171); 2nd–3rd 0.305 (235); 4th–7th 0.297 (204); undrafted 0.292 (112). Later-round/undrafted players who reach the NHL are already a selected group, so this is not a draft-hit-rate study.

---

## Outputs

```text
data/
├── raw/                          # MoneyPuck, nhl_draft/, nhl_bios/, nhl_players/, game_logs/, ncaa/, combine/, nhl_context/, headshots/, playoffs/ (gitignored)
├── nhl.db                        # SQLite database incl. prediction tables (gitignored)
└── clean_report.json             # validation checks, counts, caveats (gitignored)
reports/
├── breakout_rookie_report.md     # generated descriptive analysis report
├── prediction_report.md          # model assumptions, validation, projections
├── team_analysis_report.md       # team playoff odds, injuries, load-bearing players
├── playoff_report.md             # historical playoff performers, series model, title odds
├── predictions/
│   ├── current_season_projections.csv
│   ├── draft_prospect_projections.csv
│   ├── team_playoff_odds.csv
│   ├── team_player_impact.csv
│   ├── playoff_title_odds.csv
│   ├── playoff_player_career.csv
│   └── playoff_projected_bracket.csv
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

`sql/example_queries.sql` has 15 ready-to-run queries, including breakout seasons, rookie leaderboards, draft-tier comparisons, teammate context, team ratings, and goalie leaders:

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

## Database map

### Main tables

| Table | Grain | Unique key |
| --- | --- | --- |
| `skater_seasons` | player × season × situation | `(season, player_id, situation)` |
| `goalie_seasons` | goalie × season × situation | `(season, player_id, situation)` |
| `team_seasons` | team × season × situation | `(season, team, situation)` |
| `line_seasons` | 5-on-5 forward line or defence pairing × season × team | `(season, team, line_id, position)` |
| `line_members` | decoded player on a line | `(season, team, line_id, player_id)` |
| `players` | one row per NHL player id (bios) | `player_id` |
| `draft_picks` | one row per NHL draft pick (1979–2026), incl. NHL birth date | `(draft_year, overall_pick)`; `player_id` nullable/unique |
| `nhl_player_details` | NHL.com player landing lookups (MoneyPuck + draft candidates) | `player_id` |
| `player_season_analysis` | one row per skater-season | `(season, player_id)` |
| `seasons` | one row per season | `season` |
| `metadata` | key/value provenance, credit, definitions, caveats | `key` |
| `ncaa_skater_seasons` | NCAA D-I men's skater × season | indexed on `(season_end, name_key)` |
| `combine_top10_results` | draft year × combine test × top-10 player | indexed on `(draft_year, test_group, name_key)` |
| `current_season_projections` | player × current season projection + injury adjustment | `(season, player_id)` |
| `draft_prospect_projections` | draft pick × 2026 prospect projection | `(draft_year, overall_pick)` |
| `team_playoff_odds` | team × current season snapshot | replace on each team run |
| `team_player_impact` | projected player × current season load-bearing metrics/scenarios | indexed on `(team, player_id)` |
| `team_injuries` | current ESPN injury/IR listing per team | indexed on `team` |
| `playoff_series` | playoff series result by season/round/letter | replace on each playoff run |
| `playoff_team_seasons` | team playoff history by season | replace on each playoff run |
| `playoff_player_seasons` | playoff player production vs. regular season | replace on each playoff run |
| `playoff_player_career` | career playoff performer profile | indexed on `player_id` |
| `playoff_title_odds` | current season title/finals/conference odds | indexed on `team` |
| `playoff_projected_bracket` | projected 15-series bracket from current standings + series model | replace on each playoff run |

`situation` is `all`, `5on5`, `5on4` (power play), `4on5` (penalty kill), or `other`. `line_seasons` has only `5on5` rows; `position` is `line` (three forwards) or `pairing` (two defencemen).

MoneyPuck tables keep source stat columns with cleanups:

- Snake_case names: `I_F_xGoals` → `i_f_x_goals`, `OnIce_F_goals` → `on_ice_f_goals`, `xGoalsPercentage` → `x_goals_percentage`, `icetime`/`iceTime` → `ice_time` (seconds).
- Typos fixed: `penality*` → `penalty*`, `penalities*` → `penalties*`, `...FromxRebounds...` → `...from_x_rebounds...`.
- Team abbreviations normalized: `L.A` → `LAK`, `N.J` → `NJD`, `T.B` → `TBL`, `S.J` → `SJS`. Historical `ATL`, `ARI`, `UTA` remain their own codes.
- `season` is the starting year (`2025` = 2025-26; `2026` = 2026-27); each table gets `season_label`, and `seasons` carries `status` / `is_complete`.
- `line_id` is **TEXT**: a concatenation of 7-digit NHL player IDs (21 digits for a forward line, 14 for a pairing), larger than SQLite's signed 64-bit integer.
- For goalies, `on_goal` is shots on goal against (raw `ongoal`); saves are derived as `on_goal - goals`.

### Draft tables

`draft_picks` columns: `draft_year`, `round`, `pick_in_round`, `overall_pick`, `team_abbrev`, `team_name`, `team_pick_history`, `player_name`, `first_name`, `last_name`, `name_key`, `position_code`, `country_code`, `height_inches`, `weight_lbs`, `amateur_league`, `amateur_club`, `player_id`, `match_method`, plus `nhl_player_id`, `birth_date`, `birth_year`, and `birth_date_source`. Rows named `Void` or `Forfeited` are placeholder picks, not players.`nhl_player_id` is the NHL.com player identifier (distinct from the MoneyPuck-linked `player_id`); `birth_date_source` is `linked_player_bio`, `nhl_stats_bios`, or `nhl_search_landing`.

`match_method` is one of:

- `nhl_api_player` — linked from the NHL player endpoint's own `draftDetails` (authoritative).
- `name_exact` — unique/scored full-name match after accent normalization, including MoneyPuck's dropped-letter spellings (e.g. `Juraj Slafkovsk` ↔ `Juraj Slafkovský`).
- `name_variant` — conservative nickname/spelling match (e.g. Mitch ↔ Mitchell, Mathew ↔ Matthew).
- `name_spelling` — transliteration/dropped-vowel surname match (e.g. `Jesse Ylnen` ↔ `Jesse Ylonen`, `Anton Silaev` ↔ `Anton Silayev`).

Ambiguous same-name cases are never guessed: they are fetched from the NHL player endpoint, which either links the player or confirms undrafted status. `draft_picks.player_id` is NULL for picks that do not correspond to a MoneyPuck player, while `nhl_player_id` can still be populated from NHL.com draft/bio data. `player_draft` is the compact view of linked players and includes `draft_birth_date` / `draft_birth_date_source`.

`nhl_player_details` is not a full player dimension: it contains the cached `https://api-web.nhle.com/v1/player/{player_id}/landing` lookups for targeted MoneyPuck bios/ambiguous matches and for draft-pick search candidates, with birth date/country, position, height, weight, handedness, and draft details. Picks with missing birth dates remain NULL rather than being guessed.

### `player_season_analysis`

One row per skater-season, built by `nhl_tracker/analysis.py` and stored for fast SQL.

- **Identity / season:** `season`, `season_label`, `season_status`, `is_season_complete`, `player_id`, `player_name`, `team`, `position`, `age_at_season_start` (exact age on Oct 1), `birth_year`.
- **Draft:** `is_drafted`, `draft_year`, `draft_round`, `draft_overall_pick`, `draft_team_abbrev`, `draft_team_name`, `draft_position_code`, `draft_country_code`, `draft_amateur_league`, `draft_amateur_club`, `draft_tier` (`Top 3`, `Top 10`, `Rest of 1st`, `2nd-3rd`, `4th-7th`, `8th+`, `Undrafted`), `draft_label`, `age_at_draft_year`, `years_since_draft`.
- **Scoring / individual:** `games_played`, `goals`, `assists`, `primary_assists`, `secondary_assists`, `points`, `shots_on_goal`, `shooting_pct`, `x_goals`, `goals_above_expected`, `game_score`, `game_score_per_game`, `ice_time_seconds`, `ice_time_per_game`, rates and per-60 versions.
- **Power play / role:** power-play ice time, share, points, goals, assists, rates, and share of team points.
- **On-ice context:** goals and xG for/against, xG%, Corsi%, Fenwick%, on-ice shooting%, and per-60 versions.
- **Teammate quality (5-on-5):** `teammate_unit` (`forward_line` or `defense_pairing`), weighted teammate PPG / points per 60 / PP PPG, top teammate name and shared minutes, tracked 5v5 minutes, and `teammate_coverage_pct`.
- **Prior season / changes:** prior-season totals, rates, role, shooting, xG, and teammate values, plus deltas.
- **Experience / rookie:** `career_season_index`, `prior_games_played`, `is_first_season_in_data`, `is_rookie_season`, `rookie_season`, `rookie_season_label`, `seasons_since_rookie`.

For every tracked 5-on-5 unit a player appears on:

1. Forwards use `line` rows (other two forwards); defencemen use `pairing` rows (the other defenceman).
2. For each unit, average the other member(s)' season points per game (and points/60, PP points per game).
3. Average across the player's units, weighted by the unit's 5-on-5 ice time.

`teammate_coverage_pct` is tracked unit ice time divided by the player's total 5-on-5 ice time. Median coverage is **94.2%** (5th–95th percentile 61.5%–99.9%); 97.7% of player-seasons have a teammate-quality value. Values above 100% can occur because MoneyPuck line rows overlap slightly; low-coverage rows should be treated as noisy.

### Views

| View | Grain | What it gives you |
| --- | --- | --- |
| `skater_season_totals` | player-season | Core MoneyPuck season totals and rates with age and PP/on-ice context |
| `goalie_season_totals` | goalie-season | Games, saves, save %, GAA, xG against, goals saved above expected |
| `team_season_totals` | team-season | xG%, Corsi%, Fenwick%, goals, special teams, faceoffs, penalties, hits/takeaways/giveaways |
| `line_combos` | line/pairing-season | Decoded names, ice time, xG%/Corsi%/Fenwick%, goals for/against |
| `line_member_names` | player-line | Decoded `line_id` → player name/ordinal |
| `skater_linemates` | player-line | Line stats expanded per member, ready to self-join for teammates |
| `forward_line_pairs` | forward-line pair | Unordered forward teammate pairs with shared ice time |
| `player_draft` | linked draft pick | Compact draft-pick mapping per player |
| `rookie_seasons` | rookie player-season | `player_season_analysis` filtered to `is_rookie_season = 1` |

`sql/views.sql` contains the full definitions; `sql/example_queries.sql` has 15 explorations.

---

## Report methodology

`python -m nhl_tracker report` regenerates `reports/breakout_rookie_report.md` (the build does this automatically). Defaults:

- **Breakout qualifier:** latest complete season, age ≤ 25 on Oct 1, ≥ 50 GP in that season, ≥ 40 GP in the immediately preceding season. Ranked by `points_per_game_change`. No minimum jump is imposed.
- **Driver correlations:** Pearson correlation across qualifiers between ΔPPG and changes in PP ice time/GP, teammate PPG, own shooting %, on-ice xG%, and ice time/GP. Descriptive only.
- **Breakout by draft tier:** counts and average changes among qualifiers by `draft_tier`.
- **Rookie leaderboards and tier table:** `is_rookie_season = 1`, complete seasons, ≥ 40 GP. Undrafted rookies are shown separately.
- **Draft tiers:** `Top 3` (picks 1–3), `Top 10` (4–10), `Rest of 1st`, `2nd-3rd`, `4th-7th`, `8th+` (historical drafts), `Undrafted`.

Override with `python -m nhl_tracker report --season 2024 --top 20 --out reports/my_report.md`.

---

## Caveats

1. **Traded players do not have stint splits in the season tables.** MoneyPuck's season summary assigns one team per player-season. Use `team_season_totals` for team scoring. Line rows can span multiple teams for a traded player, so teammate metrics for traded players mix units across teams and should be treated as approximate.
2. **Teammate quality is context, not causation.** Linemate quality, PP time, and ice time move together. Coverage varies heavily by season and player, especially from 2019 onward when MoneyPuck's line rows drop sharply. Check `teammate_coverage_pct`; a large teammate change on 15% coverage is mostly noise.
3. **Line data is 5-on-5 only and changes coverage in 2019.** Roughly 10,000–13,000 line/pairing rows per season before 2019 versus roughly 2,400–3,200 after. Four historical forward-line rows encode only two player IDs; `line_members` stores what is encoded and never guesses from the hyphenated `line_name`.
4. **2026-27 is in progress.** Filter `is_season_complete = 1` for full-season work; the report does. Even complete seasons include shortened years (2012-13, 2019-20, 2020-21), so per-game counting totals are not perfectly comparable across every season.
5. **Rookie status is a proxy, not official Calder eligibility.** `is_rookie_season = 1` means: first season after 2008-09 with ≥ 25 GP, fewer than 25 prior GP in this database, and age ≤ 26 on Oct 1. Players established before 2008-09 are not flagged; a few returning veterans or late bloomers can differ from official status.
6. **Draft links are high-confidence, not omniscient.** Direct NHL player `draftDetails` links are authoritative; the rest use conservative name/position/age matching with review of ambiguous cases. Unlinked players are treated as undrafted. `match_method` and `data/clean_report.json` expose how links were made.
7. **No minimum-games filter is applied in the views/table.** Small samples produce extreme rates. Filter on `games_played`, prior GP, and/or ice time.
8. **Goalie wins and shutouts are not in MoneyPuck's season summary.** They require game-level data. `player_season_analysis` covers skaters only.
9. **xG and related metrics are MoneyPuck's model outputs**, not ground truth. `goals_above_expected` and on-ice xG% are useful process signals, not guaranteed forecasts.
10. **Projection models have limits.** The raw current-season model is a pace projection with empirical intervals; injury/IR availability and team playoff odds are applied in the separate team analysis layer, not inside the player coefficients. Trades, lineup changes, and opponent strength of schedule are not modeled; remaining games use average opponents. The prospect model is a draft-slot/bio prior without junior scoring; the goalie sample is small. Treat models as decision aids alongside scouting and news, not as certainties.
11. **Title odds are model simulations, not betting advice.** Series outcomes use a regularized historical model with current injuries and a conservative logit cap; hockey playoff series have substantial upset variance. Fractional odds are simply the model probabilities converted to ratio form.

The same source/validation warnings are written to `data/clean_report.json` on each build.

---

## Project layout

```text
nhl_tracker/
├── sources.py       # parse MoneyPuck data.htm, choose bundles vs. per-season files
├── download.py      # polite cached downloader + payload validation (CSV/ZIP/HTML/JSON)
├── clean.py         # MoneyPuck normalization, typing, key checks, line decoding
├── nhl_draft.py     # NHL draft pick download, flattening, name normalization, matching
├── draft_bios.py    # NHL historical bios + search/landing birth-date enrichment for draft picks
├── nhl_players.py   # NHL player landing details (MoneyPuck bios + draft candidates)
├── analysis.py      # player_season_analysis table (teammate quality, draft, rookies)
├── insights.py      # breakout/rookie Markdown report from SQLite
├── game_logs.py     # cached MoneyPuck skater game logs + cutoff snapshots
├── model_utils.py   # shared metrics, conformal quantiles, smearing, formatting
├── current_model.py # current-season projection model, diagnostics, validation
├── prospect_model.py# draft prospect logistic + career-scoring models, enrichment tests
├── ncaa.py          # NCAA D-I stats cache, parser, school/name matching, pre-draft features
├── combine.py       # combine top-10 cache/parsers (Topend Sports + official 2026 PDF)
├── model_report.py  # orchestrates model run, writes report/CSVs/plots/SQLite tables
├── team_analysis.py # playoff Monte Carlo, injury/IR context, load-bearing impact + validation
├── headshots.py     # lazy cached NHL.com player headshots
├── playoffs.py      # historical playoff data, performer careers, series model, title odds
├── ask.py           # natural-language read-only SQL Q&A with LLM provider adapters
├── update.py        # incremental MoneyPuck/NHL/ESPN updater + background UpdateManager
├── web.py           # read-only Flask dashboard, JSON API, preview routes
├── validation.py    # checks + clean_report.json
├── database.py      # SQLite writer, indexes, metadata, atomic replace
└── cli.py           # build, report, model, team, playoffs, update, serve
app.py               # run the local dashboard (`python app.py`)
templates/index.html # dashboard shell
static/              # dashboard CSS + JS (no build step)
sql/
├── views.sql        # analysis views
└── example_queries.sql
reports/
├── breakout_rookie_report.md
├── prediction_report.md
├── team_analysis_report.md
├── playoff_report.md
├── predictions/     # CSV projections, odds, bracket, and performer tables
└── model_diagnostics/
tests/               # offline unit tests + synthetic DB tests + snapshot integration tests
```

## Tests

```bash
python -m pytest -q
```

**87 tests pass.** They cover download-plan discovery, MoneyPuck cleaning edge cases, incremental updater current-season summary/bios refresh and atomic rebuild orchestration, draft name normalization/matching (namesakes, dropped accents, position changes, NHL-detail overrides), draft-pick birth-date enrichment sources/coverage/search filtering/verified landing matching, teammate-quality weighting, every SQL view against a synthetic database, game-log cutoff aggregation, model-helper functions, synthetic current-model fitting/diagnostics, prospect-model checks, NCAA school/name matching and feature construction, combine table/PDF parsing and feature scoring, playoff qualification/simulation, playoff movement field/odds/series diffs, rolling-week baseline selection, and snapshot history, injury classification/name matching, historical load-bearing validation metadata, lazy headshot caching/image validation, playoff parsing/probability/title-odds/bracket integration, ask-the-data SQL guardrails and tool-free JSON action loops/provider configuration, dashboard/team-analysis/playoff/ask API routes, preview security, CLI parsing, and integration checks against the locally built snapshot and prediction artifacts (skipped automatically if local data is absent).
