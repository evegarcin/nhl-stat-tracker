# Breakout & Rookie Report — through 2025-26

Generated 2026-12-22 17:38 UTC from `data/nhl.db` (snapshot source: MoneyPuck.com, updated 2026-12-22 06:51:24.789101-05:00; draft picks: NHL.com official API, 1979–2026). The in-progress season (2026-27) is excluded from full-season leaderboards.

**Data credit:** MoneyPuck.com (season stats and 5-on-5 lines) and NHL.com (draft picks). This is descriptive analysis, not a projection model or causal claim.

## 1. Breakout seasons — 2025-26

**Qualifier:** age ≤ 25 on Oct 1 of the season, at least 50 GP in 2025-26, and at least 40 GP in the prior season. Sorted by increase in points per game (PPG). 126 skaters qualified.

| Player | Team | Age | Draft | GP (prev → cur) | Pts (prev → cur) | PPG (prev → cur, Δ) | PP TOI/GP (min) | Teammate PPG | Shooting % | On-ice xG% |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Macklin Celebrini | SJS | 19 | 2024 R1 #1 | 70 → 82 | 63 → 115 | 0.90 → 1.40 (+0.50) | 2.89 → 3.48 | 0.59 → 0.70 | 10.6% → 15.7% | 53.0% → 58.0% |
| Cutter Gauthier | ANA | 21 | 2022 R1 #5 | 82 → 76 | 43 → 69 | 0.52 → 0.91 (+0.38) | 1.52 → 2.65 | 0.48 → 0.62 | 10.5% → 14.4% | 49.0% → 58.0% |
| Leo Carlsson | ANA | 20 | 2023 R1 #2 | 76 → 70 | 44 → 67 | 0.58 → 0.96 (+0.38) | 2.30 → 3.22 | 0.47 → 0.75 | 17.5% → 15.0% | 51.0% → 57.0% |
| Evan Bouchard | EDM | 25 | 2018 R1 #10 | 82 → 82 | 67 → 95 | 0.82 → 1.16 (+0.34) | 3.17 → 3.48 | 0.46 → 0.47 | 6.0% → 9.5% | 64.0% → 58.0% |
| Mattias Samuelsson | BUF | 25 | 2018 R2 #32 | 62 → 78 | 14 → 41 | 0.23 → 0.53 (+0.30) | 0.01 → 0.05 | 0.56 → 0.70 | 7.7% → 11.9% | 39.0% → 43.0% |
| Zach Benson | BUF | 20 | 2023 R1 #13 | 75 → 65 | 28 → 43 | 0.37 → 0.66 (+0.29) | 1.39 → 1.67 | 0.56 → 0.65 | 8.3% → 11.2% | 53.0% → 56.0% |
| Marat Khusnutdinov | BOS | 23 | 2020 R2 #37 | 75 → 77 | 12 → 33 | 0.16 → 0.43 (+0.27) | 0.31 → 0.62 | 0.25 → 0.79 | 12.2% → 19.2% | 36.0% → 44.0% |
| Trevor Zegras | PHI | 24 | 2019 R1 #9 | 57 → 81 | 32 → 67 | 0.56 → 0.83 (+0.27) | 2.44 → 2.78 | 0.53 → 0.65 | 12.2% → 15.6% | 51.0% → 61.0% |
| Brock Faber | MIN | 23 | 2020 R2 #45 | 78 → 80 | 29 → 51 | 0.37 → 0.64 (+0.27) | 2.16 → 1.04 | 0.33 → 0.67 | 8.1% → 8.7% | 48.0% → 51.0% |
| Josh Doan | BUF | 23 | 2021 R2 #37 | 51 → 82 | 19 → 52 | 0.37 → 0.63 (+0.26) | 1.35 → 2.68 | 0.34 → 0.68 | 8.0% → 14.7% | 64.0% → 59.0% |
| Connor Bedard | CHI | 20 | 2023 R1 #1 | 82 → 68 | 67 → 73 | 0.82 → 1.07 (+0.26) | 2.40 → 3.35 | 0.51 → 0.46 | 11.8% → 13.5% | 47.0% → 52.0% |
| Will Smith | SJS | 20 | 2023 R1 #4 | 74 → 69 | 45 → 59 | 0.61 → 0.85 (+0.25) | 1.79 → 3.11 | 0.56 → 0.98 | 14.2% → 14.5% | 49.0% → 57.0% |
| Juraj Slafkovsk | MTL | 21 | 2022 R1 #1 | 79 → 82 | 51 → 73 | 0.65 → 0.89 (+0.24) | 2.93 → 3.18 | 0.86 → 0.93 | 13.5% → 16.6% | 53.0% → 60.0% |
| Cole Caufield | MTL | 24 | 2019 R1 #15 | 82 → 81 | 70 → 88 | 0.85 → 1.09 (+0.23) | 2.90 → 3.20 | 0.80 → 0.95 | 15.4% → 19.8% | 53.0% → 63.0% |
| Jackson Blake | CAR | 22 | 2021 R4 #109 | 80 → 81 | 34 → 53 | 0.42 → 0.65 (+0.23) | 1.97 → 2.07 | 0.59 → 0.62 | 11.9% → 12.6% | 66.0% → 61.0% |


