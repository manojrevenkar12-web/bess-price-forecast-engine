"""The study: every design forecasts every day of a period, every forecast is traded, and the results are compared on the
same days. ``dev`` covers the days before ``split.heldout_from`` and chooses the engine; ``heldout`` runs once.
"""
from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from bpfe.data import quality
from bpfe.data.grid import complete_days
from bpfe.forecast import backtest
from bpfe.forecast import features as F
from bpfe.forecast.models import Gbm, Lear, Naive
from bpfe.lab import faults
from bpfe.lab import metrics as M
from bpfe.paths import DATA, REPORTS, settings
from bpfe.trading.battery import Battery
from bpfe.trading.evaluate import trade

DESIGNS = ["naive", "lear", "gbm", "gbm_cal", "ensemble", "gbm_static"]
ABLATIONS = {"gbm_static"}
LABELS = {
    "naive": "Naive (same quarter-hour, D-1 or D-7)",
    "lear": "LEAR (LASSO, asinh prices + TSO forecasts)",
    "gbm": "LightGBM quantiles",
    "gbm_cal": "LightGBM quantiles, rolling recalibration",
    "ensemble": "LEAR + LightGBM average, conformal bands",
    "gbm_static": "LightGBM trained once on 2023 (ablation)",
}
STRATEGIES = ["median", "hedged"]


def _period(frame: pd.DataFrame, which: str) -> pd.DatetimeIndex:
    cfg = settings()["split"]
    days = complete_days(frame)
    first = pd.Timestamp(cfg["first_forecast_day"])
    cut = pd.Timestamp(cfg["heldout_from"])
    last = pd.Timestamp(cfg["last_day"]) if cfg.get("last_day") else days.max()
    if which == "dev":
        return days[(days >= first) & (days < cut)]
    return days[(days >= cut) & (days <= last)]


def _warm(days: pd.DatetimeIndex, frame: pd.DataFrame) -> pd.DatetimeIndex:
    window = settings()["models"]["conformal_window_days"]
    all_days = complete_days(frame)
    return all_days[(all_days >= days.min() - pd.Timedelta(days=window + 3)) & (all_days <= days.max())]


def predict_bases(feats: pd.DataFrame, days: pd.DatetimeIndex, alt: pd.DataFrame | None = None) -> tuple[dict, dict]:
    s = settings()["models"]
    q = s["quantiles"]
    cal = s["calibration_days"]
    specs = {
        "naive": (Naive, 10_000, None),
        "lear": (Lear, s["lear"]["recalibrate_every_days"], None),
        "gbm": (lambda: Gbm(q, s["gbm"]), s["gbm"]["recalibrate_every_days"], None),
        "gbm_static": (lambda: Gbm(q, s["gbm"], "gbm_static"), 0, s["static_gbm"]["trained_until"]),
    }
    out, alt_out = {}, {}
    for name, (make, every, static) in specs.items():
        if name == "naive":
            pred, apred = backtest.run(feats, make, days, cal, len(days) + 1, alt=alt)
        else:
            pred, apred = backtest.run(feats, make, days, cal, every or 1, static_until=static, alt=alt)
        out[name], alt_out[name] = pred, apred
    return out, alt_out


def derive(bases: dict) -> dict:
    s = settings()["models"]
    q, w = s["quantiles"], s["conformal_window_days"]
    ens = bases["lear"][["date", "tod", "hour", "price", "price_minutes"]].copy()
    ens["q0.5"] = (bases["lear"]["q0.5"] + bases["gbm"]["q0.5"]) / 2
    return {
        "naive": backtest.recalibrate(bases["naive"], q, w, from_point=True),
        "lear": backtest.recalibrate(bases["lear"], q, w, from_point=True),
        "gbm": bases["gbm"],
        "gbm_cal": backtest.recalibrate(bases["gbm"], q, w, from_point=False),
        "ensemble": backtest.recalibrate(ens, q, w, from_point=True),
        "gbm_static": bases["gbm_static"],
    }


def _battery() -> Battery:
    return Battery.from_config(settings()["battery"])


