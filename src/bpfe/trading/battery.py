"""Day-ahead battery schedule from a price forecast, settled at the real clearing prices.

The battery is a price taker in the day-ahead auction: it plans a charge/discharge schedule for day D on the forecast,
the auction clears at the real prices, and the schedule is paid at those prices. The plan is a linear programme
(state-of-charge dynamics with charge and discharge losses, power and energy limits, a daily cycle cap, a throughput
cost for degradation, and the same state of charge at the start and end of each day). If the relaxation charges and
discharges in the same step, which only pays when prices are negative, the day is re-solved as a MILP that forbids it.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp


@dataclass(frozen=True)
class Battery:
    power_mw: float = 1.0
    energy_mwh: float = 2.0
    charge_efficiency: float = 0.95
    discharge_efficiency: float = 0.95
    soc_min: float = 0.05
    soc_max: float = 0.95
    soc_start: float = 0.5
    max_cycles_per_day: float = 1.5
    degradation_eur_per_mwh: float = 8.0

    @classmethod
    def from_config(cls, cfg: dict) -> Battery:
        return cls(**{k: float(v) for k, v in cfg.items()})


@dataclass
class Plan:
    charge: np.ndarray       # MW per step
    discharge: np.ndarray    # MW per step
    soc: np.ndarray          # MWh at the end of each step

    @property
    def net(self) -> np.ndarray:
        return self.discharge - self.charge


@lru_cache(maxsize=32)
def _system(n: int, dt: float, b: Battery, product_steps: int = 1):
    """Variables [c_0..c_n-1, d_0..d_n-1, s_0..s_n-1]. With hourly products (``product_steps`` > 1) the power is held
    constant over each product, as an hourly day-ahead order requires."""
    e0 = b.soc_start * b.energy_mwh
    a_eq = np.zeros((n, 3 * n))
    rhs = np.zeros(n)
    for t in range(n):
        a_eq[t, t] = -b.charge_efficiency * dt
        a_eq[t, n + t] = dt / b.discharge_efficiency
        a_eq[t, 2 * n + t] = 1.0
        if t > 0:
            a_eq[t, 2 * n + t - 1] = -1.0
        else:
            rhs[t] = e0
    end = np.zeros((1, 3 * n))
    end[0, 3 * n - 1] = 1.0
    hold = []
    if product_steps > 1:
        for t in range(n - 1):
            if (t + 1) % product_steps:
                for off in (0, n):
                    row = np.zeros(3 * n)
                    row[off + t], row[off + t + 1] = 1.0, -1.0
                    hold.append(row)
    end = np.vstack([end, *hold]) if hold else end
    cyc = np.zeros((1, 3 * n))
    cyc[0, n:2 * n] = dt
    lo = np.concatenate([np.zeros(2 * n), np.full(n, b.soc_min * b.energy_mwh)])
    hi = np.concatenate([np.full(2 * n, b.power_mw), np.full(n, b.soc_max * b.energy_mwh)])
    return a_eq, rhs, end, cyc, lo, hi, e0


def plan(buy_value: np.ndarray, sell_value: np.ndarray, b: Battery, dt: float, product_steps: int = 1) -> Plan:
    """Maximise sum(sell*d - buy*c)*dt - degradation*sum(d)*dt."""
    n = len(buy_value)
    buy = np.nan_to_num(np.asarray(buy_value, float))
    sell = np.nan_to_num(np.asarray(sell_value, float))
    if n % product_steps:
        product_steps = 1
    a_eq, rhs, end, cyc, lo, hi, e0 = _system(n, dt, b, product_steps)
    cost = np.concatenate([buy * dt, -(sell - b.degradation_eur_per_mwh) * dt, np.zeros(n)])
    a_ub = cyc
    b_ub = np.array([b.max_cycles_per_day * b.energy_mwh])
    a_eq_all = np.vstack([a_eq, end])
    b_eq_all = np.concatenate([rhs, [e0], np.zeros(end.shape[0] - 1)])
    res = linprog(cost, A_ub=a_ub, b_ub=b_ub, A_eq=a_eq_all, b_eq=b_eq_all, bounds=list(zip(lo, hi, strict=True)), method="highs")
    if res.status != 0:
        return Plan(np.zeros(n), np.zeros(n), np.full(n, e0))
    x = res.x
    c, d = x[:n], x[n:2 * n]
    if np.any((c > 1e-6) & (d > 1e-6)):
        x = _milp(cost, a_eq_all, b_eq_all, a_ub, b_ub, lo, hi, n, b)
        c, d = x[:n], x[n:2 * n]
    return Plan(np.clip(c, 0, None), np.clip(d, 0, None), x[2 * n:3 * n])


def _milp(cost, a_eq, b_eq, a_ub, b_ub, lo, hi, n, b: Battery) -> np.ndarray:
    # extra binaries z_t: c_t <= P z_t, d_t <= P (1 - z_t)
    m = 3 * n
    c_full = np.concatenate([cost, np.zeros(n)])
    pad = lambda a: np.hstack([a, np.zeros((a.shape[0], n))])  # noqa: E731
    excl_c = np.zeros((n, m + n))
    excl_d = np.zeros((n, m + n))
    for t in range(n):
        excl_c[t, t], excl_c[t, m + t] = 1.0, -b.power_mw
        excl_d[t, n + t], excl_d[t, m + t] = 1.0, b.power_mw
    cons = [LinearConstraint(pad(a_eq), b_eq, b_eq), LinearConstraint(pad(a_ub), -np.inf, b_ub),
            LinearConstraint(excl_c, -np.inf, 0.0), LinearConstraint(excl_d, -np.inf, b.power_mw)]
    integrality = np.concatenate([np.zeros(m), np.ones(n)])
    bounds = Bounds(np.concatenate([lo, np.zeros(n)]), np.concatenate([hi, np.ones(n)]))
    res = milp(c_full, constraints=cons, integrality=integrality, bounds=bounds)
    return res.x[:m] if res.x is not None else np.concatenate([np.zeros(2 * n), np.full(n, b.soc_start * b.energy_mwh)])


def settle(p: Plan, price: np.ndarray, b: Battery, dt: float) -> dict:
    price = np.asarray(price, float)
    gross = float(np.sum(price * p.net) * dt)
    throughput = float(np.sum(p.discharge) * dt)
    return {"gross": gross, "degradation": throughput * b.degradation_eur_per_mwh, "net": gross - throughput * b.degradation_eur_per_mwh,
            "discharged_mwh": throughput, "cycles": throughput / b.energy_mwh}