### What moved with the PPG jump?

Pearson correlation across all qualified skaters between each change variable and the change in points per game. Descriptive only — these drivers overlap (for example, more PP time and better linemates often arrive together).

| Change variable (current − prior) | Correlation with ΔPPG | n |
| --- | --- | --- |
| PP ice time / GP | +0.46 | 126 |
| Teammate PPG | +0.47 | 126 |
| Own shooting % | +0.54 | 126 |
| On-ice xG% | +0.32 | 126 |
| Ice time / GP | +0.56 | 126 |


Across the 126 qualifiers, average PPG change was +0.041; the top 15 averaged +0.298. Use the driver table above to see whether those jumps look opportunity-driven (PP time / linemates) or efficiency-driven (shooting / on-ice xG).

### Breakout qualifiers by draft tier

| Draft tier | Breakout qualifiers | Avg ΔPPG | Median ΔPPG | Avg ΔPP TOI/GP (min) | Avg ΔTeammate PPG |
| --- | --- | --- | --- | --- | --- |
| Top 3 | 16 | +0.112 | +0.080 | +0.23 | +0.059 |
| Top 10 | 28 | +0.008 | +0.007 | +0.18 | +0.016 |
| Rest of 1st | 33 | +0.029 | +0.019 | +0.05 | +0.051 |
| 2nd-3rd | 41 | +0.043 | +0.046 | +0.03 | +0.059 |
| 4th-7th | 6 | +0.048 | +0.030 | +0.06 | +0.053 |
| Undrafted | 2 | +0.057 | +0.057 | -0.02 | +0.057 |


## 2. Rookie seasons since 2008-09

**Rookie proxy:** first season after 2008-09 with at least 25 GP, fewer than 25 prior GP in this database, and age 26 or younger on Oct 1. Players already established in 2008-09 are not flagged; the age cap filters out veterans who first appear later in the data. Leaderboards below require at least 40 GP in the rookie season for a fair comparison. 1300 rookie seasons are flagged in total; 861 meet the GP cutoff.

### Top 15 rookie scoring seasons (min 40 GP)

| Player | Season | Team | Age | Draft | GP | Pts | PPG | PP Pts | PP TOI/GP (min) | Teammate PPG |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Connor McDavid | 2015-16 | EDM | 18 | 2015 R1 #1 | 45 | 48 | 1.07 | 14 | 2.77 | 0.55 |
| Mathew Barzal | 2017-18 | NYI | 20 | 2015 R1 #16 | 82 | 85 | 1.04 | 23 | 3.06 | 0.60 |
| Artemi Panarin | 2015-16 | CHI | 23 | Undrafted | 80 | 77 | 0.96 | 20 | 2.64 | 0.86 |
| Elias Pettersson | 2018-19 | VAN | 19 | 2017 R1 #5 | 71 | 66 | 0.93 | 18 | 3.46 | 0.52 |
| Kirill Kaprizov | 2020-21 | MIN | 23 | 2015 R5 #135 | 55 | 51 | 0.93 | 11 | 3.10 | 0.59 |
| Andrei Kuzmenko | 2022-23 | VAN | 26 | Undrafted | 81 | 74 | 0.91 | 17 | 2.90 | 0.84 |
| Macklin Celebrini | 2024-25 | SJS | 18 | 2024 R1 #1 | 70 | 63 | 0.90 | 15 | 2.89 | 0.59 |
| Connor Bedard | 2023-24 | CHI | 18 | 2023 R1 #1 | 68 | 61 | 0.90 | 17 | 3.19 | 0.54 |
| Brock Boeser | 2017-18 | VAN | 20 | 2015 R1 #23 | 62 | 55 | 0.89 | 21 | 2.76 | 0.56 |
| Jason Robertson | 2020-21 | DAL | 21 | 2017 R2 #39 | 51 | 45 | 0.88 | 6 | 2.13 | 0.78 |
| Patrik Laine | 2016-17 | WPG | 18 | 2016 R1 #2 | 73 | 64 | 0.88 | 8 | 2.47 | 0.78 |
| Cale Makar | 2019-20 | COL | 20 | 2017 R1 #4 | 57 | 50 | 0.88 | 16 | 3.45 | 0.36 |
| Auston Matthews | 2016-17 | TOR | 19 | 2016 R1 #1 | 82 | 69 | 0.84 | 17 | 2.27 | 0.50 |
| Ryan Nugent-Hopkins | 2011-12 | EDM | 18 | 2011 R1 #1 | 62 | 52 | 0.84 | 21 | 2.79 | 0.75 |
| Matt Boldy | 2021-22 | MIN | 20 | 2019 R1 #12 | 47 | 39 | 0.83 | 10 | 2.30 | 0.80 |