def evaluate(designs: dict, days: pd.DatetimeIndex) -> dict:
    cfg = settings()
    grid, hedge, st = cfg["market"]["grid_minutes"], cfg["hedge"], cfg["stats"]
    q = cfg["models"]["quantiles"]
    bat = _battery()
    preds = {k: v[v["date"].isin(days)] for k, v in designs.items()}
    pf = trade(preds["naive"], "perfect", bat, grid, hedge)
    out = {"days": int(len(days)), "from": str(days.min().date()), "to": str(days.max().date()), "perfect": _rev(pf, pf),
           "designs": {}, "monthly": {}}
    naive_err = M.daily_abs_error(preds["naive"])
    naive_rev = trade(preds["naive"], "median", bat, grid, hedge)
    daily = {"perfect": pf["net"]}
    for name, p in preds.items():
        pm = M.point_metrics(p)
        pm["rmae_vs_naive"] = pm["mae"] / M.point_metrics(preds["naive"])["mae"]
        pm["pinball"] = M.pinball(p, q)
        pm["coverage_80"] = M.coverage(p, 0.1, 0.9)
        pm["dm_vs_naive"] = M.diebold_mariano(M.daily_abs_error(p), naive_err) if name != "naive" else None
        strategies = {}
        for strat in STRATEGIES:
            r = trade(p, strat, bat, grid, hedge)
            daily[f"{name}:{strat}"] = r["net"]
            strategies[strat] = _rev(r, pf)
            strategies[strat]["vs_naive_median"] = M.block_bootstrap(r["net"] - naive_rev["net"], st["bootstrap"], st["block_days"], st["seed"])
        out["designs"][name] = {"label": LABELS[name], "forecast": pm, "trading": strategies}
        month = p["date"].dt.to_period("M").astype(str)
        out["monthly"][name] = {"mae": (p["price"] - p["q0.5"]).abs().groupby(month).mean().round(2).to_dict()}
    months = pd.Series(pf.index, index=pf.index).dt.to_period("M").astype(str)
    out["monthly"]["perfect_net_per_mw"] = pf["net"].groupby(months.values).sum().round(0).to_dict()
    out["_daily"] = daily
    return out


def _rev(r: pd.DataFrame, pf: pd.DataFrame) -> dict:
    days = len(r)
    return {"net_eur_per_mw": float(r["net"].sum()), "per_mw_year": float(r["net"].mean() * 365) if days else 0.0,
            "capture": float(r["net"].sum() / pf["net"].sum()) if pf["net"].sum() else None,
            "cycles_per_day": float(r["cycles"].mean()) if days else 0.0, "days": int(days)}


def candidates(result: dict) -> list[tuple[str, str, float]]:
    rows = []
    for name, d in result["designs"].items():
        if name in ABLATIONS:
            continue
        for strat, t in d["trading"].items():
            rows.append((name, strat, t["per_mw_year"]))
    return sorted(rows, key=lambda r: -r[2])


def rank_agreement(result: dict) -> dict:
    """Does the best forecast by error also earn the most? Spearman rank correlation over non-ablation designs."""
    names = [n for n in result["designs"] if n not in ABLATIONS]
    mae = [result["designs"][n]["forecast"]["mae"] for n in names]
    rev = [result["designs"][n]["trading"]["median"]["per_mw_year"] for n in names]
    from scipy.stats import spearmanr
    rho = spearmanr(mae, [-r for r in rev]).statistic
    return {"by_mae": [n for _, n in sorted(zip(mae, names, strict=True))], "by_revenue": [n for _, n in sorted(zip(rev, names, strict=True), reverse=True)],
            "spearman": float(rho)}


def _pred_cache(period: str, name: str):
    return DATA / "work" / f"pred_{period}_{name}.parquet"


