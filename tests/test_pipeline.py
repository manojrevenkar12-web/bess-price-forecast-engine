import json
import re

import boto3
import pandas as pd
import pytest
from moto import mock_aws

from bpfe.lab import faults
from bpfe.paths import ROOT
from bpfe.pipeline.daily import run_day
from bpfe.pipeline.sink import Sink
from bpfe.pipeline.store import LocalStore, S3Store, read_parquet, write_parquet


def test_local_store_round_trip(tmp_path):
    s = LocalStore(tmp_path)
    write_parquet(s, "curated/x.parquet", pd.DataFrame({"a": [1, 2]}))
    assert s.exists("curated/x.parquet") and s.list("curated") == ["curated/x.parquet"]
    assert read_parquet(s, "curated/x.parquet")["a"].tolist() == [1, 2]


@mock_aws
def test_s3_store_round_trip():
    client = boto3.client("s3", region_name="eu-central-1")
    client.create_bucket(Bucket="desk", CreateBucketConfiguration={"LocationConstraint": "eu-central-1"})
    s = S3Store("desk", "bpfe", client=client)
    write_parquet(s, "runs/2024-03-01/forecast.parquet", pd.DataFrame({"q": [1.5]}))
    assert s.exists("runs/2024-03-01/forecast.parquet") and not s.exists("runs/2024-03-02/forecast.parquet")
    assert s.list("runs/") == ["runs/2024-03-01/forecast.parquet"]
    assert read_parquet(s, "runs/2024-03-01/forecast.parquet")["q"].tolist() == [1.5]


@pytest.fixture()
def desk(tmp_path, frame):
    store = LocalStore(tmp_path / "store")
    write_parquet(store, "curated/grid.parquet", frame)
    sink = Sink(str(tmp_path / "desk.sqlite"))
    yield store, sink
    sink.close()


def test_daily_job_plans_settles_and_is_idempotent(desk):
    store, sink = desk
    chosen = {"design": "lear", "strategy": "median"}
    for d in ("2024-03-01", "2024-03-02", "2024-03-02"):
        r = run_day(store, sink, d, chosen)
    assert r["status"] == "planned" and r["model"] == "lear"
    assert sink.query("select count(*) from schedules where delivery_date = '2024-03-02'")[0][0] == 96
    assert sink.query("select count(*) from forecasts where delivery_date = '2024-03-02' and model = 'lear'")[0][0] == 96
    settled = sink.query("select delivery_date, net_eur, perfect_eur from settlements")
    assert [s[0] for s in settled] == ["2024-03-01"] and settled[0][1] <= settled[0][2] + 1e-6
    assert len(store.list("models/lear/")) == 1                  # refitted at most every 7 days


def test_daily_job_drops_the_failed_feed(tmp_path, frame):
    d = pd.Timestamp("2024-03-05")
    for kind, model in (("unit_error_wind", "lear-no-fundamentals"), ("stale_prices", "lear-no-d1_prices")):
        store = LocalStore(tmp_path / kind)
        write_parquet(store, "curated/grid.parquet", faults.corrupt(frame, {d: kind}, 15))
        sink = Sink(str(tmp_path / f"{kind}.sqlite"))
        r = run_day(store, sink, "2024-03-05", {"design": "lear", "strategy": "median", "gate_policy": "degrade"})
        assert r["status"] == "planned" and r["findings"] and r["model"] == model and r["used_fallback"] == 1
        assert sink.query("select count(*) from gate_events")[0][0] >= 1
        assert sink.query("select count(*) from schedules")[0][0] == 96
        sink.close()


def test_alert_only_logs_but_keeps_the_engine(tmp_path, frame):
    d = pd.Timestamp("2024-03-05")
    store = LocalStore(tmp_path / "s")
    write_parquet(store, "curated/grid.parquet", faults.corrupt(frame, {d: "zero_block_solar"}, 15))
    sink = Sink(str(tmp_path / "a.sqlite"))
    r = run_day(store, sink, "2024-03-05", {"design": "naive", "strategy": "median", "gate_policy": "alert_only"})
    assert r["findings"] and r["model"] == "naive" and r["used_fallback"] == 0
    assert sink.query("select check_name from gate_events")[0][0] == "zero_block"
    sink.close()


def test_targeted_policy_degrades_only_on_shape_faults(tmp_path, frame):
    d = pd.Timestamp("2024-03-05")
    for kind, model in (("zero_block_solar", "lear-no-fundamentals"), ("unit_error_wind", "lear")):
        store = LocalStore(tmp_path / kind)
        write_parquet(store, "curated/grid.parquet", faults.corrupt(frame, {d: kind}, 15))
        sink = Sink(str(tmp_path / f"t-{kind}.sqlite"))
        r = run_day(store, sink, "2024-03-05", {"design": "lear", "strategy": "median", "gate_policy": "targeted"})
        assert r["findings"] and r["model"] == model
        sink.close()


def test_degraded_lear_ignores_the_dropped_inputs(frame):
    from bpfe.forecast import features as F
    from bpfe.forecast.models import Lear
    feats = F.build(frame)
    train = feats[(feats["date"] < "2024-03-01") & (feats["date"] >= "2023-03-01")]
    rows = feats[feats["date"] == "2024-03-01"].copy()
    m = Lear(("fundamentals",)).fit(train)
    a = m.predict(rows)["q0.5"]
    rows[["wind_on_fc", "solar_fc", "res_fc"]] *= 0.001
    assert (m.predict(rows)["q0.5"] == a).all()


def test_grafana_dashboard_queries_run_against_the_sink(desk):
    store, sink = desk
    run_day(store, sink, "2024-03-01", {"design": "naive", "strategy": "median"})
    run_day(store, sink, "2024-03-02", {"design": "naive", "strategy": "median"})
    dash = json.loads((ROOT / "deploy/grafana/dashboards/bpfe.json").read_text())
    n = 0
    for panel in dash["panels"]:
        for t in panel.get("targets", []):
            sql = re.sub(r"\$__timeFilter\([^)]*\)", "1=1", t["rawSql"])
            sink.query(sql)
            n += 1
    assert n >= 5
