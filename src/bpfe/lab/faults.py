"""Inject the input failures a trading desk actually meets, on chosen days, into what the desk sees at issue time.

Each fault corrupts only the view of one delivery day D: its TSO forecasts, or the D-1 prices its features read. The
prices the battery is settled at are never touched.

- ``stale_fundamentals``: the forecast feed did not update; D carries D-1's load, wind and solar forecasts.
- ``unit_error_wind``: onshore wind arrives in GW instead of MW.
- ``zero_block_solar``: the solar forecast is zero from 11:00 to 14:00 (a failed upstream merge filled with zeros).
- ``stale_prices``: the D-1 price feed repeats D-2.
- ``shifted_fundamentals``: forecasts shifted by one hour (a UTC/local time mix-up).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from bpfe.forecast import features as F

FUND = ["load_fc", "wind_on_fc", "wind_off_fc", "solar_fc"]


def assign(days: pd.DatetimeIndex, kinds: list[str], share: float, seed: int) -> dict[pd.Timestamp, str]:
    rng = np.random.default_rng(seed)
    days = pd.DatetimeIndex(sorted(days))
    chosen = rng.choice(len(days), size=int(round(share * len(days))), replace=False)
    return {days[i]: kinds[j % len(kinds)] for j, i in enumerate(sorted(chosen))}


def corrupt(frame: pd.DataFrame, plan: dict[pd.Timestamp, str], grid_minutes: int) -> pd.DataFrame:
    f = frame.copy()
    per_hour = 60 // grid_minutes
    for d, kind in plan.items():
        today = f["date"] == d
        if kind == "stale_fundamentals":
            prev = f[f["date"] == d - pd.Timedelta(days=1)].groupby("tod")[FUND].mean()
            f.loc[today, FUND] = prev.reindex(f.loc[today, "tod"]).to_numpy()
        elif kind == "unit_error_wind":
            f.loc[today, "wind_on_fc"] = f.loc[today, "wind_on_fc"] / 1000.0
        elif kind == "zero_block_solar":
            mid = today & (f["tod"] >= 11 * per_hour) & (f["tod"] < 14 * per_hour)
            f.loc[mid, "solar_fc"] = 0.0
        elif kind == "stale_prices":
            yday = f["date"] == d - pd.Timedelta(days=1)
            prev = f[f["date"] == d - pd.Timedelta(days=2)].groupby("tod")["price"].mean()
            f.loc[yday, "price"] = prev.reindex(f.loc[yday, "tod"]).to_numpy()
        elif kind == "shifted_fundamentals":
            vals = f.loc[today, FUND].to_numpy()
            f.loc[today, FUND] = np.vstack([vals[:per_hour], vals[:-per_hour]])
        else:
            raise ValueError(kind)
    return f


def mixed_features(clean_feats: pd.DataFrame, corrupted_frame: pd.DataFrame, plan: dict, lag_days) -> pd.DataFrame:
    """Clean features everywhere except the fault days, whose rows are rebuilt from the corrupted view.
    The target price always comes from the clean data."""
    bad = F.build(corrupted_frame, lag_days)
    days = list(plan)
    out = clean_feats.copy()
    rows = out["date"].isin(days)
    repl = bad.loc[bad["date"].isin(days)].reindex(out.index[rows])
    for c in out.columns:
        if c in repl and c != "price":
            out.loc[rows, c] = repl[c].to_numpy()
    return out
