"""Trade every day on a forecast and settle at the real prices."""
from __future__ import annotations

import numpy as np
import pandas as pd

from bpfe.trading.battery import Battery, plan, settle


def values(day: pd.DataFrame, strategy: str, hedge: dict) -> tuple[np.ndarray, np.ndarray]:
    if strategy == "perfect":
        return day["price"].to_numpy(), day["price"].to_numpy()
    if strategy == "median":
        return day["q0.5"].to_numpy(), day["q0.5"].to_numpy()
    if strategy == "hedged":
        return day[f"q{hedge['buy_quantile']}"].to_numpy(), day[f"q{hedge['sell_quantile']}"].to_numpy()
    raise ValueError(strategy)


def trade(pred: pd.DataFrame, strategy: str, battery: Battery, grid_minutes: int, hedge: dict,
          stand_aside: set | None = None) -> pd.DataFrame:
    """One row per delivery day: net revenue in EUR for the battery (per MW when power is 1 MW)."""
    dt = grid_minutes / 60
    rows = []
    for d, day in pred.sort_index().groupby("date"):
        if day["price"].isna().any():
            continue
        if stand_aside and d in stand_aside:
            rows.append({"date": d, "gross": 0.0, "degradation": 0.0, "net": 0.0, "discharged_mwh": 0.0, "cycles": 0.0, "traded": False})
            continue
        buy, sell = values(day, strategy, hedge)
        steps = int(round(day["price_minutes"].iloc[0] / grid_minutes)) if "price_minutes" in day and day["price_minutes"].notna().all() else 1
        p = plan(buy, sell, battery, dt, product_steps=max(steps, 1))
        r = settle(p, day["price"].to_numpy(), battery, dt)
        r.update({"date": d, "traded": True})
        rows.append(r)
    return pd.DataFrame(rows).set_index("date")


def schedule(day: pd.DataFrame, strategy: str, battery: Battery, grid_minutes: int, hedge: dict) -> pd.DataFrame:
    """The planned schedule of one day, for the pipeline and the console."""
    dt = grid_minutes / 60
    buy, sell = values(day, strategy, hedge)
    steps = int(round(day["price_minutes"].iloc[0] / grid_minutes)) if "price_minutes" in day and day["price_minutes"].notna().all() else 1
    p = plan(buy, sell, battery, dt, product_steps=max(steps, 1))
    return pd.DataFrame({"charge_mw": p.charge, "discharge_mw": p.discharge, "soc_mwh": p.soc}, index=day.sort_index().index)