def run_period(frame: pd.DataFrame, which: str) -> tuple[dict, dict, dict]:
    """Forecast every day of the period with every design, on clean inputs and, with the same fitted models, on inputs
    where a share of days carry injected faults."""
    cfg = settings()
    lag = cfg["models"]["lear"]["lag_days"]
    feats = F.build(frame, lag)
    days = _period(frame, which)
    fc = cfg["faults"]
    plan = faults.assign(days, fc["kinds"], fc["share_of_days"], fc["seed"])
    bad_frame = faults.corrupt(frame, plan, cfg["market"]["grid_minutes"])
    mixed = faults.mixed_features(feats, bad_frame, plan, lag)
    bases, alt = predict_bases(feats, _warm(days, frame), alt=mixed)
    designs, bad = derive(bases), derive(alt)
    (DATA / "work").mkdir(parents=True, exist_ok=True)
    for k, v in designs.items():
        v.to_parquet(_pred_cache(which, k))
    result = evaluate(designs, days)
    result["ranking"] = candidates(result)
    result["rank_agreement"] = rank_agreement(result)
    ctx = {"feats": feats, "mixed": mixed, "plan": plan, "bad_frame": bad_frame, "bad": bad, "days": days}
    return result, designs, ctx


def dev(frame: pd.DataFrame) -> dict:
    result, designs, ctx = run_period(frame, "dev")
    daily = result.pop("_daily")
    best = result["ranking"][0]
    chosen = {"design": best[0], "strategy": best[1], "dev_per_mw_year": best[2], "rule": "highest dev net revenue per MW, ablations excluded"}
    result["faults"] = fault_study(frame, chosen, designs, ctx)
    pol = result["faults"]["policies"]
    chosen["gate_policy"] = max(POLICIES, key=lambda p: (pol[p]["saved_vs_alert_only"], p == "alert_only"))
    chosen["gate_rule"] = "policy that lost least on dev fault days and false alarms; alert_only on a tie"
    chosen["chosen_at"] = datetime.now(UTC).isoformat(timespec="seconds")
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "dev.json").write_text(json.dumps(_clean(result), indent=1) + "\n", encoding="utf-8")
    (REPORTS / "chosen.json").write_text(json.dumps(chosen, indent=1) + "\n", encoding="utf-8")
    pd.DataFrame(daily).to_parquet(DATA / "work" / "daily_dev.parquet")
    return result


def heldout(frame: pd.DataFrame) -> dict:
    chosen = json.loads((REPORTS / "chosen.json").read_text(encoding="utf-8"))
    result, designs, ctx = run_period(frame, "heldout")
    daily = result.pop("_daily")
    eng = f"{chosen['design']}:{chosen['strategy']}"
    st = settings()["stats"]
    result["engine"] = {**chosen, "heldout": result["designs"][chosen["design"]]["trading"][chosen["strategy"]],
                        "vs_lear_median": M.block_bootstrap(daily[eng] - daily["lear:median"], st["bootstrap"], st["block_days"], st["seed"]),
                        "vs_naive_median": M.block_bootstrap(daily[eng] - daily["naive:median"], st["bootstrap"], st["block_days"], st["seed"])}
    months = pd.Series(daily[eng].index, index=daily[eng].index).dt.to_period("M").astype(str)
    result["monthly"]["engine_net_per_mw"] = daily[eng].groupby(months.values).sum().round(0).to_dict()
    result["faults"] = fault_study(frame, chosen, designs, ctx)
    result["gate_on_real_data"] = gate_scan(frame, ctx["days"])
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "heldout.json").write_text(json.dumps(_clean(result), indent=1) + "\n", encoding="utf-8")
    pd.DataFrame(daily).to_parquet(DATA / "work" / "daily_heldout.parquet")
    return result


def gate_scan(frame: pd.DataFrame, days: pd.DatetimeIndex) -> dict:
    m = settings()["market"]
    q = settings()["quality"]
    found = [f.as_dict() for d in days for f in quality.check_day(frame, d, q, m["price_floor"], m["price_cap"])]
    return {"days": int(len(days)), "flagged_days": len({f["date"] for f in found}), "findings": found[:50]}


POLICIES = ["alert_only", "targeted", "degrade", "naive_fallback", "stand_aside"]


