"""Fetch the SMARD quarter-hour series this engine uses into one gzip CSV (ts_utc_ms + one column per series).

    python scripts/fetch_smard.py --since 2022-12-25 --out data/raw/smard_api/smard_quarterhour.csv.gz

Source: Bundesnetzagentur | SMARD.de, CC BY 4.0. The committed file was produced by the same requests, run in a
browser on smard.de (this project's build sandbox cannot reach smard.de).
"""
from __future__ import annotations

import argparse
import gzip
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

BASE = "https://www.smard.de/app/chart_data"
SERIES = [("price", "4169", "DE-LU"), ("wind_off_fc", "3791", "DE"), ("wind_on_fc", "123", "DE"), ("solar_fc", "125", "DE"),
          ("load_fc", "411", "DE"), ("wind_off", "1225", "DE"), ("wind_on", "4067", "DE"), ("solar", "4068", "DE"), ("load", "410", "DE")]


def get(url: str) -> dict:
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                return json.loads(r.read())
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)
    raise RuntimeError(url)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="2022-12-25")
    ap.add_argument("--out", default="data/raw/smard_api/smard_quarterhour.csv.gz")
    a = ap.parse_args()
    start = int(datetime.fromisoformat(a.since).replace(tzinfo=UTC).timestamp() * 1000)
    tasks = []
    for name, f, region in SERIES:
        idx = get(f"{BASE}/{f}/{region}/index_quarterhour.json")["timestamps"]
        tasks += [(name, f, region, ts) for ts in idx if ts >= start]
    rows: dict[int, dict] = {}

    def one(task):
        name, f, region, ts = task
        return name, get(f"{BASE}/{f}/{region}/{f}_{region}_quarterhour_{ts}.json")["series"]

    with ThreadPoolExecutor(6) as pool:
        for name, series in pool.map(one, tasks):
            for t, v in series:
                if v is not None:
                    rows.setdefault(t, {})[name] = v
    names = [s[0] for s in SERIES]
    with gzip.open(a.out, "wt") as fh:
        fh.write("ts_utc_ms," + ",".join(names) + "\n")
        for t in sorted(rows):
            fh.write(f"{t}," + ",".join(str(rows[t].get(n, "")) for n in names) + "\n")
    print(f"wrote {len(rows)} quarter-hours to {a.out}")


if __name__ == "__main__":
    main()
