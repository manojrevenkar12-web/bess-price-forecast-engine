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

![Trading console: one held-out day, forecast bands, cleared price and the battery plan](docs/console.png)

## Results dashboard (held-out, generated)

Held-out: **279 delivery days, 2026-03-01 to 2026-12-05**, run once and locked. The engine and the gate policy were chosen on 790 dev days (2024-01-01 to 2026-02-28). One battery of 1 MW / 2 MWh, day-ahead only, settled at the real clearing prices.

| | |
|---|---|
| Engine (chosen on dev) | LEAR + LightGBM average, conformal bands, median plan |
| Net revenue | **€102,210 per MW per year** (€78,128 over the held-out days) |
| Share of perfect foresight captured | **93.3%** |
| Gain over the naive forecast | €10,031 (95% interval €7,809 to €11,791) per MW per year |
| Gain over LEAR, the standard benchmark | €1,922 (95% interval €1,543 to €2,474) per MW per year |
| Forecast error (MAE) | 19.76 €/MWh, 44% of naive |
| 80% band holds the price | 73.6% of quarter-hours |
| Best forecast by error vs best by revenue | LEAR + LightGBM average, conformal bands vs LEAR + LightGBM average, conformal bands |
| Injected input faults caught by the gate | 98% of 42 fault days; false alarms on 0.8% of clean days |
| Gate policy (chosen on dev) | targeted: saved €1,052 vs alert only |
| Eval contract | 9 of 9 checks pass |

### What the held-out days say

- **Error and revenue disagree.** LightGBM quantiles ranks 4 of 5 by error but 2 by revenue (rank correlation 0.70). A battery is paid for the shape of the day, which hours are cheap and which are dear, more than for the level.
- **Drift doubles the error of a model nobody retrains, and empties its bands.** LightGBM frozen after 2023: MAE 40.7 vs 20.3 €/MWh refitted, its 80% band holds 41% of prices. Its revenue falls less, €886 per MW per year, because the daily shape drifts more slowly than the level.
- **Hedging on the forecast's own uncertainty costs money in the day-ahead market alone.** Every design earns less with the hedged plan than with the median plan: the trades it skips earn more on average than the bad days it avoids. With intraday re-trading behind it, the median plan's mistakes would also be cheaper to repair.
- **When a feed breaks, standing aside is the expensive reaction** (−€8,305 against alerting only). Dropping the failed feed saves €1,096; most of that comes from faults that move the day's shape (a zero-filled solar block, a one-hour shift), while level faults such as wind in GW cost the battery little.
- **The gate caught a real gap.** SMARD has no prices for the day before 2026-11-22, so the gate flagged 2026-11-22. The chosen targeted policy only alerts on a missing price, so the engine traded on the gap and captured 50% of perfect foresight that day, the worst held-out day. Missing prices belong on the list of failures that switch to the degraded model; the locked run keeps the policy it was given.

### Every design on the held-out days

| Design | MAE €/MWh | vs naive | Pinball | 80% band holds | DM p vs naive | Revenue €/MW/yr, median plan | Capture | Revenue, hedged plan |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| LEAR + LightGBM average, conformal bands | 19.76 | 44% | 7.30 | 74% | <0.001 | €102,210 | 93% | €99,322 |
| LightGBM quantiles | 25.88 | 58% | 9.84 | 50% | <0.001 | €101,227 | 92% | €94,484 |
| LightGBM quantiles, rolling recalibration | 20.28 | 46% | 7.28 | 77% | <0.001 | €101,047 | 92% | €94,465 |
| LEAR (LASSO, asinh prices + TSO forecasts) | 22.12 | 50% | 8.19 | 74% | <0.001 | €100,288 | 92% | €96,791 |
| LightGBM trained once on 2023 (ablation) | 40.68 | 92% | 16.57 | 41% | 0.195 | €100,161 | 91% | €91,164 |
| Naive (same quarter-hour, D-1 or D-7) | 44.43 | 100% | 17.24 | 74% | — | €92,179 | 84% | €76,580 |
| Perfect foresight (upper bound) | | | | | | €109,574 | 100% | |

