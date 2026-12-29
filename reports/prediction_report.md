# Prediction Report — 2026-27 current season & 2026 NHL draft prospects

Generated 2026-12-29 13:20 UTC from `data/nhl.db` and cached MoneyPuck game logs. Data snapshot: MoneyPuck.com, updated 2026-12-29 06:53:23.290688-05:00; draft picks: NHL.com official API. This is a statistical projection with explicit uncertainty, not a guarantee.

**Data credit:** MoneyPuck.com (season stats, game logs, lines) and NHL.com (draft picks).

## 0. Executive summary

- **Current-season model (2026-27):** 696 projected skaters with ≥ 10 GP. On the 2025-26 holdout (n = 686), rate RMSE = 0.1605 points per team game vs 0.1973 for the current-pace baseline; R² = 0.717 vs 0.572; Spearman = 0.829 vs 0.774. Returning-player model beats the 50/50 current+prior blend (0.1649 vs 0.1824 RMSE); rookie model beats current pace (0.1321 vs 0.1748).

- **Current-season leaders:** Connor McDavid projects to 77.9 rest-of-season points (projected final 162.9); the full leaderboard and prediction intervals are below and in CSV.

- **Prospect model (2026 class):** 223 picks projected. Skater regular probability (100+ NHL GP): holdout AUC 0.853, Brier 0.134; grouped CV AUC 0.787. Conditional career scoring among regulars: holdout R² 0.257 (n = 167).

- **NCAA + combine enrichment tested, not retained:** 85 of 2081 skater picks have pre-draft NCAA seasons and 460 have combine performance top-10s; neither block improved holdout/CV accuracy. The data and features are stored for scouting context and future modeling; final prospect rankings are unchanged (section 2.5).

- **Important:** the final prospect models use only draft slot, position (career-scoring model), and draft-time size. They are priors, not junior-scoring models. The raw current-season model is pace-based; injury/IR availability adjustments and team playoff odds are applied separately in the team analysis layer. Read the assumption and caveat sections before using either in decisions.

## 1. Current-season projections — 2026-27

**Target:** rest-of-season points per remaining team game, `(final points − points at cutoff) / (82 − team games at cutoff)`. Current-season points therefore cancel out, and players who miss future games lower the target naturally. Projected ROS points = predicted rate × remaining team games; projected final points = current points + projected ROS points. Intervals describe uncertainty in scoring rate, not a separate injury forecast.

**Data:** MoneyPuck skater game logs cut on Dec 21 for 2021-22 through 2026-27 (Dec 21, 2026 for the live snapshot; teams had played 34–39 games). Training history = 2021-22 through 2025-26, skaters with ≥ 10 games at the cutoff; holdout = 2025-26 (1 season); final models refit on all five historical seasons before projecting 2026-27. Returning = prior NHL season with ≥ 20 GP; everyone else is in the rookie/no-prior cohort.

Log-target models use Duan smearing for back-transformation. Coefficients below are on the log1p scale; SEs and p-values use player-cluster robust covariance for returning skaters and HC3 for rookies.

### 1.1 Final model coefficients

**Returning skaters** (n = 2,866; log-scale R² = 0.686; smearing factor = 1.0066)

| Term | Coefficient | Robust SE | 95% CI | p |
| --- | --- | --- | --- | --- |
| Intercept | 0.3206 | 0.0033 | [0.3142, 0.3270] | <0.0001 |
| Current PPG (centered) | 0.2492 | 0.0157 | [0.2185, 0.2800] | <0.0001 |
| Prior-season PPG (centered) | 0.1737 | 0.0169 | [0.1407, 0.2068] | <0.0001 |
| GP at cutoff (centered) | 0.0035 | 0.0005 | [0.0025, 0.0044] | <0.0001 |
| Current PPG × GP (reliability interaction) | -0.0019 | 0.0015 | [-0.0049, 0.0011] | 0.2150 |
| Power-play time share (centered) | 0.1607 | 0.0206 | [0.1204, 0.2011] | <0.0001 |
| On-ice xG% (centered) | 0.0642 | 0.0355 | [-0.0053, 0.1338] | 0.0701 |
| Age on Oct 1 (centered) | -0.0021 | 0.0006 | [-0.0032, -0.0010] | 0.0003 |
| Defenceman | -0.0073 | 0.0046 | [-0.0163, 0.0017] | 0.1115 |


_The PPG×GP interaction is retained as a reliability/functional-form control: it is not individually significant here, but without it the RESET test rejects the returning model (p ≈ 0.02)._

**Rookie / no-prior skaters** (n = 478; log-scale R² = 0.501; smearing factor = 1.0058)

| Term | Coefficient | Robust SE | 95% CI | p |
| --- | --- | --- | --- | --- |
| Intercept | 0.1645 | 0.0054 | [0.1539, 0.1751] | <0.0001 |
| Current PPG (centered) | 0.3809 | 0.0282 | [0.3257, 0.4361] | <0.0001 |
| GP at cutoff (centered) | 0.0070 | 0.0007 | [0.0057, 0.0083] | <0.0001 |
| Current PPG × GP (reliability interaction) | 0.0111 | 0.0033 | [0.0047, 0.0175] | 0.0007 |


