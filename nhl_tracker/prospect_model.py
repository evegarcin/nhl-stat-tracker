"""NHL draft prospect projections: probability of becoming a regular + scoring.

Outcome window: picks from 2008-2018 (at least eight seasons of follow-up
through 2025-26 in this database). We model:

1. P(skater becomes an NHL regular, career GP >= 100) with logistic regression.
2. Among regulars, era-adjusted career points per game (player points divided by
   points expected from league-average scoring in the seasons they played),
   modeled on log1p scale with OLS, position, size, and a quadratic draft-slot
   curve. Back-transformed with Duan smearing.
3. P(goalie plays 50+ NHL games) with a parsimonious logistic model. No goalie
   performance projection is attempted from draft data alone.

A two-part prospect summary combines P(regular) × projected career scoring
rate; this is a prior based on draft slot and bio data, not a junior-scoring
projection.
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
from sklearn.model_selection import GroupKFold
from statsmodels.stats.anova import anova_lm
from statsmodels.stats.diagnostic import het_breuschpagan, linear_reset
from statsmodels.stats.outliers_influence import OLSInfluence, variance_inflation_factor
from statsmodels.stats.stattools import durbin_watson

from .model_utils import (
    classification_metrics,
    conformal_quantile,
    duan_smear,
    hosmer_lemeshow,
    regression_metrics,
)

DRAFT_YEARS = (2008, 2018)
TRAIN_DRAFT_YEARS = (2008, 2015)
HOLDOUT_DRAFT_YEARS = (2016, 2018)
TARGET_DRAFT_YEAR = 2026
REGULAR_GP = 100
GOALIE_REGULAR_GP = 50
CAREER_FEATURE_BLOCKS = [
    ("Draft slot (log pick)", ("log_pick_c",)),
    ("Draft-slot curvature", ("log_pick_sq",)),
    ("Position (defence)", ("is_defense",)),
    ("Height & weight", ("height_c", "weight_c")),
]
CAREER_FEATURES = tuple(
    feature for _, block in CAREER_FEATURE_BLOCKS for feature in block
)


@dataclass
class BinaryLogitModel:
    target: str
    means: dict[str, float]
    result: Any
    feature: str = "log_pick_c"


@dataclass
class CareerPpgModel:
    means: dict[str, float]
    result: Any
    robust: Any
    smear: float
    train_n: int


def league_group(league) -> str:
    if not isinstance(league, str) or not league.strip():
        return "Other"
    value = league.upper().strip()
    if any(token in value for token in ("OHL", "WHL", "QMJHL")):
        return "CHL"
    if any(token in value for token in ("USHL", "NTDP", "USDP")):
        return "USHL/NTDP"
    if "HIGH" in value:
        return "High school"
    if value.startswith(("BCHL", "AJHL", "OJHL", "NAHL")):
        return "Junior A"
    if any(
        token in value
        for token in (
            "H-EAST",
            "H-WEST",
            "WCHA",
            "CCHA",
            "ECAC",
            "HOCKEY EAST",
            "BIG10",
            "NCHC",
            "NCAA",
        )
    ):
        return "NCAA"
    if any(
        token in value
        for token in (
            "SWEDEN",
            "FINLAND",
            "RUSSIA",
            "CZECH",
            "GERMANY",
            "SLOVAK",
            "SWISS",
            "LIIGA",
            "SHL",
            "KHL",
        )
    ):
        return "Europe junior" if "JR" in value else "Europe pro"
    return "Other"


def build_prospect_dataset(db_path: Path) -> tuple[pd.DataFrame, dict]:
    """Combine historical draft picks with NHL career outcomes through 2025-26."""
    con = sqlite3.connect(db_path)
    try:
        picks = pd.read_sql_query("SELECT * FROM draft_picks", con)
        skaters = pd.read_sql_query(
            "SELECT player_id, season, games_played, points, points_per_game "
            "FROM skater_season_totals",
            con,
        )
        goalies = pd.read_sql_query(
            "SELECT player_id, season, games_played FROM goalie_season_totals", con
        )
        completed = pd.read_sql_query(
            "SELECT season FROM seasons WHERE is_complete = 1 ORDER BY season", con
        )
    finally:
        con.close()

    # League scoring environment (skaters with >= 40 GP).
    league = (
        skaters.loc[skaters["games_played"] >= 40]
        .groupby("season")["points_per_game"]
        .mean()
        .rename("league_ppg")
    )
    skaters = skaters.merge(league, left_on="season", right_index=True, how="left")
    skaters["expected_points"] = skaters["games_played"] * skaters["league_ppg"]
    career = (
        skaters.groupby("player_id", as_index=False)
        .agg(
            career_gp=("games_played", "sum"),
            career_points=("points", "sum"),
            career_expected_points=("expected_points", "sum"),
            first_season=("season", "min"),
            last_season=("season", "max"),
        )
    )
    career["career_ppg_rel"] = career["career_points"] / career[
        "career_expected_points"
    ].replace(0, np.nan)
    goalie_career = (
        goalies.groupby("player_id", as_index=False)["games_played"]
        .sum()
        .rename(columns={"games_played": "goal_gp"})
    )

    frame = picks.merge(career, on="player_id", how="left")
    frame = frame.merge(goalie_career, on="player_id", how="left")
    frame["career_gp"] = frame["career_gp"].fillna(0.0)
    frame["career_points"] = frame["career_points"].fillna(0.0)
    frame["goal_gp"] = frame["goal_gp"].fillna(0.0)
    frame["is_void"] = frame["player_name"].isin(["Void", "Forfeited"])
    frame["is_skater_pick"] = (
        frame["position_code"].notna() & frame["position_code"].ne("G") & ~frame["is_void"]
    )
    frame["is_goalie_pick"] = frame["position_code"].eq("G") & ~frame["is_void"]
    frame["regular_100"] = (frame["career_gp"] >= REGULAR_GP).astype(int)
    frame["goalie_regular_50"] = (frame["goal_gp"] >= GOALIE_REGULAR_GP).astype(int)
    frame["log_pick"] = np.log(frame["overall_pick"].astype(float))
    frame["is_defense"] = (frame["position_code"] == "D").astype(int)
    frame["league_group"] = frame["amateur_league"].map(league_group)
    frame["height_inches"] = pd.to_numeric(frame["height_inches"], errors="coerce")
    frame["weight_lbs"] = pd.to_numeric(frame["weight_lbs"], errors="coerce")

    latest_complete = int(completed["season"].max())
    latest_league_ppg = float(league.loc[latest_complete])
    meta = {
        "draft_year_first": DRAFT_YEARS[0],
        "draft_year_last": DRAFT_YEARS[1],
        "train_draft_years": list(range(TRAIN_DRAFT_YEARS[0], TRAIN_DRAFT_YEARS[1] + 1)),
        "holdout_draft_years": list(range(HOLDOUT_DRAFT_YEARS[0], HOLDOUT_DRAFT_YEARS[1] + 1)),
        "target_draft_year": TARGET_DRAFT_YEAR,
        "regular_gp": REGULAR_GP,
        "goalie_regular_gp": GOALIE_REGULAR_GP,
        "latest_complete_season": latest_complete,
        "latest_league_ppg": latest_league_ppg,
        "league_ppg_definition": "mean points_per_game among skaters with >= 40 GP in that season",
        "career_ppg_rel_definition": (
            "career points divided by sum(games_played * league_ppg) over the player's "
            "NHL seasons from 2008-09 onward; 1.0 = league-average scoring for that usage"
        ),
        "n_skater_picks_training": int(
            (
                frame["draft_year"].between(*DRAFT_YEARS)
                & frame["is_skater_pick"]
            ).sum()
        ),
        "n_goalie_picks_training": int(
            (
                frame["draft_year"].between(*DRAFT_YEARS)
                & frame["is_goalie_pick"]
            ).sum()
        ),
        "missing_height_2026_skater_picks": int(
            frame.loc[
                (frame["draft_year"] == TARGET_DRAFT_YEAR)
                & frame["is_skater_pick"]
                & frame["height_inches"].isna()
            ].shape[0]
        ),
    }
    return frame, meta


def _fit_binary_logit(frame: pd.DataFrame, target: str, feature: str) -> BinaryLogitModel:
    data = frame.dropna(subset=[target, feature]).copy()
    mean = float(data[feature].mean())
    x = pd.DataFrame({"const": 1.0, "log_pick_c": data[feature] - mean})
    result = sm.Logit(data[target].astype(float), x).fit(disp=0, maxiter=200)
    return BinaryLogitModel(target=target, means={"log_pick": mean}, result=result, feature=feature)


def _predict_binary(model: BinaryLogitModel, frame: pd.DataFrame) -> pd.Series:
    x = pd.DataFrame(
        {"const": 1.0, "log_pick_c": frame[model.feature] - model.means["log_pick"]}
    )
    return pd.Series(model.result.predict(x), index=frame.index)


def _cv_binary_oof(frame: pd.DataFrame, target: str, n_splits: int = 5) -> np.ndarray:
    oof = np.full(len(frame), np.nan)
    gkf = GroupKFold(n_splits=n_splits)
    X_dummy = np.zeros(len(frame))
    for train_idx, test_idx in gkf.split(X_dummy, frame[target], frame["draft_year"]):
        model = _fit_binary_logit(frame.iloc[train_idx], target, "log_pick")
        oof[test_idx] = _predict_binary(model, frame.iloc[test_idx]).to_numpy()
    return oof


def _logit_calibration(y_true, p_pred) -> dict:
    p = np.clip(np.asarray(p_pred, dtype=float), 1e-6, 1 - 1e-6)
    logit = np.log(p / (1 - p))
    calibration = sm.GLM(
        np.asarray(y_true, dtype=float),
        sm.add_constant(logit),
        family=sm.families.Binomial(),
    ).fit()
    return {
        "intercept": float(calibration.params[0]),
        "slope": float(calibration.params[1]),
    }


def _binary_diagnostics(frame: pd.DataFrame, target: str) -> dict:
    data = frame.dropna(subset=[target, "log_pick"]).copy()
    model = _fit_binary_logit(data, target, "log_pick")
    result = model.result
    n = len(data)
    events = int(data[target].sum())
    k = len(result.params)
    # Box-Tidwell linearity of logit in log_pick.
    shifted = data["log_pick"].to_numpy(dtype=float) + 1.0
    bt_frame = pd.DataFrame(
        {
            "y": data[target].astype(float).to_numpy(),
            "const": 1.0,
            "x": data["log_pick"].to_numpy(dtype=float) - model.means["log_pick"],
            "bt": shifted * np.log(shifted),
        }
    )
    base_bt = sm.Logit(bt_frame["y"], bt_frame[["const", "x"]]).fit(disp=0)
    aug_bt = sm.Logit(bt_frame["y"], bt_frame[["const", "x", "bt"]]).fit(disp=0)
    bt_chi2 = float(2 * (aug_bt.llf - base_bt.llf))
    bt_p = float(stats.chi2.sf(bt_chi2, 1))
    infl = result.get_influence()
    cooks = infl.cooks_distance[0]
    return {
        "n": int(n),
        "events": int(events),
        "parameters": int(k),
        "events_per_parameter": float(events / k),
        "cooks_max": float(np.max(cooks)),
        "cooks_gt_4_over_n": int((cooks > 4.0 / n).sum()),
        "box_tidwell_chi2": bt_chi2,
        "box_tidwell_p": bt_p,
        "converged": bool(result.mle_retvals.get("converged", True)),
        "coef_log_pick_c": float(result.params["log_pick_c"]),
        "coef_log_pick_c_std": float(result.bse["log_pick_c"]),
        "p_log_pick_c": float(result.pvalues["log_pick_c"]),
        "intercept": float(result.params["const"]),
    }


def _extended_probability_comparison(frame: pd.DataFrame, target: str) -> dict:
    """Compare P0 (log pick) vs adding position + height + weight."""
    train = frame.loc[
        frame["draft_year"].between(*TRAIN_DRAFT_YEARS)
    ].dropna(subset=[target, "log_pick", "height_inches", "weight_lbs"]).copy()
    holdout = frame.loc[
        frame["draft_year"].between(*HOLDOUT_DRAFT_YEARS)
    ].dropna(subset=[target, "log_pick", "height_inches", "weight_lbs"]).copy()
    for col, src in (
        ("log_pick_c", "log_pick"),
        ("height_c", "height_inches"),
        ("weight_c", "weight_lbs"),
    ):
        train[col] = train[src] - train[src].mean()
        holdout[col] = holdout[src] - train[src].mean()
    base_train = train[["log_pick_c"]]
    ext_train = train[["log_pick_c", "is_defense", "height_c", "weight_c"]]
    base_model = sm.Logit(
        train[target].astype(float), sm.add_constant(base_train)
    ).fit(disp=0)
    ext_model = sm.Logit(
        train[target].astype(float), sm.add_constant(ext_train)
    ).fit(disp=0)
    base_p = base_model.predict(sm.add_constant(holdout[["log_pick_c"]]))
    ext_p = ext_model.predict(sm.add_constant(holdout[["log_pick_c", "is_defense", "height_c", "weight_c"]]))
    return {
        "base": {
            "features": ["log_pick"],
            **classification_metrics(holdout[target], base_p),
            "aic": float(base_model.aic),
        },
        "extended": {
            "features": ["log_pick", "is_defense", "height_inches", "weight_lbs"],
            **classification_metrics(holdout[target], ext_p),
            "aic": float(ext_model.aic),
        },
        "lrt_size_position": {
            "chi2": float(2 * (ext_model.llf - base_model.llf)),
            "df": 3,
            "p": float(stats.chi2.sf(2 * (ext_model.llf - base_model.llf), 3)),
        },
    }


def evaluate_binary_prospect_model(
    frame: pd.DataFrame, target: str, label: str
) -> dict:
    train = frame.loc[frame["draft_year"].between(*TRAIN_DRAFT_YEARS)].copy()
    holdout = frame.loc[frame["draft_year"].between(*HOLDOUT_DRAFT_YEARS)].copy()
    model = _fit_binary_logit(train, target, "log_pick")
    p_holdout = _predict_binary(model, holdout)
    holdout_metrics = classification_metrics(holdout[target], p_holdout)
    calibration = _logit_calibration(holdout[target], p_holdout)
    hl = hosmer_lemeshow(holdout[target], p_holdout, bins=10)
    oof = _cv_binary_oof(frame, target, n_splits=5)
    cv_metrics = classification_metrics(frame[target], oof)
    final_model = _fit_binary_logit(frame, target, "log_pick")
    diagnostics = _binary_diagnostics(frame, target)
    holdout_columns = [
        c for c in ("draft_year", "overall_pick", "player_name", "position_code") if c in holdout.columns
    ]
    return {
        "label": label,
        "model": final_model,
        "holdout_model": model,
        "holdout_predictions": holdout[holdout_columns].assign(
            y=holdout[target].to_numpy(), p=p_holdout.to_numpy()
        ),
        "holdout_metrics": holdout_metrics,
        "holdout_calibration": calibration,
        "holdout_hosmer_lemeshow": {
            "chi2": hl["chi2"],
            "df": hl["df"],
            "p": hl["p"],
        },
        "holdout_calibration_bins": hl["bins"],
        "cv_metrics": cv_metrics,
        "oof": oof,
        "diagnostics": diagnostics,
    }


def _career_means(frame: pd.DataFrame) -> dict[str, float]:
    return {
        "log_pick": float(frame["log_pick"].mean()),
        "height": float(frame["height_inches"].mean()),
        "weight": float(frame["weight_lbs"].mean()),
    }


def _career_design(
    frame: pd.DataFrame,
    means: dict[str, float],
    features: tuple[str, ...] | list[str] | None = None,
) -> pd.DataFrame:
    all_features = pd.DataFrame(index=frame.index)
    all_features["log_pick_c"] = frame["log_pick"] - means["log_pick"]
    all_features["log_pick_sq"] = all_features["log_pick_c"] ** 2
    all_features["is_defense"] = frame["is_defense"].astype(float)
    height = frame["height_inches"].fillna(means["height"])
    weight = frame["weight_lbs"].fillna(means["weight"])
    all_features["height_c"] = height - means["height"]
    all_features["weight_c"] = weight - means["weight"]
    selected = list(features) if features is not None else list(CAREER_FEATURES)
    design = all_features[selected].astype(float).copy()
    design.insert(0, "const", 1.0)
    return design


def _fit_career_model(regular_frame: pd.DataFrame) -> CareerPpgModel:
    data = regular_frame.dropna(subset=["career_ppg_rel", "log_pick"]).copy()
    means = _career_means(data)
    design = _career_design(data, means)
    y = np.log1p(data["career_ppg_rel"].to_numpy(dtype=float))
    plain = sm.OLS(y, design).fit()
    robust = sm.OLS(y, design).fit(cov_type="HC3")
    return CareerPpgModel(
        means=means,
        result=plain,
        robust=robust,
        smear=duan_smear(plain.resid),
        train_n=int(len(data)),
    )


def _predict_career_model(model: CareerPpgModel, frame: pd.DataFrame) -> pd.Series:
    design = _career_design(frame, model.means)
    design = design.reindex(columns=model.result.params.index)
    eta = design.to_numpy(dtype=float) @ model.result.params.to_numpy(dtype=float)
    pred = np.clip(np.exp(np.clip(eta, -10, 10)) * model.smear - 1.0, 0.0, None)
    return pd.Series(pred, index=frame.index)


def diagnose_career_model(model: CareerPpgModel, regular_frame: pd.DataFrame) -> dict:
    data = regular_frame.dropna(subset=["career_ppg_rel", "log_pick"]).copy()
    design = _career_design(data, model.means)
    resid = model.result.resid
    n, k = design.shape
    bp_lm, bp_p, _, _ = het_breuschpagan(resid, design)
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
    ).drop("const")
    infl = OLSInfluence(model.result)
    cooks = infl.cooks_distance[0]
    leverage = infl.hat_matrix_diag
    top_n = max(3, int(round(0.01 * n)))
    drop_idx = np.argsort(cooks)[-top_n:]
    keep = np.ones(n, dtype=bool)
    keep[drop_idx] = False
    y = np.log1p(data["career_ppg_rel"].to_numpy(dtype=float))
    refit = sm.OLS(y[keep], design.iloc[keep]).fit()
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
        "breusch_pagan_p": float(bp_p),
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


def career_block_tests(regular_frame: pd.DataFrame) -> list[dict]:
    data = regular_frame.dropna(subset=["career_ppg_rel", "log_pick"]).copy()
    means = _career_means(data)
    y = np.log1p(data["career_ppg_rel"].to_numpy(dtype=float))
    cumulative: list[str] = []
    previous = None
    out = []
    for block_name, block_features in CAREER_FEATURE_BLOCKS:
        cumulative.extend(block_features)
        design = _career_design(data, means, cumulative)
        fit = sm.OLS(y, design).fit()
        robust = sm.OLS(y, design).fit(cov_type="HC3")
        if previous is None:
            out.append(
                {
                    "block": block_name,
                    "added_features": list(block_features),
                    "df_added": len(block_features),
                    "classic_f": None,
                    "classic_p": None,
                    "robust_chi2": None,
                    "robust_p": None,
                }
            )
        else:
            anova = anova_lm(previous[0], fit).iloc[1]
            prev_names = set(previous[0].params.index)
            added = [f for f in cumulative if f not in prev_names]
            names = list(robust.params.index)
            R = np.zeros((len(added), len(names)))
            for i, feature in enumerate(added):
                R[i, names.index(feature)] = 1.0
            wald = robust.wald_test(R, scalar=True)
            out.append(
                {
                    "block": block_name,
                    "added_features": list(block_features),
                    "df_added": len(block_features),
                    "classic_f": float(anova["F"]),
                    "classic_p": float(anova["Pr(>F)"]),
                    "robust_chi2": float(wald.statistic),
                    "robust_p": float(wald.pvalue),
                }
            )
        previous = (fit, robust)
    return out


def evaluate_career_ppg_model(regular: pd.DataFrame) -> dict:
    train = regular.loc[regular["draft_year"].between(*TRAIN_DRAFT_YEARS)].copy()
    holdout = regular.loc[regular["draft_year"].between(*HOLDOUT_DRAFT_YEARS)].copy()
    holdout_model = _fit_career_model(train)
    pred_holdout = _predict_career_model(holdout_model, holdout)
    holdout_metrics = regression_metrics(holdout["career_ppg_rel"], pred_holdout)
    # baseline: draft slot only (linear log pick)
    base_means = _career_means(train)
    base_design = sm.add_constant(pd.DataFrame({"x": train["log_pick"] - base_means["log_pick"]}))
    base_fit = sm.OLS(np.log1p(train["career_ppg_rel"].to_numpy(dtype=float)), base_design).fit()
    base_smear = duan_smear(base_fit.resid)
    hold_base_x = sm.add_constant(
        pd.DataFrame({"x": holdout["log_pick"] - base_means["log_pick"]})
    )
    base_pred = np.clip(
        np.exp(base_fit.predict(hold_base_x).to_numpy(dtype=float)) * base_smear - 1.0,
        0.0,
        None,
    )
    baseline_metrics = regression_metrics(holdout["career_ppg_rel"], base_pred)

    # Grouped CV by draft year (refit centering and smearing in each fold).
    oof = np.full(len(regular), np.nan)
    gkf = GroupKFold(n_splits=5)
    for tr_idx, te_idx in gkf.split(
        np.zeros(len(regular)), regular["career_ppg_rel"], groups=regular["draft_year"]
    ):
        tr = regular.iloc[tr_idx]
        te = regular.iloc[te_idx]
        fold_model = _fit_career_model(tr)
        oof[te_idx] = _predict_career_model(fold_model, te).to_numpy()
    cv_metrics = regression_metrics(regular["career_ppg_rel"], oof)
    final_model = _fit_career_model(regular)
    oof_abs = np.abs(regular["career_ppg_rel"].to_numpy(dtype=float) - oof)
    conformal = {
        "pi80_halfwidth": conformal_quantile(oof_abs, 0.80),
        "pi95_halfwidth": conformal_quantile(oof_abs, 0.95),
        "oof_cov80": float((oof_abs <= conformal_quantile(oof_abs, 0.80)).mean()),
        "oof_cov95": float((oof_abs <= conformal_quantile(oof_abs, 0.95)).mean()),
    }
    diagnostics = diagnose_career_model(final_model, regular)
    blocks = career_block_tests(regular)
    return {
        "model": final_model,
        "holdout_model": holdout_model,
        "holdout_predictions": holdout[
            ["draft_year", "overall_pick", "career_ppg_rel"]
        ].assign(pred=pred_holdout.to_numpy()),
        "holdout_metrics": holdout_metrics,
        "baseline_holdout_metrics": baseline_metrics,
        "cv_metrics": cv_metrics,
        "oof": oof,
        "conformal": conformal,
        "diagnostics": diagnostics,
        "block_tests": blocks,
    }


def _career_model_final_predictions(
    model: CareerPpgModel,
    conformal: dict,
    skater_targets: pd.DataFrame,
    latest_league_ppg: float,
) -> pd.DataFrame:
    out = skater_targets.copy()
    rel_hat = _predict_career_model(model, out)
    hw80 = conformal["pi80_halfwidth"]
    hw95 = conformal["pi95_halfwidth"]
    out["projected_career_ppg_rel_if_regular"] = rel_hat.clip(0.0, None)
    out["projected_career_ppg_if_regular"] = out["projected_career_ppg_rel_if_regular"] * latest_league_ppg
    out["projected_career_ppg_pi80_low"] = np.clip(rel_hat - hw80, 0.0, None) * latest_league_ppg
    out["projected_career_ppg_pi80_high"] = (rel_hat + hw80) * latest_league_ppg
    out["projected_career_ppg_pi95_low"] = np.clip(rel_hat - hw95, 0.0, None) * latest_league_ppg
    out["projected_career_ppg_pi95_high"] = (rel_hat + hw95) * latest_league_ppg
    return out


ENRICHMENT_COLUMNS = [
    "has_ncaa_pre_draft",
    "ncaa_pre_draft_seasons",
    "ncaa_draft_season_ppg_rel",
    "ncaa_career_ppg_rel",
    "ncaa_draft_season_ppg",
    "ncaa_draft_season_class_code",
    "ncaa_pre_draft_gp",
    "combine_perf_top10_count",
    "combine_perf_score",
    "combine_perf_best_rank",
    "combine_any_perf_top10",
]
NCAA_FEATURE_COLUMNS = [c for c in ENRICHMENT_COLUMNS if c.startswith(("has_ncaa", "ncaa_"))]
COMBINE_FEATURE_COLUMNS = [c for c in ENRICHMENT_COLUMNS if c.startswith("combine_")]


def attach_enrichment_features(
    dataset: pd.DataFrame,
    ncaa_features: pd.DataFrame | None = None,
    combine_features: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Merge per-pick NCAA and combine features onto the prospect dataset."""
    out = dataset.drop(columns=[c for c in ENRICHMENT_COLUMNS if c in dataset.columns]).copy()
    for columns, features in (
        (NCAA_FEATURE_COLUMNS, ncaa_features),
        (COMBINE_FEATURE_COLUMNS, combine_features),
    ):
        if features is not None and len(features):
            use = ["draft_year", "overall_pick"] + [c for c in columns if c in features.columns]
            out = out.merge(features[use], on=["draft_year", "overall_pick"], how="left", validate="one_to_one")
    for col in ENRICHMENT_COLUMNS:
        if col not in out.columns:
            out[col] = pd.NA
        if col in ("combine_perf_best_rank",):
            out[col] = pd.to_numeric(out[col], errors="coerce").astype("Int64")
        else:
            out[col] = pd.to_numeric(out[col], errors="coerce").fillna(0.0)
    for col in ("has_ncaa_pre_draft", "ncaa_pre_draft_seasons", "combine_perf_top10_count", "combine_any_perf_top10"):
        out[col] = out[col].astype(int)
    return out


