# bess-price-forecast-engine

Day-ahead price forecasts for battery trading on the German power market (DE-LU), scored by the euros a battery earns
with them, not only by their error. Built on real market data from SMARD (Bundesnetzagentur).

A forecast for battery trading is only as good as the schedule it produces. This engine forecasts every quarter-hour of
day D at 10:00 on D-1, before the auction closes, with calibrated uncertainty bands. A 1 MW / 2 MWh battery plans its
charge and discharge on that forecast, and the plan is paid at the real clearing prices. Every model is compared on
the same days, on revenue and on error, with a held-out period that ran once and is locked.

It also does the unglamorous part of a production forecasting engine: a quality gate that checks every input feed
before the forecast runs, drift monitoring for a market that keeps changing, and a daily batch job that writes forecasts,
schedules and settlements to PostgreSQL behind a Grafana dashboard, reading from local storage or S3.



_No held-out results yet: run `bpfe ingest`, `bpfe dev`, `bpfe heldout`, `bpfe report`._

## What is in the engine

- **Data.** `bpfe ingest` reads SMARD CSV exports in either language and layout (prices, forecasted generation and
  consumption, actuals), handles the October clock change, converts MWh per interval to MW, and puts everything on one
  15-minute grid. Hourly products before the 1 October 2025 switch to quarter-hour day-ahead products are kept as hourly
  and flagged, so models and the battery know which era they are in. A data audit lists gaps, flat lines and range
  violations.
- **Features at issue time.** Prices up to D-1, the TSO's load, wind and solar forecasts for D, residual load, and the
  calendar with German holidays. A test perturbs future prices and checks no feature or forecast moves.
- **Models.** Naive; LEAR (LASSO on asinh-stabilised prices, one model per hour, the standard benchmark in
  electricity-price forecasting); LightGBM quantile regression; LightGBM with rolling quantile recalibration; an average
  of LEAR and LightGBM with conformal bands; and LightGBM trained once on 2023, to measure drift.
- **Battery.** A linear programme (MILP when prices are negative) with charge and discharge losses, state-of-charge
  limits, a daily cycle cap, a throughput cost, and power held for the whole hour when the product is hourly. Two plans:
  on the median forecast, and hedged (buy valued at the 75% quantile, sell at the 25%).
- **Quality gate.** Missing, stale, out-of-scale, negative, zero-filled and time-shifted forecast feeds, and repeated or
  out-of-range price files. Four policies are compared on injected faults; the one used is chosen on dev.
- **Drift.** Population stability index of the residual-load forecast, rolling error against the model's dev error, and
  the frozen-model ablation month by month.
- **Pipeline.** `bpfe daily` runs the 10:00 job: issue-time view, gate, model refit on schedule (artifacts kept in the
  store), forecast, recalibration from stored forecasts, schedule, settlement of the previous day, drift. Storage is a
  local folder or S3; the sink is SQLite or PostgreSQL; `deploy/` has a Docker image, docker-compose and a provisioned
  Grafana dashboard whose queries are tested against the sink.
- **Console.** `web/` is a React console over the held-out results: one day at a time with forecast bands, cleared
  price and the battery's plan, then models and revenue, drift, broken inputs, and the contract and data audit.

## Limits

- **Day-ahead only.** Multi-market battery trading also stacks intraday (continuous and auctions) and balancing
  (FCR, aFRR) revenue. The battery here trades the day-ahead auction only, as a price taker; real bids move prices a
  little and intraday re-optimisation would earn more. Perfect-foresight revenue is a day-ahead upper bound, not a
  multi-market one.
- **TSO forecasts as inputs.** SMARD's forecasted generation and consumption stand in for the commercial weather-based
  forecasts a desk buys before gate closure; TSO forecasts may be published after 10:00, so they are a slightly
  optimistic proxy.
- **No fuel or carbon prices.** Gas and EUA prices drive the price level; they are not in SMARD. Rolling refits and
  recalibration absorb level changes with a lag.
- **Injected faults are simulated.** The faults are realistic kinds, injected into real data on chosen days; how often
  they happen in a real desk is not known here.
- **One battery, one market.** No degradation model beyond a throughput cost, no portfolio, no grid fees.

## Run it

```bash
pip install -e ".[dev]"
bpfe ingest --raw path/to/smard/csvs
bpfe dev && bpfe heldout && bpfe report && bpfe check
pytest -q && ruff check .
cd web && npm ci && npm test && npm run dev
```

Desk with PostgreSQL and Grafana:

```bash
export POSTGRES_PASSWORD=change-me
docker compose -f deploy/docker-compose.yml up -d postgres grafana
bpfe stage --store data/store
bpfe daily --date 2026-11-01 --until 2026-11-30 --store data/store --sink postgresql://bpfe:$POSTGRES_PASSWORD@localhost:5432/bpfe
```

See [AGENTS.md](AGENTS.md) for the invariants and [docs/adr](docs/adr) for the decisions.

## Data

Market data: Bundesnetzagentur | SMARD.de, licensed CC BY 4.0. The curated 15-minute grid built from it is in
`data/curated/grid.parquet`.
