"""Read the SMARD chart-data export (``scripts/fetch_smard.py``): one row per quarter-hour, UTC milliseconds.

SMARD's chart-data service (https://www.smard.de/app/chart_data/...) serves the same series as the Downloadcenter as
weekly JSON chunks. The export keeps SMARD's units: EUR/MWh for the day-ahead price, MWh per quarter-hour for energy.
Energy becomes MW (average power) here. Before the 1 October 2025 switch to quarter-hour day-ahead products, SMARD
repeats each hourly price on its four quarters; ``price_minutes`` records which product each step belongs to, and
``check_products`` verifies the repetition instead of assuming it.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from bpfe.data.grid import annotate
from bpfe.data.smard import TZ

SERIES = {  # column -> SMARD filter id and region, as fetched
    "price": ("4169", "DE-LU"), "wind_off_fc": ("3791", "DE"), "wind_on_fc": ("123", "DE"), "solar_fc": ("125", "DE"),
    "load_fc": ("411", "DE"), "wind_off": ("1225", "DE"), "wind_on": ("4067", "DE"), "solar": ("4068", "DE"), "load": ("410", "DE"),
}
ENERGY = [c for c in SERIES if c != "price"]
SWITCH = pd.Timestamp("2025-10-01", tz=TZ)


def read(path: str | Path, grid_minutes: int = 15, first_day: str | None = None) -> pd.DataFrame:
    raw = pd.read_csv(path)
    idx = pd.to_datetime(raw.pop("ts_utc_ms"), unit="ms", utc=True)
    frame = raw.set_index(idx).sort_index()
    frame = frame[~frame.index.duplicated(keep="first")]
    full = pd.date_range(frame.index.min(), frame.index.max(), freq=f"{grid_minutes}min", tz="UTC")
    frame = frame.reindex(full)
    frame[ENERGY] = frame[ENERGY] * (60 / grid_minutes)          # MWh per quarter-hour -> MW
    frame["price_minutes"] = np.where(frame.index < SWITCH, 60.0, float(grid_minutes))
    if first_day:
        frame = frame[frame.index >= pd.Timestamp(first_day, tz=TZ)]
    return annotate(frame, grid_minutes)


def check_products(frame: pd.DataFrame) -> dict:
    """Share of complete hours whose four quarter-hour prices are identical, before and after the switch."""
    p = frame["price"].dropna()
    hours = p.groupby(p.index.floor("h"))
    same = hours.agg(lambda s: len(s) == 4 and s.nunique() == 1)
    before = same[same.index < SWITCH]
    after = same[same.index >= SWITCH]
    return {"hourly_before_switch": float(before.mean()) if len(before) else None,
            "hourly_after_switch": float(after.mean()) if len(after) else None}