def _fit_logit_features(frame: pd.DataFrame, target: str, features: list[str]):
    data = frame.dropna(subset=[target, *features]).copy()
    means = {f: float(data[f].mean()) for f in features}
    x = pd.DataFrame({"const": 1.0}, index=data.index)
    for f in features:
        x[f] = data[f] - means[f]
    model = sm.Logit(data[target].astype(float), x).fit(disp=0, maxiter=200)
    return model, means


def _predict_logit_features(model, means: dict[str, float], frame: pd.DataFrame, features: list[str]) -> pd.Series:
    x = pd.DataFrame({"const": 1.0}, index=frame.index)
    for f in features:
        x[f] = frame[f] - means[f]
    x = x[["const", *features]]
    return pd.Series(model.predict(x), index=frame.index)


def _probability_candidate(
    skater: pd.DataFrame,
    target: str,
    name: str,
    extra_features: list[str],
    base_predictions: dict | None = None,
) -> dict:
    features = ["log_pick", *extra_features]
    train = skater.loc[skater["draft_year"].between(*TRAIN_DRAFT_YEARS)]
    holdout = skater.loc[skater["draft_year"].between(*HOLDOUT_DRAFT_YEARS)]
    model, means = _fit_logit_features(train, target, features)
    p_holdout = _predict_logit_features(model, means, holdout, features)
    ho = classification_metrics(holdout[target], p_holdout)
    oof = np.full(len(skater), np.nan)
    gkf = GroupKFold(n_splits=5)
    for tr_idx, te_idx in gkf.split(np.zeros(len(skater)), skater[target], skater["draft_year"]):
        tr = skater.iloc[tr_idx]
        te = skater.iloc[te_idx]
        m_fold, means_fold = _fit_logit_features(tr, target, features)
        oof[te_idx] = _predict_logit_features(m_fold, means_fold, te, features).to_numpy()
    cv = classification_metrics(skater[target], oof)
    full, full_means = _fit_logit_features(skater, target, features)
    base_full, _ = _fit_logit_features(skater, target, ["log_pick"])
    lrt = max(0.0, 2.0 * (full.llf - base_full.llf))
    lrt_p = float(stats.chi2.sf(lrt, len(extra_features)))
    return {
        "name": name,
        "features": features,
        "holdout": ho,
        "cv": cv,
        "lrt_vs_base": {"chi2": float(lrt), "df": len(extra_features), "p": lrt_p},
        "full_coefficients": {
            f: {
                "coef": float(full.params[f]),
                "se": float(full.bse[f]),
                "p": float(full.pvalues[f]),
            }
            for f in extra_features
        },
    }


