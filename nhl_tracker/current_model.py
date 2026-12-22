"""Current-season projection model with cutoff-validated historical training.

Target: rest-of-season points per remaining team game, so current points cancel
out and injuries / missed games lower the target naturally. We fit separate
models for returning skaters (prior NHL season with >= 20 GP) and rookies /
no-prior-season skaters, using game-log snapshots at Dec 21 for 2021-22 through
2026-27.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy import stats
from statsmodels.stats.anova import anova_lm
from statsmodels.stats.diagnostic import het_breuschpagan, linear_reset
from statsmodels.stats.outliers_influence import OLSInfluence, variance_inflation_factor
from statsmodels.stats.stattools import durbin_watson

from .clean import season_label
from .game_logs import (
    CUTOFF_MMDD,
    DEFAULT_MODEL_SEASONS,
    FULL_SEASON_GAMES,
    build_cutoff_snapshot,
    latest_game_date,
)
from .model_utils import (
    conformal_quantile,
    duan_smear,
    regression_metrics,
)

TRAIN_SEASONS = (2021, 2022, 2023, 2024)
VALIDATION_SEASON = 2025
CURRENT_SEASON = 2026
HISTORY_SEASONS = (2021, 2022, 2023, 2024, 2025)
MIN_GP = 10
PRIOR_MIN_GP = 20
COHORTS = ("returning", "rookie")
FEATURE_BLOCKS = {
    "returning": [
        (
            "Core performance & reliability",
            ("cur_ppg_c", "prior_ppg_c", "gp_c", "cur_ppg_x_gp"),
        ),
        ("Power-play role", ("cur_pp_share_c",)),
        ("On-ice process", ("cur_on_ice_xg_pct_c",)),
        ("Age & position", ("age_c", "is_defense")),
    ],
    "rookie": [
        ("Core performance", ("cur_ppg_c", "gp_c")),
        ("Sample-size interaction", ("cur_ppg_x_gp",)),
    ],
}
MODEL_FEATURES = {
    cohort: tuple(feat for _, block in blocks for feat in block)
    for cohort, blocks in FEATURE_BLOCKS.items()
}
CENTER_COLUMNS = {
    "returning": ["cur_ppg", "prior_ppg", "gp", "cur_pp_share", "cur_on_ice_xg_pct", "age"],
    "rookie": ["cur_ppg", "gp"],
}
MODEL_RAW_REQUIRED = {
    "returning": [
        "cur_ppg",
        "prior_ppg",
        "gp",
        "cur_pp_share",
        "cur_on_ice_xg_pct",
        "age",
        "is_defense",
        "y",
    ],
    "rookie": ["cur_ppg", "gp", "y"],
}
PREDICTION_COLUMNS = [
    "season",
    "season_label",
    "player_id",
    "player_name",
    "team",
    "position",
    "age",
    "draft_label",
    "draft_tier",
    "draft_overall_pick",
    "cohort",
    "games_played_to_date",
    "team_games_played",
    "remaining_team_games",
    "points_to_date",
    "current_ppg",
    "current_pp_toi_pg",
    "current_pp_share",
    "current_ice_time_pg",
    "current_on_ice_xg_pct",
    "prior_gp",
    "prior_ppg",
    "projected_ros_pts_per_team_game",
    "projected_ros_points",
    "projected_final_points",
    "pi80_low_rate",
    "pi80_high_rate",
    "pi80_low_ros_points",
    "pi80_high_ros_points",
    "pi95_low_rate",
    "pi95_high_rate",
    "pi95_low_ros_points",
    "pi95_high_ros_points",
    "cutoff_date_iso",
]


@dataclass
class CurrentModel:
    cohort: str
    features: tuple[str, ...]
    means: dict[str, float]
    result: Any
    robust: Any
    smear: float
    train_n: int


def build_current_panel(
    db_path: Path,
    game_log_dir: Path,
    game_manifest: dict,
    *,
    live_cutoff_date: int | None = None,
) -> pd.DataFrame:
    """Create the player-season cutoff panel for 2021-22 through 2026-27.

    Historical seasons keep the Dec 21 cutoff for model training/validation.
    The live season uses ``live_cutoff_date`` (defaults to the latest game date
    in the cached game log) so projections advance with every game played.
    """
    con = sqlite3.connect(db_path)
    try:
        analysis = pd.read_sql_query("SELECT * FROM player_season_analysis", con)
        players = pd.read_sql_query(
            "SELECT player_id, player_name, birth_year, position FROM players", con
        )
        draft = pd.read_sql_query(
            "SELECT player_id, draft_year, round, overall_pick FROM draft_picks "
            "WHERE player_id IS NOT NULL",
            con,
        )
    finally:
        con.close()
    if live_cutoff_date is None:
        live_cutoff_date, _ = latest_game_date(
            game_log_dir, game_manifest, CURRENT_SEASON
        )

    frames = []
    for season in DEFAULT_MODEL_SEASONS:
        if season == CURRENT_SEASON:
            snapshot, _ = build_cutoff_snapshot(
                game_log_dir, game_manifest, season, cutoff_date=int(live_cutoff_date)
            )
        else:
            snapshot, _ = build_cutoff_snapshot(
                game_log_dir, game_manifest, season, cutoff_mmdd=CUTOFF_MMDD
            )
        snapshot = snapshot.rename(columns={"playerId": "player_id"})
        current = analysis.loc[
            analysis["season"] == season,
            [
                "player_id",
                "player_name",
                "age_at_season_start",
                "position",
                "draft_overall_pick",
                "draft_tier",
                "draft_label",
                "games_played",
                "points",
                "points_per_game",
            ],
        ].rename(
            columns={
                "player_name": "analysis_name",
                "age_at_season_start": "age",
                "position": "pos_current",
                "games_played": "final_gp",
                "points": "final_points",
                "points_per_game": "final_ppg",
            }
        )
        prior = analysis.loc[
            analysis["season"] == season - 1,
            [
                "player_id",
                "games_played",
                "points_per_game",
                "power_play_time_share",
                "on_ice_x_goals_pct",
                "teammate_ppg_weighted",
            ],
        ].rename(
            columns={
                "games_played": "prior_gp",
                "points_per_game": "prior_ppg",
                "power_play_time_share": "prior_pp_share",
                "on_ice_x_goals_pct": "prior_on_ice_xg_pct",
                "teammate_ppg_weighted": "prior_teammate_ppg_weighted",
            }
        )
        x = snapshot.merge(current, on="player_id", how="left", validate="one_to_one")
        x = x.merge(prior, on="player_id", how="left", validate="many_to_one")
        if season == CURRENT_SEASON:
            # Newly debuted skaters may not be in the season-summary table yet.
            bio = players.rename(
                columns={
                    "player_name": "bio_name",
                    "position": "bio_position",
                    "birth_year": "bio_birth_year",
                }
            )
            x = x.merge(bio, on="player_id", how="left", validate="one_to_one")
            pick = draft.rename(
                columns={
                    "overall_pick": "pick_overall",
                    "round": "pick_round",
                }
            )
            x = x.merge(pick, on="player_id", how="left", validate="many_to_one")
            x["analysis_name"] = x["analysis_name"].fillna(x["bio_name"])
            x["pos_current"] = x["pos_current"].fillna(x["bio_position"])
            x["age"] = pd.to_numeric(x["age"], errors="coerce")
            birth_age = season - pd.to_numeric(x["bio_birth_year"], errors="coerce")
            x["age"] = x["age"].fillna(birth_age)
            x["draft_overall_pick"] = x["draft_overall_pick"].fillna(x["pick_overall"])
            x["draft_year"] = pd.to_numeric(x.get("draft_year"), errors="coerce")
            x["pick_round"] = pd.to_numeric(x["pick_round"], errors="coerce")
            missing_tier = x["draft_tier"].isna()
            if missing_tier.any():
                def _fallback_tier(row):
                    if pd.isna(row["pick_overall"]):
                        return "Undrafted"
                    overall = int(row["pick_overall"])
                    rnd = int(row["pick_round"]) if pd.notna(row["pick_round"]) else 1
                    if overall <= 3:
                        return "Top 3"
                    if overall <= 10:
                        return "Top 10"
                    if rnd == 1:
                        return "Rest of 1st"
                    if rnd <= 3:
                        return "2nd-3rd"
                    if rnd <= 7:
                        return "4th-7th"
                    return "8th+"
                x.loc[missing_tier, "draft_tier"] = x.loc[missing_tier].apply(_fallback_tier, axis=1)
            missing_label = x["draft_label"].isna()
            if missing_label.any():
                labels = []
                for row in x.loc[missing_label].itertuples(index=False):
                    if pd.isna(row.pick_overall):
                        labels.append("Undrafted")
                    else:
                        yr = int(row.draft_year) if pd.notna(getattr(row, "draft_year", np.nan)) else ""
                        rnd = int(row.pick_round) if pd.notna(row.pick_round) else 1
                        labels.append(f"{yr} R{rnd} #{int(row.pick_overall)}".strip())
                x.loc[missing_label, "draft_label"] = labels
            if x["age"].isna().any():
                fallback_age = float(analysis["age_at_season_start"].median())
                x["age"] = x["age"].fillna(fallback_age if np.isfinite(fallback_age) else 27.0)
        x["season"] = season
        x["season_label"] = season_label(season)
        x["gp"] = pd.to_numeric(x["games_played_to_date"], errors="coerce")
        x["cur_ppg"] = x["points_to_date"] / x["gp"]
        x["cur_pp_toi_pg"] = x["pp_ice_time_to_date"] / x["gp"] / 60.0
        x["cur_ice_time_pg"] = x["ice_time_to_date"] / x["gp"] / 60.0
        x["cur_pp_share"] = (
            (x["pp_ice_time_to_date"] / x["team_pp_seconds_to_date"])
            .replace([np.inf, -np.inf], np.nan)
            .fillna(0.0)
            .clip(0.0, 1.25)
        )
        x["cur_on_ice_xg_pct"] = (
            x["on_ice_x_goals_for_to_date"]
            / (x["on_ice_x_goals_for_to_date"] + x["on_ice_x_goals_against_to_date"])
        ).fillna(0.5)
        x["cur_shooting_pct"] = (
            x["goals_to_date"] / x["shots_on_goal_to_date"].replace(0, np.nan)
        )
        x["remaining_team_games"] = FULL_SEASON_GAMES - x["team_games_played"].astype(float)
        x["prior_gp"] = pd.to_numeric(x["prior_gp"], errors="coerce").fillna(0.0)
        x["has_prior"] = x["prior_gp"] >= PRIOR_MIN_GP
        x["cohort"] = np.where(x["has_prior"], "returning", "rookie")
        x["is_defense"] = (x["pos_current"] == "D").astype(int)
        x["pos_group"] = np.where(x["pos_current"].isin(["C", "L", "R"]), "F", x["pos_current"])
        x["team"] = x["team"].astype(str)
        x["player_name"] = x["analysis_name"].fillna(x["player_name"])
        x["y"] = np.nan
        historical = season < CURRENT_SEASON
        valid_remaining = x["remaining_team_games"] > 0
        x.loc[historical & valid_remaining, "y"] = (
            (x.loc[historical & valid_remaining, "final_points"] - x.loc[historical & valid_remaining, "points_to_date"])
            / x.loc[historical & valid_remaining, "remaining_team_games"]
        )
        x["actual_ros_points"] = np.where(
            historical, x["final_points"] - x["points_to_date"], np.nan
        )
        x["actual_final_points"] = np.where(historical, x["final_points"], np.nan)
        x["age"] = pd.to_numeric(x["age"], errors="coerce")
        keep = [
            "season",
            "season_label",
            "player_id",
            "player_name",
            "team",
            "pos_current",
            "age",
            "draft_overall_pick",
            "draft_tier",
            "draft_label",
            "gp",
            "team_games_played",
            "remaining_team_games",
            "points_to_date",
            "goals_to_date",
            "shots_on_goal_to_date",
            "cur_ppg",
            "cur_pp_toi_pg",
            "cur_ice_time_pg",
            "cur_pp_share",
            "cur_on_ice_xg_pct",
            "cur_shooting_pct",
            "prior_gp",
            "prior_ppg",
            "prior_pp_share",
            "prior_on_ice_xg_pct",
            "prior_teammate_ppg_weighted",
            "has_prior",
            "cohort",
            "is_defense",
            "pos_group",
            "final_gp",
            "final_points",
            "final_ppg",
            "y",
            "actual_ros_points",
            "actual_final_points",
            "cutoff_date",
            "cutoff_date_iso",
        ]
        frames.append(x[keep])
    panel = pd.concat(frames, ignore_index=True)
    panel = panel.loc[panel["gp"] >= MIN_GP].copy()
    panel["pos_current"] = panel["pos_current"].fillna("F")
    return panel.sort_values(["season", "player_id"]).reset_index(drop=True)


def _centered_columns(raw: pd.DataFrame, cohort: str, means: dict[str, float]) -> pd.DataFrame:
    out = pd.DataFrame(index=raw.index)
    if cohort == "returning":
        out["cur_ppg_c"] = raw["cur_ppg"] - means["cur_ppg"]
        out["prior_ppg_c"] = raw["prior_ppg"] - means["prior_ppg"]
        out["gp_c"] = raw["gp"] - means["gp"]
        out["cur_ppg_x_gp"] = out["cur_ppg_c"] * out["gp_c"]
        out["cur_pp_share_c"] = raw["cur_pp_share"] - means["cur_pp_share"]
        out["cur_on_ice_xg_pct_c"] = raw["cur_on_ice_xg_pct"] - means["cur_on_ice_xg_pct"]
        out["age_c"] = raw["age"] - means["age"]
        out["is_defense"] = raw["is_defense"].astype(float)
    elif cohort == "rookie":
        out["cur_ppg_c"] = raw["cur_ppg"] - means["cur_ppg"]
        out["gp_c"] = raw["gp"] - means["gp"]
        out["cur_ppg_x_gp"] = out["cur_ppg_c"] * out["gp_c"]
    else:
        raise ValueError(f"unknown cohort: {cohort}")
    return out


def _design(
    raw: pd.DataFrame,
    cohort: str,
    means: dict[str, float],
    features: tuple[str, ...] | list[str] | None = None,
) -> pd.DataFrame:
    feats = tuple(features) if features is not None else MODEL_FEATURES[cohort]
    centered = _centered_columns(raw, cohort, means)
    design = centered[list(feats)].astype(float).copy()
    design.insert(0, "const", 1.0)
    return design


def _fit_data(raw_train: pd.DataFrame, cohort: str) -> pd.DataFrame:
    required = MODEL_RAW_REQUIRED[cohort]
    return raw_train.dropna(subset=required).copy()


def fit_current_model(raw_train: pd.DataFrame, cohort: str) -> CurrentModel:
    data = _fit_data(raw_train, cohort)
    if len(data) < 30:
        raise ValueError(f"Too few training rows for {cohort}: {len(data)}")
    means = {col: float(data[col].mean()) for col in CENTER_COLUMNS[cohort]}
    design = _design(data, cohort, means)
    y = np.log1p(data["y"].to_numpy(dtype=float))
    plain = sm.OLS(y, design).fit()
    if cohort == "returning":
        robust = sm.OLS(y, design).fit(
            cov_type="cluster", cov_kwds={"groups": data["player_id"].to_numpy()}
        )
    else:
        robust = sm.OLS(y, design).fit(cov_type="HC3")
    return CurrentModel(
        cohort=cohort,
        features=MODEL_FEATURES[cohort],
        means=means,
        result=plain,
        robust=robust,
        smear=duan_smear(plain.resid),
        train_n=int(len(data)),
    )


def predict_current_model(model: CurrentModel, raw: pd.DataFrame) -> pd.Series:
    design = _design(raw, model.cohort, model.means, model.features)
    design = design.reindex(columns=model.result.params.index)
    eta = design.to_numpy(dtype=float) @ model.result.params.to_numpy(dtype=float)
    pred = np.exp(np.clip(eta, -10, 10)) * model.smear - 1.0
    return pd.Series(np.clip(pred, 0.0, None), index=raw.index)


def diagnose_ols_model(model: CurrentModel, raw: pd.DataFrame) -> dict:
    data = _fit_data(raw, model.cohort)
    design = _design(data, model.cohort, model.means, model.features)
    resid = model.result.resid
    n, k = design.shape
    bp_lm, bp_lm_p, bp_f, bp_f_p = het_breuschpagan(resid, design)
    jb_stat, jb_p = stats.jarque_bera(resid)
    res_skew = float(stats.skew(resid))
    res_excess_kurtosis = float(stats.kurtosis(resid, fisher=True))
    reset = linear_reset(model.result, power=2, use_f=True)
    vif = pd.Series(
        [
            variance_inflation_factor(design.to_numpy(dtype=float), i)
            for i in range(design.shape[1])
        ],
        index=design.columns,
    )
    vif = vif.drop("const")
    infl = OLSInfluence(model.result)
    cooks = infl.cooks_distance[0]
    leverage = infl.hat_matrix_diag
    # Sensitivity: refit without the top 1% of Cook's D observations.
    top_n = max(5, int(round(0.01 * n)))
    drop_idx = np.argsort(cooks)[-top_n:]
    keep_mask = np.ones(n, dtype=bool)
    keep_mask[drop_idx] = False
    refit = sm.OLS(
        np.log1p(data["y"].to_numpy(dtype=float))[keep_mask],
        design.iloc[keep_mask],
    ).fit()
    coef_names = [c for c in design.columns if c != "const"]
    coef_change_se = np.abs(
        (refit.params[coef_names] - model.result.params[coef_names])
        / model.robust.bse[coef_names]
    )
    return {
        "n": int(n),
        "k": int(k),
        "r2": float(model.result.rsquared),
        "adj_r2": float(model.result.rsquared_adj),
        "aic": float(model.result.aic),
        "condition_number": float(model.result.condition_number),
        "breusch_pagan_lm": float(bp_lm),
        "breusch_pagan_p": float(bp_lm_p),
        "jarque_bera_stat": float(jb_stat),
        "jarque_bera_p": float(jb_p),
        "residual_skew": res_skew,
        "residual_excess_kurtosis": res_excess_kurtosis,
        "reset_f": float(reset.fvalue),
        "reset_p": float(reset.pvalue),
        "durbin_watson": float(durbin_watson(resid)),
        "vif": {str(key): float(val) for key, val in vif.items()},
        "max_vif": float(vif.max()),
        "cooks_max": float(cooks.max()),
        "cooks_gt_1": int((cooks > 1.0).sum()),
        "cooks_gt_4_over_n": int((cooks > 4.0 / n).sum()),
        "leverage_gt_2k_over_n": int((leverage > 2.0 * k / n).sum()),
        "influence_refit_rows": int(top_n),
        "influence_max_coef_change_se": float(coef_change_se.max()),
        "influence_r2_change": float(refit.rsquared - model.result.rsquared),
    }


def nested_block_tests(raw: pd.DataFrame, cohort: str) -> list[dict]:
    data = _fit_data(raw, cohort)
    means = {col: float(data[col].mean()) for col in CENTER_COLUMNS[cohort]}
    y = np.log1p(data["y"].to_numpy(dtype=float))
    cumulative: list[str] = []
    previous_fit = None
    out = []
    for block_name, block_features in FEATURE_BLOCKS[cohort]:
        cumulative.extend(block_features)
        design = _design(data, cohort, means, cumulative)
        current_fit = sm.OLS(y, design).fit()
        if cohort == "returning":
            current_robust = sm.OLS(y, design).fit(
                cov_type="cluster", cov_kwds={"groups": data["player_id"].to_numpy()}
            )
        else:
            current_robust = sm.OLS(y, design).fit(cov_type="HC3")
        if previous_fit is None:
            out.append(
                {
                    "block": block_name,
                    "added_features": list(block_features),
                    "df_added": len(block_features),
                    "classic_f": None,
                    "classic_p": None,
                    "robust_chi2": None,
                    "robust_p": None,
                    "cumulative_features": list(cumulative),
                }
            )
        else:
            anova = anova_lm(previous_fit, current_fit).iloc[1]
            added = [f for f in cumulative if f in current_robust.params.index and f not in previous_fit.params.index]
            names = list(current_robust.params.index)
            restriction = np.zeros((len(added), len(names)))
            for row_i, feature in enumerate(added):
                restriction[row_i, names.index(feature)] = 1.0
            wald = current_robust.wald_test(restriction, scalar=True)
            out.append(
                {
                    "block": block_name,
                    "added_features": list(block_features),
                    "df_added": len(block_features),
                    "classic_f": float(anova["F"]),
                    "classic_p": float(anova["Pr(>F)"]),
                    "robust_chi2": float(wald.statistic),
                    "robust_p": float(wald.pvalue),
                    "cumulative_features": list(cumulative),
                }
            )
        previous_fit = current_fit
    return out


def _add_point_projections(frame: pd.DataFrame, rate_col: str, prefix: str) -> pd.DataFrame:
    out = frame.copy()
    out[f"{prefix}_ros_points"] = out[rate_col] * out["remaining_team_games"]
    out[f"{prefix}_final_points"] = out["points_to_date"] + out[f"{prefix}_ros_points"]
    return out


def _point_metrics(frame: pd.DataFrame, prefix: str) -> dict:
    rate = regression_metrics(frame["y"], frame[rate_col_for(prefix)])
    ros = regression_metrics(frame["actual_ros_points"], frame[f"{prefix}_ros_points"])
    final = regression_metrics(frame["actual_final_points"], frame[f"{prefix}_final_points"])
    return {
        "n": rate["n"],
        "rate_rmse": rate["rmse"],
        "rate_mae": rate["mae"],
        "rate_r2": rate["r2"],
        "rate_spearman": rate["spearman"],
        "ros_points_rmse": ros["rmse"],
        "ros_points_mae": ros["mae"],
        "final_points_rmse": final["rmse"],
        "final_points_mae": final["mae"],
    }


def rate_col_for(prefix: str) -> str:
    return "pred_rate" if prefix == "model" else f"baseline_{prefix}"


def evaluate_current_models(panel: pd.DataFrame) -> dict:
    """Holdout validation (2025), leave-one-season-out CV, and 2026 projections."""
    history = panel.loc[panel["season"].isin(HISTORY_SEASONS)].copy()
    validation_frames: list[pd.DataFrame] = []
    oof_frames: list[pd.DataFrame] = []
    conformal: dict[str, dict[str, float]] = {}

    for cohort in COHORTS:
        cohort_hist = history.loc[history["cohort"] == cohort].copy()
        train = cohort_hist.loc[cohort_hist["season"].isin(TRAIN_SEASONS)]
        val = cohort_hist.loc[cohort_hist["season"] == VALIDATION_SEASON].copy()
        holdout_model = fit_current_model(train, cohort)
        val["pred_rate"] = predict_current_model(holdout_model, val)
        val["baseline_current"] = val["cur_ppg"]
        if cohort == "returning":
            val["baseline_blend"] = 0.5 * val["cur_ppg"] + 0.5 * val["prior_ppg"]
            val["baseline_prior"] = val["prior_ppg"]
        else:
            val["baseline_blend"] = 0.8 * val["cur_ppg"]
        validation_frames.append(val)

        # Leave-one-season-out OOF predictions.
        oof_parts = []
        for held_out in HISTORY_SEASONS:
            tr = cohort_hist.loc[cohort_hist["season"] != held_out]
            te = cohort_hist.loc[cohort_hist["season"] == held_out].copy()
            model = fit_current_model(tr, cohort)
            te["pred_rate"] = predict_current_model(model, te)
            oof_parts.append(te)
        oof = pd.concat(oof_parts, ignore_index=True)
        oof_frames.append(oof)
        abs_resid = np.abs(oof["y"] - oof["pred_rate"])
        conformal[cohort] = {
            "pi80_halfwidth": conformal_quantile(abs_resid, 0.80),
            "pi95_halfwidth": conformal_quantile(abs_resid, 0.95),
            "oof_n": int(len(abs_resid)),
        }

    validation = pd.concat(validation_frames, ignore_index=True)
    oof = pd.concat(oof_frames, ignore_index=True)

    validation_summary: dict[str, dict] = {}
    for prefix in ("current", "blend", "prior", "model"):
        if prefix == "prior":
            frame = validation.loc[validation["cohort"] == "returning"]
        else:
            frame = validation
        if f"baseline_{prefix}" not in frame.columns and prefix != "model":
            continue
        frame = _add_point_projections(frame, rate_col_for(prefix), prefix)
        validation_summary[prefix] = _point_metrics(frame, prefix)
        if prefix == "model":
            for cohort in COHORTS:
                sub = frame.loc[frame["cohort"] == cohort]
                validation_summary[f"model_{cohort}"] = _point_metrics(sub, prefix)
        if prefix in ("current", "blend"):
            for cohort in COHORTS:
                sub = frame.loc[frame["cohort"] == cohort]
                validation_summary[f"{prefix}_{cohort}"] = _point_metrics(sub, prefix)

    oof_summary: dict[str, dict] = {}
    for prefix in ("model",):
        frame = _add_point_projections(oof, rate_col_for(prefix), prefix)
        oof_summary["model"] = _point_metrics(frame, prefix)
        for cohort in COHORTS:
            oof_summary[f"model_{cohort}"] = _point_metrics(
                frame.loc[frame["cohort"] == cohort], prefix
            )

    # Coverage of conformal intervals in OOF and holdout (using OOF widths).
    conformal_coverage = {}
    for cohort in COHORTS:
        cohort_oof = oof.loc[oof["cohort"] == cohort]
        cohort_val = validation.loc[validation["cohort"] == cohort]
        abs_oof = np.abs(cohort_oof["y"] - cohort_oof["pred_rate"])
        abs_val = np.abs(cohort_val["y"] - cohort_val["pred_rate"])
        conformal_coverage[cohort] = {
            "oof_cov80": float((abs_oof <= conformal[cohort]["pi80_halfwidth"]).mean()),
            "oof_cov95": float((abs_oof <= conformal[cohort]["pi95_halfwidth"]).mean()),
            "holdout_cov80": float((abs_val <= conformal[cohort]["pi80_halfwidth"]).mean()),
            "holdout_cov95": float((abs_val <= conformal[cohort]["pi95_halfwidth"]).mean()),
        }

    # Calibration of holdout predictions on the original (points/game) scale.
    holdout_calibration: dict[str, dict] = {}
    for label, sub in (
        ("all", validation),
        ("returning", validation.loc[validation["cohort"] == "returning"]),
        ("rookie", validation.loc[validation["cohort"] == "rookie"]),
    ):
        fit = sm.OLS(sub["y"].to_numpy(dtype=float), sm.add_constant(sub["pred_rate"].to_numpy(dtype=float))).fit()
        holdout_calibration[label] = {
            "intercept": float(fit.params[0]),
            "slope": float(fit.params[1]),
        }

    # Final models on 2021-2025, diagnostics, and 2026 projections.
    final_models: dict[str, CurrentModel] = {}
    diagnostics: dict[str, dict] = {}
    block_tests: dict[str, list[dict]] = {}
    for cohort in COHORTS:
        cohort_hist = history.loc[history["cohort"] == cohort].copy()
        model = fit_current_model(cohort_hist, cohort)
        final_models[cohort] = model
        diagnostics[cohort] = diagnose_ols_model(model, cohort_hist)
        block_tests[cohort] = nested_block_tests(cohort_hist, cohort)

    current = panel.loc[
        (panel["season"] == CURRENT_SEASON) & (panel["gp"] >= MIN_GP)
    ].copy()
    projection_parts = []
    for cohort in COHORTS:
        part = current.loc[current["cohort"] == cohort].copy()
        if part.empty:
            continue
        model = final_models[cohort]
        part["pred_rate"] = predict_current_model(model, part)
        hw80 = conformal[cohort]["pi80_halfwidth"]
        hw95 = conformal[cohort]["pi95_halfwidth"]
        part["projected_ros_pts_per_team_game"] = part["pred_rate"]
        part["projected_ros_points"] = part["pred_rate"] * part["remaining_team_games"]
        part["projected_final_points"] = part["points_to_date"] + part["projected_ros_points"]
        part["pi80_low_rate"] = np.clip(part["pred_rate"] - hw80, 0.0, None)
        part["pi80_high_rate"] = part["pred_rate"] + hw80
        part["pi95_low_rate"] = np.clip(part["pred_rate"] - hw95, 0.0, None)
        part["pi95_high_rate"] = part["pred_rate"] + hw95
        for level in ("80", "95"):
            part[f"pi{level}_low_ros_points"] = (
                part[f"pi{level}_low_rate"] * part["remaining_team_games"]
            )
            part[f"pi{level}_high_ros_points"] = (
                part[f"pi{level}_high_rate"] * part["remaining_team_games"]
            )
        projection_parts.append(part)
    projections = pd.concat(projection_parts, ignore_index=True)
    projections = projections.rename(
        columns={
            "gp": "games_played_to_date",
            "pos_current": "position",
            "cur_ppg": "current_ppg",
            "cur_pp_toi_pg": "current_pp_toi_pg",
            "cur_pp_share": "current_pp_share",
            "cur_ice_time_pg": "current_ice_time_pg",
            "cur_on_ice_xg_pct": "current_on_ice_xg_pct",
        }
    )
    projections = projections[PREDICTION_COLUMNS].sort_values(
        "projected_ros_points", ascending=False
    ).reset_index(drop=True)
    for col in (
        "draft_overall_pick",
        "games_played_to_date",
        "team_games_played",
        "remaining_team_games",
        "points_to_date",
    ):
        projections[col] = pd.to_numeric(projections[col], errors="coerce").round().astype("Int64")
    for col in (
        "projected_ros_pts_per_team_game",
        "projected_ros_points",
        "projected_final_points",
        "pi80_low_rate",
        "pi80_high_rate",
        "pi80_low_ros_points",
        "pi80_high_ros_points",
        "pi95_low_rate",
        "pi95_high_rate",
        "pi95_low_ros_points",
        "pi95_high_ros_points",
    ):
        projections[col] = projections[col].round(4)

    return {
        "validation": validation,
        "oof": oof,
        "validation_summary": validation_summary,
        "cv_summary": oof_summary,
        "conformal": conformal,
        "conformal_coverage": conformal_coverage,
        "holdout_calibration": holdout_calibration,
        "models": final_models,
        "diagnostics": diagnostics,
        "block_tests": block_tests,
        "predictions": projections,
    }


def summarize_validation(validation: pd.DataFrame) -> pd.DataFrame:
    """Convenience table used by the report writer."""
    rows = []
    for label, prefix, subset in [
        ("All skaters — model", "model", validation),
        ("All skaters — current pace", "current", validation),
        ("Returning — model", "model", validation.loc[validation["cohort"] == "returning"]),
        ("Returning — current pace", "current", validation.loc[validation["cohort"] == "returning"]),
        ("Returning — 50/50 current+prior", "blend", validation.loc[validation["cohort"] == "returning"]),
        ("Returning — prior PPG", "prior", validation.loc[validation["cohort"] == "returning"]),
        ("Rookie — model", "model", validation.loc[validation["cohort"] == "rookie"]),
        ("Rookie — current pace", "current", validation.loc[validation["cohort"] == "rookie"]),
        ("Rookie — 0.8 × current pace", "blend", validation.loc[validation["cohort"] == "rookie"]),
    ]:
        frame = _add_point_projections(subset, rate_col_for(prefix), prefix)
        metrics = _point_metrics(frame, prefix)
        rows.append({"model": label, **metrics})
    return pd.DataFrame(rows)
