from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"
REPORTS = Path(os.environ.get("BPFE_REPORTS", ROOT / "reports"))
DATA = Path(os.environ.get("BPFE_DATA", ROOT / "data"))


@lru_cache
def settings() -> dict:
    return yaml.safe_load((CONFIG / "engine.yml").read_text(encoding="utf-8"))


def contract() -> dict:
    return yaml.safe_load((CONFIG / "evals.yml").read_text(encoding="utf-8"))


def data_path(rel: str) -> Path:
    """Paths in config are relative to the data root (``BPFE_DATA`` or ``./data``)."""
    p = Path(rel)
    if p.parts and p.parts[0] == "data":
        p = Path(*p.parts[1:])
    return DATA / p