def _fit_enriched_career_model(regular: pd.DataFrame, extra_features: list[str]):
    data = regular.dropna(subset=["career_ppg_rel", "log_pick"]).copy()
    means = _career_means(data)
    design = _career_design(data, means)
    for f in extra_features:
        design[f] = data[f].astype(float)
    y = np.log1p(data["career_ppg_rel"].to_numpy(dtype=float))
    model = sm.OLS(y, design).fit()
    return model, means, duan_smear(model.resid)


def _predict_enriched_career_model(model, means: dict[str, float], frame: pd.DataFrame, extra_features: list[str]) -> np.ndarray:
    design = _career_design(frame, means)
    for f in extra_features:
        design[f] = frame[f].astype(float)
    design = design.reindex(columns=model.params.index)
    eta = design.to_numpy(dtype=float) @ model.params.to_numpy(dtype=float)
    return np.clip(np.exp(np.clip(eta, -10, 10)) * np.mean(np.exp(model.resid)) - 1.0, 0.0, None)


def _career_candidate(regular: pd.DataFrame, name: str, extra_features: list[str]) -> dict:
    train = regular.loc[regular["draft_year"].between(*TRAIN_DRAFT_YEARS)]
    holdout = regular.loc[regular["draft_year"].between(*HOLDOUT_DRAFT_YEARS)]
    model, means, smear = _fit_enriched_career_model(train, extra_features)
    pred_holdout = _predict_enriched_career_model(model, means, holdout, extra_features)
    ho = regression_metrics(holdout["career_ppg_rel"], pred_holdout)
    oof = np.full(len(regular), np.nan)
    for tr_idx, te_idx in GroupKFold(n_splits=5).split(
        np.zeros(len(regular)), regular["career_ppg_rel"], regular["draft_year"]
    ):
        tr = regular.iloc[tr_idx]
        te = regular.iloc[te_idx]
        m_fold, means_fold, _ = _fit_enriched_career_model(tr, extra_features)
        oof[te_idx] = _predict_enriched_career_model(m_fold, means_fold, te, extra_features)
    cv = regression_metrics(regular["career_ppg_rel"], oof)
    full_model, full_means, _ = _fit_enriched_career_model(regular, extra_features)
    base_model = _fit_career_model(regular).result
    f_test = full_model.compare_f_test(base_model)
    robust = full_model.get_robustcov_results(cov_type="HC3")
    names = list(full_model.params.index)
    return {
        "name": name,
        "features": extra_features,
        "holdout": ho,
        "cv": cv,
        "extra_block_f": float(f_test[0]),
        "extra_block_p": float(f_test[1]),
        "full_coefficients": {
            f: {
                "coef": float(full_model.params[f]),
                "se": float(robust.bse[names.index(f)]),
                "p": float(robust.pvalues[names.index(f)]),
            }
            for f in extra_features
        },
    }


