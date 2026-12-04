"""Data quality: an audit of the whole dataset and a gate that runs before every day's forecast.

The gate answers one question at the issue time of day D: which inputs can be trusted enough to trade on? It checks the
TSO forecasts for D and the prices of D-1 against their own recent history. A failed feed is dropped and the day is
forecast by a model trained without it (``drop_fundamentals`` or ``drop_d1_prices``); the study compares this with
standing aside and with a naive fallback.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

FUNDAMENTALS = ("load_fc", "wind_on_fc", "wind_off_fc", "solar_fc")


@dataclass
class Finding:
    date: str
    feed: str
    check: str
    detail: str
    action: str           # drop_fundamentals | drop_d1_prices

    def as_dict(self) -> dict:
        return asdict(self)


def _day(frame: pd.DataFrame, d: pd.Timestamp, col: str) -> pd.Series:
    s = frame.loc[frame["date"] == d, [col, "tod"]]
    return s.groupby("tod")[col].mean()


def check_day(frame: pd.DataFrame, d: pd.Timestamp, q: dict, price_floor: float, price_cap: float) -> list[Finding]:
    """``frame`` is what the desk sees at 10:00 on D-1: prices up to D-1 and forecasts up to D."""
    d = pd.Timestamp(d)
    ds = d.date().isoformat()
    out: list[Finding] = []
    hist = frame[(frame["date"] < d) & (frame["date"] >= d - pd.Timedelta(days=90))]
    if hist["date"].nunique() < q["min_history_days"]:
        return out
    daily = hist.groupby("date")[list(FUNDAMENTALS)].mean()
    for col in FUNDAMENTALS:
        today, yday = _day(frame, d, col), _day(frame, d - pd.Timedelta(days=1), col)
        if today.empty or today.isna().any():
            out.append(Finding(ds, col, "missing", f"{int(today.isna().sum()) if not today.empty else 'all'} steps missing", "drop_fundamentals"))
            continue
        both = pd.concat([today, yday], axis=1, keys=["t", "y"]).dropna()
        live = both[(both["t"].abs() > 1.0) | (both["y"].abs() > 1.0)]
        if len(live) >= 8 and np.mean(np.isclose(live["t"], live["y"], rtol=0, atol=0.5)) >= q["stale_share"]:
            out.append(Finding(ds, col, "stale", "same values as the previous day's forecast", "drop_fundamentals"))
            continue
        lo, hi = daily[col].quantile(0.05), daily[col].quantile(0.95)     # quantiles: a few bad days in the history do not move them
        mean = today.mean()
        f = q["magnitude_factor"]
        if (lo > 0 and mean < lo / f) or (hi > 0 and mean > hi * f):
            out.append(Finding(ds, col, "magnitude", f"daily mean {mean:.0f} MW outside {lo / f:.0f}..{hi * f:.0f} MW, "
                               f"{f:g}x the 90-day 5-95% range (unit or scaling error?)", "drop_fundamentals"))
            continue
        if (today < 0).any():
            out.append(Finding(ds, col, "negative", "negative MW in a generation or load forecast", "drop_fundamentals"))
            continue
    solar = _day(frame, d, "solar_fc")
    if not solar.empty and not solar.isna().any() and not any(f.feed == "solar_fc" for f in out):
        steps = len(solar)
        per_hour = steps / 24
        mid = solar[(solar.index >= 10 * per_hour) & (solar.index < 15 * per_hour)]
        hist_mid = hist[(hist["tod"] >= 10 * per_hour) & (hist["tod"] < 15 * per_hour)]
        typical = hist_mid.groupby("tod")["solar_fc"].median()
        expect_sun = typical.reindex(mid.index).fillna(0) > 0.05 * max(hist["solar_fc"].max(), 1.0)
        zero_run = _longest_run((mid <= 1.0) & expect_sun)
        if zero_run >= q["zero_block_steps"]:
            out.append(Finding(ds, "solar_fc", "zero_block", f"{zero_run} midday steps at zero", "drop_fundamentals"))
        else:
            today_rows = frame[frame["date"] == d]
            shift = _centroid(today_rows) - np.nanmedian(_centroids(hist[hist["date"] >= d - pd.Timedelta(days=30)]))
            if not np.isnan(shift) and abs(shift) > q["solar_centroid_shift_minutes"]:
                out.append(Finding(ds, "solar_fc", "time_shift", f"solar profile centred {shift:+.0f} min from its usual time (UTC)", "drop_fundamentals"))
    p1, p2 = _day(frame, d - pd.Timedelta(days=1), "price"), _day(frame, d - pd.Timedelta(days=2), "price")
    if p1.empty or p1.isna().all():
        out.append(Finding(ds, "price", "missing", "prices of D-1 missing", "drop_d1_prices"))
    else:
        both = pd.concat([p1, p2], axis=1, keys=["a", "b"]).dropna()
        if len(both) and np.mean(np.isclose(both["a"], both["b"], atol=0.005)) >= q["stale_share"]:
            out.append(Finding(ds, "price", "stale", "D-1 prices identical to D-2", "drop_d1_prices"))
        elif (p1 < price_floor).any() or (p1 > price_cap).any():
            out.append(Finding(ds, "price", "range", "D-1 price outside the auction limits", "drop_d1_prices"))
    return out


def drops(findings: list[Finding]) -> tuple[str, ...]:
    """The feature groups a degraded model must leave out, given the day's findings."""
    out = set()
    for f in findings:
        out.add("fundamentals" if f.action == "drop_fundamentals" else "d1_prices")
    return tuple(sorted(out))


