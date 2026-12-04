"""Read SMARD (Bundesnetzagentur) CSV exports.

SMARD exports one CSV per data category: semicolon separated, local German time, German or English headers and number
formats, ``-`` for missing values, energies in MWh per interval. This module turns any of the five exports the engine
uses into tidy series in MW (average power over the interval) or EUR/MWh, indexed by the interval start in UTC.

The file kind is detected from its columns, so file names do not matter.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

TZ = "Europe/Berlin"

# column name fragments (lower case, units and "Originalauflösungen"/"Original resolutions" stripped) -> series name
PRICE_COLS = {"deutschland/luxemburg": "price", "germany/luxembourg": "price"}
FORECAST_GEN_COLS = {
    "wind offshore": "wind_off_fc", "wind onshore": "wind_on_fc", "photovoltaik": "solar_fc", "photovoltaics": "solar_fc",
    "photovoltaic": "solar_fc",
}
ACTUAL_GEN_COLS = {"wind offshore": "wind_off", "wind onshore": "wind_on", "photovoltaik": "solar", "photovoltaics": "solar", "photovoltaic": "solar"}
FORECAST_LOAD_COLS = {"gesamt (netzlast)": "load_fc", "total (grid load)": "load_fc", "netzlast": "load_fc", "grid load": "load_fc",
                      "residuallast": "residual_fc", "residual load": "residual_fc"}
ACTUAL_LOAD_COLS = {"netzlast": "load", "grid load": "load", "residuallast": "residual", "residual load": "residual"}

KINDS = ("price", "forecast_generation", "actual_generation", "forecast_consumption", "actual_consumption")


@dataclass
class SmardFile:
    path: str
    kind: str
    resolution_minutes: int
    series: pd.DataFrame      # index: interval start, UTC; columns: series names


def _clean(col: str) -> str:
    c = col.lower()
    c = re.sub(r"\[.*?\]", "", c)
    for junk in ("originalauflösungen", "original resolutions", "berechnete auflösungen", "calculated resolutions"):
        c = c.replace(junk, "")
    return re.sub(r"\s+", " ", c).strip()


def _english(cols: list[str]) -> bool:
    joined = " ".join(c.lower() for c in cols)
    return "start date" in joined or "date from" in joined or "germany" in joined or "grid load" in joined


def kind_of(cols: list[str], name: str = "") -> str:
    clean = [_clean(c) for c in cols]
    joined = " | ".join(clean)
    raw = " ".join(c.lower() for c in cols)
    n = name.lower()
    if "€/mwh" in raw or "eur/mwh" in raw:
        return "price"
    forecast_hint = "prognos" in n or "forecast" in n
    if any(k in joined for k in ("netzlast", "grid load")):
        if "gesamt (netzlast)" in joined or "total (grid load)" in joined or forecast_hint:
            return "forecast_consumption"
        return "actual_consumption"
    if any(k in joined for k in ("wind onshore", "photovolta")):
        if "wind und photovoltaik" in joined or "wind and photovoltaic" in joined or "wind and solar" in joined or forecast_hint:
            return "forecast_generation"
        if any(k in joined for k in ("biomasse", "biomass", "braunkohle", "lignite", "kernenergie", "nuclear")):
            return "actual_generation"
        return "forecast_generation" if forecast_hint else "actual_generation"
    raise ValueError(f"{name}: not a SMARD price, generation or consumption export (columns: {cols[:6]})")


def _local_index(starts: pd.Series) -> pd.DatetimeIndex:
    """Local wall-clock starts -> UTC. In the October change hour each wall time appears twice: first is summer time."""
    naive = pd.DatetimeIndex(starts)
    ambiguous = ~pd.Index(naive).duplicated(keep="first")
    local = naive.tz_localize(TZ, ambiguous=np.asarray(ambiguous), nonexistent="shift_forward")
    return local.tz_convert("UTC")


def _parse_times(df: pd.DataFrame, english: bool) -> tuple[pd.Series, pd.Series]:
    cols = {c.lower().strip(): c for c in df.columns}
    if "datum von" in cols or "start date" in cols or "date from" in cols:
        a = cols.get("datum von") or cols.get("start date") or cols.get("date from")
        b = cols.get("datum bis") or cols.get("end date") or cols.get("date to")
        fmts = ["%d.%m.%Y %H:%M", "%b %d, %Y %I:%M %p", "%m/%d/%Y %I:%M %p", "%Y-%m-%d %H:%M"]
        for fmt in fmts:
            try:
                return pd.to_datetime(df[a], format=fmt), pd.to_datetime(df[b], format=fmt)
            except (ValueError, TypeError):
                continue
        return pd.to_datetime(df[a], dayfirst=not english), pd.to_datetime(df[b], dayfirst=not english)
    # older layout: Datum; Anfang; Ende (or Date; Start; End)
    d = cols.get("datum") or cols.get("date")
    s = cols.get("anfang") or cols.get("start") or cols.get("uhrzeit")
    e = cols.get("ende") or cols.get("end")
    if not (d and s):
        raise ValueError("no time columns found")
    day = pd.to_datetime(df[d], dayfirst=not english)
    start = day + pd.to_timedelta(df[s].astype(str).str.slice(0, 5) + ":00")
    if e:
        end = day + pd.to_timedelta(df[e].astype(str).str.slice(0, 5) + ":00")
        end = end.where(end > start, end + pd.Timedelta(days=1))
    else:
        end = start + (start.diff().median() if len(start) > 1 else pd.Timedelta(hours=1))
    return start, end


def _numbers(col: pd.Series, english: bool) -> pd.Series:
    s = col.astype(str).str.strip().replace({"-": "", "": "", "nan": ""})
    if english:
        s = s.str.replace(",", "", regex=False)
    else:
        s = s.str.replace(".", "", regex=False).str.replace(",", ".", regex=False)
    return pd.to_numeric(s, errors="coerce")


def read_text(text: str, name: str = "") -> SmardFile:
    df = pd.read_csv(io.StringIO(text), sep=";", dtype=str, keep_default_na=False)
    df.columns = [c.strip().lstrip("﻿") for c in df.columns]
    english = _english(list(df.columns))
    kind = kind_of(list(df.columns), name)
    start, end = _parse_times(df, english)
    minutes = int(round((end - start).dt.total_seconds().median() / 60))
    mapping = {"price": PRICE_COLS, "forecast_generation": FORECAST_GEN_COLS, "actual_generation": ACTUAL_GEN_COLS,
               "forecast_consumption": FORECAST_LOAD_COLS, "actual_consumption": ACTUAL_LOAD_COLS}[kind]
    out = {}
    for col in df.columns:
        c = _clean(col)
        for frag, target in mapping.items():
            if target in out:
                continue
            exact = c == frag
            # "netzlast" must not catch "netzlast inkl. pumpspeicher"; price must be the zone itself, not "∅ anrainer"
            if exact or (c.startswith(frag) and kind in ("price",) and "anrainer" not in c and "neighbour" not in c):
                out[target] = _numbers(df[col], english)
                break
    if not out:
        raise ValueError(f"{name}: no usable columns among {list(df.columns)[:8]}")
    frame = pd.DataFrame(out)
    if kind != "price":
        hours = ((end - start).dt.total_seconds() / 3600).to_numpy()
        frame = frame.div(hours, axis=0)                  # MWh per interval -> MW
    frame.index = _local_index(start)
    frame = frame[~frame.index.duplicated(keep="first")].sort_index()
    return SmardFile(path=name, kind=kind, resolution_minutes=minutes, series=frame)


def read_file(path: str | Path) -> SmardFile:
    p = Path(path)
    raw = p.read_bytes()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return read_text(raw.decode(enc), p.name)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"{p}: unreadable encoding")


def read_dir(path: str | Path) -> list[SmardFile]:
    files = sorted(Path(path).glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"no SMARD CSV files in {path}")
    return [read_file(f) for f in files]