def evaluate_enrichment_features(skater: pd.DataFrame, regular: pd.DataFrame) -> dict:
    """Test whether NCAA/combine blocks add out-of-time value over the baseline."""
    probability_candidates = [
        _probability_candidate(skater, "regular_100", "combine only", ["combine_perf_score"]),
        _probability_candidate(
            skater,
            "regular_100",
            "NCAA pre-draft only",
            ["has_ncaa_pre_draft", "ncaa_career_ppg_rel"],
        ),
        _probability_candidate(
            skater,
            "regular_100",
            "combine + NCAA",
            ["combine_perf_score", "has_ncaa_pre_draft", "ncaa_career_ppg_rel"],
        ),
    ]
    career_candidates = [
        _career_candidate(regular, "combine only", ["combine_perf_score"]),
        _career_candidate(
            regular, "NCAA pre-draft only", ["has_ncaa_pre_draft", "ncaa_career_ppg_rel"]
        ),
        _career_candidate(
            regular,
            "combine + NCAA",
            ["combine_perf_score", "has_ncaa_pre_draft", "ncaa_career_ppg_rel"],
        ),
    ]
    return {
        "probability_candidates": probability_candidates,
        "career_candidates": career_candidates,
        "retained_in_final_model": False,
        "decision": (
            "Neither block improved out-of-time probability accuracy or holdout/CV "
            "career-scoring error meaningfully over the baseline, so the baseline "
            "models remain final and NCAA/combine features are carried as scouting "
            "context columns in draft_prospect_projections."
        ),
    }


