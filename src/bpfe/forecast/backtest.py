"""Rolling-origin backtest and rolling quantile recalibration.

For each block of ``recalibrate_every_days`` days the model is refitted on the ``calibration_days`` before the block and
predicts every step of the block. A forecast for day D therefore uses prices up to D-1 only through the features, and
model weights estimated no later than the start of its block.
"""
from __future__ import annotations

from collections.abc import Callable

import numpy as np
import pandas as pd

from bpfe.forecast.models import Model


def run(feats: pd.DataFrame, make: Callable[[], Model], days: pd.DatetimeIndex, calibration_days: int, every: int,
        static_until: str | None = None, alt: pd.DataFrame | None = None) -> tuple[pd.DataFrame, pd.DataFrame | None]:
    """Predict ``days``. ``alt`` is a second feature table (e.g. with corrupted inputs on some days); the same fitted
    model predicts it, so the two predictions differ only through their inputs."""
    days = pd.DatetimeIndex(sorted(days))
    rows = feats[feats["date"].isin(days)]
    alt_rows = alt[alt["date"].isin(days)] if alt is not None else None
    parts, alt_parts = [], []

    def predict(model: Model, block) -> None:
        parts.append(model.predict(rows if block is None else rows[rows["date"].isin(block)]))
        if alt_rows is not None:
            alt_parts.append(model.predict(alt_rows if block is None else alt_rows[alt_rows["date"].isin(block)]))

    if static_until is not None:
        end = pd.Timestamp(static_until)
        train = feats[(feats["date"] <= end) & (feats["date"] > end - pd.Timedelta(days=calibration_days))]
        predict(make().fit(train), None)
    else:
        for i in range(0, len(days), every):
            block = days[i:i + every]
            start = block[0]
            train = feats[(feats["date"] < start) & (feats["date"] >= start - pd.Timedelta(days=calibration_days))]
            predict(make().fit(train), block)
    keep = ["date", "tod", "hour", "price", "price_minutes"]
    pred = pd.concat(parts).sort_index().join(rows[keep])
    alt_pred = pd.concat(alt_parts).sort_index().join(alt_rows[keep]) if alt_rows is not None else None
    return pred, alt_pred


def quantile_cols(pred: pd.DataFrame) -> list[str]:
    return [c for c in pred.columns if c.startswith("q")]


def recalibrate(pred: pd.DataFrame, quantiles: list[float], window_days: int, from_point: bool) -> pd.DataFrame:
    """Shift each quantile by the empirical quantile of its recent errors, per hour of day.

    ``from_point``: build every quantile from the 0.5 forecast plus the quantiles of its recent residuals (split
    conformal on a rolling window). Otherwise each native quantile ``q_tau`` is moved by the ``tau`` quantile of
    ``price - q_tau`` over the window, which restores coverage when the price level drifts.
    Errors of day D-1 are known at the issue time of D, because D-1 cleared on D-2.
    """
    pred = pred.sort_values(["date"], kind="stable")
    out = pred.copy()
    base = np.column_stack([(pred["q0.5"] if from_point else pred[f"q{q}"]).to_numpy() for q in quantiles])
    resid = pred["price"].to_numpy()[:, None] - base
    dates = pred["date"].to_numpy()
    hours = pred["hour"].to_numpy()
    newq = base.copy()
    uniq = np.unique(dates)
    min_days = max(7, window_days // 4)
    for d in uniq:
        lo = np.searchsorted(dates, d - np.timedelta64(window_days, "D"), side="left")
        hi = np.searchsorted(dates, d, side="left")
        end = np.searchsorted(dates, d, side="right")
        if len(np.unique(dates[lo:hi])) < min_days:
            continue
        win_h, win_r = hours[lo:hi], resid[lo:hi]
        ok = ~np.isnan(win_r).any(axis=1)
        for h in np.unique(hours[hi:end]):
            sel = (win_h == h) & ok
            if sel.sum() < 8:
                continue
            offs = np.array([np.quantile(win_r[sel, j], q) for j, q in enumerate(quantiles)])
            rows = np.arange(hi, end)[hours[hi:end] == h]
            newq[rows] = base[rows] + offs
    cols = [f"q{q}" for q in quantiles]
    out[cols] = np.sort(newq, axis=1)
    return out.sort_index()


def apply_offsets(today: pd.DataFrame, history: pd.DataFrame, quantiles: list[float], from_point: bool, window_days: int) -> pd.DataFrame:
    """One day of ``recalibrate``: shift today's quantiles by the per-hour error quantiles of the last ``window_days``
    days in ``history`` (past forecasts joined with the prices they turned out to be). Used by the daily pipeline;
    a test checks it matches ``recalibrate`` day by day."""
    out = today.copy()
    d = today["date"].iloc[0]
    win = history[(history["date"] < d) & (history["date"] >= d - pd.Timedelta(days=window_days))].dropna(subset=["price"])
    cols = [f"q{q}" for q in quantiles]
    base = np.column_stack([(today["q0.5"] if from_point else today[f"q{q}"]).to_numpy() for q in quantiles])
    if win["date"].nunique() < max(7, window_days // 4):
        out[cols] = np.sort(base, axis=1)
        return out
    hb = np.column_stack([(win["q0.5"] if from_point else win[f"q{q}"]).to_numpy() for q in quantiles])
    resid = win["price"].to_numpy()[:, None] - hb
    ok = ~np.isnan(resid).any(axis=1)
    newq = base.copy()
    hours = today["hour"].to_numpy()
    wh = win["hour"].to_numpy()
    for h in np.unique(hours):
        sel = (wh == h) & ok
        if sel.sum() < 8:
            continue
        offs = np.array([np.quantile(resid[sel, j], q) for j, q in enumerate(quantiles)])
        newq[hours == h] = base[hours == h] + offs
    out[cols] = np.sort(newq, axis=1)
    return out
