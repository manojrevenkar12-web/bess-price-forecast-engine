"""German public holidays that move national load (computed, no dependency)."""
from __future__ import annotations

from collections.abc import Iterable
from datetime import date, timedelta

import pandas as pd


def easter(year: int) -> date:
    """Anonymous Gregorian algorithm."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month, day = divmod(h + l_ - 7 * m + 114, 31)
    return date(year, month, day + 1)


def holidays_de(years: Iterable[int]) -> pd.DatetimeIndex:
    """Nationwide holidays plus Corpus Christi and All Saints, which are holidays in the most populous states
    (Bavaria, Baden-Wuerttemberg, North Rhine-Westphalia) and visibly lower national load."""
    out = []
    for y in years:
        e = easter(y)
        out += [date(y, 1, 1), e - timedelta(days=2), e + timedelta(days=1), date(y, 5, 1), e + timedelta(days=39),
                e + timedelta(days=50), e + timedelta(days=60), date(y, 10, 3), date(y, 11, 1), date(y, 12, 25), date(y, 12, 26)]
    return pd.DatetimeIndex(sorted(out))


def special_days(years: Iterable[int]) -> pd.DatetimeIndex:
    """Days between Christmas and New Year and Christmas Eve / New Year's Eve: low industrial load."""
    out = []
    for y in years:
        out += [date(y, 12, d) for d in (24, 27, 28, 29, 30, 31)]
    return pd.DatetimeIndex(out)
