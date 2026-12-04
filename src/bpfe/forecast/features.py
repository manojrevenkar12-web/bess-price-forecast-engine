"""Features available at the issue time (10:00 on D-1) for every delivery step of day D.

Known at issue time: day-ahead prices for every day up to and including D-1 (they cleared on D-2), the TSO forecasts of
load, wind and solar for D, and the calendar. Actual generation of D-1 is incomplete at 10:00, so it is not used.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from bpfe.forecast.calendar import holidays_de, special_days

FUNDAMENTALS = ["load_fc", "wind_on_fc", "wind_off_fc", "solar_fc"]


def _daily_pivot(frame: pd.DataFrame, col: str) -> pd.DataFrame:
    p = frame.pivot_table(index="date", columns="tod", values=col, aggfunc="mean")
    full = pd.date_range(p.index.min(), p.index.max(), freq="D")
    return p.reindex(full)


def _lagged(pivot: pd.DataFrame, k: int, name: str) -> pd.DataFrame:
    lag = pivot.copy()
    lag.index = lag.index + pd.Timedelta(days=k)
    s = lag.stack(future_stack=True).rename(name)
    s.index.names = ["date", "tod"]
    return s.reset_index()


def build(frame: pd.DataFrame, lag_days: list[int] | tuple[int, ...] = (1, 2, 3, 7)) -> pd.DataFrame:
    f = frame.copy()
    f["wind_fc"] = f["wind_on_fc"] + f["wind_off_fc"]
    f["res_fc"] = f["load_fc"] - f["wind_fc"] - f["solar_fc"]
    f["ren_share"] = (f["wind_fc"] + f["solar_fc"]) / f["load_fc"].clip(lower=1.0)
    years = range(f["date"].dt.year.min(), f["date"].dt.year.max() + 1)
    f["holiday"] = f["date"].isin(holidays_de(years)).astype(int)
    f["special"] = f["date"].isin(special_days(years)).astype(int)
    doy = f["date"].dt.dayofyear
    f["doy_sin"] = np.sin(2 * np.pi * doy / 365.25)
    f["doy_cos"] = np.cos(2 * np.pi * doy / 365.25)
    f["quarter_product"] = (f["price_minutes"].fillna(60) < 60).astype(int)

    keyed = f.reset_index().rename(columns={"index": "ts"})
    if "ts" not in keyed.columns:
        keyed = keyed.rename(columns={keyed.columns[0]: "ts"})

    price = _daily_pivot(f, "price")
    for k in lag_days:
        keyed = keyed.merge(_lagged(price, k, f"price_d{k}"), on=["date", "tod"], how="left")
    d1 = price.copy()
    d1.index = d1.index + pd.Timedelta(days=1)
    stats = pd.DataFrame({"d1_mean": d1.mean(axis=1), "d1_max": d1.max(axis=1), "d1_min": d1.min(axis=1), "d1_std": d1.std(axis=1),
                          "d1_evening": d1.loc[:, [c for c in d1.columns if 17 * 4 <= c * (96 / d1.shape[1]) < 21 * 4]].mean(axis=1)})
    stats.index.name = "date"
    keyed = keyed.merge(stats.reset_index(), on="date", how="left")

    res = _daily_pivot(f, "res_fc")
    keyed = keyed.merge(_lagged(res, 1, "res_fc_d1"), on=["date", "tod"], how="left")
    keyed["res_delta_d1"] = keyed["res_fc"] - keyed["res_fc_d1"]
    day = f.groupby("date")["res_fc"].agg(res_day_mean="mean", res_day_max="max", res_day_min="min")
    keyed = keyed.merge(day.reset_index(), on="date", how="left")
    keyed["res_rel_day"] = keyed["res_fc"] - keyed["res_day_mean"]
    sol = f.groupby("date")["solar_fc"].sum().rename("solar_day")
    keyed = keyed.merge(sol.reset_index(), on="date", how="left")
    return keyed.set_index("ts").sort_index()


PRICE_LAGS = ["price_d1", "price_d2", "price_d3", "price_d7", "d1_mean", "d1_max", "d1_min", "d1_std", "d1_evening"]
FUND = ["load_fc", "wind_on_fc", "wind_off_fc", "solar_fc", "res_fc", "ren_share", "res_fc_d1", "res_delta_d1", "res_day_mean",
        "res_day_max", "res_day_min", "res_rel_day", "solar_day"]
CAL = ["tod", "hour", "dow", "month", "holiday", "special", "doy_sin", "doy_cos", "quarter_product"]
ALL = PRICE_LAGS + FUND + CAL
