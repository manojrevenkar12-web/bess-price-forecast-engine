import numpy as np
import pytest

from bpfe.trading.battery import Battery, plan, settle

B = Battery()


def test_buys_low_sells_high_and_respects_every_limit():
    prices = np.array([20.0] * 24 + [200.0] * 24 + [20.0] * 24 + [200.0] * 24)
    p = plan(prices, prices, B, 0.25)
    assert p.charge[:24].sum() > 0 and p.discharge[24:48].sum() > 0
    assert np.all(p.charge <= B.power_mw + 1e-9) and np.all(p.discharge <= B.power_mw + 1e-9)
    assert p.soc.min() >= B.soc_min * B.energy_mwh - 1e-6 and p.soc.max() <= B.soc_max * B.energy_mwh + 1e-6
    assert p.soc[-1] == pytest.approx(B.soc_start * B.energy_mwh)
    assert p.discharge.sum() * 0.25 <= B.max_cycles_per_day * B.energy_mwh + 1e-6
    r = settle(p, prices, B, 0.25)
    assert r["net"] > 0 and r["net"] == pytest.approx(r["gross"] - r["degradation"])


def test_flat_prices_mean_no_trading():
    p = plan(np.full(96, 50.0), np.full(96, 50.0), B, 0.25)
    assert p.charge.sum() == pytest.approx(0, abs=1e-6) and p.discharge.sum() == pytest.approx(0, abs=1e-6)


def test_never_charges_and_discharges_in_the_same_step_even_at_negative_prices():
    prices = np.array([-200.0] * 48 + [-150.0] * 48)
    p = plan(prices, prices, B, 0.25)
    assert not np.any((p.charge > 1e-6) & (p.discharge > 1e-6))


def test_hourly_products_hold_power_for_the_whole_hour():
    rng = np.random.default_rng(0)
    hourly = np.repeat(rng.normal(60, 40, 24), 4)
    p = plan(hourly, hourly, B, 0.25, product_steps=4)
    for arr in (p.charge, p.discharge):
        blocks = arr.reshape(24, 4)
        assert np.allclose(blocks, blocks[:, :1], atol=1e-6)


def test_dst_day_lengths_work():
    for n in (92, 100):
        prices = np.sin(np.linspace(0, 6, n)) * 80 + 60
        p = plan(prices, prices, B, 0.25, product_steps=4)
        assert len(p.charge) == n and p.soc[-1] == pytest.approx(B.soc_start * B.energy_mwh)


def test_hedged_values_trade_less_than_the_point_forecast():
    prices = np.array([40.0] * 48 + [90.0] * 48)
    point = plan(prices, prices, B, 0.25)
    hedged = plan(prices + 30, prices - 30, B, 0.25)           # buy valued high, sell valued low: the spread shrinks to -10
    assert point.discharge.sum() > 0 and hedged.discharge.sum() == pytest.approx(0, abs=1e-6)