def shape_fault(findings: list[Finding], q: dict) -> bool:
    """A finding that changes the shape of the day (where the cheap and dear hours fall), not only its level."""
    return any(f.check in q.get("shape_checks", []) for f in findings)


def _utc_minutes(rows: pd.DataFrame) -> np.ndarray:
    idx = rows.index
    return (idx.hour * 60 + idx.minute).to_numpy(dtype=float)


def _centroid(rows: pd.DataFrame) -> float:
    """Solar-weighted mean time of day in UTC minutes: solar noon does not move with daylight saving time in UTC."""
    w = rows["solar_fc"].clip(lower=0).to_numpy()
    return float(np.sum(w * _utc_minutes(rows)) / w.sum()) if w.sum() > 0 else np.nan


def _centroids(rows: pd.DataFrame) -> np.ndarray:
    return np.array([_centroid(g) for _, g in rows.groupby("date")])


def _longest_run(mask: pd.Series) -> int:
    best = cur = 0
    for v in mask.to_numpy():
        cur = cur + 1 if v else 0
        best = max(best, cur)
    return best


def audit(frame: pd.DataFrame, grid_minutes: int, price_floor: float, price_cap: float) -> list[dict]:
    """Dataset-level findings: gaps, DST day lengths, flat lines, out-of-range values."""
    rows = []
    steps = 24 * 60 // grid_minutes
    per_day = frame.groupby("date").size()
    odd = per_day[~per_day.isin([steps, steps - 60 // grid_minutes, steps + 60 // grid_minutes])]
    rows.append({"check": "day length", "series": "all", "count": int(len(odd)), "detail": "days with a step count other than 92/96/100",
                 "examples": [d.date().isoformat() for d in odd.index[:3]]})
    for col in ("price", *FUNDAMENTALS):
        if col not in frame:
            continue
        s = frame[col]
        miss = s.isna()
        rows.append({"check": "missing", "series": col, "count": int(miss.sum()), "detail": "grid steps without a value",
                     "examples": sorted({d.date().isoformat() for d in frame.loc[miss, "date"].iloc[:200]})[:3]})
        if col != "price":
            run_id = (s.diff().fillna(1) != 0).cumsum()
            lengths = s.groupby(run_id).transform("size")
            flat = (lengths >= 4 * (60 // grid_minutes)) & (s.abs() > 1.0)
            rows.append({"check": "flat line", "series": col, "count": int(flat.sum()), "detail": "non-zero value unchanged for 4+ hours",
                         "examples": sorted({d.date().isoformat() for d in frame.loc[flat, "date"].iloc[:200]})[:3]})
            neg = s < 0
            rows.append({"check": "negative", "series": col, "count": int(neg.sum()), "detail": "negative MW", "examples": []})
        else:
            bad = (s < price_floor) | (s > price_cap)
            rows.append({"check": "auction limits", "series": col, "count": int(bad.sum()), "detail": f"outside [{price_floor}, {price_cap}] EUR/MWh",
                         "examples": sorted({d.date().isoformat() for d in frame.loc[bad, "date"]})[:3]})
            negp = s < 0
            rows.append({"check": "negative prices", "series": col, "count": int(negp.sum()), "detail": "steps below zero (real, not an error)",
                         "examples": []})
    return rows
