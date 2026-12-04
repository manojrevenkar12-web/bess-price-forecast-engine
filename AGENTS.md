# AGENTS.md

Rules for anyone, person or agent, changing this repository.

## What this is

A day-ahead electricity price forecasting engine for battery trading in Germany (DE-LU), and the study that keeps it honest.
Every model forecasts every quarter-hour of every delivery day at 10:00 the day before, a 1 MW / 2 MWh battery plans its
schedule on that forecast, and the schedule is settled at the real clearing price. Models are compared on what they earn,
not only on their error. A quality gate checks the input feeds before each day's forecast.

## Invariants

1. **Issue time is sacred.** A forecast for day D sees prices up to D-1 and TSO forecasts up to D, nothing else. Features
   are built in `forecast/features.py` only; `tests/test_forecast.py` perturbs future prices and checks nothing moves.
2. **Settlement prices are never touched.** Injected faults change what the desk sees at 10:00, never the price a schedule
   is paid at (`lab/faults.py`, checked in `tests/test_quality.py`).
3. **Held-out runs once.** `bpfe heldout` refuses to run when `reports/heldout.lock` exists. The lock hashes the held-out
   report, the curated data and every file that decides behaviour; `bpfe check` (CI) fails if any of them change.
4. **Choices are made on dev.** The engine design, its trading plan and the gate policy are chosen by fixed rules on dev
   days (`reports/chosen.json`) before held-out runs. The eval contract (`config/evals.yml`) was written after dev and
   before held-out.
5. **Settings live in config.** Battery, split dates, model and gate settings are in `config/engine.yml`.
6. **Reports are generated.** `README.md` and `web/public/data/report.json` come from `bpfe report`. Never edit them by
   hand; CI regenerates the README and fails on a difference.
7. **The model forecasts, code decides.** The battery schedule is an optimisation with hard limits (power, energy,
   cycles, state of charge); no forecast can make it break them.
8. **Writes are atomic and idempotent.** The store writes through a temporary file and a rename; re-running a day in the
   pipeline replaces that day's rows.

## Commands

```bash
pip install -e ".[dev]"
bpfe ingest --raw path/to/smard/csvs   # SMARD exports -> data/curated/grid.parquet + reports/data_audit.json
bpfe dev                               # every design on dev days; writes reports/dev.json and reports/chosen.json
bpfe heldout                           # once; writes reports/heldout.json and the lock
bpfe report                            # README + console data
bpfe check                             # contract + lock (CI)
bpfe stage --store data/store          # or s3://bucket/prefix
bpfe daily --date 2026-11-20 --until 2026-11-30 --store data/store --sink data/desk.sqlite
pytest -q && ruff check .
cd web && npm ci && npm test && npm run build
```

`bpfe simulate` writes a simulated market with the same columns. It exists for tests and dry runs only; no published
number comes from it. Point `BPFE_DATA` and `BPFE_REPORTS` at a scratch folder when you use it.

## Layout

- `src/bpfe/data` SMARD reader, the model grid, the quality audit and gate, the simulated market
- `src/bpfe/forecast` calendar, issue-time features, models (naive, LEAR, LightGBM quantiles), backtest and recalibration
- `src/bpfe/trading` the battery optimiser and settlement
- `src/bpfe/monitor` drift (PSI, rolling error)
- `src/bpfe/pipeline` the daily job, object store (local or S3), SQL sink (SQLite or PostgreSQL)
- `src/bpfe/lab` metrics and statistics, the study, fault injection, lock, contract, report
- `deploy/` Docker image, docker-compose with PostgreSQL and a provisioned Grafana dashboard
- `web/` the trading console (React, Vite, Framer Motion), feature folders under `src/features`
