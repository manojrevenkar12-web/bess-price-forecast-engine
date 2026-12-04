"""Drift monitoring for a non-stationary price series: input drift (population stability of the residual-load
forecast against the calibration window) and output drift (rolling error against the model's own reference error)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def psi(reference: np.ndarray, current: np.ndarray, bins: int = 10) -> float:
    reference = reference[~np.isnan(reference)]
    current = current[~np.isnan(current)]
    if len(reference) < bins or len(current) < bins:
        return float("nan")
    edges = np.unique(np.quantile(reference, np.linspace(0, 1, bins + 1)))
    edges[0], edges[-1] = -np.inf, np.inf
    r = np.histogram(reference, edges)[0] / len(reference)
    c = np.histogram(current, edges)[0] / len(current)
    r, c = np.clip(r, 1e-4, None), np.clip(c, 1e-4, None)
    return float(np.sum((c - r) * np.log(c / r)))


def rolling_mae(pred: pd.DataFrame, window_days: int = 28) -> pd.Series:
    daily = (pred["price"] - pred["q0.5"]).abs().groupby(pred["date"]).mean()
    return daily.rolling(window_days, min_periods=window_days // 2).mean()


def monthly_psi(frame: pd.DataFrame, column: str, reference_until: str) -> dict[str, float]:
    ref = frame.loc[frame["date"] <= pd.Timestamp(reference_until), column].to_numpy(dtype=float)
    month = frame["date"].dt.to_period("M").astype(str)
    out = {}
    for m, g in frame[frame["date"] > pd.Timestamp(reference_until)].groupby(month):
        out[m] = round(psi(ref, g[column].to_numpy(dtype=float)), 3)
    return out


def status(pred: pd.DataFrame, reference_mae: float, warn_ratio: float = 1.3, alert_ratio: float = 1.6, window_days: int = 28) -> dict:
    r = rolling_mae(pred, window_days).dropna()
    if r.empty:
        return {"level": "unknown", "rolling_mae": None, "ratio": None}
    ratio = float(r.iloc[-1] / reference_mae) if reference_mae else None
    level = "ok" if ratio is None or ratio < warn_ratio else ("warn" if ratio < alert_ratio else "alert")
    return {"level": level, "rolling_mae": float(r.iloc[-1]), "ratio": ratio}
