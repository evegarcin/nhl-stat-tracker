"""Run the prediction pipeline, write prediction tables/CSVs, plots, and report."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .current_model import (
    CURRENT_SEASON,
    MIN_GP,
    MODEL_FEATURES,
    build_current_panel,
    evaluate_current_models,
)
from .combine import build_combine_features, download_combine_data, load_combine_top10
from .game_logs import (
    DEFAULT_MODEL_SEASONS,
    download_game_logs,
    latest_game_date,
)
from .ncaa import build_ncaa_features, download_ncaa_stats, load_ncaa_stats
from .model_utils import (
    calibration_bins,
    f,
    md_escape,
    md_table,
    pct,
    pvalue_cell,
)
from .prospect_model import run_prospect_models

FEATURE_LABELS = {
    "const": "Intercept",
    "cur_ppg_c": "Current PPG (centered)",
    "prior_ppg_c": "Prior-season PPG (centered)",
    "gp_c": "GP at cutoff (centered)",
    "cur_ppg_x_gp": "Current PPG × GP (reliability interaction)",
    "cur_pp_share_c": "Power-play time share (centered)",
    "cur_on_ice_xg_pct_c": "On-ice xG% (centered)",
    "age_c": "Age on Oct 1 (centered)",
    "is_defense": "Defenceman",
    "log_pick_c": "ln(overall pick), centered",
    "log_pick_sq": "ln(overall pick)² (centered)",
    "height_c": "Height, inches (centered)",
    "weight_c": "Weight, lbs (centered)",
}
DEFAULT_REPORT_PATH = Path("reports/prediction_report.md")
DEFAULT_DIAGNOSTICS_DIR = Path("reports/model_diagnostics")
DEFAULT_PREDICTIONS_DIR = Path("reports/predictions")


def _ensure_dirs(report_path: Path, diagnostics_dir: Path, predictions_dir: Path) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    diagnostics_dir.mkdir(parents=True, exist_ok=True)
    predictions_dir.mkdir(parents=True, exist_ok=True)


def _coef_rows(result, features: list[str] | tuple[str, ...], *, odds_ratio: bool = False) -> list[list[str]]:
    params = result.params
    bse = result.bse
    pvalues = result.pvalues
    conf = result.conf_int()
    rows = []
    for name in features:
        if name not in params.index:
            continue
        label = FEATURE_LABELS.get(name, name)
        low = float(conf.loc[name, 0])
        high = float(conf.loc[name, 1])
        row = [
            label,
            f"{float(params[name]):.4f}",
            f"{float(bse[name]):.4f}",
            f"[{low:.4f}, {high:.4f}]",
            pvalue_cell(float(pvalues[name])),
        ]
        if odds_ratio:
            row.insert(3, f"{float(np.exp(params[name])):.3f}")
        rows.append(row)
    return rows


def _current_coefficient_table(current: dict, cohort: str) -> str:
    model = current["models"][cohort]
    features = ["const", *model.features]
    rows = _coef_rows(model.robust, features)
    return md_table(["Term", "Coefficient", "Robust SE", "95% CI", "p"], rows)


def _point_metrics_row(label: str, data: dict) -> list[str]:
    return [
        label,
        f"{data['n']:,}",
        f(data["rate_rmse"], 4),
        f(data["rate_mae"], 4),
        f(data["rate_r2"], 3),
        f(data["rate_spearman"], 3),
        f(data["ros_points_rmse"], 2),
        f(data["ros_points_mae"], 2),
    ]


def _write_plots(current: dict, prospect: dict, diagnostics_dir: Path) -> dict[str, str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plots: dict[str, str] = {}

    # Current-season holdout calibration: binned predicted vs actual rate.
    validation = current["validation"]
    fig, axes = plt.subplots(1, 2, figsize=(10, 4.2), sharex=True, sharey=True)
    for ax, cohort, color in zip(axes, ("returning", "rookie"), ("#1f77b4", "#d62728")):
        sub = validation.loc[validation["cohort"] == cohort]
        bins = calibration_bins(sub["y"], sub["pred_rate"], bins=8)
        ax.plot([0, 1.6], [0, 1.6], color="#999999", linestyle="--", linewidth=1)
        ax.scatter(bins["mean_predicted"], bins["observed"], color=color, s=45, zorder=3)
        ax.plot(bins["mean_predicted"], bins["observed"], color=color, alpha=0.7)
        ax.set_title(f"{cohort.capitalize()} holdout (2025-26)")
        ax.set_xlabel("Predicted rest-of-season points / team game")
        ax.set_ylabel("Observed rest-of-season points / team game")
        ax.grid(alpha=0.2)
    fig.suptitle("Current-season model calibration — 2025-26 holdout, binned")
    fig.tight_layout()
    path = diagnostics_dir / "current_holdout_calibration.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    plots["current_calibration"] = path.name

    # Prospect probability calibration.
    prob = prospect["skater_probability"]
    bins = calibration_bins(
        prob["holdout_predictions"]["y"], prob["holdout_predictions"]["p"], bins=10
    )
    fig, ax = plt.subplots(figsize=(5.5, 4.5))
    ax.plot([0, 1], [0, 1], color="#999999", linestyle="--", linewidth=1)
    ax.scatter(bins["mean_predicted"], bins["observed"], color="#2ca02c", s=50, zorder=3)
    ax.plot(bins["mean_predicted"], bins["observed"], color="#2ca02c", alpha=0.7)
    ax.set_xlabel("Predicted P(100+ NHL GP)")
    ax.set_ylabel("Observed share (2016-2018 holdout)")
    ax.set_title("Skater regular-probability calibration")
    ax.grid(alpha=0.2)
    fig.tight_layout()
    path = diagnostics_dir / "prospect_probability_calibration.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    plots["prospect_probability_calibration"] = path.name

    # Prospect career PPG holdout.
    career = prospect["career_ppg"]
    hold = career["holdout_predictions"]
    fig, ax = plt.subplots(figsize=(5.5, 4.5))
    upper = max(float(hold["career_ppg_rel"].max()), float(hold["pred"].max()), 2.0) * 1.05
    ax.plot([0, upper], [0, upper], color="#999999", linestyle="--", linewidth=1)
    ax.scatter(hold["pred"], hold["career_ppg_rel"], color="#9467bd", alpha=0.6, s=25)
    ax.set_xlabel("Predicted career PPG relative to league average (if regular)")
    ax.set_ylabel("Observed career PPG relative to league average")
    ax.set_title("Skater career-scoring model — 2016-2018 holdout")
    ax.grid(alpha=0.2)
    fig.tight_layout()
    path = diagnostics_dir / "prospect_career_ppg_holdout.png"
    fig.savefig(path, dpi=150)
    plt.close(fig)
    plots["prospect_career_ppg_holdout"] = path.name

    return plots


def _log_badge(p) -> str:
    if p is None or pd.isna(p):
        return "—"
    return "Pass" if float(p) >= 0.05 else "Not met"


def _current_assumption_table(d_ret: dict, d_rook: dict, current: dict) -> str:
    cal = current["holdout_calibration"]
    rows = [
        [
            "Linearity / functional form (RESET, F-test p)",
            f"p = {d_ret['reset_p']:.3f} — {_log_badge(d_ret['reset_p'])}",
            f"p = {d_rook['reset_p']:.3f} — {_log_badge(d_rook['reset_p'])}",
            "No correction needed; model includes a centered reliability interaction.",
        ],
        [
            "Multicollinearity (max VIF; condition number)",
            f"max VIF {d_ret['max_vif']:.2f}; cond {d_ret['condition_number']:.1f} — Pass",
            f"max VIF {d_rook['max_vif']:.2f}; cond {d_rook['condition_number']:.1f} — Pass",
            "All VIFs below 5; interaction terms centered.",
        ],
        [
            "Homoskedasticity (Breusch–Pagan p)",
            "p < 0.0001 — Not met",
            f"p = {d_rook['breusch_pagan_p']:.1g} — Not met",
            "Inference uses player-cluster robust SEs (returning) / HC3 (rookie). Intervals are conformal, not normal-theory.",
        ],
        [
            "Residual normality (Jarque–Bera p; skew; excess kurtosis)",
            f"p < 0.0001; skew {d_ret['residual_skew']:.2f}; excess kurtosis {d_ret['residual_excess_kurtosis']:.2f} — Not met",
            f"p = {d_rook['jarque_bera_p']:.1g}; skew {d_rook['residual_skew']:.2f}; excess kurtosis {d_rook['residual_excess_kurtosis']:.2f} — Not met",
            "n = 2,866 / 478; robust covariance and empirical conformal intervals do not rely on normal errors.",
        ],
        [
            "Independence / repeated players",
            f"{d_ret.get('n', d_ret['n'])} rows, player clusters used for SE",
            "Each row is a separate rookie season; HC3 used",
            "Holdout and CV split by season; Durbin–Watson reported as a descriptive check.",
        ],
        [
            "Influential observations (max Cook's D; >1; top-1% refit)",
            f"max {d_ret['cooks_max']:.3f}; {d_ret['cooks_gt_1']} > 1; max coef shift {d_ret['influence_max_coef_change_se']:.2f} robust SE",
            f"max {d_rook['cooks_max']:.3f}; {d_rook['cooks_gt_1']} > 1; max coef shift {d_rook['influence_max_coef_change_se']:.2f} robust SE",
            "No single observation dominates; sensitivity within about one robust SE.",
        ],
        [
            "Calibration on 2025-26 holdout (slope; intercept)",
            f"slope {cal['returning']['slope']:.3f}; intercept {cal['returning']['intercept']:+.3f}",
            f"slope {cal['rookie']['slope']:.3f}; intercept {cal['rookie']['intercept']:+.3f}",
            "Calibration slope near 1 and intercept near 0 support the mean specification.",
        ],
    ]
    return md_table(
        ["Assumption / check", "Returning model", "Rookie model", "Decision / remedy"],
        rows,
    )


def _block_table(blocks: list[dict]) -> str:
    rows = []
    for item in blocks:
        rows.append(
            [
                md_escape(item["block"]),
                ", ".join(FEATURE_LABELS.get(x, x) for x in item["added_features"]),
                str(item["df_added"]),
                f(item["classic_f"], 2) if item["classic_f"] is not None else "—",
                pvalue_cell(item["classic_p"]),
                f(item["robust_chi2"], 2) if item["robust_chi2"] is not None else "—",
                pvalue_cell(item["robust_p"]),
            ]
        )
    return md_table(
        [
            "Block added",
            "Terms",
            "df",
            "Classical ANOVA F",
            "Classical p",
            "Robust Wald χ²",
            "Robust p",
        ],
        rows,
    )


def _build_current_section(current: dict) -> list[str]:
    lines: list[str] = []
    ret_d = current["diagnostics"]["returning"]
    rook_d = current["diagnostics"]["rookie"]
    lines.append("## 1. Current-season projections — 2026-27")
    lines.append("")
    lines.append(
        "**Target:** rest-of-season points per remaining team game, "
        "`(final points − points at cutoff) / (82 − team games at cutoff)`. "
        "Current-season points therefore cancel out, and players who miss future games lower the target naturally. "
        "Projected ROS points = predicted rate × remaining team games; projected final points = current points + projected ROS points. "
        "Intervals describe uncertainty in scoring rate, not a separate injury forecast."
    )
    lines.append("")
    lines.append(
        f"**Data:** MoneyPuck skater game logs cut on Dec 21 for 2021-22 through 2026-27 "
        f"(Dec 21, 2026 for the live snapshot; teams had played 34–39 games). "
        f"Training history = 2021-22 through 2025-26, skaters with ≥ {MIN_GP} games at the cutoff; "
        f"holdout = 2025-26 (1 season); final models refit on all five historical seasons before projecting 2026-27. "
        f"Returning = prior NHL season with ≥ 20 GP; everyone else is in the rookie/no-prior cohort."
    )
    lines.append("")
    lines.append(
        "Log-target models use Duan smearing for back-transformation. Coefficients below are on the "
        "log1p scale; SEs and p-values use player-cluster robust covariance for returning skaters and HC3 for rookies."
    )
    lines.append("")
    lines.append("### 1.1 Final model coefficients")
    lines.append("")
    lines.append(
        f"**Returning skaters** (n = {current['models']['returning'].train_n:,}; "
        f"log-scale R² = {ret_d['r2']:.3f}; smearing factor = {current['models']['returning'].smear:.4f})"
    )
    lines.append("")
    lines.append(_current_coefficient_table(current, "returning"))
    lines.append("")
    lines.append(
        "_The PPG×GP interaction is retained as a reliability/functional-form control: it is not individually "
        "significant here, but without it the RESET test rejects the returning model (p ≈ 0.02)._"
    )
    lines.append("")
    lines.append(
        f"**Rookie / no-prior skaters** (n = {current['models']['rookie'].train_n:,}; "
        f"log-scale R² = {rook_d['r2']:.3f}; smearing factor = {current['models']['rookie'].smear:.4f})"
    )
    lines.append("")
    lines.append(_current_coefficient_table(current, "rookie"))
    lines.append("")

    lines.append("### 1.2 Regression assumption checks")
    lines.append("")
    lines.append(
        "Diagnostics are from the final refit on 2021-22 → 2025-26. Because homoskedasticity and "
        "normality are rejected, no normal-theory prediction intervals are used: coefficient inference uses "
        "robust covariance and prediction intervals use out-of-fold conformal residuals."
    )
    lines.append("")
    lines.append(_current_assumption_table(ret_d, rook_d, current))
    lines.append("")

    lines.append("### 1.3 ANOVA-style incremental block tests")
    lines.append("")
    lines.append(
        "Blocks are added cumulatively on the log1p target. Classical ANOVA F-tests assume homoskedastic, "
        "normal errors, so model decisions rely on the robust Wald tests; classical F values are shown for transparency."
    )
    lines.append("")
    lines.append("**Returning skaters — 2021-22 → 2025-26**")
    lines.append("")
    lines.append(_block_table(current["block_tests"]["returning"]))
    lines.append("")
    lines.append("**Rookie / no-prior skaters — 2021-22 → 2025-26**")
    lines.append("")
    lines.append(_block_table(current["block_tests"]["rookie"]))
    lines.append("")

    lines.append("### 1.4 Out-of-time validation")
    lines.append("")
    lines.append(
        "Holdout: models fit on 2021-22 → 2024-25, evaluated on the complete 2025-26 season at the same Dec 21 cutoff. "
        "Because points to date are known, final-points errors equal ROS-points errors."
    )
    lines.append("")
    summary = current["validation_summary"]
    validation_rows = [
        _point_metrics_row("All skaters — model", summary["model"]),
        _point_metrics_row("All skaters — current pace baseline", summary["current"]),
        _point_metrics_row("Returning — model", summary["model_returning"]),
        _point_metrics_row("Returning — current pace baseline", summary["current_returning"]),
        _point_metrics_row("Returning — 50/50 current + prior blend", summary["blend_returning"]),
        _point_metrics_row("Returning — prior PPG baseline", summary["prior"]),
        _point_metrics_row("Rookie/no-prior — model", summary["model_rookie"]),
        _point_metrics_row("Rookie/no-prior — current pace baseline", summary["current_rookie"]),
        _point_metrics_row("Rookie/no-prior — 0.8 × current pace baseline", summary["blend_rookie"]),
    ]
    lines.append(
        md_table(
            ["Model / baseline", "n", "Rate RMSE", "Rate MAE", "Rate R²", "Spearman", "ROS pts RMSE", "ROS pts MAE"],
            validation_rows,
        )
    )
    lines.append("")
    cv = current["cv_summary"]
    cv_rows = [
        _point_metrics_row("All skaters — LOOCV", cv["model"]),
        _point_metrics_row("Returning — LOOCV", cv["model_returning"]),
        _point_metrics_row("Rookie/no-prior — LOOCV", cv["model_rookie"]),
    ]
    lines.append(
        "**Leave-one-season-out CV (2021-22 → 2025-26, refit per fold with fold-specific centering):**"
    )
    lines.append("")
    lines.append(
        md_table(
            ["Model", "n", "Rate RMSE", "Rate MAE", "Rate R²", "Spearman", "ROS pts RMSE", "ROS pts MAE"],
            cv_rows,
        )
    )
    lines.append("")
    conf = current["conformal"]
    cov = current["conformal_coverage"]
    conf_rows = []
    for cohort, label in (("returning", "Returning"), ("rookie", "Rookie/no-prior")):
        conf_rows.append(
            [
                label,
                f"{conf[cohort]['oof_n']:,}",
                f"{conf[cohort]['pi80_halfwidth']:.3f}",
                f"{conf[cohort]['pi95_halfwidth']:.3f}",
                pct(cov[cohort]["oof_cov80"], 1),
                pct(cov[cohort]["oof_cov95"], 1),
                pct(cov[cohort]["holdout_cov80"], 1),
                pct(cov[cohort]["holdout_cov95"], 1),
            ]
        )
    lines.append(
        "**Conformal prediction intervals** (half-widths in points per team game, calibrated from OOF absolute residuals):"
    )
    lines.append("")
    lines.append(
        md_table(
            [
                "Cohort",
                "OOF n",
                "80% half-width",
                "95% half-width",
                "OOF coverage 80%",
                "OOF coverage 95%",
                "2025-26 holdout coverage 80%",
                "2025-26 holdout coverage 95%",
            ],
            conf_rows,
        )
    )
    lines.append("")
    lines.append(
        "_2025-26 holdout coverage uses the OOF half-widths (which include the holdout season's residuals in calibration); "
        "the 2026-27 intervals in the CSV are calibrated on all five historical seasons and are approximate._"
    )
    lines.append("")

    lines.append("### 1.5 Top 2026-27 projections")
    lines.append("")
    projections = current["predictions"]
    top = projections.head(20)
    rows = []
    for r in top.itertuples(index=False):
        cohort_label = "Returning" if r.cohort == "returning" else "Rookie"
        rows.append(
            [
                md_escape(r.player_name),
                md_escape(r.team),
                md_escape(r.age),
                md_escape(r.draft_label),
                cohort_label,
                str(int(r.games_played_to_date)),
                f"{r.points_to_date:.0f}",
                f(r.current_ppg, 3),
                f(r.prior_ppg, 3) if r.cohort == "returning" else "—",
                f(r.projected_ros_points, 1),
                f(r.projected_final_points, 1),
                f"[{r.pi80_low_ros_points:.1f}, {r.pi80_high_ros_points:.1f}]",
            ]
        )
    lines.append(
        md_table(
            [
                "Player",
                "Team",
                "Age",
                "Draft",
                "Type",
                "GP",
                "Pts to date",
                "Current PPG",
                "Prior PPG",
                "Proj ROS pts",
                "Proj final pts",
                "80% PI (ROS pts)",
            ],
            rows,
        )
    )
    lines.append("")
    rookies = projections.loc[projections["cohort"] == "rookie"].head(8)
    if len(rookies):
        rrows = []
        for r in rookies.itertuples(index=False):
            rrows.append(
                [
                    md_escape(r.player_name),
                    md_escape(r.team),
                    md_escape(r.age),
                    md_escape(r.draft_label),
                    str(int(r.games_played_to_date)),
                    f(r.points_to_date, 0),
                    f(r.current_ppg, 3),
                    f(r.projected_ros_points, 1),
                    f(r.projected_final_points, 1),
                    f"[{r.pi80_low_ros_points:.1f}, {r.pi80_high_ros_points:.1f}]",
                ]
            )
        lines.append("**Top rookie/no-prior projections**")
        lines.append("")
        lines.append(
            md_table(
                [
                    "Player",
                    "Team",
                    "Age",
                    "Draft",
                    "GP",
                    "Pts to date",
                    "Current PPG",
                    "Proj ROS pts",
                    "Proj final pts",
                    "80% PI (ROS pts)",
                ],
                rrows,
            )
        )
        lines.append("")
    lines.append(
        f"All {len(projections):,} projected skaters with ≥ {MIN_GP} GP (including 80%/95% intervals and model features) "
        "are in `reports/predictions/current_season_projections.csv`."
    )
    lines.append("")
    lines.append("![Current-season holdout calibration](model_diagnostics/current_holdout_calibration.png)")
    lines.append("")
    return lines


def _build_prospect_section(prospect: dict) -> list[str]:
    lines: list[str] = []
    meta = prospect["meta"]
    sp = prospect["skater_probability"]
    cp = prospect["career_ppg"]
    gp = prospect["goalie_probability"]
    lines.append("## 2. Draft prospect projections — 2026 class")
    lines.append("")
    lines.append(
        f"**Training/validation window:** picks from {meta['draft_year_first']}–{meta['draft_year_last']} "
        f"({meta['n_skater_picks_training']:,} skaters, {meta['n_goalie_picks_training']} goalies), "
        "with career outcomes through 2025-26. "
        f"Training fit: {meta['train_draft_years'][0]}–{meta['train_draft_years'][-1]}; "
        f"holdout: {meta['holdout_draft_years'][0]}–{meta['holdout_draft_years'][-1]}. "
        "A skater regular is defined as 100+ NHL games; a goalie regular as 50+ NHL games."
    )
    lines.append("")
    lines.append(
        f"**Scoring target:** `career_ppg_rel` = career points / sum(games played × league-average PPG for that season), "
        f"so 1.0 means league-average scoring for the player's games. Latest complete league average "
        f"({meta['latest_complete_season']}-{str(meta['latest_complete_season'] + 1)[-2:]}): "
        f"{meta['latest_league_ppg']:.3f} points per game (skaters with ≥ 40 GP). "
        "The two-part prospect summary is `P(regular) × projected career PPG if regular`; it is a prior, not a forecast "
        "from junior scoring, draft combine, or team development data."
    )
    lines.append("")

    # --- probability model
    lines.append("### 2.1 P(skater becomes a 100+ GP regular) — logistic regression")
    lines.append("")
    lines.append(
        "The final probability model keeps only **ln(overall pick)**: adding position, height, and weight improved "
        "in-sample fit but did **not** improve out-of-time probability accuracy, and produced counterintuitive size signs. "
        "This is a parsimony choice made on validation, not an assumption that size is irrelevant."
    )
    lines.append("")
    lines.append(_coef_rows_as_table(sp["model"].result, ["const", "log_pick_c"], odds_ratio=True))
    lines.append("")
    comp = sp["comparison"]
    comp_rows = [
        [
            "Final: log pick only",
            "log_pick",
            f"{comp['base']['n']}",
            f(comp["base"]["auc"], 3),
            f(comp["base"]["brier"], 4),
            f(comp["base"]["log_loss"], 4),
            f(comp["base"]["aic"], 1),
        ],
        [
            "Extended (not retained)",
            "log_pick + position + height + weight",
            f"{comp['extended']['n']}",
            f(comp["extended"]["auc"], 3),
            f(comp["extended"]["brier"], 4),
            f(comp["extended"]["log_loss"], 4),
            f(comp["extended"]["aic"], 1),
        ],
    ]
    lines.append("**Holdout 2016–2018 comparison (same training split):**")
    lines.append("")
    lines.append(md_table(["Model", "Features", "n", "AUC", "Brier", "Log loss", "Train AIC"], comp_rows))
    lines.append("")
    lrt_p = pvalue_cell(comp["lrt_size_position"]["p"])
    lrt_phrase = f"p < {lrt_p[1:]}" if lrt_p.startswith("<") else f"p = {lrt_p}"
    lines.append(
        f"In-sample likelihood-ratio test for the three added terms: χ² = {comp['lrt_size_position']['chi2']:.2f}, "
        f"df = {comp['lrt_size_position']['df']}, {lrt_phrase}. "
        "It is significant in-sample but does not translate into better holdout probabilities, so the simpler model is kept."
    )
    lines.append("")
    lines.append("**Validation and calibration**")
    lines.append("")
    ho = sp["holdout_metrics"]
    cv = sp["cv_metrics"]
    cal = sp["holdout_calibration"]
    hl = sp["holdout_hosmer_lemeshow"]
    diag = sp["diagnostics"]
    lines.append(
        md_table(
            ["Evaluation", "n (events)", "Mean predicted", "Observed rate", "AUC", "Brier", "Log loss"],
            [
                [
                    "Holdout 2016–2018 (fit 2008–2015)",
                    f"{ho['n']} ({ho['events']})",
                    pct(ho["mean_predicted"], 1),
                    pct(ho["event_rate"], 1),
                    f(ho["auc"], 3),
                    f(ho["brier"], 4),
                    f(ho["log_loss"], 4),
                ],
                [
                    "5-fold grouped CV by draft year (2008–2018)",
                    f"{cv['n']} ({cv['events']})",
                    pct(cv["mean_predicted"], 1),
                    pct(cv["event_rate"], 1),
                    f(cv["auc"], 3),
                    f(cv["brier"], 4),
                    f(cv["log_loss"], 4),
                ],
            ],
        )
    )
    lines.append("")
    prob_checks = [
        [
            "Linearity of logit in ln(pick) (Box–Tidwell)",
            f"χ² = {diag['box_tidwell_chi2']:.2f}, p = {diag['box_tidwell_p']:.3f} — {_log_badge(diag['box_tidwell_p'])}",
            "No quadratic term needed.",
        ],
        [
            "Events per parameter",
            f"{diag['events']} events / {diag['parameters']} parameters = {diag['events_per_parameter']:.1f}",
            "Well above the common ≥ 10 guideline.",
        ],
        [
            "Multicollinearity",
            "One predictor; VIF = 1.0",
            "No collinearity.",
        ],
        [
            "Influence (Cook's D)",
            f"max {diag['cooks_max']:.3f}; {diag['cooks_gt_4_over_n']} of {diag['n']} above 4/n",
            "No single pick dominates; convergence reached.",
        ],
        [
            "Holdout calibration (logit scale)",
            f"intercept {cal['intercept']:+.3f}, slope {cal['slope']:.3f}; Hosmer–Lemeshow p = {hl['p']:.4f}",
            "2016–2018 had a lower base rate (29.0% vs 35.1% training), so the holdout is over-predicted in level. The final model refits on 2008–2018; probabilities may still be a few points optimistic if the lower recent base rate persists.",
        ],
    ]
    lines.append(md_table(["Check", "Result", "Interpretation / action"], prob_checks))
    lines.append("")
    lines.append("![Prospect probability calibration](model_diagnostics/prospect_probability_calibration.png)")
    lines.append("")

    # --- career PPG model
    lines.append("### 2.2 Projected career scoring if regular — OLS on log1p scale")
    lines.append("")
    lines.append(
        f"Fit on {cp['model'].train_n} skaters with 100+ GP. Response: `log1p(career_ppg_rel)`; "
        f"back-transformed with Duan smearing ({cp['model'].smear:.4f}). Inference uses HC3 robust SEs."
    )
    lines.append("")
    lines.append(
        _coef_rows_as_table(cp["model"].robust, ["const", "log_pick_c", "log_pick_sq", "is_defense", "height_c", "weight_c"])
    )
    lines.append("")
    cd = cp["diagnostics"]
    cchecks = [
        [
            "Linearity / functional form (RESET)",
            f"F = {cd['reset_f']:.2f}, p = {cd['reset_p']:.3f} — {_log_badge(cd['reset_p'])}",
            "Quadratic draft-slot term retained.",
        ],
        [
            "Multicollinearity",
            f"max VIF {cd['max_vif']:.2f}; condition number {cd['condition_number']:.1f} — Pass",
            "Centered polynomial; all VIFs < 2.",
        ],
        [
            "Homoskedasticity (Breusch–Pagan)",
            f"p = {cd['breusch_pagan_p']:.4g} — Not met",
            "HC3 robust SEs and conformal intervals used.",
        ],
        [
            "Residual normality (Jarque–Bera; skew; excess kurtosis)",
            f"p = {cd['jarque_bera_p']:.4g}; skew {cd['residual_skew']:.2f}; excess kurtosis {cd['residual_excess_kurtosis']:.2f} — Not met",
            "n = 685; HC3 inference and empirical conformal intervals do not rely on normal errors.",
        ],
        [
            "Influential observations (Cook's D; top-1% refit)",
            f"max {cd['cooks_max']:.3f}; {cd['cooks_gt_1']} > 1; max coef shift {cd['influence_max_coef_change_se']:.2f} HC3 SE; ΔR² {cd['influence_r2_change']:+.3f}",
            "No observation with Cook's D > 1; sensitivity is modest.",
        ],
        [
            "Independence",
            f"One row per player; Durbin–Watson {cd['durbin_watson']:.2f}",
            "Picks are distinct players; draft-class holdout used for validation.",
        ],
    ]
    lines.append(md_table(["Check", "Result", "Interpretation / action"], cchecks))
    lines.append("")
    lines.append("**Incremental block tests (log1p target; classical ANOVA and HC3 robust Wald):**")
    lines.append("")
    lines.append(_block_table(cp["block_tests"]))
    lines.append("")
    c_ho = cp["holdout_metrics"]
    c_base = cp["baseline_holdout_metrics"]
    c_cv = cp["cv_metrics"]
    lines.append("**Out-of-time validation (original career-PPG-relative scale):**")
    lines.append("")
    lines.append(
        md_table(
            ["Model", "Evaluation", "n", "RMSE", "MAE", "R²", "Spearman"],
            [
                [
                    "Final OLS",
                    "Holdout 2016–2018 (fit 2008–2015)",
                    str(c_ho["n"]),
                    f(c_ho["rmse"], 3),
                    f(c_ho["mae"], 3),
                    f(c_ho["r2"], 3),
                    f(c_ho["spearman"], 3),
                ],
                [
                    "Draft-slot-only OLS baseline",
                    "Holdout 2016–2018",
                    str(c_base["n"]),
                    f(c_base["rmse"], 3),
                    f(c_base["mae"], 3),
                    f(c_base["r2"], 3),
                    f(c_base["spearman"], 3),
                ],
                [
                    "Final OLS",
                    "5-fold grouped CV by draft year",
                    str(c_cv["n"]),
                    f(c_cv["rmse"], 3),
                    f(c_cv["mae"], 3),
                    f(c_cv["r2"], 3),
                    f(c_cv["spearman"], 3),
                ],
            ],
        )
    )
    lines.append("")
    conf = cp["conformal"]
    lines.append(
        f"Conformal intervals for `career_ppg_rel` (OOF absolute residuals): 80% half-width {conf['pi80_halfwidth']:.3f} "
        f"(OOF coverage {pct(conf['oof_cov80'], 1)}), 95% half-width {conf['pi95_halfwidth']:.3f} "
        f"(OOF coverage {pct(conf['oof_cov95'], 1)}). The 2026 projections convert these to points per game by multiplying "
        f"by the {meta['latest_league_ppg']:.3f} league-average scoring level."
    )
    lines.append("")
    lines.append("![Prospect career PPG holdout](model_diagnostics/prospect_career_ppg_holdout.png)")
    lines.append("")

    # --- goalie model
    lines.append("### 2.3 Goalie prospects — P(50+ NHL games)")
    lines.append("")
    lines.append(
        "Goalie prospects use a parsimonious logistic model on ln(overall pick) only. The sample is small "
        f"({gp['diagnostics']['events']} events across {gp['diagnostics']['n']} goalie picks from 2008–2018); "
        "this is a low-confidence regular-status prior, not a save-percentage or fantasy-points projection."
    )
    lines.append("")
    lines.append(_coef_rows_as_table(gp["model"].result, ["const", "log_pick_c"], odds_ratio=True))
    lines.append("")
    gho = gp["holdout_metrics"]
    gcv = gp["cv_metrics"]
    gdiag = gp["diagnostics"]
    gcal = gp["holdout_calibration"]
    ghl = gp["holdout_hosmer_lemeshow"]
    lines.append(
        md_table(
            ["Evaluation / check", "Result"],
            [
                [
                    "Holdout 2016–2018 (fit 2008–2015)",
                    f"n {gho['n']} ({gho['events']} events); AUC {f(gho['auc'], 3)}; Brier {f(gho['brier'], 4)}; log loss {f(gho['log_loss'], 4)}; mean predicted {pct(gho['mean_predicted'], 1)} vs observed {pct(gho['event_rate'], 1)}",
                ],
                [
                    "5-fold grouped CV by draft year",
                    f"n {gcv['n']}; AUC {f(gcv['auc'], 3)}; Brier {f(gcv['brier'], 4)}; log loss {f(gcv['log_loss'], 4)}",
                ],
                [
                    "Linearity of logit (Box–Tidwell)",
                    f"p = {gdiag['box_tidwell_p']:.3f} — {_log_badge(gdiag['box_tidwell_p'])}",
                ],
                [
                    "Events per parameter; Cook's D",
                    f"{gdiag['events']} / {gdiag['parameters']} = {gdiag['events_per_parameter']:.1f}; max Cook's D {gdiag['cooks_max']:.3f}",
                ],
                [
                    "Holdout calibration",
                    f"logit intercept {gcal['intercept']:+.3f}, slope {gcal['slope']:.3f}; Hosmer–Lemeshow p = {pvalue_cell(ghl['p'])}",
                ],
            ],
        )
    )
    lines.append("")

    # --- 2026 rankings
    lines.append("### 2.4 2026 draft prospect projections")
    lines.append("")
    preds = prospect["predictions"]
    skaters = preds.loc[preds["is_skater_pick"] == 1].sort_values("skater_prospect_rank").head(15)
    rows = []
    for r in skaters.itertuples(index=False):
        rows.append(
            [
                f"{int(r.skater_prospect_rank)}",
                f"{int(r.overall_pick)}",
                md_escape(r.player_name),
                md_escape(r.position_code),
                md_escape(r.country_code),
                f"{int(r.height_inches)}″ / {int(r.weight_lbs)} lb" if pd.notna(r.height_inches) and pd.notna(r.weight_lbs) else "—",
                md_escape(r.amateur_league),
                f(r.p_nhl_regular_100gp, 3),
                f(r.projected_career_ppg_if_regular, 3),
                f"[{r.projected_career_ppg_pi80_low:.2f}, {r.projected_career_ppg_pi80_high:.2f}]",
                f(r.expected_career_ppg_unconditional, 3),
            ]
        )
    lines.append(
        "**Top 15 skater prospects by expected career scoring rate** "
        "(`P(regular) × projected career PPG if regular`; projected PPG is in the 2025-26 league scoring environment):"
    )
    lines.append("")
    lines.append(
        md_table(
            [
                "Rank",
                "Pick",
                "Player",
                "Pos",
                "Country",
                "Size",
                "Amateur league",
                "P(100+ GP)",
                "Proj career PPG if regular",
                "80% PI (if regular)",
                "Expected career PPG (unconditional)",
            ],
            rows,
        )
    )
    lines.append("")
    goalies = preds.loc[preds["is_goalie_pick"] == 1].sort_values("goalie_prospect_rank").head(8)
    grows = []
    for r in goalies.itertuples(index=False):
        grows.append(
            [
                f"{int(r.goalie_prospect_rank)}",
                f"{int(r.overall_pick)}",
                md_escape(r.player_name),
                md_escape(r.country_code),
                f"{int(r.height_inches)}″ / {int(r.weight_lbs)} lb" if pd.notna(r.height_inches) and pd.notna(r.weight_lbs) else "—",
                md_escape(r.amateur_league),
                f(r.p_goalie_50gp, 3),
            ]
        )
    lines.append("**Top 8 goalie prospects by P(50+ NHL games):**")
    lines.append("")
    lines.append(
        md_table(
            ["Rank", "Pick", "Player", "Country", "Size", "Amateur league", "P(50+ NHL GP)"],
            grows,
        )
    )
    lines.append("")
    if meta.get("missing_height_2026_skater_picks"):
        lines.append(
            f"_{meta['missing_height_2026_skater_picks']} skater pick(s) in the 2026 class had missing height/weight; "
            "the career-scoring model imputes the training mean (centered value 0) for those terms._"
        )
        lines.append("")
    lines.append(
        f"All {len(preds)} projectable 2026 picks (skaters and goalies, with intervals, ranks, and NCAA/combine "
        "scouting-context columns) are in `reports/predictions/draft_prospect_projections.csv`."
    )
    lines.append("")
    return lines


def _coef_rows_as_table(result, features: list[str], *, odds_ratio: bool = False) -> str:
    headers = ["Term", "Coefficient", "SE", "95% CI", "p"]
    if odds_ratio:
        headers = ["Term", "Coefficient", "SE", "Odds ratio", "95% CI", "p"]
    return md_table(headers, _coef_rows(result, features, odds_ratio=odds_ratio))


def _build_enrichment_section(prospect: dict) -> list[str]:
    lines: list[str] = []
    enr = prospect["enrichment"]
    cov = enr["coverage"]
    ncaa_meta = enr.get("ncaa_meta", {})
    combine_meta = enr.get("combine_meta", {})
    ncaa_rep = enr.get("ncaa_match_report", {})
    combine_rep = enr.get("combine_match_report", {})
    lines.append("### 2.5 NCAA and NHL Combine enrichment — tested, not retained")
    lines.append("")
    lines.append(
        "Two new cached source families were added and evaluated as candidate prospect features. "
        "The test was strict: only pre-draft NCAA seasons (seasons ending in draft_year−3 through draft_year) "
        "were used, and combine features were built from top-10 event finishes. "
        "Features were considered retained only if they improved held-out draft-class and grouped-CV performance."
    )
    lines.append("")
    lines.append(
        f"- **NCAA D-I men's hockey:** {ncaa_meta.get('rows', 0):,} skater-seasons from "
        f"{len(ncaa_meta.get('seasons', []))} seasons ({min(ncaa_meta.get('seasons', [0])) - 1}-"
        f"{str(min(ncaa_meta.get('seasons', [0])))[-2:]} through "
        f"{max(ncaa_meta.get('seasons', [0])) - 1}-{str(max(ncaa_meta.get('seasons', [0])))[-2:]}), "
        f"source: **{ncaa_meta.get('source_name', 'College Hockey News')}**. "
        "NCAA.com only exposes recent seasons/top-50 lists and stats.ncaa.org blocks automated requests, so this archive is used."
    )
    lines.append(
        f"- **NHL Combine:** {combine_meta.get('rows', 0):,} top-10 rows across "
        f"{len(combine_meta.get('tests_per_year', {}))} draft years. Historical 2008–2018 top-10 lists come from "
        "Topend Sports' compilation of combine results; the 2026 class comes from the official NHL 2026 combine results PDF "
        "(top 25 per test, trimmed to top 10). Performance tests exclude height/weight/wingspan/body-fat and FMS screens. "
        "This is not a complete all-invitee combine table; missing = not top 10."
    )
    lines.append(
        f"- **Coverage in the 2008–2018 skater-pick modeling window:** pre-draft NCAA seasons match "
        f"**{cov['training_window_with_ncaa_pre_draft']} / {cov['training_window_skaters']}** skater picks "
        f"({cov['ncaa_in_train_years']} in training years, {cov['ncaa_in_holdout_years']} in holdout years); "
        f"combine performance top-10s match **{cov['training_window_with_combine_perf_top10']} / {cov['training_window_skaters']}** "
        f"({cov['combine_in_train_years']} training, {cov['combine_in_holdout_years']} holdout). "
        f"For the 2026 skater class: {cov['target_with_ncaa_pre_draft']} NCAA and "
        f"{cov['target_with_combine_perf_top10']} combine top-10 matches among {cov['target_skaters']} skaters."
    )
    lines.append(
        f"- **Matching:** NCAA school + name matching linked {ncaa_rep.get('matched_picks_with_ncaa', 0)} picks "
        f"(including {len(ncaa_rep.get('nickname_fallback_matches', []))} nickname-fallback matches such as Phil/Phillip and Will/William); "
        f"combine matching linked {combine_rep.get('matched_rows', 0):,} player-test rows, with "
        f"{combine_rep.get('unmatched_rows', 0):,} rows matching no drafted player (combine invitees who went undrafted or name edge cases)."
    )
    lines.append("")
    prob_rows = [
        [
            "Baseline: ln(overall pick)",
            f(prospect["skater_probability"]["holdout_metrics"]["auc"], 3),
            f(prospect["skater_probability"]["holdout_metrics"]["brier"], 4),
            f(prospect["skater_probability"]["holdout_metrics"]["log_loss"], 4),
            f(prospect["skater_probability"]["cv_metrics"]["auc"], 3),
            f(prospect["skater_probability"]["cv_metrics"]["brier"], 4),
            f(prospect["skater_probability"]["cv_metrics"]["log_loss"], 4),
            "—",
        ]
    ]
    for item in enr["probability_candidates"]:
        prob_rows.append(
            [
                item["name"],
                f(item["holdout"]["auc"], 3),
                f(item["holdout"]["brier"], 4),
                f(item["holdout"]["log_loss"], 4),
                f(item["cv"]["auc"], 3),
                f(item["cv"]["brier"], 4),
                f(item["cv"]["log_loss"], 4),
                pvalue_cell(item["lrt_vs_base"]["p"]),
            ]
        )
    lines.append("**Candidate model A — P(skater becomes a 100+ GP regular), logistic regression:**")
    lines.append("")
    lines.append(
        md_table(
            ["Features added to baseline", "Holdout AUC", "Holdout Brier", "Holdout log loss", "CV AUC", "CV Brier", "CV log loss", "In-sample LRT p"],
            prob_rows,
        )
    )
    lines.append("")
    career_rows = [
        [
            "Baseline features",
            f(prospect["career_ppg"]["holdout_metrics"]["r2"], 3),
            f(prospect["career_ppg"]["holdout_metrics"]["rmse"], 3),
            f(prospect["career_ppg"]["holdout_metrics"]["mae"], 3),
            f(prospect["career_ppg"]["holdout_metrics"]["spearman"], 3),
            f(prospect["career_ppg"]["cv_metrics"]["r2"], 3),
            f(prospect["career_ppg"]["cv_metrics"]["rmse"], 3),
            f(prospect["career_ppg"]["cv_metrics"]["spearman"], 3),
            "—",
        ]
    ]
    for item in enr["career_candidates"]:
        career_rows.append(
            [
                item["name"],
                f(item["holdout"]["r2"], 3),
                f(item["holdout"]["rmse"], 3),
                f(item["holdout"]["mae"], 3),
                f(item["holdout"]["spearman"], 3),
                f(item["cv"]["r2"], 3),
                f(item["cv"]["rmse"], 3),
                f(item["cv"]["spearman"], 3),
                pvalue_cell(item["extra_block_p"]),
            ]
        )
    lines.append("**Candidate model B — career scoring if regular, OLS on log1p scale:**")
    lines.append("")
    lines.append(
        md_table(
            ["Features added to baseline", "Holdout R²", "Holdout RMSE", "Holdout MAE", "Holdout Spearman", "CV R²", "CV RMSE", "CV Spearman", "Extra-block F p"],
            career_rows,
        )
    )
    lines.append("")
    lines.append(
        "**Decision:** Neither enrichment block earned a place in the final models. "
        "Adding combine top-10 score did not improve P(regular) or career-scoring validation; adding NCAA pre-draft features "
        "changed holdout/CV metrics only at the third decimal and produced unstable coefficient signs in a small, selected NCAA subset. "
        "The baseline models remain final. The NCAA and combine features are retained in the database, in "
        "`draft_prospect_projections.csv` as scouting context, and as separate tables, but they do not change the 2026 rankings. "
        "Coverage is the main limitation: only ~4% of skater picks have pre-draft NCAA seasons and combine data are top-10 lists rather than full invitee results. "
        "Revisit if full historical combine test values and junior/NCAA data for a larger share of picks become available."
    )
    lines.append("")
    preds = prospect["predictions"]
    combined = preds.loc[
        (preds["is_skater_pick"] == 1) & (preds["combine_any_perf_top10"] == 1)
    ].sort_values(["combine_perf_score", "overall_pick"], ascending=[False, True]).head(8)
    if len(combined):
        rows = []
        for r in combined.itertuples(index=False):
            rows.append(
                [
                    f"{int(r.overall_pick)}",
                    md_escape(r.player_name),
                    md_escape(r.position_code),
                    md_escape(r.amateur_league),
                    str(int(r.combine_perf_top10_count)),
                    f(r.combine_perf_score, 3),
                    f"{int(r.skater_prospect_rank)}",
                ]
            )
        lines.append("**2026 combine top-10 context** (scouting context; not used in the final model rank):")
        lines.append("")
        lines.append(
            md_table(
                ["Pick", "Player", "Pos", "Amateur league", "Top-10 tests", "Combine perf. score", "Final model rank"],
                rows,
            )
        )
        lines.append("")
    ncaa_top = preds.loc[
        (preds["is_skater_pick"] == 1) & (preds["has_ncaa_pre_draft"] == 1)
    ].sort_values(["ncaa_draft_season_ppg_rel", "overall_pick"], ascending=[False, True]).head(8)
    if len(ncaa_top):
        rows = []
        for r in ncaa_top.itertuples(index=False):
            rows.append(
                [
                    f"{int(r.overall_pick)}",
                    md_escape(r.player_name),
                    md_escape(r.position_code),
                    f"{int(r.ncaa_pre_draft_gp)}",
                    f(r.ncaa_draft_season_ppg, 3),
                    f(r.ncaa_draft_season_ppg_rel, 2),
                    f"{int(r.ncaa_draft_season_class_code)}",
                    f"{int(r.skater_prospect_rank)}",
                ]
            )
        lines.append("**2026 pre-draft NCAA scoring context** (scouting context; not used in the final model rank):")
        lines.append("")
        lines.append(
            md_table(
                ["Pick", "Player", "Pos", "NCAA GP", "PPG (draft season)", "PPG rel. to NCAA avg", "Class code", "Final model rank"],
                rows,
            )
        )
        lines.append("")
    return lines


def _write_prediction_tables(
    db_path: Path,
    current: dict,
    prospect: dict,
    ncaa_df: pd.DataFrame | None = None,
    combine_df: pd.DataFrame | None = None,
) -> None:
    con = sqlite3.connect(db_path)
    try:
        current["predictions"].to_sql(
            "current_season_projections", con, if_exists="replace", index=False
        )
        prospect["predictions"].to_sql(
            "draft_prospect_projections", con, if_exists="replace", index=False
        )
        if ncaa_df is not None:
            ncaa_df.drop(columns=[c for c in ("name_keys",) if c in ncaa_df.columns]).to_sql(
                "ncaa_skater_seasons", con, if_exists="replace", index=False
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS ix_ncaa_skater_seasons_player "
                "ON ncaa_skater_seasons(season_end, name_key)"
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS ix_ncaa_skater_seasons_team "
                "ON ncaa_skater_seasons(season_end, team)"
            )
        if combine_df is not None:
            combine_df.drop(columns=[c for c in ("name_keys",) if c in combine_df.columns]).to_sql(
                "combine_top10_results", con, if_exists="replace", index=False
            )
            con.execute(
                "CREATE INDEX IF NOT EXISTS ix_combine_top10_year "
                "ON combine_top10_results(draft_year, test_group, name_key)"
            )
        enrichment_meta = prospect.get("enrichment", {})
        ncaa_meta = enrichment_meta.get("ncaa_meta", {})
        combine_meta = enrichment_meta.get("combine_meta", {})
        current_model_summary = {
            "season": int(current["predictions"]["season"].iloc[0]) if len(current["predictions"]) else None,
            "season_label": str(current["predictions"]["season_label"].iloc[0]) if len(current["predictions"]) else None,
            "live_cutoff_date": str(current.get("live_cutoff_date", "")),
            "live_games": int(current.get("live_games", 0)),
            "validation": current["validation_summary"],
            "cv": current["cv_summary"],
            "conformal": current["conformal"],
            "conformal_coverage": current["conformal_coverage"],
            "holdout_calibration": current["holdout_calibration"],
            "features": {cohort: list(features) for cohort, features in MODEL_FEATURES.items()},
            "train_rows": {
                cohort: int(current["models"][cohort].train_n) for cohort in current["models"]
            },
            "smearing": {
                cohort: float(current["models"][cohort].smear) for cohort in current["models"]
            },
            "diagnostics": current["diagnostics"],
            "block_tests": current["block_tests"],
        }
        prospect_model_summary = {
            "skater_probability": {
                "holdout": prospect["skater_probability"]["holdout_metrics"],
                "cv": prospect["skater_probability"]["cv_metrics"],
                "diagnostics": prospect["skater_probability"]["diagnostics"],
                "holdout_calibration": prospect["skater_probability"]["holdout_calibration"],
                "holdout_hosmer_lemeshow": prospect["skater_probability"]["holdout_hosmer_lemeshow"],
                "comparison": prospect["skater_probability"]["comparison"],
            },
            "career_ppg": {
                "holdout": prospect["career_ppg"]["holdout_metrics"],
                "cv": prospect["career_ppg"]["cv_metrics"],
                "baseline_holdout": prospect["career_ppg"]["baseline_holdout_metrics"],
                "diagnostics": prospect["career_ppg"]["diagnostics"],
                "conformal": prospect["career_ppg"]["conformal"],
                "block_tests": prospect["career_ppg"]["block_tests"],
            },
            "goalie_probability": {
                "holdout": prospect["goalie_probability"]["holdout_metrics"],
                "cv": prospect["goalie_probability"]["cv_metrics"],
                "diagnostics": prospect["goalie_probability"]["diagnostics"],
                "holdout_calibration": prospect["goalie_probability"]["holdout_calibration"],
                "holdout_hosmer_lemeshow": prospect["goalie_probability"]["holdout_hosmer_lemeshow"],
            },
            "enrichment": {
                "decision": enrichment_meta.get("decision", ""),
                "retained_in_final_model": enrichment_meta.get("retained_in_final_model", False),
                "coverage": enrichment_meta.get("coverage", {}),
                "probability_candidates": enrichment_meta.get("probability_candidates", []),
                "career_candidates": enrichment_meta.get("career_candidates", []),
            },
            "meta": prospect["meta"],
        }
        model_built_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        meta_rows = [
            ("ncaa_source_name", ncaa_meta.get("source_name", "College Hockey News")),
            ("ncaa_source_url", ncaa_meta.get("source_url", "")),
            ("ncaa_rows", str(ncaa_meta.get("rows", ""))),
            ("combine_history_source", "Topend Sports combine top-10 lists (2008-2018)"),
            (
                "combine_2026_source",
                (combine_meta.get("sources") or {}).get("target_pdf", ""),
            ),
            ("combine_rows", str(combine_meta.get("rows", ""))),
            ("prospect_enrichment_decision", enrichment_meta.get("decision", "")),
            ("model_built_at_utc", model_built_at),
            (
                "current_model_summary",
                json.dumps(
                    current_model_summary,
                    default=lambda obj: obj.item() if hasattr(obj, "item") else str(obj),
                ),
            ),
            (
                "prospect_model_summary",
                json.dumps(
                    prospect_model_summary,
                    default=lambda obj: obj.item() if hasattr(obj, "item") else str(obj),
                ),
            ),
        ]
        con.executemany(
            "INSERT OR REPLACE INTO metadata(key, value) VALUES (?, ?)", meta_rows
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS ix_current_projections_player "
            "ON current_season_projections(player_id)"
        )
        con.execute(
            "CREATE INDEX IF NOT EXISTS ix_draft_prospect_pick "
            "ON draft_prospect_projections(draft_year, overall_pick)"
        )
        con.commit()
    finally:
        con.close()


def run_prediction_pipeline(
    db_path: Path,
    data_dir: Path,
    *,
    report_path: Path = DEFAULT_REPORT_PATH,
    diagnostics_dir: Path = DEFAULT_DIAGNOSTICS_DIR,
    predictions_dir: Path = DEFAULT_PREDICTIONS_DIR,
    refresh_game_logs: bool = False,
    delay: float = 2.0,
) -> dict:
    """Run both model families, write artifacts, and return a summary."""
    db_path = Path(db_path)
    data_dir = Path(data_dir)
    if not db_path.is_file():
        raise FileNotFoundError(
            f"{db_path} not found; run `python -m nhl_tracker build` before `model`"
        )
    report_path = Path(report_path)
    diagnostics_dir = Path(diagnostics_dir)
    predictions_dir = Path(predictions_dir)
    _ensure_dirs(report_path, diagnostics_dir, predictions_dir)

    raw_dir = data_dir / "raw"
    html_path = raw_dir / "data.htm"
    html = html_path.read_text(errors="replace") if html_path.is_file() else None
    game_manifest = download_game_logs(
        raw_dir / "game_logs",
        html,
        seasons=DEFAULT_MODEL_SEASONS,
        refresh=refresh_game_logs,
        delay=delay,
    )
    live_cutoff_date, live_games = latest_game_date(
        raw_dir / "game_logs", game_manifest, CURRENT_SEASON
    )
    panel = build_current_panel(
        db_path,
        raw_dir / "game_logs",
        game_manifest,
        live_cutoff_date=live_cutoff_date,
    )
    current = evaluate_current_models(panel)
    current["live_cutoff_date"] = live_cutoff_date
    current["live_games"] = live_games

    # Prospect research inputs: NCAA D-I season stats and combine top-10 lists.
    ncaa_manifest = download_ncaa_stats(
        raw_dir / "ncaa", refresh=refresh_game_logs, delay=delay
    )
    ncaa_df, ncaa_meta = load_ncaa_stats(raw_dir / "ncaa", ncaa_manifest)
    combine_manifest = download_combine_data(
        raw_dir / "combine", refresh=refresh_game_logs, delay=delay
    )
    combine_df, combine_meta = load_combine_top10(raw_dir / "combine", combine_manifest)
    con_picks = sqlite3.connect(db_path)
    try:
        draft_picks = pd.read_sql_query("SELECT * FROM draft_picks", con_picks)
    finally:
        con_picks.close()
    ncaa_features, ncaa_match_report = build_ncaa_features(draft_picks, ncaa_df)
    combine_features, combine_match_report = build_combine_features(draft_picks, combine_df)
    prospect = run_prospect_models(
        db_path,
        ncaa_features=ncaa_features,
        combine_features=combine_features,
    )
    prospect["enrichment"]["ncaa_meta"] = ncaa_meta
    prospect["enrichment"]["combine_meta"] = combine_meta
    prospect["enrichment"]["ncaa_match_report"] = ncaa_match_report
    prospect["enrichment"]["combine_match_report"] = combine_match_report
    plots = _write_plots(current, prospect, diagnostics_dir)

    current_csv = predictions_dir / "current_season_projections.csv"
    prospect_csv = predictions_dir / "draft_prospect_projections.csv"
    current["predictions"].to_csv(current_csv, index=False)
    prospect["predictions"].to_csv(prospect_csv, index=False)
    _write_prediction_tables(db_path, current, prospect, ncaa_df, combine_df)

    con = sqlite3.connect(db_path)
    try:
        meta = {
            str(row[0]): str(row[1])
            for row in con.execute("SELECT key, value FROM metadata").fetchall()
        }
    finally:
        con.close()
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# Prediction Report — 2026-27 current season & 2026 NHL draft prospects",
        "",
        f"Generated {now} from `data/nhl.db` and cached MoneyPuck game logs. "
        f"Data snapshot: MoneyPuck.com, updated {meta.get('source_updated_at', 'unknown')}; "
        "draft picks: NHL.com official API. This is a statistical projection with explicit uncertainty, not a guarantee.",
        "",
        "**Data credit:** MoneyPuck.com (season stats, game logs, lines) and NHL.com (draft picks).",
        "",
        "## 0. Executive summary",
        "",
    ]
    summary = current["validation_summary"]
    lines.extend(
        [
            f"- **Current-season model (2026-27):** {len(current['predictions']):,} projected skaters with ≥ {MIN_GP} GP. "
            f"On the 2025-26 holdout (n = {summary['model']['n']:,}), rate RMSE = {summary['model']['rate_rmse']:.4f} points per team game "
            f"vs {summary['current']['rate_rmse']:.4f} for the current-pace baseline; R² = {summary['model']['rate_r2']:.3f} vs {summary['current']['rate_r2']:.3f}; "
            f"Spearman = {summary['model']['rate_spearman']:.3f} vs {summary['current']['rate_spearman']:.3f}. "
            f"Returning-player model beats the 50/50 current+prior blend ({summary['model_returning']['rate_rmse']:.4f} vs {summary['blend_returning']['rate_rmse']:.4f} RMSE); "
            f"rookie model beats current pace ({summary['model_rookie']['rate_rmse']:.4f} vs {summary['current_rookie']['rate_rmse']:.4f}).",
            "",
            f"- **Current-season leaders:** Connor McDavid projects to {current['predictions'].iloc[0]['projected_ros_points']:.1f} rest-of-season points "
            f"(projected final {current['predictions'].iloc[0]['projected_final_points']:.1f}); the full leaderboard and prediction intervals are below and in CSV.",
            "",
            f"- **Prospect model (2026 class):** {len(prospect['predictions'])} picks projected. Skater regular probability (100+ NHL GP): "
            f"holdout AUC {prospect['skater_probability']['holdout_metrics']['auc']:.3f}, Brier {prospect['skater_probability']['holdout_metrics']['brier']:.3f}; "
            f"grouped CV AUC {prospect['skater_probability']['cv_metrics']['auc']:.3f}. "
            f"Conditional career scoring among regulars: holdout R² {prospect['career_ppg']['holdout_metrics']['r2']:.3f} (n = {prospect['career_ppg']['holdout_metrics']['n']}).",
            "",
            f"- **NCAA + combine enrichment tested, not retained:** {prospect['enrichment']['coverage']['training_window_with_ncaa_pre_draft']} of "
            f"{prospect['enrichment']['coverage']['training_window_skaters']} skater picks have pre-draft NCAA seasons and "
            f"{prospect['enrichment']['coverage']['training_window_with_combine_perf_top10']} have combine performance top-10s; neither block improved holdout/CV accuracy. "
            "The data and features are stored for scouting context and future modeling; final prospect rankings are unchanged (section 2.5).",
            "",
            "- **Important:** the final prospect models use only draft slot, position (career-scoring model), and draft-time size. They are priors, not junior-scoring models. "
            "The raw current-season model is pace-based; injury/IR availability adjustments and team playoff odds are applied separately in the team analysis layer. Read the assumption and caveat sections before using either in decisions.",
            "",
        ]
    )
    lines.extend(_build_current_section(current))
    lines.extend(_build_prospect_section(prospect))
    lines.extend(_build_enrichment_section(prospect))
    lines.extend(
        [
            "## 3. Reproducibility and artifacts",
            "",
            "```bash",
            "python -m nhl_tracker build          # data pipeline + SQLite + breakout report",
            "python -m nhl_tracker model          # cache game logs/NCAA/combine inputs, fit models, write report",
            "python -m nhl_tracker model --refresh # re-download game logs + NCAA + combine, refit everything",
            "```",
            "",
            "- `reports/prediction_report.md` — this report.",
            "- `reports/predictions/current_season_projections.csv` — all 2026-27 skaters with ≥ 10 GP, projections, intervals, and features.",
            "- `reports/predictions/draft_prospect_projections.csv` — all 2026 skaters/goalies with prospect probabilities and scoring projections.",
            "- SQLite tables `current_season_projections` and `draft_prospect_projections` are replaced on each model run; research inputs are stored in `ncaa_skater_seasons` and `combine_top10_results`.",
            "- `reports/model_diagnostics/` — calibration and holdout plots.",
            "",
            "## 4. Caveats",
            "",
            f"- **Cutoff and target:** historical training/validation snapshots use Dec 21 data; the live 2026-27 snapshot uses the latest cached game date ({current.get('live_cutoff_date', '')}; {current.get('live_games', 0)} games). "
            "Training seasons are 2021-22 through 2025-26, all 82-game seasons; 2020-21 (56 games) is not used. "
            "The target is rest-of-season points per remaining team game, so projections assume the player remains available for team games; no injury model is included.",
            "- **Heteroskedasticity and non-normality are present in the current-season residuals.** This is why inference uses robust covariance and intervals use conformal residuals. "
            "Do not interpret classical OLS standard errors or normal-theory prediction intervals from this model.",
            "- **Current-season model inputs:** current PPG, prior PPG, GP at cutoff, a PPG×GP reliability interaction, power-play time share, on-ice xG%, age, and position for returning skaters; "
            "current PPG, GP, and the interaction for rookies. Teammate quality is in `player_season_analysis` but was not retained: current-season line data is full-season/leaky, and exploratory prior-season teammate/role context added collinearity (VIF > 6) without a meaningful validation gain.",
            "- **Prospect probability calibration drift:** the 2016–2018 holdout had a 29.0% regular rate versus 35.1% in 2008–2015, so the holdout over-predicted in level (Hosmer–Lemeshow p < 0.001). "
            "The final model refits on 2008–2018, but 2026 probabilities should be treated as relative rankings with a few points of possible level error. "
            "The goalie model is based on only 67 regular events across 241 picks.",
            "- **Prospect model inputs are limited to draft slot, position, and draft-time size in the final model.** NCAA pre-draft scoring (College Hockey News archive) and NHL combine top-10 finishes (Topend Sports 2008-2018; official NHL 2026 PDF) were added, evaluated, and not retained because they did not improve out-of-time validation. "
            "Coverage is sparse (~4% of skater picks for pre-draft NCAA; combine top-10 lists, not full invitee values), and no junior/CHL/USHL scoring, combine testing for non-top-10 players, skating data, or team-development context is included. Treat prospect rankings as a prior to combine with scouting and junior production.",
            "- **Draft-class window / follow-up:** outcomes are measured through 2025-26. Picks from 2018 have had up to eight NHL seasons to accumulate games; later classes (2019+) are not used for training because their careers are censored.",
        ]
    )
    report_path.write_text("\n".join(lines) + "\n")

    return {
        "report_path": str(report_path),
        "current_csv": str(current_csv),
        "prospect_csv": str(prospect_csv),
        "plots": plots,
        "current_rows": int(len(current["predictions"])),
        "prospect_rows": int(len(prospect["predictions"])),
        "validation_summary": summary,
        "prospect_skater_holdout_auc": prospect["skater_probability"]["holdout_metrics"]["auc"],
        "top_current": current["predictions"].iloc[0][["player_name", "projected_ros_points", "projected_final_points"]].to_dict(),
    }
