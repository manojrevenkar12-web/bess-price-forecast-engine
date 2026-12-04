import numpy as np
import pandas as pd
import pytest

from bpfe.forecast import backtest
from bpfe.forecast import features as F
from bpfe.forecast.calendar import easter, holidays_de
from bpfe.forecast.models import Lear, Naive
from bpfe.lab import metrics as M


def test_easter_and_holidays():
    assert str(easter(2024)) == "2024-03-31" and str(easter(2025)) == "2025-04-20" and str(easter(2026)) == "2026-04-05"
    h = holidays_de([2024])
    assert pd.Timestamp("2024-05-09") in h and pd.Timestamp("2024-10-03") in h      # Ascension, Unity Day


def test_features_of_day_d_do_not_see_prices_of_day_d_or_later(frame):
    d = pd.Timestamp("2024-02-20")
    a = F.build(frame)
    later = frame.copy()
    later.loc[later["date"] >= d, "price"] += 500.0
    b = F.build(later)
    cols = F.PRICE_LAGS + F.FUND + F.CAL
    pd.testing.assert_frame_equal(a.loc[a["date"] == d, cols], b.loc[b["date"] == d, cols])


def test_backtest_forecast_for_d_ignores_the_future(frame):
    feats = F.build(frame)
    days = pd.date_range("2024-02-12", "2024-02-25")
    p1, _ = backtest.run(feats, Lear, days, 364, 7)
    fut = frame.copy()
    fut.loc[fut["date"] >= pd.Timestamp("2024-02-19"), "price"] *= 3
    p2, _ = backtest.run(F.build(fut), Lear, days, 364, 7)
    first = p1["date"] == pd.Timestamp("2024-02-19")
    assert np.allclose(p1.loc[first, "q0.5"], p2.loc[first, "q0.5"])     # trained before the 19th, prices of D-1 unchanged


def test_lear_beats_naive_on_the_simulated_market(frame):
    feats = F.build(frame)
    days = pd.date_range("2024-02-01", "2024-03-15")
    naive, _ = backtest.run(feats, Naive, days, 364, 1000)
    lear, _ = backtest.run(feats, Lear, days, 364, 7)
    assert M.point_metrics(lear)["mae"] < 0.7 * M.point_metrics(naive)["mae"]


def test_recalibration_restores_coverage_after_a_level_shift():
    rng = np.random.default_rng(0)
    days = pd.date_range("2024-01-01", periods=120)
    rows = []
    for i, d in enumerate(days):
        for h in range(24):
            price = 50 + (40 if i >= 60 else 0) + rng.normal(0, 10)        # the level jumps on day 60
            rows.append({"date": d, "hour": h, "tod": h, "price": price, "q0.5": 50.0})
    pred = pd.DataFrame(rows, index=pd.date_range("2024-01-01", periods=len(rows), freq="h", tz="UTC"))
    q = [0.1, 0.25, 0.5, 0.75, 0.9]
    cal = backtest.recalibrate(pred, q, 28, from_point=True)
    late = cal[cal["date"] >= days[95]]
    assert M.coverage(late) == pytest.approx(0.8, abs=0.08)
    assert abs((late["price"] - late["q0.5"]).mean()) < 4            # the point forecast followed the level


def test_daily_offsets_match_the_backtest_recalibration():
    rng = np.random.default_rng(1)
    days = pd.date_range("2024-01-01", periods=45)
    rows = [{"date": d, "hour": h, "tod": h, "price": 60 + rng.normal(0, 15), "q0.5": 55.0 + rng.normal(0, 2)} for d in days for h in range(24)]
    pred = pd.DataFrame(rows, index=pd.date_range("2024-01-01", periods=len(rows), freq="h", tz="UTC"))
    q = [0.1, 0.25, 0.5, 0.75, 0.9]
    full = backtest.recalibrate(pred, q, 28, from_point=True)
    d = days[40]
    one = backtest.apply_offsets(pred[pred["date"] == d], pred[pred["date"] < d], q, True, 28)
    cols = [f"q{x}" for x in q]
    assert np.allclose(one[cols].to_numpy(), full.loc[full["date"] == d, cols].to_numpy())


def test_diebold_mariano_and_bootstrap_signs():
    rng = np.random.default_rng(2)
    a = pd.Series(rng.normal(10, 1, 200))
    b = a + 2 + rng.normal(0, 1, 200)
    assert M.diebold_mariano(a, b)["p"] < 0.01
    bs = M.block_bootstrap(b - a, 500, 7, 0)
    assert bs["lo"] > 0
