# 1. Score forecasts by what a battery earns with them

## Context
A price forecast for battery trading is used to decide when to charge and when to discharge. Mean absolute error weighs
every quarter-hour equally, but the schedule depends on the shape of the day: which hours are cheapest and dearest, and
by how much. A forecast can have a lower error and still put the charge and discharge in the wrong hours.

## Decision
Every design is evaluated by trading a 1 MW / 2 MWh battery on its forecast in the day-ahead auction and settling at the
real clearing prices, net of a throughput cost. The engine is the design and plan with the highest dev revenue. Error,
pinball loss, coverage and Diebold–Mariano tests are reported next to revenue, not instead of it.

## Consequences
The battery model must be credible: hourly products before October 2025 hold power for the whole hour, state of charge
returns to its start each day, cycles are capped, and simultaneous charge and discharge is forbidden (MILP when needed).
Revenue is day-ahead only; intraday and balancing revenue are out of scope and stated as a limit.
