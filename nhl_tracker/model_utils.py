"""Small shared helpers for model evaluation, formatting, and reports."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
from scipy import stats


def md_escape(value) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)) or pd.isna(value):
        return "—"
    return str(value).replace("|", "\\|").replace("\n", " ")


def md_table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return "_No rows._\n"
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    lines.extend("| " + " | ".join(str(cell) for cell in row) + " |" for row in rows)
    return "\n".join(lines) + "\n"


def f(value, digits: int = 2, suffix: str = "") -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):.{digits}f}{suffix}"


def pct(value, digits: int = 1) -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value) * 100:.{digits}f}%"


def signed(value, digits: int = 3, suffix: str = "") -> str:
    if value is None or pd.isna(value):
        return "—"
    return f"{float(value):+.{digits}f}{suffix}"


def pvalue_cell(p) -> str:
    if p is None or pd.isna(p):
        return "—"
    value = float(p)
    if value < 1e-4:
        return "<0.0001"
    return f"{value:.4f}"


def regression_metrics(y_true, y_pred) -> dict:
    y = np.asarray(y_true, dtype=float)
    p = np.asarray(y_pred, dtype=float)
    mask = ~(np.isnan(y) | np.isnan(p))
    y, p = y[mask], p[mask]
    if len(y) == 0:
        return {"n": 0, "rmse": None, "mae": None, "r2": None, "spearman": None}
    err = p - y
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    return {
        "n": int(len(y)),
        "rmse": float(np.sqrt(np.mean(err**2))),
        "mae": float(np.mean(np.abs(err))),
        "r2": float(1.0 - np.sum(err**2) / ss_tot) if ss_tot > 0 else None,
        "spearman": float(stats.spearmanr(p, y).statistic)
        if len(y) > 2 and np.std(p) > 0
        else None,
    }


def classification_metrics(y_true, p_pred) -> dict:
    from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score

    y = np.asarray(y_true, dtype=int)
    p = np.clip(np.asarray(p_pred, dtype=float), 1e-6, 1 - 1e-6)
    return {
        "n": int(len(y)),
        "events": int(y.sum()),
        "event_rate": float(y.mean()) if len(y) else None,
        "mean_predicted": float(p.mean()) if len(p) else None,
        "auc": float(roc_auc_score(y, p)) if len(np.unique(y)) == 2 else None,
        "brier": float(brier_score_loss(y, p)) if len(y) else None,
        "log_loss": float(log_loss(y, p, labels=[0, 1])) if len(y) else None,
    }


def calibration_bins(y_true, p_pred, bins: int = 10) -> pd.DataFrame:
    frame = pd.DataFrame({"y": np.asarray(y_true, dtype=float), "p": np.asarray(p_pred, dtype=float)})
    frame = frame.dropna()
    if len(frame) == 0:
        return pd.DataFrame(columns=["n", "mean_predicted", "observed"])
    frame["bin"] = pd.qcut(frame["p"], q=min(bins, frame["p"].nunique()), duplicates="drop")
    out = (
        frame.groupby("bin", observed=True)
        .agg(n=("y", "size"), mean_predicted=("p", "mean"), observed=("y", "mean"))
        .reset_index(drop=True)
    )
    return out


def hosmer_lemeshow(y_true, p_pred, bins: int = 10) -> dict:
    table = calibration_bins(y_true, p_pred, bins=bins)
    if table.empty:
        return {"chi2": None, "df": 0, "p": None, "bins": table}
    p = np.clip(table["mean_predicted"].to_numpy(), 1e-9, 1 - 1e-9)
    n = table["n"].to_numpy()
    obs = table["observed"].to_numpy()
    stat = float(np.sum(n * (obs - p) ** 2 / (p * (1 - p))))
    df = max(len(table) - 2, 0)
    return {
        "chi2": stat,
        "df": df,
        "p": float(stats.chi2.sf(stat, df)) if df > 0 else None,
        "bins": table,
    }


def duan_smear(residuals) -> float:
    """Duan smearing factor for log/log1p back-transformation."""
    return float(np.mean(np.exp(np.asarray(residuals, dtype=float))))


def conformal_quantile(abs_residuals, coverage: float) -> float:
    """Finite-sample split-conformal quantile of absolute residuals."""
    values = np.sort(np.asarray(abs_residuals, dtype=float))
    values = values[~np.isnan(values)]
    n = len(values)
    if n == 0:
        return float("nan")
    # The ceil((n + 1) * coverage)-th smallest absolute residual is the
    # finite-sample split-conformal quantile (1-based rank, capped at n).
    rank = min(n, max(1, math.ceil((n + 1) * coverage)))
    return float(values[rank - 1])
