"""Forecast and trading metrics, and the statistics behind every comparison."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats


def point_metrics(pred: pd.DataFrame) -> dict:
    ok = pred["price"].notna() & pred["q0.5"].notna()
    e = (pred.loc[ok, "price"] - pred.loc[ok, "q0.5"]).to_numpy()
    return {"mae": float(np.mean(np.abs(e))), "rmse": float(np.sqrt(np.mean(e**2))), "bias": float(np.mean(-e)), "n": int(ok.sum())}


def pinball(pred: pd.DataFrame, quantiles: list[float]) -> float | None:
    cols = [f"q{q}" for q in quantiles]
    if not all(c in pred for c in cols):
        return None
    y = pred["price"].to_numpy()[:, None]
    qs = pred[cols].to_numpy()
    tau = np.array(quantiles)[None, :]
    d = y - qs
    loss = np.maximum(tau * d, (tau - 1) * d)
    return float(np.nanmean(loss))


def coverage(pred: pd.DataFrame, lo: float = 0.1, hi: float = 0.9) -> float | None:
    a, b = f"q{lo}", f"q{hi}"
    if a not in pred or b not in pred:
        return None
    ok = pred[[a, b, "price"]].notna().all(axis=1)
    p = pred[ok]
    return float(((p["price"] >= p[a]) & (p["price"] <= p[b])).mean())


def daily_abs_error(pred: pd.DataFrame) -> pd.Series:
    return (pred["price"] - pred["q0.5"]).abs().groupby(pred["date"]).mean()


def diebold_mariano(loss_a: pd.Series, loss_b: pd.Series, lag: int = 7) -> dict:
    """H1: model a has lower loss than b. Daily loss differentials, Newey-West variance."""
    d = (loss_a - loss_b).dropna().to_numpy()
    n = len(d)
    if n < 10:
        return {"stat": None, "p": None}
    mean = d.mean()
    dc = d - mean
    var = np.sum(dc**2) / n
    for k in range(1, lag + 1):
        w = 1 - k / (lag + 1)
        var += 2 * w * np.sum(dc[k:] * dc[:-k]) / n
    stat = mean / np.sqrt(var / n) if var > 0 else 0.0
    return {"stat": float(stat), "p": float(stats.norm.cdf(stat))}


def block_bootstrap(diff: pd.Series, n_boot: int, block: int, seed: int) -> dict:
    """Paired moving-block bootstrap of the mean daily difference; blocks of ``block`` days keep weekly structure."""
    x = diff.dropna().to_numpy()
    n = len(x)
    if n == 0:
        return {"mean": None, "lo": None, "hi": None}
    rng = np.random.default_rng(seed)
    nb = int(np.ceil(n / block))
    means = np.empty(n_boot)
    for i in range(n_boot):
        starts = rng.integers(0, max(n - block + 1, 1), size=nb)
        idx = (starts[:, None] + np.arange(block)[None, :]).ravel()[:n]
        means[i] = x[np.clip(idx, 0, n - 1)].mean()
    return {"mean": float(x.mean()), "lo": float(np.quantile(means, 0.025)), "hi": float(np.quantile(means, 0.975))}