def fault_study(frame: pd.DataFrame, chosen: dict, clean_d: dict, ctx: dict) -> dict:
    """Corrupt the inputs of a share of the period's days, then compare what each gate policy earns:
    ``alert_only`` logs the findings and trades the engine on the corrupted inputs anyway; ``degrade`` forecasts
    flagged days with a LEAR trained without the failed feed; ``targeted`` degrades only when a shape check failed
    (``quality.shape_checks``) and otherwise alerts; ``naive_fallback`` uses the naive forecast;
    ``stand_aside`` does not trade flagged days. Every policy also pays for its false alarms on clean days."""
    cfg = settings()
    m, q = cfg["market"], cfg["quality"]
    grid, hedge = m["grid_minutes"], cfg["hedge"]
    s = cfg["models"]
    days, plan, bad_frame, bad_d = ctx["days"], ctx["plan"], ctx["bad_frame"], ctx["bad"]
    design, strat = chosen["design"], chosen["strategy"]
    bat = _battery()
    findings = {d: quality.check_day(bad_frame, d, q, m["price_floor"], m["price_cap"]) for d in days}
    flagged = {d for d, fs in findings.items() if fs}
    warm = _warm(days, frame)

    degraded = {}
    for drop in sorted({quality.drops(fs) for fs in findings.values() if fs}):
        _, apred = backtest.run(ctx["feats"], lambda drop=drop: Lear(drop), warm, s["calibration_days"], s["lear"]["recalibrate_every_days"],
                                alt=ctx["mixed"])
        degraded[drop] = backtest.recalibrate(apred, s["quantiles"], s["conformal_window_days"], from_point=True)

    def pick(p: pd.DataFrame, which) -> pd.DataFrame:
        return p[p["date"].isin(which)]

    eng_bad = pick(bad_d[design], days)
    clean = trade(pick(clean_d[design], days), strat, bat, grid, hedge)["net"]
    results = {"alert_only": trade(eng_bad, strat, bat, grid, hedge)["net"]}
    parts = [eng_bad[~eng_bad["date"].isin(flagged)]] + [pick(degraded[quality.drops(findings[d])], [d]) for d in flagged]
    results["degrade"] = trade(pd.concat(parts).sort_index(), strat, bat, grid, hedge)["net"]
    shaped = {d for d in flagged if quality.shape_fault(findings[d], q)}
    parts = [eng_bad[~eng_bad["date"].isin(shaped)]] + [pick(degraded[quality.drops(findings[d])], [d]) for d in shaped]
    results["targeted"] = trade(pd.concat(parts).sort_index(), strat, bat, grid, hedge)["net"]
    naive = pick(bad_d["naive"], flagged)
    results["naive_fallback"] = trade(pd.concat([eng_bad[~eng_bad["date"].isin(flagged)], naive]).sort_index(), strat, bat, grid, hedge)["net"]
    results["stand_aside"] = trade(eng_bad, strat, bat, grid, hedge, stand_aside=flagged)["net"]

    fault_days = pd.DatetimeIndex(sorted(plan))
    clean_days = days.difference(fault_days)
    false_alarms = [d for d in clean_days if findings[d]]
    policies = {}
    for name, net in results.items():
        loss = clean - net
        policies[name] = {"lost_on_fault_days": float(loss.loc[fault_days].sum()), "lost_on_false_alarms": float(loss.loc[false_alarms].sum()),
                          "lost_total": float(loss.loc[list(fault_days) + false_alarms].sum())}
    base = policies["alert_only"]["lost_total"]
    for name in policies:
        policies[name]["saved_vs_alert_only"] = base - policies[name]["lost_total"]
    by_kind = {}
    for kind in cfg["faults"]["kinds"]:
        kd = [d for d, k in plan.items() if k == kind]
        by_kind[kind] = {"days": len(kd), "caught": sum(bool(findings[d]) for d in kd),
                         **{f"lost_{p}": float((clean - results[p]).loc[kd].sum()) for p in POLICIES}}
    return {"fault_days": len(fault_days), "clean_days": len(clean_days), "clean_net_on_fault_days": float(clean.loc[fault_days].sum()),
            "detected_share": float(np.mean([bool(findings[d]) for d in fault_days])), "false_alarm_share": len(false_alarms) / max(len(clean_days), 1),
            "false_alarm_days": len(false_alarms), "policies": policies, "by_kind": by_kind}


def _clean(x):
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [_clean(v) for v in x]
    if isinstance(x, float | np.floating):
        return None if not np.isfinite(x) else round(float(x), 4)
    if isinstance(x, np.integer):
        return int(x)
    return x
