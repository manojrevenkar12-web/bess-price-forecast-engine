import pandas as pd
import pytest

from bpfe.data import quality
from bpfe.lab import faults
from bpfe.paths import settings

Q = settings()["quality"]
M = settings()["market"]


def _check(frame, d):
    return quality.check_day(frame, d, Q, M["price_floor"], M["price_cap"])


@pytest.mark.parametrize("kind,check", [
    ("stale_fundamentals", "stale"), ("unit_error_wind", "magnitude"), ("zero_block_solar", "zero_block"),
    ("stale_prices", "stale"), ("shifted_fundamentals", "time_shift"),
])
def test_every_injected_fault_is_caught(frame, kind, check):
    d = pd.Timestamp("2024-03-12")
    bad = faults.corrupt(frame, {d: kind}, 15)
    found = _check(bad, d)
    assert any(f.check == check for f in found), found
    expected = ("d1_prices",) if kind == "stale_prices" else ("fundamentals",)
    assert quality.drops(found) == expected


def test_clean_days_are_rarely_flagged(frame):
    days = pd.date_range("2024-02-01", "2024-03-31")
    flagged = [d for d in days if _check(frame, d)]
    assert len(flagged) / len(days) < 0.07


def test_injected_faults_never_touch_the_settlement_price(frame):
    d = pd.Timestamp("2024-03-12")
    bad = faults.corrupt(frame, {d: "stale_prices"}, 15)
    from bpfe.forecast import features as F
    clean = F.build(frame)
    mixed = faults.mixed_features(clean, bad, {d: "stale_prices"}, [1, 2, 3, 7])
    rows = mixed["date"] == d
    assert (mixed.loc[rows, "price"] == clean.loc[rows, "price"]).all()
    assert not (mixed.loc[rows, "price_d1"] == clean.loc[rows, "price_d1"]).all()


def test_audit_reports_gaps_and_day_lengths(frame):
    f = frame.copy()
    f.loc[f.index[100:110], "wind_on_fc"] = float("nan")
    rows = {(r["check"], r["series"]): r for r in quality.audit(f, 15, -500, 4000)}
    assert rows[("missing", "wind_on_fc")]["count"] == 10
    assert rows[("day length", "all")]["count"] == 0        # 92- and 100-step clock-change days are expected
