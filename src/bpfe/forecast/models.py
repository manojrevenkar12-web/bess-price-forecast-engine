"""Forecasting models. Every model is refitted on a rolling calibration window and predicts one or more quantiles.

- ``naive``: the price of the same quarter-hour one week earlier on Mon/Sat/Sun, one day earlier otherwise (the standard
  electricity-price-forecasting naive benchmark).
- ``lear``: LASSO-estimated autoregression on asinh-stabilised prices, one model per hour of the day, lags of 1, 2, 3 and
  7 days plus TSO load/wind/solar forecasts (after Lago, De Ridder, Vrancx and De Schutter 2021).
- ``gbm``: LightGBM quantile regression over all features, one model per quantile.
- ``gbm_static``: the same model trained once on 2023 and never again (the drift ablation).

Point forecasts are the 0.5 quantile.
"""
from __future__ import annotations

import warnings

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.linear_model import LassoLarsIC

from bpfe.forecast import features as F


class Model:
    name = "model"
    quantiles: tuple[float, ...] = (0.5,)

    def fit(self, train: pd.DataFrame) -> Model:
        return self

    def predict(self, rows: pd.DataFrame) -> pd.DataFrame:
        raise NotImplementedError


class Naive(Model):
    name = "naive"

    def predict(self, rows: pd.DataFrame) -> pd.DataFrame:
        weekly = rows["dow"].isin([0, 5, 6])
        p = np.where(weekly, rows["price_d7"], rows["price_d1"])
        p = np.where(np.isnan(p), np.where(weekly, rows["price_d1"], rows["price_d7"]), p)
        p = np.where(np.isnan(p), rows["d1_mean"], p)
        return pd.DataFrame({"q0.5": p}, index=rows.index)


LEAR_PRICE = ["price_d1", "price_d2", "price_d3", "price_d7", "d1_mean", "d1_max", "d1_min"]
LEAR_EXO = ["load_fc", "wind_on_fc", "wind_off_fc", "solar_fc", "res_fc", "res_day_mean", "res_delta_d1"]
D1_PRICES = {"price_d1", "d1_mean", "d1_max", "d1_min"}


class Lear(Model):
    """``drop`` builds the degraded variants the quality gate falls back to: ``"fundamentals"`` leaves out every TSO
    forecast, ``"d1_prices"`` leaves out the D-1 prices (the model then leans on D-2, D-3 and D-7)."""
    name = "lear"

    def __init__(self, drop: tuple[str, ...] = ()) -> None:
        self.models: dict[int, LassoLarsIC] = {}
        self.drop = tuple(sorted(drop))
        self.price_cols = [c for c in LEAR_PRICE if not ("d1_prices" in self.drop and c in D1_PRICES)]
        self.exo_cols = [] if "fundamentals" in self.drop else list(LEAR_EXO)
        if self.drop:
            self.name = "lear-no-" + "-".join(self.drop)

    def _scale(self, train: pd.DataFrame) -> None:
        p = train["price"].to_numpy()
        self.m = float(np.median(p))
        mad = float(np.median(np.abs(p - self.m))) * 1.4826
        self.s = mad if mad > 1e-6 else float(np.std(p) or 1.0)
        exo = train[self.exo_cols]
        self.mu, self.sd = exo.mean(), exo.std().replace(0, 1.0)

    def _x(self, rows: pd.DataFrame) -> np.ndarray:
        pz = np.arcsinh((rows[self.price_cols].to_numpy() - self.m) / self.s)
        ez = ((rows[self.exo_cols] - self.mu) / self.sd).to_numpy() if self.exo_cols else np.zeros((len(rows), 0))
        dow = np.eye(7)[rows["dow"].to_numpy()]
        quarter = np.eye(4)[(rows["tod"].to_numpy() % 4)]
        flags = rows[["holiday", "special", "quarter_product"]].to_numpy()
        x = np.hstack([pz, ez, dow, quarter, flags])
        return np.nan_to_num(x, nan=0.0)

    def fit(self, train: pd.DataFrame) -> Lear:
        train = train.dropna(subset=["price", "price_d2", "price_d7"])
        self._scale(train)
        y = np.arcsinh((train["price"].to_numpy() - self.m) / self.s)
        x = self._x(train)
        hours = train["hour"].to_numpy()
        self.models = {}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for h in range(24):
                mask = hours == h
                if mask.sum() < 50:
                    continue
                self.models[h] = LassoLarsIC(criterion="aic", max_iter=200).fit(x[mask], y[mask])
        return self

    def predict(self, rows: pd.DataFrame) -> pd.DataFrame:
        x = self._x(rows)
        out = np.full(len(rows), np.nan)
        hours = rows["hour"].to_numpy()
        for h, m in self.models.items():
            mask = hours == h
            if mask.any():
                out[mask] = np.sinh(m.predict(x[mask])) * self.s + self.m
        return pd.DataFrame({"q0.5": out}, index=rows.index)


class Gbm(Model):
    name = "gbm"

    def __init__(self, quantiles: list[float], params: dict, name: str = "gbm") -> None:
        self.quantiles = tuple(quantiles)
        self.params = params
        self.name = name
        self.models: dict[float, lgb.LGBMRegressor] = {}

    def fit(self, train: pd.DataFrame) -> Gbm:
        train = train.dropna(subset=["price"])
        x, y = train[F.ALL], train["price"]
        self.models = {}
        for q in self.quantiles:
            m = lgb.LGBMRegressor(objective="quantile", alpha=q, n_estimators=self.params["n_estimators"], learning_rate=self.params["learning_rate"],
                                  num_leaves=self.params["num_leaves"], min_child_samples=self.params["min_child_samples"],
                                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, random_state=self.params["seed"], verbose=-1, n_jobs=-1)
            self.models[q] = m.fit(x, y)
        return self

    def predict(self, rows: pd.DataFrame) -> pd.DataFrame:
        x = rows[F.ALL]
        preds = np.column_stack([self.models[q].predict(x) for q in self.quantiles])
        preds.sort(axis=1)                                   # no crossing quantiles
        return pd.DataFrame(preds, index=rows.index, columns=[f"q{q}" for q in self.quantiles])
