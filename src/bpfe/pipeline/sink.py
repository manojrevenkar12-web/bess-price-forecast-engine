"""SQL sink the trading desk and Grafana read: SQLite for local runs and tests, PostgreSQL in deployment.

Tables
  forecasts(run_date, delivery_date, ts, tod, model, q10, q25, q50, q75, q90)
  schedules(run_date, delivery_date, ts, charge_mw, discharge_mw, soc_mwh)
  settlements(delivery_date, model, strategy, net_eur, perfect_eur, capture, cycles)
  gate_events(run_date, delivery_date, feed, check_name, detail, action)
  drift(run_date, model, rolling_mae, reference_mae, ratio, level, psi_residual_load)
  runs(run_date, delivery_date, model, strategy, status, used_fallback, stood_aside, seconds)
  prices(delivery_date, ts, price)                 cleared day-ahead prices, written when a day is settled
"""
from __future__ import annotations

import sqlite3

DDL = [
    """create table if not exists forecasts (run_date text, delivery_date text, ts text, tod integer, model text,
       q10 real, q25 real, q50 real, q75 real, q90 real, primary key (delivery_date, ts, model))""",
    """create table if not exists schedules (run_date text, delivery_date text, ts text, charge_mw real, discharge_mw real, soc_mwh real,
       primary key (delivery_date, ts))""",
    """create table if not exists settlements (delivery_date text, model text, strategy text, net_eur real, perfect_eur real, capture real,
       cycles real, primary key (delivery_date))""",
    """create table if not exists gate_events (run_date text, delivery_date text, feed text, check_name text, detail text, action text)""",
    """create table if not exists drift (run_date text, model text, rolling_mae real, reference_mae real, ratio real, level text,
       psi_residual_load real, primary key (run_date))""",
    """create table if not exists runs (run_date text, delivery_date text, model text, strategy text, status text, used_fallback integer,
       stood_aside integer, seconds real, primary key (delivery_date))""",
    """create table if not exists prices (delivery_date text, ts text, price real, primary key (ts))""",
]


def _dialect(ddl: str, postgres: bool) -> str:
    if not postgres:
        return ddl
    return (ddl.replace(" ts text", " ts timestamptz").replace("delivery_date text", "delivery_date date")
            .replace("run_date text", "run_date date").replace(" real", " double precision"))


class Sink:
    """Idempotent writes: re-running a day replaces that day's rows."""

    def __init__(self, dsn: str) -> None:
        self.postgres = dsn.startswith(("postgres://", "postgresql://"))
        if self.postgres:
            import psycopg
            self.conn = psycopg.connect(dsn, autocommit=False)
            self.ph = "%s"
        else:
            self.conn = sqlite3.connect(dsn.removeprefix("sqlite:///"))
            self.ph = "?"
        cur = self.conn.cursor()
        for ddl in DDL:
            cur.execute(_dialect(ddl, self.postgres))
        self.conn.commit()

    def replace(self, table: str, key: dict, rows: list[dict]) -> None:
        cur = self.conn.cursor()
        where = " and ".join(f"{k} = {self.ph}" for k in key)
        cur.execute(f"delete from {table} where {where}", tuple(key.values()))
        if rows:
            cols = list(rows[0])
            sql = f"insert into {table} ({', '.join(cols)}) values ({', '.join([self.ph] * len(cols))})"
            cur.executemany(sql, [tuple(r[c] for c in cols) for r in rows])
        self.conn.commit()

    def query(self, sql: str, params: tuple = ()) -> list[tuple]:
        cur = self.conn.cursor()
        cur.execute(sql, params)
        return cur.fetchall()

    def close(self) -> None:
        self.conn.close()