MAE is per quarter-hour. *DM p* is a one-sided Diebold–Mariano test on daily absolute error against naive. Revenue is net of an €8/MWh throughput cost. The *hedged* plan values a purchase at the 75% quantile and a sale at the 25% quantile, so it only trades spreads that survive the forecast's own uncertainty.

### Drift: error by month (€/MWh) and what the battery earned

| Month | Naive | LEAR | LightGBM quantiles | LightGBM quantiles | LightGBM, trained once | Engine €/MW | Perfect €/MW |
|---|---:|---:|---:|---:|---:|---:|---:|
| 2026-03 | 44.7 | 19.8 | 17.1 | 17.2 | 14.9 | €8,784 | €9,241 |
| 2026-04 | 40.1 | 20.9 | 15.7 | 15.3 | 16.5 | €8,988 | €9,499 |
| 2026-05 | 27.4 | 14.7 | 15.9 | 13.6 | 16.3 | €8,989 | €9,484 |
| 2026-06 | 37.1 | 18.5 | 20.0 | 17.9 | 22.8 | €9,652 | €10,149 |
| 2026-07 | 24.1 | 15.3 | 18.0 | 13.8 | 24.0 | €7,668 | €8,097 |
| 2026-08 | 25.9 | 17.6 | 21.6 | 15.8 | 39.2 | €8,351 | €8,825 |
| 2026-09 | 62.6 | 27.4 | 31.5 | 24.4 | 51.3 | €11,232 | €11,930 |
| 2026-10 | 65.2 | 29.6 | 33.8 | 27.4 | 61.9 | €7,479 | €8,245 |
| 2026-11 | 62.9 | 29.2 | 47.8 | 27.2 | 97.0 | €4,798 | €5,777 |
| 2026-12 | 113.7 | 62.8 | 103.7 | 84.3 | 194.6 | €2,186 | €2,510 |

Residual-load PSI against 2023 (above 0.25 means the input distribution moved): 2026-01 0.201, 2026-02 0.136, 2026-03 0.042, 2026-04 0.138, 2026-05 0.184, 2026-06 0.199, 2026-07 0.409, 2026-08 0.591, 2026-09 0.258, 2026-10 0.111, 2026-11 0.265, 2026-12 2.485.

### Input faults: what each gate policy saves

42 held-out days carried one injected fault each, in what the desk sees at 10:00 (never in the settlement prices).

| Gate policy | Lost on fault days | Lost on false alarms | Saved vs alert only |
|---|---:|---:|---:|
| Alert only (trade the engine anyway) | €1,699 | €0 | €0 |
| Drop the feed only for shape faults (zeros, time shift) | €618 | €29 | €1,052 |
| Drop the failed feed (degraded LEAR) | €567 | €36 | €1,096 |
| Naive fallback | €1,340 | €32 | €327 |
| Stand aside | €9,769 | €235 | −€8,305 |

| Injected fault | Days | Caught | Lost, alert only | Lost, targeted | Lost, drop feed | Lost, stand aside |
|---|---:|---:|---:|---:|---:|---:|
| stale fundamentals | 9 | 9 | €223 | €223 | €67 | €1,882 |
| unit error wind | 9 | 9 | €4 | €4 | €178 | €2,286 |
| zero block solar | 8 | 8 | €1,065 | €121 | €121 | €2,065 |
| stale prices | 8 | 8 | €92 | €96 | €27 | €1,477 |
| shifted fundamentals | 8 | 7 | €315 | €174 | €174 | €2,059 |

On the real, uncorrupted held-out inputs the gate flagged 3 of 279 days.

### Eval contract

