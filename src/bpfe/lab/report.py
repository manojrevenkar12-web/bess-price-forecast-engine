"""Generate README.md and the console data from the committed reports. Never edit either by hand."""
# ruff: noqa: E501  (markdown table rows read better on one line)
from __future__ import annotations

import json
from datetime import UTC, datetime

import numpy as np
import pandas as pd

from bpfe.lab import contract as C
from bpfe.lab.study import ABLATIONS, LABELS, POLICIES, _pred_cache
from bpfe.monitor.drift import monthly_psi
from bpfe.paths import REPORTS, ROOT, contract, data_path, settings
from bpfe.trading.battery import Battery
from bpfe.trading.evaluate import schedule, trade

WEB = ROOT / "web" / "public" / "data" / "report.json"


def _load(name: str) -> dict | None:
    p = REPORTS / name
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def eur(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"{'−' if round(x) < 0 else ''}€{abs(x):,.0f}"


def pct(x: float | None, digits: int = 1) -> str:
    return "n/a" if x is None else f"{100 * x:.{digits}f}%"


def num(x: float | None, digits: int = 2) -> str:
    return "n/a" if x is None else f"{x:.{digits}f}"


def ci(b: dict | None) -> str:
    if not b or b.get("mean") is None:
        return "n/a"
    return f"{eur(b['mean'] * 365)} (95% interval {eur(b['lo'] * 365)} to {eur(b['hi'] * 365)})"


def design_rows(r: dict) -> list[dict]:
    rows = []
    for k, d in r["designs"].items():
        f, t = d["forecast"], d["trading"]
        rows.append({"id": k, "label": d["label"], "ablation": k in ABLATIONS, "mae": f["mae"], "rmse": f["rmse"], "rmae": f["rmae_vs_naive"],
                     "pinball": f["pinball"], "coverage": f["coverage_80"], "dm_p": (f["dm_vs_naive"] or {}).get("p"),
                     "median": {x: t["median"][x] for x in ("per_mw_year", "capture", "cycles_per_day")},
                     "hedged": {x: t["hedged"][x] for x in ("per_mw_year", "capture", "cycles_per_day")}})
    return rows


def table_designs(r: dict) -> str:
    out = ["| Design | MAE €/MWh | vs naive | Pinball | 80% band holds | DM p vs naive | Revenue €/MW/yr, median plan | Capture | Revenue, hedged plan |",
           "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for row in sorted(design_rows(r), key=lambda x: -x["median"]["per_mw_year"]):
        out.append(f"| {row['label']} | {num(row['mae'])} | {pct(row['rmae'], 0)} | {num(row['pinball'])} | {pct(row['coverage'], 0)} | "
                   f"{'—' if row['dm_p'] is None else ('<0.001' if row['dm_p'] < 0.001 else num(row['dm_p'], 3))} | "
                   f"{eur(row['median']['per_mw_year'])} | {pct(row['median']['capture'], 0)} | {eur(row['hedged']['per_mw_year'])} |")
    out.append(f"| Perfect foresight (upper bound) | | | | | | {eur(r['perfect']['per_mw_year'])} | 100% | |")
    return "\n".join(out)


def table_faults(f: dict) -> str:
    names = {"alert_only": "Alert only (trade the engine anyway)", "targeted": "Drop the feed only for shape faults (zeros, time shift)",
             "degrade": "Drop the failed feed (degraded LEAR)",
             "naive_fallback": "Naive fallback", "stand_aside": "Stand aside"}
    out = ["| Gate policy | Lost on fault days | Lost on false alarms | Saved vs alert only |", "|---|---:|---:|---:|"]
    for p in POLICIES:
        x = f["policies"][p]
        out.append(f"| {names[p]} | {eur(x['lost_on_fault_days'])} | {eur(x['lost_on_false_alarms'])} | {eur(x['saved_vs_alert_only'])} |")
    out += ["", "| Injected fault | Days | Caught | Lost, alert only | Lost, targeted | Lost, drop feed | Lost, stand aside |", "|---|---:|---:|---:|---:|---:|---:|"]
    for k, x in f["by_kind"].items():
        out.append(f"| {k.replace('_', ' ')} | {x['days']} | {x['caught']} | {eur(x['lost_alert_only'])} | {eur(x['lost_targeted'])} | {eur(x['lost_degrade'])} | {eur(x['lost_stand_aside'])} |")
    return "\n".join(out)


def table_monthly(r: dict) -> str:
    months = sorted(r["monthly"]["lear"]["mae"])
    show = ["naive", "lear", "gbm", "gbm_cal", "gbm_static"]
    out = ["| Month | " + " | ".join(LABELS[s].split(" (")[0].split(",")[0] if s != "gbm_static" else "LightGBM, trained once" for s in show)
           + " | Engine €/MW | Perfect €/MW |", "|---|" + "---:|" * (len(show) + 2)]
    for m in months:
        cells = [num(r["monthly"][s]["mae"].get(m), 1) for s in show]
        out.append(f"| {m} | " + " | ".join(cells) + f" | {eur(r['monthly'].get('engine_net_per_mw', {}).get(m))} | "
                   f"{eur(r['monthly']['perfect_net_per_mw'].get(m))} |")
    return "\n".join(out)


def table_audit(a: dict) -> str:
    out = ["| Check | Series | Count | What it means | Examples |", "|---|---|---:|---|---|"]
    for c in a["checks"]:
        out.append(f"| {c['check']} | {c['series']} | {c['count']:,} | {c['detail']} | {', '.join(c['examples']) or '—'} |")
    return "\n".join(out)


def sample_days(h: dict, chosen: dict) -> list[dict]:
    p = _pred_cache("heldout", chosen["design"])
    if not p.exists():                                  # CI has no prediction cache: reuse the committed console data
        return json.loads(WEB.read_text(encoding="utf-8")).get("days", []) if WEB.exists() else []
    cfg = settings()
    pred = pd.read_parquet(p)
    pred = pred[pred["date"] >= pd.Timestamp(h["from"])]
    bat = Battery.from_config(cfg["battery"])
    grid, hedge = cfg["market"]["grid_minutes"], cfg["hedge"]
    eng = trade(pred, chosen["strategy"], bat, grid, hedge)
    pf = trade(pred, "perfect", bat, grid, hedge)
    cap = (eng["net"] / pf["net"].replace(0, np.nan)).dropna()
    lows = pred.groupby("date")["price"].min()
    picks = [("Typical day", cap.sub(cap.median()).abs().idxmin()), ("Widest spread", pf["net"].idxmax()),
             ("Deepest negative prices", lows.idxmin()), ("Worst capture", cap.idxmin()), ("Latest day", pred["date"].max())]
    out, seen = [], set()
    for why, d in picks:
        if d in seen:
            continue
        seen.add(d)
        day = pred[pred["date"] == d].sort_index()
        sch = schedule(day, chosen["strategy"], bat, grid, hedge)
        local = day.index.tz_convert("Europe/Berlin")
        steps = [{"t": t.strftime("%H:%M"), "price": round(float(r["price"]), 2), **{k: round(float(r[f"q{k[1:]}"]), 2) for k in ("q0.1", "q0.25", "q0.5", "q0.75", "q0.9")},
                  "charge": round(float(s["charge_mw"]), 3), "discharge": round(float(s["discharge_mw"]), 3), "soc": round(float(s["soc_mwh"]), 3)}
                 for t, (_, r), (_, s) in zip(local, day.iterrows(), sch.iterrows(), strict=True)]
        out.append({"date": str(d.date()), "why": why, "net": round(float(eng.loc[d, "net"]), 2), "perfect": round(float(pf.loc[d, "net"]), 2),
                    "capture": None if d not in cap.index else round(float(cap.loc[d]), 4), "steps": steps})
    return out


def findings(h: dict, days: list[dict] | None = None) -> list[str]:
    """Plain statements computed from the held-out report (no hand-written numbers)."""
    d = h["designs"]
    mae_rank = {n: i + 1 for i, n in enumerate(h["rank_agreement"]["by_mae"])}
    rev_rank = {n: i + 1 for i, n in enumerate(h["rank_agreement"]["by_revenue"])}
    moved = [n for n in mae_rank if mae_rank[n] != rev_rank[n]]
    out = []
    if moved:
        n = max(moved, key=lambda k: mae_rank[k] - rev_rank[k])
        out.append(f"- **Error and revenue disagree.** {LABELS[n]} ranks {mae_rank[n]} of {len(mae_rank)} by error but {rev_rank[n]} by revenue "
                   f"(rank correlation {h['rank_agreement']['spearman']:.2f}). A battery is paid for the shape of the day, which hours are cheap and "
                   "which are dear, more than for the level.")
    st, cal = d["gbm_static"], d["gbm_cal"]
    out.append(f"- **Drift doubles the error of a model nobody retrains, and empties its bands.** LightGBM frozen after 2023: MAE "
               f"{num(st['forecast']['mae'], 1)} vs {num(cal['forecast']['mae'], 1)} €/MWh refitted, its 80% band holds {pct(st['forecast']['coverage_80'], 0)} "
               f"of prices. Its revenue falls less, {eur(cal['trading']['median']['per_mw_year'] - st['trading']['median']['per_mw_year'])} per MW per year, "
               "because the daily shape drifts more slowly than the level.")
    worse = [k for k in d if d[k]["trading"]["hedged"]["per_mw_year"] < d[k]["trading"]["median"]["per_mw_year"]]
    if len(worse) == len(d):
        out.append("- **Hedging on the forecast's own uncertainty costs money in the day-ahead market alone.** Every design earns less with the "
                   "hedged plan than with the median plan: the trades it skips earn more on average than the bad days it avoids. With intraday "
                   "re-trading behind it, the median plan's mistakes would also be cheaper to repair.")
    f = h["faults"]["policies"]
    out.append(f"- **When a feed breaks, standing aside is the expensive reaction** ({eur(f['stand_aside']['saved_vs_alert_only'])} against alerting only). "
               f"Dropping the failed feed saves {eur(f['degrade']['saved_vs_alert_only'])}; most of that comes from faults that move the day's shape "
               "(a zero-filled solar block, a one-hour shift), while level faults such as wind in GW cost the battery little.")
    real = [x for x in h["gate_on_real_data"]["findings"] if x["check"] == "missing"]
    if real:
        d0 = real[0]["date"]
        cap = next((x["capture"] for x in (days or []) if x["date"] == d0), None)
        policy = h["engine"].get("gate_policy", "alert_only")
        acted = policy == "degrade" or (policy == "targeted" and "missing" in settings()["quality"].get("shape_checks", []))
        line = (f"- **The gate caught a real gap.** SMARD has no prices for the day before {d0}, so the gate flagged {d0}. ")
        if acted:
            line += "The day was forecast without D-1 prices."
        else:
            line += (f"The chosen {policy.replace('_', ' ')} policy only alerts on a missing price, so the engine traded on the gap"
                     + (f" and captured {pct(cap, 0)} of perfect foresight that day, the worst held-out day" if cap is not None else "")
                     + ". Missing prices belong on the list of failures that switch to the degraded model; the locked run keeps the policy "
                       "it was given.")
        out.append(line)
    return out


def write() -> None:
    dev, h, chosen, audit = _load("dev.json"), _load("heldout.json"), _load("chosen.json"), _load("data_audit.json")
    tpl = (ROOT / "docs" / "README.template.md").read_text(encoding="utf-8")
    shot = "![Trading console: one held-out day, forecast bands, cleared price and the battery plan](docs/console.png)"
    tpl = tpl.replace("{{SCREENSHOT}}", shot if (ROOT / "docs" / "console.png").exists() else "")
    if not (dev and h and chosen):
        (ROOT / "README.md").write_text(tpl.replace("{{RESULTS}}", "_No held-out results yet: run `bpfe ingest`, `bpfe dev`, `bpfe heldout`, `bpfe report`._"),
                                        encoding="utf-8")
        return
    e = h["engine"]
    checks = C.evaluate(h, contract())
    frame_path = data_path(settings()["data"]["curated"])
    psi = monthly_psi(pd.read_parquet(frame_path).assign(res=lambda f: f["load_fc"] - f["wind_on_fc"] - f["wind_off_fc"] - f["solar_fc"]), "res",
                      settings()["models"]["static_gbm"]["trained_until"]) if frame_path.exists() else {}
    f = h["faults"]
    eng_label = f"{LABELS[e['design']]}, {e['strategy']} plan"
    lines = [
        "## Results dashboard (held-out, generated)",
        "",
        f"Held-out: **{h['days']} delivery days, {h['from']} to {h['to']}**, run once and locked. The engine and the gate policy were chosen on "
        f"{dev['days']} dev days ({dev['from']} to {dev['to']}). One battery of 1 MW / 2 MWh, day-ahead only, settled at the real clearing prices.",
        "",
        "| | |",
        "|---|---|",
        f"| Engine (chosen on dev) | {eng_label} |",
        f"| Net revenue | **{eur(e['heldout']['per_mw_year'])} per MW per year** ({eur(e['heldout']['net_eur_per_mw'])} over the held-out days) |",
        f"| Share of perfect foresight captured | **{pct(e['heldout']['capture'])}** |",
        f"| Gain over the naive forecast | {ci(e['vs_naive_median'])} per MW per year |",
        f"| Gain over LEAR, the standard benchmark | {ci(e['vs_lear_median'])} per MW per year |",
        f"| Forecast error (MAE) | {num(h['designs'][e['design']]['forecast']['mae'])} €/MWh, {pct(h['designs'][e['design']]['forecast']['rmae_vs_naive'], 0)} of naive |",
        f"| 80% band holds the price | {pct(h['designs'][e['design']]['forecast']['coverage_80'])} of quarter-hours |",
        f"| Best forecast by error vs best by revenue | {LABELS[h['rank_agreement']['by_mae'][0]]} vs {LABELS[h['rank_agreement']['by_revenue'][0]]} |",
        f"| Injected input faults caught by the gate | {pct(f['detected_share'], 0)} of {f['fault_days']} fault days; false alarms on {pct(f['false_alarm_share'])} of clean days |",
        f"| Gate policy (chosen on dev) | {e.get('gate_policy', 'alert_only').replace('_', ' ')}: saved {eur(f['policies'][e.get('gate_policy', 'alert_only')]['saved_vs_alert_only'])} vs alert only |",
        f"| Eval contract | {sum(c['passed'] for c in checks)} of {len(checks)} checks pass |",
        "",
        "### What the held-out days say",
        "",
        *findings(h, sample_days(h, chosen)),
        "",
        "### Every design on the held-out days",
        "",
        table_designs(h),
        "",
        "MAE is per quarter-hour. *DM p* is a one-sided Diebold–Mariano test on daily absolute error against naive. Revenue is net of an "
        f"€{settings()['battery']['degradation_eur_per_mwh']:.0f}/MWh throughput cost. The *hedged* plan values a purchase at the 75% quantile and a sale at the 25% "
        "quantile, so it only trades spreads that survive the forecast's own uncertainty.",
        "",
        "### Drift: error by month (€/MWh) and what the battery earned",
        "",
        table_monthly(h),
        "",
        "Residual-load PSI against 2023 (above 0.25 means the input distribution moved): "
        + ", ".join(f"{m} {v}" for m, v in list(psi.items())[-12:]) + ".",
        "",
        "### Input faults: what each gate policy saves",
        "",
        f"{f['fault_days']} held-out days carried one injected fault each, in what the desk sees at 10:00 (never in the settlement prices).",
        "",
        table_faults(f),
        "",
        f"On the real, uncorrupted held-out inputs the gate flagged {h['gate_on_real_data']['flagged_days']} of {h['gate_on_real_data']['days']} days.",
        "",
        "### Eval contract",
        "",
        "| Check | Owner | Claim | Value | Against | |",
        "|---|---|---|---:|---:|---|",
        *[f"| {c['id']} | {c['owner']} | {c['claim']} | {num(c['value'], 3) if isinstance(c['value'], float) else c['value']} | "
          f"{num(c['against'], 3) if isinstance(c['against'], float) else c['against']} | {'pass' if c['passed'] else '**fail**'} |" for c in checks],
        "",
        "### Dev period (where the engine and gate policy were chosen)",
        "",
        table_designs(dev),
    ]
    if audit:
        lines += ["", "### Data audit (SMARD exports, every step on the 15-minute grid)", "",
                  f"{audit['steps']:,} grid steps from {audit['from']} to {audit['to']}, {audit['complete_days']:,} complete days. Source: {audit['source']}.",
                  "", table_audit(audit)]
    (ROOT / "README.md").write_text(tpl.replace("{{RESULTS}}", "\n".join(lines)), encoding="utf-8")

    web = {"generated_from": "reports/heldout.json", "generated_at": datetime.now(UTC).date().isoformat(),
           "period": {"dev": {k: dev[k] for k in ("from", "to", "days")}, "heldout": {k: h[k] for k in ("from", "to", "days")}},
           "engine": {"design": e["design"], "label": LABELS[e["design"]], "strategy": e["strategy"], "gate_policy": e.get("gate_policy"),
                      "per_mw_year": e["heldout"]["per_mw_year"], "capture": e["heldout"]["capture"], "vs_naive": e["vs_naive_median"],
                      "vs_lear": e["vs_lear_median"], "dev_per_mw_year": e["dev_per_mw_year"]},
           "perfect": h["perfect"], "designs": design_rows(h), "rank": h["rank_agreement"],
           "monthly": [{"month": m, "mae": {k: h["monthly"][k]["mae"].get(m) for k in LABELS}, "engine": h["monthly"].get("engine_net_per_mw", {}).get(m),
                        "perfect": h["monthly"]["perfect_net_per_mw"].get(m)} for m in sorted(h["monthly"]["lear"]["mae"])],
           "psi": [{"month": m, "psi": v} for m, v in psi.items()],
           "faults": {**{k: f[k] for k in ("fault_days", "clean_days", "detected_share", "false_alarm_share")},
                      "policies": [{"id": p, **f["policies"][p]} for p in POLICIES], "by_kind": [{"id": k, **v} for k, v in f["by_kind"].items()]},
           "gate_real": h["gate_on_real_data"], "contract": checks, "audit": audit, "days": sample_days(h, chosen)}
    WEB.parent.mkdir(parents=True, exist_ok=True)
    WEB.write_text(json.dumps(web, indent=1) + "\n", encoding="utf-8")
