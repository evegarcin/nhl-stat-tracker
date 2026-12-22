import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from nhl_tracker.current_model import (
    diagnose_ols_model,
    fit_current_model,
    nested_block_tests,
    predict_current_model,
)
from nhl_tracker.model_utils import (
    classification_metrics,
    conformal_quantile,
    duan_smear,
    regression_metrics,
)
from nhl_tracker.prospect_model import league_group, run_prospect_models


def test_duan_smearing_and_conformal_quantile():
    residuals = np.log([1.0, 2.0, 4.0])
    assert duan_smear(residuals) == pytest.approx((1 + 2 + 4) / 3)
    values = np.array([1.0, 2.0, 3.0, 4.0])
    assert conformal_quantile(values, 0.5) == pytest.approx(3.0)
    assert conformal_quantile(values, 0.8) == pytest.approx(4.0)
    assert conformal_quantile([], 0.8) != conformal_quantile([], 0.8)  # NaN


def test_regression_and_classification_metrics():
    metrics = regression_metrics([1, 2, 3, 4], [1, 2, 3, 5])
    assert metrics["n"] == 4
    assert metrics["mae"] == pytest.approx(0.25)
    assert metrics["rmse"] == pytest.approx(0.5)
    assert metrics["spearman"] == pytest.approx(1.0)
    perfect = regression_metrics([1, 2, 3], [1, 2, 3])
    assert perfect["rmse"] == pytest.approx(0.0)
    assert perfect["r2"] == pytest.approx(1.0)

    binary = classification_metrics([0, 0, 1, 1], [0.1, 0.2, 0.8, 0.9])
    assert binary["n"] == 4
    assert binary["events"] == 2
    assert binary["auc"] == pytest.approx(1.0)
    assert binary["brier"] < 0.05


def _synthetic_current_frame(cohort: str, n: int = 240, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame(
        {
            "player_id": np.arange(1, n + 1),
            "cur_ppg": rng.uniform(0.15, 1.25, n),
            "gp": rng.integers(12, 40, n).astype(float),
            "age": rng.normal(26.0, 3.0, n),
            "is_defense": rng.integers(0, 2, n).astype(float),
        }
    )
    if cohort == "returning":
        frame["prior_ppg"] = frame["cur_ppg"] * 0.6 + rng.normal(0.25, 0.12, n)
        frame["cur_pp_share"] = rng.uniform(0.05, 0.9, n)
        frame["cur_on_ice_xg_pct"] = rng.uniform(0.35, 0.65, n)
    noise = rng.normal(0.0, 0.05, n)
    if cohort == "returning":
        eta = (
            0.10
            + 0.30 * (frame["cur_ppg"] - 0.7)
            + 0.20 * (frame["prior_ppg"] - frame["prior_ppg"].mean())
            + 0.01 * (frame["gp"] - frame["gp"].mean())
            - 0.003 * (frame["age"] - 26.0)
            + 0.15 * (frame["cur_pp_share"] - 0.45)
            + 0.10 * (frame["cur_on_ice_xg_pct"] - 0.5)
            - 0.02 * frame["is_defense"]
            + noise
        )
    else:
        eta = (
            0.10
            + 0.45 * (frame["cur_ppg"] - 0.5)
            + 0.008 * (frame["gp"] - frame["gp"].mean())
            + noise
        )
    frame["y"] = np.clip(np.exp(eta) - 1.0, 0.0, None)
    return frame


def test_current_models_fit_predict_and_diagnose_on_synthetic_data():
    for cohort in ("returning", "rookie"):
        frame = _synthetic_current_frame(cohort)
        model = fit_current_model(frame, cohort)
        assert model.cohort == cohort
        assert model.train_n == len(frame)
        pred = predict_current_model(model, frame)
        assert pred.notna().all()
        assert (pred >= 0).all()
        # A higher current scoring rate should not reduce the projection.
        raised = frame.iloc[[0]].copy()
        base = float(pred.iloc[0])
        raised["cur_ppg"] = raised["cur_ppg"] + 0.5
        assert float(predict_current_model(model, raised).iloc[0]) > base

        diagnostics = diagnose_ols_model(model, frame)
        assert diagnostics["n"] == len(frame)
        assert diagnostics["max_vif"] < 10
        assert diagnostics["cooks_gt_1"] == 0
        assert "reset_p" in diagnostics and "breusch_pagan_p" in diagnostics

        blocks = nested_block_tests(frame, cohort)
        expected_blocks = 4 if cohort == "returning" else 2
        assert len(blocks) == expected_blocks
        assert blocks[0]["classic_p"] is None
        assert blocks[-1]["robust_p"] is not None and blocks[-1]["robust_p"] < 0.10


def test_league_group_mapping_for_prospect_features():
    assert league_group("OHL") == "CHL"
    assert league_group("WHL") == "CHL"
    assert league_group("NTDP - USHL") == "USHL/NTDP"
    assert league_group("H-EAST") == "NCAA"
    assert league_group("BIG10") == "NCAA"
    assert league_group("SWEDEN") == "Europe pro"
    assert league_group("SWEDEN-JR.") == "Europe junior"
    assert league_group("HIGH-MN") == "High school"
    assert league_group(None) == "Other"


def test_prospect_models_on_built_snapshot_if_present():
    db_path = Path("data/nhl.db")
    if not db_path.is_file():
        pytest.skip("Run `python -m nhl_tracker build` first")
    with sqlite3.connect(db_path) as con:
        tables = {
            row[0]
            for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    if "draft_picks" not in tables:
        pytest.skip("Draft tables not built")
    result = run_prospect_models(db_path)
    preds = result["predictions"]
    assert len(preds) >= 200
    skaters = preds.loc[preds["is_skater_pick"]]
    goalies = preds.loc[preds["is_goalie_pick"]]
    assert len(skaters) > 150 and len(goalies) > 20
    assert skaters["p_nhl_regular_100gp"].between(0, 1).all()
    assert skaters["expected_career_ppg_unconditional"].notna().all()
    assert skaters.loc[skaters["overall_pick"] == 1, "skater_prospect_rank"].iloc[0] == 1
    assert result["skater_probability"]["holdout_metrics"]["auc"] > 0.8
    assert result["skater_probability"]["holdout_metrics"]["brier"] < 0.2
    assert result["skater_probability"]["diagnostics"]["box_tidwell_p"] > 0.05
    assert result["career_ppg"]["holdout_metrics"]["r2"] > 0.15
    assert result["career_ppg"]["diagnostics"]["reset_p"] > 0.05
    assert result["career_ppg"]["diagnostics"]["max_vif"] < 5
    assert result["goalie_probability"]["holdout_metrics"]["auc"] > 0.65
    assert goalies["p_goalie_50gp"].between(0, 1).all()
