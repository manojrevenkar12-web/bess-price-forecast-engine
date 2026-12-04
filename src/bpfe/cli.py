from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from bpfe.paths import REPORTS, contract, data_path, settings


def _frame() -> pd.DataFrame:
    p = data_path(settings()["data"]["curated"])
    if not p.exists():
        sys.exit(f"{p} missing: run `bpfe ingest` (SMARD exports) or `bpfe simulate` first")
    return pd.read_parquet(p)


def cmd_ingest(a) -> None:
    from bpfe.data import grid, quality, smard, smard_api
    cfg = settings()
    api = a.api or (None if a.raw else str(data_path(cfg["data"]["api_export"])))
    if api:
        frame = smard_api.read(api, cfg["market"]["grid_minutes"], cfg["data"]["first_day"])
        files = [smard.SmardFile(api, "chart_data_export", cfg["market"]["grid_minutes"], frame)]
        print(f"{api}: {len(frame)} steps; hourly-product check {smard_api.check_products(frame)}")
    else:
        files = smard.read_dir(a.raw)
        for f in files:
            print(f"{f.path}: {f.kind}, {f.resolution_minutes} min, {len(f.series)} rows, "
                  f"{f.series.index.min().date()} .. {f.series.index.max().date()}, columns {list(f.series.columns)}")
        frame = grid.build(files, cfg["market"]["grid_minutes"], cfg["data"]["first_day"])
    out = data_path(cfg["data"]["curated"])
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(out)
    m = cfg["market"]
    audit = {"source": "Bundesnetzagentur | SMARD.de, CC BY 4.0", "files": [{"file": str(f.path).replace(str(data_path("")), "data"), "kind": f.kind,
             "minutes": f.resolution_minutes, "rows": len(f.series)} for f in files], "steps": len(frame), "from": str(frame["date"].min().date()),
             "to": str(frame["date"].max().date()), "complete_days": int(len(grid.complete_days(frame))),
             "checks": quality.audit(frame, m["grid_minutes"], m["price_floor"], m["price_cap"])}
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / "data_audit.json").write_text(json.dumps(audit, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {out} ({len(frame)} steps, {audit['complete_days']} complete days)")


def cmd_simulate(a) -> None:
    from bpfe.data.simulate import market
    frame = market(a.start, a.end, settings()["market"]["grid_minutes"], a.seed)
    out = data_path(settings()["data"]["curated"])
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(out)
    print(f"wrote simulated market to {out} ({len(frame)} steps)")


def cmd_dev(a) -> None:
    from bpfe.lab import study
    r = study.dev(_frame())
    for name, strat, v in r["ranking"]:
        print(f"{name:12s} {strat:7s} {v:10.0f} EUR/MW/yr")
    print(json.loads((REPORTS / "chosen.json").read_text()))


def cmd_heldout(a) -> None:
    from bpfe.lab import lock, study
    if lock.LOCK.exists():
        sys.exit("held-out already ran (reports/heldout.lock). It runs once; see AGENTS.md.")
    study.heldout(_frame())
    lock.write(data_path(settings()["data"]["curated"]))
    print("held-out done and locked")


def cmd_report(a) -> None:
    from bpfe.lab import report
    report.write()


def cmd_check(a) -> None:
    from bpfe.lab import contract as C
    from bpfe.lab import lock
    problems = lock.check(data_path(settings()["data"]["curated"]))
    heldout = REPORTS / "heldout.json"
    if heldout.exists():
        for r in C.evaluate(json.loads(heldout.read_text()), contract()):
            print(f"{'PASS' if r['passed'] else 'FAIL'} {r['id']}: {r['claim']} ({r['value']} vs {r['against']})")
            if not r["passed"]:
                problems.append(f"contract {r['id']} failed")
    for p in problems:
        print("PROBLEM", p)
    sys.exit(1 if problems else 0)


def cmd_daily(a) -> None:
    from bpfe.pipeline.daily import run_day
    from bpfe.pipeline.sink import Sink
    from bpfe.pipeline.store import open_store
    store, sink = open_store(a.store), Sink(a.sink)
    days = pd.date_range(a.date, a.until or a.date)
    for d in days:
        r = run_day(store, sink, d.date().isoformat())
        print(json.dumps({k: r[k] for k in ("delivery_date", "model", "status", "seconds")} | {"findings": len(r["findings"])}))
    sink.close()


def cmd_stage(a) -> None:
    """Copy the curated grid into a store (local folder or s3://bucket/prefix) for the daily job."""
    from bpfe.pipeline.store import open_store, write_parquet
    write_parquet(open_store(a.store), "curated/grid.parquet", _frame())
    print(f"staged curated/grid.parquet in {a.store}")


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="bpfe", description="battery price forecast engine")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("ingest", help="SMARD chart-data export (default) or Downloadcenter CSVs -> curated grid + data audit")
    s.add_argument("--api", help="gzip CSV from scripts/fetch_smard.py")
    s.add_argument("--raw", help="folder of SMARD Downloadcenter CSV exports")
    s.set_defaults(fn=cmd_ingest)
    s = sub.add_parser("simulate", help="simulated market for tests and CI")
    s.add_argument("--start", default="2023-01-01")
    s.add_argument("--end", default="2026-11-30")
    s.add_argument("--seed", type=int, default=1)
    s.set_defaults(fn=cmd_simulate)
    sub.add_parser("dev", help="run every design on dev days and choose the engine").set_defaults(fn=cmd_dev)
    sub.add_parser("heldout", help="run once on held-out days and lock").set_defaults(fn=cmd_heldout)
    sub.add_parser("report", help="regenerate README and console data").set_defaults(fn=cmd_report)
    sub.add_parser("check", help="eval contract + lock (CI)").set_defaults(fn=cmd_check)
    s = sub.add_parser("stage", help="put the curated grid into a store")
    s.add_argument("--store", default="data/store")
    s.set_defaults(fn=cmd_stage)
    s = sub.add_parser("daily", help="the 10:00 batch job for delivery day DATE (or DATE..UNTIL)")
    s.add_argument("--date", required=True)
    s.add_argument("--until")
    s.add_argument("--store", default="data/store")
    s.add_argument("--sink", default="data/desk.sqlite")
    s.set_defaults(fn=cmd_daily)
    a = p.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