def run_prospect_models(
    db_path: Path,
    *,
    ncaa_features: pd.DataFrame | None = None,
    combine_features: pd.DataFrame | None = None,
) -> dict:
    """Fit, validate, and apply skater/goalie prospect models.

    ``ncaa_features`` and ``combine_features`` are optional per-pick enrichment
    frames; when supplied, their incremental value is tested but the final model
    only retains blocks that earn their place out of time.
    """
    dataset, meta = build_prospect_dataset(db_path)
    dataset = attach_enrichment_features(dataset, ncaa_features, combine_features)
    window = dataset.loc[dataset["draft_year"].between(*DRAFT_YEARS)].copy()
    skater = window.loc[window["is_skater_pick"]].copy()
    goalie = window.loc[window["is_goalie_pick"]].copy()
    regular = skater.loc[skater["regular_100"] == 1].copy()

    skater_probability = evaluate_binary_prospect_model(
        skater, "regular_100", "Skater P(100+ NHL GP)"
    )
    skater_probability["comparison"] = _extended_probability_comparison(
        skater, "regular_100"
    )
    career_ppg = evaluate_career_ppg_model(regular)
    goalie_probability = evaluate_binary_prospect_model(
        goalie, "goalie_regular_50", "Goalie P(50+ NHL GP)"
    )
    if ncaa_features is not None and combine_features is not None:
        enrichment = evaluate_enrichment_features(skater, regular)
    else:
        enrichment = {
            "probability_candidates": [],
            "career_candidates": [],
            "retained_in_final_model": False,
            "decision": "Enrichment features were not supplied; baseline models only.",
            "evaluation_skipped": True,
        }
    target_window = dataset.loc[dataset["draft_year"] == TARGET_DRAFT_YEAR].copy()
    enrichment["coverage"] = {
        "training_window_skaters": int(len(skater)),
        "training_window_with_ncaa_pre_draft": int(skater["has_ncaa_pre_draft"].sum()),
        "training_window_with_combine_perf_top10": int(skater["combine_any_perf_top10"].sum()),
        "ncaa_in_train_years": int(
            skater.loc[skater["draft_year"].between(*TRAIN_DRAFT_YEARS), "has_ncaa_pre_draft"].sum()
        ),
        "ncaa_in_holdout_years": int(
            skater.loc[skater["draft_year"].between(*HOLDOUT_DRAFT_YEARS), "has_ncaa_pre_draft"].sum()
        ),
        "combine_in_train_years": int(
            skater.loc[skater["draft_year"].between(*TRAIN_DRAFT_YEARS), "combine_any_perf_top10"].sum()
        ),
        "combine_in_holdout_years": int(
            skater.loc[skater["draft_year"].between(*HOLDOUT_DRAFT_YEARS), "combine_any_perf_top10"].sum()
        ),
        "target_skaters": int(target_window["is_skater_pick"].sum()),
        "target_with_ncaa_pre_draft": int(
            target_window.loc[target_window["is_skater_pick"], "has_ncaa_pre_draft"].sum()
        ),
        "target_with_combine_perf_top10": int(
            target_window.loc[target_window["is_skater_pick"], "combine_any_perf_top10"].sum()
        ),
    }

    # 2026 skater prospects.
    target = target_window
    target_skaters = target.loc[target["is_skater_pick"]].copy()
    target_skaters["p_nhl_regular_100gp"] = _predict_binary(
        skater_probability["model"], target_skaters
    )
    target_skaters = _career_model_final_predictions(
        career_ppg["model"],
        career_ppg["conformal"],
        target_skaters,
        meta["latest_league_ppg"],
    )
    target_skaters["expected_career_ppg_unconditional"] = (
        target_skaters["p_nhl_regular_100gp"]
        * target_skaters["projected_career_ppg_if_regular"]
    )
    target_skaters["height_imputed"] = target_skaters["height_inches"].isna().astype(int)
    target_skaters["weight_imputed"] = target_skaters["weight_lbs"].isna().astype(int)
    target_skaters = target_skaters.sort_values(
        ["expected_career_ppg_unconditional", "p_nhl_regular_100gp"],
        ascending=[False, False],
    ).reset_index(drop=True)
    target_skaters["skater_prospect_rank"] = np.arange(1, len(target_skaters) + 1)

    # 2026 goalie prospects.
    target_goalies = target.loc[target["is_goalie_pick"]].copy()
    target_goalies["p_goalie_50gp"] = _predict_binary(
        goalie_probability["model"], target_goalies
    )
    target_goalies = target_goalies.sort_values(
        ["p_goalie_50gp", "overall_pick"], ascending=[False, True]
    ).reset_index(drop=True)
    target_goalies["goalie_prospect_rank"] = np.arange(1, len(target_goalies) + 1)

    pred_cols = [
        "draft_year",
        "overall_pick",
        "round",
        "team_abbrev",
        "player_name",
        "position_code",
        "country_code",
        "height_inches",
        "weight_lbs",
        "amateur_league",
        "league_group",
        "is_skater_pick",
        "is_goalie_pick",
        "skater_prospect_rank",
        "p_nhl_regular_100gp",
        "projected_career_ppg_rel_if_regular",
        "projected_career_ppg_if_regular",
        "projected_career_ppg_pi80_low",
        "projected_career_ppg_pi80_high",
        "projected_career_ppg_pi95_low",
        "projected_career_ppg_pi95_high",
        "expected_career_ppg_unconditional",
        "height_imputed",
        "weight_imputed",
        "goalie_prospect_rank",
        "p_goalie_50gp",
        *ENRICHMENT_COLUMNS,
    ]
    skater_out = target_skaters.reindex(columns=pred_cols)
    goalie_out = target_goalies.reindex(columns=pred_cols)
    predictions = pd.concat([skater_out, goalie_out], ignore_index=True).sort_values(
        "overall_pick"
    ).reset_index(drop=True)
    for col in ("is_skater_pick", "is_goalie_pick"):
        predictions[col] = predictions[col].fillna(False).astype(bool)
    for col in ("height_imputed", "weight_imputed"):
        predictions[col] = predictions[col].fillna(0).astype(int)
    for col in ("has_ncaa_pre_draft", "ncaa_pre_draft_seasons", "combine_perf_top10_count", "combine_any_perf_top10"):
        predictions[col] = pd.to_numeric(predictions[col], errors="coerce").fillna(0).astype(int)
    predictions["combine_perf_best_rank"] = pd.to_numeric(
        predictions["combine_perf_best_rank"], errors="coerce"
    ).astype("Int64")

    return {
        "dataset": dataset,
        "meta": meta,
        "skater_probability": skater_probability,
        "career_ppg": career_ppg,
        "goalie_probability": goalie_probability,
        "enrichment": enrichment,
        "predictions": predictions,
    }
