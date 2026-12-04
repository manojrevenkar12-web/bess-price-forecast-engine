"""Put every series on one UTC grid and attach local calendar keys.

Coarser series are repeated inside their interval (an hourly price is the price of each of its quarters); finer series are
averaged. ``price_minutes`` keeps the product length of each price so models can tell the hourly era from the quarter-hour
era that began with the SDAC switch on 1 October 2025.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from bpfe.data.smard import TZ, SmardFile

REQUIRED = ("price", "load_fc", "wind_on_fc", "wind_off_fc", "solar_fc")
OPTIONAL = ("load", "wind_on", "wind_off", "solar", "residual_fc")


def _to_grid(s: pd.Series, minutes: int, grid: int, index: pd.DatetimeIndex) -> pd.Series:
    s = s[~s.index.duplicated()].sort_index()
    if minutes < grid:
        s = s.resample(f"{grid}min").mean()
        return s.reindex(index)
    if minutes > grid:
        reps = minutes // grid
        return s.reindex(index, method="ffill", limit=reps - 1)
    return s.reindex(index)


def build(files: list[SmardFile], grid_minutes: int, first_day: str | None = None) -> pd.DataFrame:
    parts: dict[str, list[tuple[int, pd.Series]]] = {}
    for f in files:
        for col in f.series.columns:
            parts.setdefault(col, []).append((f.resolution_minutes, f.series[col].dropna()))
    missing = [c for c in REQUIRED if c not in parts]
    if missing:
        raise ValueError(f"missing SMARD series: {missing}. Export prices, forecasted generation and forecasted consumption.")
    start = min(s.index.min() for lst in parts.values() for _, s in lst)
    end = max(s.index.max() for lst in parts.values() for _, s in lst)
    if first_day:
        start = max(start, pd.Timestamp(first_day, tz=TZ).tz_convert("UTC"))
    index = pd.date_range(start.floor(f"{grid_minutes}min"), end, freq=f"{grid_minutes}min", tz="UTC")
    out = pd.DataFrame(index=index)
    price_minutes = pd.Series(np.nan, index=index)
    for col, lst in parts.items():
        merged = pd.Series(np.nan, index=index, dtype=float)
        # the finest resolution wins where several files overlap (e.g. an hourly and a quarter-hour price export)
        for minutes, s in sorted(lst, key=lambda t: t[0]):
            g = _to_grid(s, minutes, grid_minutes, index)
            if col == "price":
                price_minutes = price_minutes.combine_first(pd.Series(np.where(g.notna(), float(minutes), np.nan), index=index))
            merged = merged.combine_first(g)
        out[col] = merged
    out["price_minutes"] = price_minutes
    return annotate(out, grid_minutes)


def annotate(frame: pd.DataFrame, grid_minutes: int) -> pd.DataFrame:
    local = frame.index.tz_convert(TZ)
    frame = frame.copy()
    frame["date"] = pd.to_datetime(local.date)
    frame["tod"] = ((local.hour * 60 + local.minute) // grid_minutes).astype(int)
    frame["hour"] = local.hour.astype(int)
    frame["dow"] = local.dayofweek.astype(int)
    frame["month"] = local.month.astype(int)
    return frame


def complete_days(frame: pd.DataFrame) -> pd.DatetimeIndex:
    """Local dates whose prices and required forecasts are all present."""
    ok = frame[list(REQUIRED)].notna().all(axis=1).groupby(frame["date"]).all()
    return pd.DatetimeIndex(ok[ok].index)
