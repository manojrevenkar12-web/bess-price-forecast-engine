"""Object storage for the batch pipeline: a local directory or an S3 bucket behind the same interface.

Layout (both backends):
  raw/smard/<file>.csv                 the CSV exports as downloaded
  curated/grid.parquet                 every series on the model grid
  runs/<date>/forecast.parquet         the day's quantile forecast
  runs/<date>/schedule.parquet         the day's battery schedule
"""
from __future__ import annotations

import io
from pathlib import Path

import pandas as pd


class LocalStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def write(self, key: str, data: bytes) -> None:
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".tmp")
        tmp.write_bytes(data)
        tmp.replace(p)                                       # atomic: a killed run never leaves half a file

    def read(self, key: str) -> bytes:
        return (self.root / key).read_bytes()

    def exists(self, key: str) -> bool:
        return (self.root / key).exists()

    def list(self, prefix: str) -> list[str]:
        base = self.root / prefix
        if not base.exists():
            return []
        return sorted(str(p.relative_to(self.root)) for p in base.rglob("*") if p.is_file() and not p.name.endswith(".tmp"))


class S3Store:
    def __init__(self, bucket: str, prefix: str = "", client=None) -> None:
        if client is None:
            import boto3
            client = boto3.client("s3")
        self.s3, self.bucket, self.prefix = client, bucket, prefix.strip("/")

    def _k(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def write(self, key: str, data: bytes) -> None:
        self.s3.put_object(Bucket=self.bucket, Key=self._k(key), Body=data)

    def read(self, key: str) -> bytes:
        return self.s3.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read()

    def exists(self, key: str) -> bool:
        res = self.s3.list_objects_v2(Bucket=self.bucket, Prefix=self._k(key), MaxKeys=1)
        return any(o["Key"] == self._k(key) for o in res.get("Contents", []))

    def list(self, prefix: str) -> list[str]:
        out, token = [], None
        while True:
            kw = {"Bucket": self.bucket, "Prefix": self._k(prefix)}
            if token:
                kw["ContinuationToken"] = token
            res = self.s3.list_objects_v2(**kw)
            cut = len(self.prefix) + 1 if self.prefix else 0
            out += [o["Key"][cut:] for o in res.get("Contents", [])]
            if not res.get("IsTruncated"):
                return sorted(out)
            token = res["NextContinuationToken"]


def open_store(uri: str):
    if uri.startswith("s3://"):
        bucket, _, prefix = uri[5:].partition("/")
        return S3Store(bucket, prefix)
    return LocalStore(uri)


def write_parquet(store, key: str, df: pd.DataFrame) -> None:
    buf = io.BytesIO()
    df.to_parquet(buf)
    store.write(key, buf.getvalue())


def read_parquet(store, key: str) -> pd.DataFrame:
    return pd.read_parquet(io.BytesIO(store.read(key)))