### 1.2 Regression assumption checks

Diagnostics are from the final refit on 2021-22 → 2025-26. Because homoskedasticity and normality are rejected, no normal-theory prediction intervals are used: coefficient inference uses robust covariance and prediction intervals use out-of-fold conformal residuals.

| Assumption / check | Returning model | Rookie model | Decision / remedy |
| --- | --- | --- | --- |
| Linearity / functional form (RESET, F-test p) | p = 0.120 — Pass | p = 0.109 — Pass | No correction needed; model includes a centered reliability interaction. |
| Multicollinearity (max VIF; condition number) | max VIF 4.55; cond 108.0 — Pass | max VIF 1.21; cond 45.1 — Pass | All VIFs below 5; interaction terms centered. |
| Homoskedasticity (Breusch–Pagan p) | p < 0.0001 — Not met | p = 1e-05 — Not met | Inference uses player-cluster robust SEs (returning) / HC3 (rookie). Intervals are conformal, not normal-theory. |
| Residual normality (Jarque–Bera p; skew; excess kurtosis) | p < 0.0001; skew -0.31; excess kurtosis 1.17 — Not met | p = 3e-07; skew 0.59; excess kurtosis 0.36 — Not met | n = 2,866 / 478; robust covariance and empirical conformal intervals do not rely on normal errors. |
| Independence / repeated players | 2866 rows, player clusters used for SE | Each row is a separate rookie season; HC3 used | Holdout and CV split by season; Durbin–Watson reported as a descriptive check. |
| Influential observations (max Cook's D; >1; top-1% refit) | max 0.031; 0 > 1; max coef shift 0.99 robust SE | max 0.026; 0 > 1; max coef shift 0.82 robust SE | No single observation dominates; sensitivity within about one robust SE. |
| Calibration on 2025-26 holdout (slope; intercept) | slope 1.014; intercept -0.011 | slope 1.104; intercept -0.024 | Calibration slope near 1 and intercept near 0 support the mean specification. |


### 1.3 ANOVA-style incremental block tests

Blocks are added cumulatively on the log1p target. Classical ANOVA F-tests assume homoskedastic, normal errors, so model decisions rely on the robust Wald tests; classical F values are shown for transparency.

**Returning skaters — 2021-22 → 2025-26**

| Block added | Terms | df | Classical ANOVA F | Classical p | Robust Wald χ² | Robust p |
| --- | --- | --- | --- | --- | --- | --- |
| Core performance & reliability | Current PPG (centered), Prior-season PPG (centered), GP at cutoff (centered), Current PPG × GP (reliability interaction) | 4 | — | — | — | — |
| Power-play role | Power-play time share (centered) | 1 | 92.68 | <0.0001 | 72.08 | <0.0001 |
| On-ice process | On-ice xG% (centered) | 1 | 4.12 | 0.0424 | 3.98 | 0.0460 |
| Age & position | Age on Oct 1 (centered), Defenceman | 2 | 8.93 | 0.0001 | 15.42 | 0.0004 |


**Rookie / no-prior skaters — 2021-22 → 2025-26**

| Block added | Terms | df | Classical ANOVA F | Classical p | Robust Wald χ² | Robust p |
| --- | --- | --- | --- | --- | --- | --- |
| Core performance | Current PPG (centered), GP at cutoff (centered) | 2 | — | — | — | — |
| Sample-size interaction | Current PPG × GP (reliability interaction) | 1 | 8.92 | 0.0030 | 11.50 | 0.0007 |


### 1.4 Out-of-time validation

Holdout: models fit on 2021-22 → 2024-25, evaluated on the complete 2025-26 season at the same Dec 21 cutoff. Because points to date are known, final-points errors equal ROS-points errors.

| Model / baseline | n | Rate RMSE | Rate MAE | Rate R² | Spearman | ROS pts RMSE | ROS pts MAE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| All skaters — model | 686 | 0.1605 | 0.1215 | 0.717 | 0.829 | 7.42 | 5.63 |
| All skaters — current pace baseline | 686 | 0.1973 | 0.1484 | 0.572 | 0.774 | 9.14 | 6.87 |
| Returning — model | 586 | 0.1649 | 0.1249 | 0.710 | 0.825 | 7.63 | 5.79 |
| Returning — current pace baseline | 586 | 0.2009 | 0.1490 | 0.570 | 0.785 | 9.31 | 6.90 |
| Returning — 50/50 current + prior blend | 586 | 0.1824 | 0.1384 | 0.645 | 0.807 | 8.45 | 6.41 |
| Returning — prior PPG baseline | 586 | 0.2031 | 0.1563 | 0.561 | 0.746 | 9.41 | 7.25 |
| Rookie/no-prior — model | 100 | 0.1321 | 0.1012 | 0.571 | 0.719 | 6.07 | 4.67 |
| Rookie/no-prior — current pace baseline | 100 | 0.1748 | 0.1445 | 0.250 | 0.612 | 8.08 | 6.68 |
| Rookie/no-prior — 0.8 × current pace baseline | 100 | 0.1533 | 0.1233 | 0.423 | 0.612 | 7.07 | 5.70 |


**Leave-one-season-out CV (2021-22 → 2025-26, refit per fold with fold-specific centering):**

| Model | n | Rate RMSE | Rate MAE | Rate R² | Spearman | ROS pts RMSE | ROS pts MAE |
| --- | --- | --- | --- | --- | --- | --- | --- |
| All skaters — LOOCV | 3,344 | 0.1673 | 0.1247 | 0.694 | 0.804 | 8.29 | 6.16 |
| Returning — LOOCV | 2,866 | 0.1717 | 0.1278 | 0.688 | 0.806 | 8.51 | 6.31 |
| Rookie/no-prior — LOOCV | 478 | 0.1379 | 0.1061 | 0.495 | 0.669 | 6.83 | 5.25 |


**Conformal prediction intervals** (half-widths in points per team game, calibrated from OOF absolute residuals):

| Cohort | OOF n | 80% half-width | 95% half-width | OOF coverage 80% | OOF coverage 95% | 2025-26 holdout coverage 80% | 2025-26 holdout coverage 95% |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Returning | 2,866 | 0.200 | 0.356 | 80.0% | 95.0% | 82.3% | 95.6% |
| Rookie/no-prior | 478 | 0.167 | 0.266 | 80.3% | 95.4% | 85.0% | 97.0% |


_2025-26 holdout coverage uses the OOF half-widths (which include the holdout season's residuals in calibration); the 2026-27 intervals in the CSV are calibrated on all five historical seasons and are approximate._

### 1.5 Top 2026-27 projections

| Player | Team | Age | Draft | Type | GP | Pts to date | Current PPG | Prior PPG | Proj ROS pts | Proj final pts | 80% PI (ROS pts) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Connor McDavid | EDM | 29 | 2015 R1 #1 | Returning | 40 | 85 | 2.125 | 1.683 | 77.9 | 162.9 | [69.5, 86.3] |
| Leon Draisaitl | EDM | 30 | 2014 R1 #3 | Returning | 40 | 71 | 1.775 | 1.492 | 65.2 | 136.2 | [56.8, 73.6] |
| Nathan MacKinnon | COL | 31 | 2013 R1 #1 | Returning | 22 | 34 | 1.545 | 1.588 | 56.4 | 90.4 | [47.4, 65.5] |
| Nikita Kucherov | TBL | 33 | 2011 R2 #58 | Returning | 31 | 40 | 1.290 | 1.711 | 56.0 | 96.0 | [47.2, 64.8] |
| Macklin Celebrini | SJS | 20 | 2024 R1 #1 | Returning | 39 | 55 | 1.410 | 1.402 | 53.8 | 108.8 | [45.6, 62.0] |
| Evan Bouchard | EDM | 26 | 2018 R1 #10 | Returning | 40 | 57 | 1.425 | 1.159 | 51.7 | 108.7 | [43.3, 60.1] |
| Kirill Kaprizov | MIN | 29 | 2015 R5 #135 | Returning | 37 | 56 | 1.514 | 1.141 | 51.4 | 107.4 | [43.0, 59.8] |
| Jason Robertson | DAL | 27 | 2017 R2 #39 | Returning | 36 | 45 | 1.250 | 1.171 | 51.0 | 96.0 | [42.0, 60.0] |
| Mikko Rantanen | DAL | 29 | 2015 R1 #10 | Returning | 34 | 42 | 1.235 | 1.203 | 50.2 | 92.2 | [41.2, 59.2] |
| Artemi Panarin | LAK | 34 | Undrafted | Returning | 32 | 44 | 1.375 | 1.077 | 49.5 | 93.5 | [40.3, 58.7] |
| Jack Hughes | NJD | 25 | 2019 R1 #1 | Returning | 40 | 51 | 1.275 | 1.262 | 49.0 | 100.0 | [40.6, 57.4] |
| Sebastian Aho | CAR | 29 | 2015 R2 #35 | Returning | 37 | 49 | 1.324 | 1.013 | 48.8 | 97.8 | [39.8, 57.8] |
| Matthew Tkachuk | FLA | 28 | 2016 R1 #6 | Returning | 36 | 47 | 1.306 | 1.097 | 48.8 | 95.8 | [39.9, 57.6] |
| Wyatt Johnston | DAL | 23 | 2021 R1 #23 | Returning | 35 | 42 | 1.200 | 1.049 | 47.8 | 89.8 | [38.8, 56.8] |
| Jack Eichel | VGK | 29 | 2015 R1 #2 | Returning | 39 | 45 | 1.154 | 1.216 | 47.2 | 92.2 | [38.6, 55.8] |
| David Pastrnak | BOS | 30 | 2014 R1 #25 | Returning | 33 | 39 | 1.182 | 1.299 | 46.0 | 85.0 | [37.4, 54.6] |
| Kyle Connor | WPG | 29 | 2015 R1 #17 | Returning | 40 | 48 | 1.200 | 1.122 | 44.6 | 92.6 | [36.2, 53.0] |
| Matt Boldy | MIN | 25 | 2019 R1 #12 | Returning | 40 | 44 | 1.100 | 1.118 | 44.5 | 88.5 | [36.1, 52.9] |
| Mitch Marner | VGK | 29 | 2015 R1 #4 | Returning | 37 | 45 | 1.216 | 0.988 | 44.5 | 89.5 | [35.9, 53.1] |
| Jake Guentzel | TBL | 31 | 2013 R3 #77 | Returning | 38 | 40 | 1.053 | 1.086 | 44.1 | 84.1 | [35.3, 52.9] |


**Top rookie/no-prior projections**

| Player | Team | Age | Draft | GP | Pts to date | Current PPG | Proj ROS pts | Proj final pts | 80% PI (ROS pts) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Cole Hutson | WSH | 20 | 2024 R2 #43 | 35 | 34 | 0.971 | 39.5 | 73.5 | [31.7, 47.4] |
| Ivar Stenberg | SJS | 19 | 2026 R1 #2 | 40 | 33 | 0.825 | 33.6 | 66.6 | [26.7, 40.4] |
| Roman Kantserov | CHI | 22 | 2023 R2 #44 | 37 | 27 | 0.730 | 29.8 | 56.8 | [22.3, 37.3] |
| Trevor Connelly | VGK | 20 | 2024 R1 #19 | 39 | 27 | 0.692 | 28.6 | 55.6 | [21.5, 35.8] |
| T.J. Hughes | COL | 24 | Undrafted | 37 | 24 | 0.649 | 26.6 | 50.6 | [19.0, 34.1] |
| Jonathan Lekkerimki | VAN | 22 | 2022 R1 #15 | 40 | 24 | 0.600 | 25.1 | 49.1 | [18.1, 32.1] |
| Tristan Luneau | ANA | 22 | 2022 R2 #53 | 40 | 23 | 0.575 | 24.1 | 47.1 | [17.1, 31.1] |
| William Karlsson | VGK | 33 | 2011 R2 #53 | 39 | 21 | 0.538 | 22.7 | 43.7 | [15.5, 29.8] |


All 696 projected skaters with ≥ 10 GP (including 80%/95% intervals and model features) are in `reports/predictions/current_season_projections.csv`.

![Current-season holdout calibration](model_diagnostics/current_holdout_calibration.png)

## 2. Draft prospect projections — 2026 class

**Training/validation window:** picks from 2008–2018 (2,081 skaters, 241 goalies), with career outcomes through 2025-26. Training fit: 2008–2015; holdout: 2016–2018. A skater regular is defined as 100+ NHL games; a goalie regular as 50+ NHL games.

**Scoring target:** `career_ppg_rel` = career points / sum(games played × league-average PPG for that season), so 1.0 means league-average scoring for the player's games. Latest complete league average (2025-26): 0.472 points per game (skaters with ≥ 40 GP). The two-part prospect summary is `P(regular) × projected career PPG if regular`; it is a prior, not a forecast from junior scoring, draft combine, or team development data.

### 2.1 P(skater becomes a 100+ GP regular) — logistic regression

The final probability model keeps only **ln(overall pick)**: adding position, height, and weight improved in-sample fit but did **not** improve out-of-time probability accuracy, and produced counterintuitive size signs. This is a parsimony choice made on validation, not an assumption that size is irrelevant.

| Term | Coefficient | SE | Odds ratio | 95% CI | p |
| --- | --- | --- | --- | --- | --- |
| Intercept | -0.7947 | 0.0547 | 0.452 | [-0.9020, -0.6875] | <0.0001 |
| ln(overall pick), centered | -1.3906 | 0.0720 | 0.249 | [-1.5317, -1.2496] | <0.0001 |


**Holdout 2016–2018 comparison (same training split):**

| Model | Features | n | AUC | Brier | Log loss | Train AIC |
| --- | --- | --- | --- | --- | --- | --- |
| Final: log pick only | log_pick | 576 | 0.853 | 0.1339 | 0.4309 | 1570.1 |
| Extended (not retained) | log_pick + position + height + weight | 576 | 0.838 | 0.1393 | 0.4438 | 1546.4 |


In-sample likelihood-ratio test for the three added terms: χ² = 29.71, df = 3, p < 0.0001. It is significant in-sample but does not translate into better holdout probabilities, so the simpler model is kept.

**Validation and calibration**

| Evaluation | n (events) | Mean predicted | Observed rate | AUC | Brier | Log loss |
| --- | --- | --- | --- | --- | --- | --- |
| Holdout 2016–2018 (fit 2008–2015) | 576 (167) | 34.3% | 29.0% | 0.853 | 0.1339 | 0.4309 |
| 5-fold grouped CV by draft year (2008–2018) | 2081 (685) | 32.9% | 32.9% | 0.787 | 0.1611 | 0.4948 |


| Check | Result | Interpretation / action |
| --- | --- | --- |
| Linearity of logit in ln(pick) (Box–Tidwell) | χ² = 0.31, p = 0.579 — Pass | No quadratic term needed. |
| Events per parameter | 685 events / 2 parameters = 342.5 | Well above the common ≥ 10 guideline. |
| Multicollinearity | One predictor; VIF = 1.0 | No collinearity. |
| Influence (Cook's D) | max 0.022; 123 of 2081 above 4/n | No single pick dominates; convergence reached. |
| Holdout calibration (logit scale) | intercept -0.111, slope 1.392; Hosmer–Lemeshow p = 0.0008 | 2016–2018 had a lower base rate (29.0% vs 35.1% training), so the holdout is over-predicted in level. The final model refits on 2008–2018; probabilities may still be a few points optimistic if the lower recent base rate persists. |


![Prospect probability calibration](model_diagnostics/prospect_probability_calibration.png)

### 2.2 Projected career scoring if regular — OLS on log1p scale

Fit on 685 skaters with 100+ GP. Response: `log1p(career_ppg_rel)`; back-transformed with Duan smearing (1.0197). Inference uses HC3 robust SEs.

| Term | Coefficient | SE | 95% CI | p |
| --- | --- | --- | --- | --- |
| Intercept | 0.6072 | 0.0120 | [0.5837, 0.6307] | <0.0001 |
| ln(overall pick), centered | -0.0759 | 0.0071 | [-0.0899, -0.0619] | <0.0001 |
| ln(overall pick)² (centered) | 0.0191 | 0.0043 | [0.0107, 0.0276] | <0.0001 |
| Defenceman | -0.1224 | 0.0156 | [-0.1530, -0.0918] | <0.0001 |
| Height, inches (centered) | -0.0138 | 0.0046 | [-0.0228, -0.0047] | 0.0029 |
| Weight, lbs (centered) | -0.0028 | 0.0006 | [-0.0040, -0.0016] | <0.0001 |


| Check | Result | Interpretation / action |
| --- | --- | --- |
| Linearity / functional form (RESET) | F = 0.00, p = 0.971 — Pass | Quadratic draft-slot term retained. |
| Multicollinearity | max VIF 1.65; condition number 36.1 — Pass | Centered polynomial; all VIFs < 2. |
| Homoskedasticity (Breusch–Pagan) | p = 0.0003112 — Not met | HC3 robust SEs and conformal intervals used. |
| Residual normality (Jarque–Bera; skew; excess kurtosis) | p = 4.832e-08; skew 0.53; excess kurtosis 0.26 — Not met | n = 685; HC3 inference and empirical conformal intervals do not rely on normal errors. |
| Influential observations (Cook's D; top-1% refit) | max 0.058; 0 > 1; max coef shift 0.58 HC3 SE; ΔR² +0.012 | No observation with Cook's D > 1; sensitivity is modest. |
| Independence | One row per player; Durbin–Watson 2.10 | Picks are distinct players; draft-class holdout used for validation. |


**Incremental block tests (log1p target; classical ANOVA and HC3 robust Wald):**

| Block added | Terms | df | Classical ANOVA F | Classical p | Robust Wald χ² | Robust p |
| --- | --- | --- | --- | --- | --- | --- |
| Draft slot (log pick) | ln(overall pick), centered | 1 | — | — | — | — |
| Draft-slot curvature | ln(overall pick)² (centered) | 1 | 21.60 | <0.0001 | 20.54 | <0.0001 |
| Position (defence) | Defenceman | 1 | 86.11 | <0.0001 | 93.68 | <0.0001 |
| Height & weight | Height, inches (centered), Weight, lbs (centered) | 2 | 33.73 | <0.0001 | 67.26 | <0.0001 |


**Out-of-time validation (original career-PPG-relative scale):**

| Model | Evaluation | n | RMSE | MAE | R² | Spearman |
| --- | --- | --- | --- | --- | --- | --- |
| Final OLS | Holdout 2016–2018 (fit 2008–2015) | 167 | 0.432 | 0.349 | 0.257 | 0.532 |
| Draft-slot-only OLS baseline | Holdout 2016–2018 | 167 | 0.453 | 0.372 | 0.181 | 0.401 |
| Final OLS | 5-fold grouped CV by draft year | 685 | 0.404 | 0.306 | 0.336 | 0.562 |


Conformal intervals for `career_ppg_rel` (OOF absolute residuals): 80% half-width 0.457 (OOF coverage 80.1%), 95% half-width 0.822 (OOF coverage 95.2%). The 2026 projections convert these to points per game by multiplying by the 0.472 league-average scoring level.

![Prospect career PPG holdout](model_diagnostics/prospect_career_ppg_holdout.png)

### 2.3 Goalie prospects — P(50+ NHL games)

Goalie prospects use a parsimonious logistic model on ln(overall pick) only. The sample is small (67 events across 241 goalie picks from 2008–2018); this is a low-confidence regular-status prior, not a save-percentage or fantasy-points projection.

| Term | Coefficient | SE | Odds ratio | 95% CI | p |
| --- | --- | --- | --- | --- | --- |
| Intercept | -1.0953 | 0.1630 | 0.334 | [-1.4147, -0.7759] | <0.0001 |
| ln(overall pick), centered | -1.6736 | 0.2905 | 0.188 | [-2.2430, -1.1042] | <0.0001 |


| Evaluation / check | Result |
| --- | --- |
| Holdout 2016–2018 (fit 2008–2015) | n 68 (15 events); AUC 0.772; Brier 0.1448; log loss 0.4553; mean predicted 26.6% vs observed 22.1% |
| 5-fold grouped CV by draft year | n 241; AUC 0.761; Brier 0.1699; log loss 0.5138 |
| Linearity of logit (Box–Tidwell) | p = 0.102 — Pass |
| Events per parameter; Cook's D | 67 / 2 = 33.5; max Cook's D 0.102 |
| Holdout calibration | logit intercept +0.079, slope 1.425; Hosmer–Lemeshow p = 0.6923 |


### 2.4 2026 draft prospect projections

**Top 15 skater prospects by expected career scoring rate** (`P(regular) × projected career PPG if regular`; projected PPG is in the 2025-26 league scoring environment):

| Rank | Pick | Player | Pos | Country | Size | Amateur league | P(100+ GP) | Proj career PPG if regular | 80% PI (if regular) | Expected career PPG (unconditional) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | Gavin McKenna | LW | CAN | 72″ / 170 lb | BIG10 | 0.995 | 1.114 | [0.90, 1.33] | 1.108 |
| 2 | 2 | Ivar Stenberg | LW | SWE | 71″ / 190 lb | SWEDEN | 0.986 | 0.851 | [0.64, 1.07] | 0.839 |
| 3 | 3 | Caleb Malhotra | C | CAN | 74″ / 185 lb | OHL | 0.976 | 0.725 | [0.51, 0.94] | 0.707 |
| 4 | 8 | Viggo Bjorck | C | SWE | 69″ / 180 lb | SWEDEN | 0.913 | 0.646 | [0.43, 0.86] | 0.590 |
| 5 | 10 | Wyatt Cullen | LW | USA | 73″ / 183 lb | NTDP - USHL | 0.885 | 0.547 | [0.33, 0.76] | 0.484 |
| 6 | 11 | Tynan Lawrence | C | CAN | 73″ / 183 lb | H-EAST | 0.870 | 0.535 | [0.32, 0.75] | 0.466 |
| 7 | 4 | Daxon Rudolph | D | CAN | 75″ / 205 lb | WHL | 0.965 | 0.469 | [0.25, 0.68] | 0.453 |
| 8 | 12 | Alexander Command | C | SWE | 73″ / 187 lb | SWEDEN-JR. | 0.856 | 0.513 | [0.30, 0.73] | 0.440 |
| 9 | 6 | Carson Carels | D | CAN | 74″ / 194 lb | WHL | 0.940 | 0.453 | [0.24, 0.67] | 0.425 |
| 10 | 15 | Nikita Klepov | RW | USA | 72″ / 186 lb | OHL | 0.813 | 0.504 | [0.29, 0.72] | 0.410 |
| 11 | 5 | Alberts Smits | D | LVA | 75″ / 209 lb | GERMANY | 0.953 | 0.427 | [0.21, 0.64] | 0.407 |
| 12 | 7 | Chase Reid | D | USA | 75″ / 190 lb | OHL | 0.926 | 0.430 | [0.21, 0.65] | 0.398 |
| 13 | 19 | Elton Hermansson | RW | SWE | 73″ / 182 lb | SWEDEN-2 | 0.758 | 0.478 | [0.26, 0.69] | 0.362 |
| 14 | 22 | Liam Ruck | RW | CAN | 72″ / 174 lb | WHL | 0.719 | 0.498 | [0.28, 0.71] | 0.358 |
| 15 | 14 | Oscar Hemming | LW | FIN | 76″ / 204 lb | H-EAST | 0.828 | 0.414 | [0.20, 0.63] | 0.342 |


**Top 8 goalie prospects by P(50+ NHL games):**

| Rank | Pick | Player | Country | Size | Amateur league | P(50+ NHL GP) |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 42 | Tobias Trejbal | CZE | 76″ / 198 lb | USHL | 0.616 |
| 2 | 56 | Yuri Ivanov | RUS | 75″ / 166 lb | RUSSIA-JR. | 0.498 |
| 3 | 62 | Martin Psohlavec | CZE | 77″ / 183 lb | CZECHIA-JR. | 0.456 |
| 4 | 67 | Danai Shaiikov | KAZ | 74″ / 186 lb | QMJHL | 0.424 |
| 5 | 70 | Dmitri Borichev | RUS | 74″ / 188 lb | RUSSIA-JR. | 0.406 |
| 6 | 71 | Samuel Hrenak | SVK | 75″ / 190 lb | USHL | 0.400 |
| 7 | 78 | Dmitri Ivchenko | RUS | 75″ / 179 lb | RUSSIA-JR. | 0.363 |
| 8 | 79 | Michal Orsulak | CZE | 76″ / 224 lb | WHL | 0.358 |


All 223 projectable 2026 picks (skaters and goalies, with intervals, ranks, and NCAA/combine scouting-context columns) are in `reports/predictions/draft_prospect_projections.csv`.

### 2.5 NCAA and NHL Combine enrichment — tested, not retained

Two new cached source families were added and evaluated as candidate prospect features. The test was strict: only pre-draft NCAA seasons (seasons ending in draft_year−3 through draft_year) were used, and combine features were built from top-10 event finishes. Features were considered retained only if they improved held-out draft-class and grouped-CV performance.

- **NCAA D-I men's hockey:** 29,736 skater-seasons from 21 seasons (2005-06 through 2025-26), source: **College Hockey News NCAA D-I men's hockey stats archive**. NCAA.com only exposes recent seasons/top-50 lists and stats.ncaa.org blocks automated requests, so this archive is used.
- **NHL Combine:** 1,428 top-10 rows across 12 draft years. Historical 2008–2018 top-10 lists come from Topend Sports' compilation of combine results; the 2026 class comes from the official NHL 2026 combine results PDF (top 25 per test, trimmed to top 10). Performance tests exclude height/weight/wingspan/body-fat and FMS screens. This is not a complete all-invitee combine table; missing = not top 10.
- **Coverage in the 2008–2018 skater-pick modeling window:** pre-draft NCAA seasons match **85 / 2081** skater picks (58 in training years, 27 in holdout years); combine performance top-10s match **460 / 2081** (333 training, 127 holdout). For the 2026 skater class: 10 NCAA and 47 combine top-10 matches among 191 skaters.
- **Matching:** NCAA school + name matching linked 157 picks (including 12 nickname-fallback matches such as Phil/Phillip and Will/William); combine matching linked 1,057 player-test rows, with 122 rows matching no drafted player (combine invitees who went undrafted or name edge cases).

**Candidate model A — P(skater becomes a 100+ GP regular), logistic regression:**

| Features added to baseline | Holdout AUC | Holdout Brier | Holdout log loss | CV AUC | CV Brier | CV log loss | In-sample LRT p |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline: ln(overall pick) | 0.853 | 0.1339 | 0.4309 | 0.787 | 0.1611 | 0.4948 | — |
| combine only | 0.849 | 0.1365 | 0.4367 | 0.787 | 0.1612 | 0.4951 | 0.5131 |
| NCAA pre-draft only | 0.852 | 0.1335 | 0.4293 | 0.788 | 0.1604 | 0.4930 | 0.0081 |
| combine + NCAA | 0.848 | 0.1364 | 0.4358 | 0.788 | 0.1605 | 0.4933 | 0.0178 |


**Candidate model B — career scoring if regular, OLS on log1p scale:**

| Features added to baseline | Holdout R² | Holdout RMSE | Holdout MAE | Holdout Spearman | CV R² | CV RMSE | CV Spearman | Extra-block F p |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Baseline features | 0.257 | 0.432 | 0.349 | 0.532 | 0.336 | 0.404 | 0.562 | — |
| combine only | 0.261 | 0.431 | 0.347 | 0.534 | 0.332 | 0.405 | 0.560 | 0.1839 |
| NCAA pre-draft only | 0.256 | 0.432 | 0.349 | 0.530 | 0.333 | 0.405 | 0.560 | 0.7800 |
| combine + NCAA | 0.261 | 0.431 | 0.347 | 0.533 | 0.328 | 0.407 | 0.557 | 0.4457 |


**Decision:** Neither enrichment block earned a place in the final models. Adding combine top-10 score did not improve P(regular) or career-scoring validation; adding NCAA pre-draft features changed holdout/CV metrics only at the third decimal and produced unstable coefficient signs in a small, selected NCAA subset. The baseline models remain final. The NCAA and combine features are retained in the database, in `draft_prospect_projections.csv` as scouting context, and as separate tables, but they do not change the 2026 rankings. Coverage is the main limitation: only ~4% of skater picks have pre-draft NCAA seasons and combine data are top-10 lists rather than full invitee results. Revisit if full historical combine test values and junior/NCAA data for a larger share of picks become available.

**2026 combine top-10 context** (scouting context; not used in the final model rank):

| Pick | Player | Pos | Amateur league | Top-10 tests | Combine perf. score | Final model rank |
| --- | --- | --- | --- | --- | --- | --- |
| 41 | Niklas Aaram-Olsen | LW | SWEDEN-JR. | 7 | 0.364 | 34 |
| 69 | Ethan MacKenzie | D | WHL | 7 | 0.314 | 76 |
| 20 | Ilia Morozov | C | NCHC | 6 | 0.271 | 21 |
| 50 | Mathis Preston | RW | WHL | 7 | 0.264 | 38 |
| 143 | Beckham Edwards | C | OHL | 4 | 0.236 | 110 |
| 77 | Charlie Morrison | D | QMJHL | 6 | 0.229 | 95 |
| 181 | Cole Zurawski | RW | OHL | 6 | 0.207 | 138 |
| 107 | Landon Nycz | D | H-EAST | 5 | 0.200 | 130 |


**2026 pre-draft NCAA scoring context** (scouting context; not used in the final model rank):

| Pick | Player | Pos | NCAA GP | PPG (draft season) | PPG rel. to NCAA avg | Class code | Final model rank |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | Gavin McKenna | LW | 35 | 1.457 | 3.69 | 1 | 1 |
| 96 | Adam Valentini | C | 40 | 0.675 | 1.71 | 1 | 70 |
| 205 | Robert Cowan | RW | 39 | 0.615 | 1.56 | 1 | 141 |
| 9 | Keaton Verhoeff | D | 36 | 0.556 | 1.41 | 1 | 19 |
| 20 | Ilia Morozov | C | 36 | 0.556 | 1.41 | 1 | 21 |
| 14 | Oscar Hemming | LW | 19 | 0.421 | 1.07 | 1 | 15 |
| 11 | Tynan Lawrence | C | 18 | 0.389 | 0.99 | 1 | 6 |
| 93 | Cooper Cleaves | D | 30 | 0.333 | 0.84 | 1 | 109 |


## 3. Reproducibility and artifacts

```bash
python -m nhl_tracker build          # data pipeline + SQLite + breakout report
python -m nhl_tracker model          # cache game logs/NCAA/combine inputs, fit models, write report
python -m nhl_tracker model --refresh # re-download game logs + NCAA + combine, refit everything
```

- `reports/prediction_report.md` — this report.
- `reports/predictions/current_season_projections.csv` — all 2026-27 skaters with ≥ 10 GP, projections, intervals, and features.
- `reports/predictions/draft_prospect_projections.csv` — all 2026 skaters/goalies with prospect probabilities and scoring projections.
- SQLite tables `current_season_projections` and `draft_prospect_projections` are replaced on each model run; research inputs are stored in `ncaa_skater_seasons` and `combine_top10_results`.
- `reports/model_diagnostics/` — calibration and holdout plots.

## 4. Caveats

- **Cutoff and target:** historical training/validation snapshots use Dec 21 data; the live 2026-27 snapshot uses the latest cached game date (20261227; 618 games). Training seasons are 2021-22 through 2025-26, all 82-game seasons; 2020-21 (56 games) is not used. The target is rest-of-season points per remaining team game, so projections assume the player remains available for team games; no injury model is included.
- **Heteroskedasticity and non-normality are present in the current-season residuals.** This is why inference uses robust covariance and intervals use conformal residuals. Do not interpret classical OLS standard errors or normal-theory prediction intervals from this model.
- **Current-season model inputs:** current PPG, prior PPG, GP at cutoff, a PPG×GP reliability interaction, power-play time share, on-ice xG%, age, and position for returning skaters; current PPG, GP, and the interaction for rookies. Teammate quality is in `player_season_analysis` but was not retained: current-season line data is full-season/leaky, and exploratory prior-season teammate/role context added collinearity (VIF > 6) without a meaningful validation gain.
- **Prospect probability calibration drift:** the 2016–2018 holdout had a 29.0% regular rate versus 35.1% in 2008–2015, so the holdout over-predicted in level (Hosmer–Lemeshow p < 0.001). The final model refits on 2008–2018, but 2026 probabilities should be treated as relative rankings with a few points of possible level error. The goalie model is based on only 67 regular events across 241 picks.
- **Prospect model inputs are limited to draft slot, position, and draft-time size in the final model.** NCAA pre-draft scoring (College Hockey News archive) and NHL combine top-10 finishes (Topend Sports 2008-2018; official NHL 2026 PDF) were added, evaluated, and not retained because they did not improve out-of-time validation. Coverage is sparse (~4% of skater picks for pre-draft NCAA; combine top-10 lists, not full invitee values), and no junior/CHL/USHL scoring, combine testing for non-top-10 players, skating data, or team-development context is included. Treat prospect rankings as a prior to combine with scouting and junior production.
- **Draft-class window / follow-up:** outcomes are measured through 2025-26. Picks from 2018 have had up to eight NHL seasons to accumulate games; later classes (2019+) are not used for training because their careers are censored.
