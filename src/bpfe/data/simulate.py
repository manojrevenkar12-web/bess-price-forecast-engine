"""A simulated German day-ahead market with known structure, for tests and CI only.

The published results come from real SMARD exports. This market exists so the engine, the battery optimiser and the
quality gate can be tested without the data: prices follow a merit order on residual load (load minus wind and solar),
the fuel level drifts as a random walk with one regime break, solar capacity grows, and the auction switches from
hourly to quarter-hour products on 1 October 2025, as the real one did.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from bpfe.data.grid import annotate
from bpfe.data.smard import TZ
from bpfe.forecast.calendar import holidays_de


def market(start: str = "2023-01-01", end: str = "2026-11-30", grid_minutes: int = 15, seed: int = 1) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    local = pd.date_range(pd.Timestamp(start, tz=TZ), pd.Timestamp(end, tz=TZ) + pd.DateOffset(days=1), freq=f"{grid_minutes}min",
                          inclusive="left")
    idx = local.tz_convert("UTC")
    n = len(idx)
    steps_per_day = 24 * 60 // grid_minutes
    h = (local.hour + local.minute / 60).to_numpy()
    doy = local.dayofyear.to_numpy()
    years = ((idx - idx[0]).total_seconds() / (365.25 * 86400)).to_numpy()
    dates = pd.DatetimeIndex(local.date)
    hol = dates.isin(holidays_de(range(local.year.min(), local.year.max() + 1)))
    weekend = local.dayofweek.to_numpy() >= 5

    season = np.cos(2 * np.pi * (doy - 15) / 365.25)            # +1 mid January, -1 mid July
    shape = 0.82 + 0.12 * np.exp(-((h - 12) / 4.5) ** 2) + 0.1 * np.exp(-((h - 19) / 2.2) ** 2) - 0.08 * np.exp(-((h - 3.5) / 2.5) ** 2)
    load = 56_000 * shape * (1 + 0.07 * season) * np.where(weekend, 0.86, 1.0) * np.where(hol, 0.8, 1.0)
    load *= 1 + 0.015 * rng.standard_normal(n)

    # solar: clear-sky bell, daily cloudiness, capacity growth
    daylen = 12 + 4 * -season
    h_utc = (idx.hour + idx.minute / 60).to_numpy()
    bell = np.clip(np.cos(np.pi * (h_utc - 11.25) / daylen), 0, None) ** 1.6     # solar noon is fixed in UTC, not in local time
    cloud_day = rng.beta(2.2, 1.6, size=n // steps_per_day + 2)
    cloud = np.repeat(cloud_day, steps_per_day)[:n] * (1 + 0.08 * rng.standard_normal(n)).clip(0.6, 1.3)
    solar_cap = 70_000 + 13_000 * years
    solar = solar_cap * 0.68 * bell * cloud * (0.75 - 0.25 * season)
    solar = np.clip(solar, 0, None)

    # wind: AR(1) capacity factor with seasonal mean
    cf = np.empty(n)
    x = 0.0
    phi = 0.995 ** (grid_minutes / 15)
    noise = rng.standard_normal(n)
    for i in range(n):
        x = phi * x + np.sqrt(1 - phi**2) * noise[i]
        cf[i] = x
    mean_cf = 0.22 + 0.08 * season
    wind_cf = np.clip(mean_cf * np.exp(0.75 * cf - 0.28), 0.01, 0.92)
    wind_on = (58_000 + 2_500 * years) * wind_cf
    wind_off = (8_300 + 500 * years) * np.clip(wind_cf * 1.5 + 0.05 * rng.standard_normal(n), 0.0, 0.95)

    def forecast(actual: np.ndarray, rel: float) -> np.ndarray:
        err_day = np.repeat(rng.normal(0, rel, size=n // steps_per_day + 2), steps_per_day)[:n]
        return np.clip(actual * (1 + err_day + rel * 0.6 * rng.standard_normal(n)), 0, None)

    load_fc = forecast(load, 0.02)
    solar_fc = forecast(solar, 0.08)
    wind_on_fc = forecast(wind_on, 0.09)
    wind_off_fc = forecast(wind_off, 0.10)

    residual = (load - wind_on - wind_off - solar) / 1000.0     # GW
    walk = np.cumsum(rng.normal(0, 0.012, size=n // steps_per_day + 2))
    level_day = 95 * np.exp(walk - walk.mean())
    level = np.repeat(level_day, steps_per_day)[:n]
    level *= np.where(idx >= pd.Timestamp("2025-04-01", tz="UTC"), 0.82, 1.0)      # a regime break the static model never sees
    merit = 0.25 + 1.55 / (1 + np.exp(-(residual - 28) / 7.5))
    price = level * merit + 0.04 * np.clip(residual - 48, 0, None) ** 2
    price -= np.where(residual < 3, (3 - residual) * 6.0, 0.0)
    price += 6 * rng.standard_normal(n)
    spikes = rng.random(n) < 0.0008
    price += spikes * rng.gamma(2.0, 180, n)

    frame = pd.DataFrame({"price": price, "load_fc": load_fc, "wind_on_fc": wind_on_fc, "wind_off_fc": wind_off_fc, "solar_fc": solar_fc,
                          "load": load, "wind_on": wind_on, "wind_off": wind_off, "solar": solar}, index=idx)
    # hourly products before the quarter-hour switch: each quarter carries its hour's price
    switch = pd.Timestamp("2025-10-01", tz=TZ)
    hourly = local < switch
    hour_key = idx.floor("h")
    hourly_mean = frame["price"].groupby(hour_key).transform("mean")
    frame.loc[hourly, "price"] = hourly_mean[hourly]
    frame["price"] = frame["price"].clip(-500, 4000).round(2)
    frame["price_minutes"] = np.where(hourly, 60.0, float(grid_minutes))
    return annotate(frame, grid_minutes)