### Rookie seasons by draft tier (min 40 GP)

Draft tier compares where players were selected; it is not a projection. Later-round and undrafted rookies who make the NHL are already a selected group.

| Draft tier | Rookies | Avg GP | Avg age | Avg PPG | Median PPG | Avg PP TOI/GP (min) | Best rookie PPG |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Top 3 | 49 | 69.3 | 18.5 | 0.547 | 0.532 | 2.14 | Connor McDavid (2015-16): 1.07 |
| Top 10 | 85 | 68.8 | 19.5 | 0.439 | 0.416 | 1.67 | Elias Pettersson (2018-19): 0.93 |
| Rest of 1st | 171 | 62.0 | 20.6 | 0.371 | 0.361 | 1.20 | Mathew Barzal (2017-18): 1.04 |
| 2nd-3rd | 235 | 61.3 | 22.0 | 0.305 | 0.277 | 0.85 | Jason Robertson (2020-21): 0.88 |
| 4th-7th | 204 | 58.2 | 22.9 | 0.297 | 0.276 | 0.73 | Kirill Kaprizov (2020-21): 0.93 |
| 8th+ | 5 | 59.8 | 25.0 | 0.254 | 0.164 | 0.64 | Matt Moulson (2009-10): 0.58 |
| Undrafted | 112 | 56.1 | 24.0 | 0.292 | 0.245 | 0.70 | Artemi Panarin (2015-16): 0.96 |


### Best undrafted rookie seasons

| Player | Season | Team | Age | GP | Pts | PPG | PP TOI/GP (min) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Artemi Panarin | 2015-16 | CHI | 23 | 80 | 77 | 0.96 | 2.64 |
| Andrei Kuzmenko | 2022-23 | VAN | 26 | 81 | 74 | 0.91 | 2.90 |
| Yanni Gourde | 2017-18 | TBL | 25 | 82 | 64 | 0.78 | 1.78 |
| Cory Conacher | 2012-13 | OTT | 22 | 47 | 29 | 0.62 | 1.97 |
| Tyler Johnson | 2013-14 | TBL | 23 | 82 | 50 | 0.61 | 2.41 |
| Matt Read | 2011-12 | PHI | 25 | 79 | 47 | 0.59 | 2.33 |
| Damien Brunner | 2012-13 | DET | 26 | 44 | 26 | 0.59 | 2.73 |
| Mats Zuccarello | 2010-11 | NYR | 23 | 42 | 23 | 0.55 | 2.31 |


## Methodology & caveats

- **Breakout sample:** latest complete season through 2025-26; age ≤ 25; ≥ 50 GP in the current season; ≥ 40 GP in the immediately preceding season. ΔPPG is current minus prior. No minimum threshold on the size of the jump is imposed.
- **Teammate PPG:** for forwards, the ice-time-weighted average points per game of the other two forwards on each tracked 5-on-5 line; for defencemen, the other defenceman on each tracked pairing. It is a context proxy, not a causal estimate. Coverage varies by season and player; check `teammate_coverage_pct` in `player_season_analysis` before trusting a large change.
- **Rookie flag:** first season after 2008-09 with ≥ 25 GP, < 25 prior GP in this database, and age ≤ 26 on Oct 1. This is a transparent proxy, not the official Calder eligibility determination; it cannot identify players who were already veterans in 2008-09, and a few late-blooming or returning players may differ from official rookie status.
- **Draft data:** NHL.com official API picks for 1979–2026 (11,291 picks; 2,721 linked to a MoneyPuck player). Unlinked players are treated as undrafted. `match_method` on `draft_picks` shows how each link was made.
- **Season tables use one team per player-season.** Traded players' totals sit with one team; line rows can span teams. See the README's caveats before using team-level teammate conclusions for traded players.
- **No projection:** this report identifies historical breakouts and rookie comparisons. It does not forecast future points or account for injuries, role changes not captured by the data, or regression to the mean.
