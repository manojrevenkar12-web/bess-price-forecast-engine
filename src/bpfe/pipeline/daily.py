"""The daily batch job, run at 10:00 on D-1 for delivery day D.

1. Read the curated grid from the store and cut it to what is known at issue time (no prices for D).
2. Run the quality gate on the inputs for D.
3. Fit or reuse the chosen model (refit every ``recalibrate_every_days``; artifacts are kept in the store).
4. Forecast D, recalibrate the quantiles from the stored forecasts of the last weeks and the prices they met.
5. Plan the battery schedule (or stand aside), write forecasts, schedule, gate events and the run to the sink.
6. Settle D-1 now that its prices are known, and update drift.
"""
from __future__ import annotations

import json
import pickle
import time

import numpy as np
import pandas as pd

from bpfe.data import quality
from bpfe.forecast import backtest
from bpfe.forecast import features as F
from bpfe.forecast.models import Gbm, Lear, Naive
from bpfe.monitor import drift
from bpfe.paths import REPORTS, settings
from bpfe.pipeline.sink import Sink
from bpfe.pipeline.store import read_parquet, write_parquet
from bpfe.trading.battery import Battery, plan, settle
from bpfe.trading.evaluate import schedule

BASES = {"naive": ["naive"], "lear": ["lear"], "gbm": ["gbm"], "gbm_cal": ["gbm"], "ensemble": ["lear", "gbm"], "gbm_static": ["gbm"]}
FROM_POINT = {"naive": True, "lear": True, "ensemble": True, "gbm_cal": False}


def _chosen() -> dict:
    p = REPORTS / "chosen.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"design": "ensemble", "strategy": "median"}


def issue_view(frame: pd.DataFrame, d: pd.Timestamp) -> pd.DataFrame:
    view = frame[frame["date"] <= d].copy()
    view.loc[view["date"] == d, "price"] = np.nan
    for col in ("load", "wind_on", "wind_off", "solar"):
        if col in view:
            view.loc[view["date"] >= d - pd.Timedelta(days=1), col] = np.nan
    return view


def _model(store, base: str, d: pd.Timestamp, feats: pd.DataFrame):
    s = settings()["models"]
    if base == "naive":
        return Naive()
    if base.startswith("lear-no-"):                      # degraded variants are fitted fresh on the day they are needed
        train = feats[(feats["date"] < d) & (feats["date"] >= d - pd.Timedelta(days=s["calibration_days"]))]
        return Lear(tuple(base.removeprefix("lear-no-").split("-"))).fit(train)
    every = s[base]["recalibrate_every_days"]
    keys = store.list(f"models/{base}/")
    fresh = [k for k in keys if pd.Timestamp(k.rsplit("/", 1)[-1].removesuffix(".pkl")) > d - pd.Timedelta(days=every)]
    if fresh:
        return pickle.loads(store.read(fresh[-1]))
    train = feats[(feats["date"] < d) & (feats["date"] >= d - pd.Timedelta(days=s["calibration_days"]))]
    model = (Lear() if base == "lear" else Gbm(s["quantiles"], s["gbm"])).fit(train)
    store.write(f"models/{base}/{d.date().isoformat()}.pkl", pickle.dumps(model))
    return model


def _history(sink: Sink, frame: pd.DataFrame, model: str, d: pd.Timestamp, window: int) -> pd.DataFrame:
    since = (d - pd.Timedelta(days=window + 1)).date().isoformat()
    rows = sink.query("select delivery_date, ts, q10, q25, q50, q75, q90 from forecasts where model = "
                      f"{sink.ph} and delivery_date >= {sink.ph} and delivery_date < {sink.ph}", (model, since, d.date().isoformat()))
    h = pd.DataFrame(rows, columns=["delivery_date", "ts", "q0.1", "q0.25", "q0.5", "q0.75", "q0.9"])
    if h.empty:
        return pd.DataFrame(columns=["date", "hour", "price", "q0.5"])
    h["ts"] = pd.to_datetime(h["ts"], utc=True)
    h = h.set_index("ts").join(frame[["date", "hour", "price"]], how="left")
    return h


