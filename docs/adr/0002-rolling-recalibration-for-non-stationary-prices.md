# 2. Refit on a rolling year and recalibrate quantiles on the last four weeks

## Context
German day-ahead prices are not stationary: fuel and carbon prices move the level, solar build-out moves the daily
shape, and the auction switched from hourly to quarter-hour products on 1 October 2025. A model fitted once degrades.

## Decision
Models refit on the last 364 days (LEAR weekly, LightGBM every 14 days). Each quantile is then shifted by the per-hour
quantile of its own errors over the last 28 days, which keeps the forecast bands honest after a level shift. A model
trained once on 2023 and never again is kept as an ablation so the cost of drift is measured, not asserted. Input drift is
tracked with the population stability index of the residual-load forecast.

## Consequences
The daily pipeline stores raw and recalibrated forecasts so the recalibration can be computed from what was actually
forecast. A test checks the pipeline's one-day recalibration equals the backtest's.