| Check | Owner | Claim | Value | Against | |
|---|---|---|---:|---:|---|
| engine-beats-naive | forecasting | the engine earns more than trading on the naive forecast (95% interval above zero) | 21.395 | 0 | pass |
| engine-capture | trading | the engine captures at least 85% of perfect-foresight day-ahead revenue (dev 93%) | 0.933 | 0.850 | pass |
| engine-error | forecasting | the engine's error is at most 60% of naive's (dev 46%) | 0.445 | 0.600 | pass |
| bands-hold | forecasting | the recalibrated 80% band holds at least 72% of quarter-hours (dev 76%) | 0.765 | 0.720 | pass |
| recalibration-helps-bands | forecasting | rolling recalibration widens LightGBM's bands to hold more prices than the raw quantiles | 0.765 | 0.498 | pass |
| drift-costs-the-frozen-model | monitoring | the model trained once on 2023 has a higher error than the same model refitted | 40.681 | 20.284 | pass |
| gate-detects | data quality | the gate catches at least 90% of injected input faults | 0.976 | 0.900 | pass |
| gate-false-alarms | data quality | the gate flags at most 3% of clean days | 0.008 | 0.030 | pass |
| gate-policy-pays | data quality | the gate policy chosen on dev loses less than alerting only | 1052.040 | 0 | pass |

### Dev period (where the engine and gate policy were chosen)

| Design | MAE €/MWh | vs naive | Pinball | 80% band holds | DM p vs naive | Revenue €/MW/yr, median plan | Capture | Revenue, hedged plan |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| LEAR + LightGBM average, conformal bands | 12.58 | 46% | 4.69 | 77% | <0.001 | €59,333 | 93% | €57,261 |
| LightGBM quantiles | 14.21 | 52% | 5.31 | 54% | <0.001 | €59,148 | 93% | €57,769 |
| LightGBM quantiles, rolling recalibration | 13.02 | 47% | 4.66 | 76% | <0.001 | €58,889 | 92% | €56,684 |
| LightGBM trained once on 2023 (ablation) | 15.90 | 58% | 6.28 | 49% | <0.001 | €58,618 | 92% | €57,367 |
| LEAR (LASSO, asinh prices + TSO forecasts) | 13.75 | 50% | 5.10 | 78% | <0.001 | €58,387 | 92% | €56,190 |
| Naive (same quarter-hour, D-1 or D-7) | 27.59 | 100% | 10.67 | 78% | — | €51,262 | 80% | €40,444 |
| Perfect foresight (upper bound) | | | | | | €63,773 | 100% | |

### Data audit (SMARD exports, every step on the 15-minute grid)

137,760 grid steps from 2023-01-01 to 2026-12-05, 1,434 complete days. Source: Bundesnetzagentur | SMARD.de, CC BY 4.0.

| Check | Series | Count | What it means | Examples |
|---|---|---:|---|---|
| day length | all | 0 | days with a step count other than 92/96/100 | — |
| missing | price | 96 | grid steps without a value | 2026-11-21 |
| auction limits | price | 0 | outside [-500, 4000] EUR/MWh | — |
| negative prices | price | 7,191 | steps below zero (real, not an error) | — |
| missing | load_fc | 0 | grid steps without a value | — |
| flat line | load_fc | 0 | non-zero value unchanged for 4+ hours | — |
| negative | load_fc | 0 | negative MW | — |
| missing | wind_on_fc | 0 | grid steps without a value | — |
| flat line | wind_on_fc | 0 | non-zero value unchanged for 4+ hours | — |
| negative | wind_on_fc | 0 | negative MW | — |
| missing | wind_off_fc | 0 | grid steps without a value | — |
| flat line | wind_off_fc | 0 | non-zero value unchanged for 4+ hours | — |
| negative | wind_off_fc | 0 | negative MW | — |
| missing | solar_fc | 0 | grid steps without a value | — |
| flat line | solar_fc | 0 | non-zero value unchanged for 4+ hours | — |
| negative | solar_fc | 0 | negative MW | — |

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