def run_day(store, sink: Sink, delivery: str, chosen: dict | None = None) -> dict:
    t0 = time.time()
    cfg = settings()
    m, q, s = cfg["market"], cfg["quality"], cfg["models"]
    quantiles = s["quantiles"]
    d = pd.Timestamp(delivery)
    chosen = chosen or _chosen()
    frame = read_parquet(store, "curated/grid.parquet")
    frame = frame[frame["date"] >= d - pd.Timedelta(days=s["calibration_days"] + 60)]
    view = issue_view(frame, d)
    run_date = (d - pd.Timedelta(days=1)).date().isoformat()
    ds = d.date().isoformat()

    findings = quality.check_day(view, d, q, m["price_floor"], m["price_cap"])
    sink.replace("gate_events", {"delivery_date": ds}, [{"run_date": run_date, "delivery_date": ds, "feed": f.feed, "check_name": f.check,
                                                          "detail": f.detail, "action": f.action} for f in findings])
    drop = quality.drops(findings)
    policy = chosen.get("gate_policy", "alert_only")
    stand = bool(findings) and policy == "stand_aside"
    design = chosen["design"]
    if findings and (policy == "degrade" or (policy == "targeted" and quality.shape_fault(findings, q))):
        design = "lear-no-" + "-".join(drop)
    elif findings and policy == "naive_fallback":
        design = "naive"
    strategy = chosen["strategy"]

    feats = F.build(view, s["lear"]["lag_days"])
    rows = feats[feats["date"] == d]
    bases = BASES.get(design, [design])
    preds = {b: _model(store, b, d, feats).predict(rows) for b in bases}
    if design == "ensemble":
        raw = pd.DataFrame({"q0.5": (preds["lear"]["q0.5"] + preds["gbm"]["q0.5"]) / 2}, index=rows.index)
    else:
        raw = preds[bases[0]]
    raw = raw.join(rows[["date", "tod", "hour", "price_minutes"]])
    if design in FROM_POINT or design.startswith("lear-no-"):
        hist = _history(sink, frame, f"{design}:raw", d, s["conformal_window_days"])
        cal = backtest.apply_offsets(raw, hist, quantiles, FROM_POINT.get(design, True), s["conformal_window_days"])
    else:
        cal = raw.copy()
    for col in [f"q{x}" for x in quantiles]:
        if col not in raw:
            raw[col] = raw["q0.5"]

    def frows(p: pd.DataFrame, model: str) -> list[dict]:
        return [{"run_date": run_date, "delivery_date": ds, "ts": ts.isoformat(), "tod": int(r["tod"]), "model": model,
                 "q10": float(r["q0.1"]), "q25": float(r["q0.25"]), "q50": float(r["q0.5"]), "q75": float(r["q0.75"]), "q90": float(r["q0.9"])}
                for ts, r in p.iterrows()]

    sink.replace("forecasts", {"delivery_date": ds, "model": f"{design}:raw"}, frows(raw, f"{design}:raw"))
    sink.replace("forecasts", {"delivery_date": ds, "model": design}, frows(cal, design))
    bat = Battery.from_config(cfg["battery"])
    if stand:
        sched = pd.DataFrame({"charge_mw": 0.0, "discharge_mw": 0.0, "soc_mwh": bat.soc_start * bat.energy_mwh}, index=cal.index)
    else:
        sched = schedule(cal, strategy, bat, m["grid_minutes"], cfg["hedge"])
    sink.replace("schedules", {"delivery_date": ds}, [{"run_date": run_date, "delivery_date": ds, "ts": ts.isoformat(), **{k: float(v) for k, v in r.items()}}
                                                      for ts, r in sched.iterrows()])
    write_parquet(store, f"runs/{ds}/forecast.parquet", cal)
    write_parquet(store, f"runs/{ds}/schedule.parquet", sched)

    settled = settle_previous(sink, frame, d, bat, m["grid_minutes"], design, strategy)
    drift_row = update_drift(sink, frame, d, design, run_date)
    status = {"run_date": run_date, "delivery_date": ds, "model": design, "strategy": strategy, "status": "stood_aside" if stand else "planned",
              "used_fallback": int(design != chosen["design"]), "stood_aside": int(stand), "seconds": round(time.time() - t0, 2)}
    sink.replace("runs", {"delivery_date": ds}, [status])
    return {**status, "findings": [f.as_dict() for f in findings], "settled_previous": settled, "drift": drift_row}


def settle_previous(sink: Sink, frame: pd.DataFrame, d: pd.Timestamp, bat: Battery, grid: int, design: str, strategy: str) -> dict | None:
    prev = (d - pd.Timedelta(days=1)).date().isoformat()
    rows = sink.query(f"select ts, charge_mw, discharge_mw, soc_mwh from schedules where delivery_date = {sink.ph} order by ts", (prev,))
    if not rows:
        return None
    sch = pd.DataFrame(rows, columns=["ts", "charge", "discharge", "soc"])
    sch["ts"] = pd.to_datetime(sch["ts"], utc=True)
    prices = frame["price"].reindex(sch["ts"]).to_numpy()
    if np.isnan(prices).any():
        return None
    dt = grid / 60
    from bpfe.trading.battery import Plan
    r = settle(Plan(sch["charge"].to_numpy(), sch["discharge"].to_numpy(), sch["soc"].to_numpy()), prices, bat, dt)
    pf = settle(plan(prices, prices, bat, dt), prices, bat, dt)
    row = {"delivery_date": prev, "model": design, "strategy": strategy, "net_eur": r["net"], "perfect_eur": pf["net"],
           "capture": r["net"] / pf["net"] if pf["net"] else None, "cycles": r["cycles"]}
    sink.replace("settlements", {"delivery_date": prev}, [row])
    sink.replace("prices", {"delivery_date": prev}, [{"delivery_date": prev, "ts": t.isoformat(), "price": float(v)}
                                                     for t, v in zip(sch["ts"], prices, strict=True)])
    return row


def update_drift(sink: Sink, frame: pd.DataFrame, d: pd.Timestamp, design: str, run_date: str) -> dict:
    s = settings()["models"]
    hist = _history(sink, frame, design, d, 28).dropna(subset=["price"])
    ref = None
    dev = REPORTS / "dev.json"
    if dev.exists():
        ref = json.loads(dev.read_text(encoding="utf-8"))["designs"].get(design, {}).get("forecast", {}).get("mae")
    st = drift.status(hist, ref) if len(hist) and ref else {"level": "unknown", "rolling_mae": None, "ratio": None}
    fe = frame.assign(res=frame["load_fc"] - frame["wind_on_fc"] - frame["wind_off_fc"] - frame["solar_fc"])
    ref_win = fe[(fe["date"] < d - pd.Timedelta(days=28)) & (fe["date"] >= d - pd.Timedelta(days=s["calibration_days"]))]["res"].to_numpy()
    cur = fe[(fe["date"] <= d) & (fe["date"] > d - pd.Timedelta(days=28))]["res"].to_numpy()
    p = drift.psi(ref_win, cur)
    row = {"run_date": run_date, "model": design, "rolling_mae": st["rolling_mae"], "reference_mae": ref, "ratio": st["ratio"], "level": st["level"],
           "psi_residual_load": None if np.isnan(p) else p}
    sink.replace("drift", {"run_date": run_date}, [row])
    return row
