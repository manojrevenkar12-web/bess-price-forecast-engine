"""The held-out run happens once. ``bpfe heldout`` refuses to run when the lock exists; the lock records hashes of the
held-out report, the curated data and every file that decides behaviour, and CI checks them."""
from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from bpfe.paths import CONFIG, REPORTS, ROOT

LOCK = REPORTS / "heldout.lock"


def decision_files() -> list[Path]:
    src = ROOT / "src" / "bpfe"
    return [
        CONFIG / "engine.yml",
        REPORTS / "chosen.json",
        *sorted((src / "data").glob("*.py")),
        *sorted((src / "forecast").glob("*.py")),
        *sorted((src / "trading").glob("*.py")),
        src / "lab" / "study.py",
        src / "lab" / "metrics.py",
        src / "lab" / "faults.py",
    ]


def _rel(p: Path) -> str:
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(data_file: Path) -> dict:
    lock = {
        "locked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "report": _sha(REPORTS / "heldout.json"),
        "data": _sha(data_file) if data_file.exists() else None,
        "decision_files": {_rel(p): _sha(p) for p in decision_files()},
    }
    LOCK.write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    return lock


def check(data_file: Path | None = None) -> list[str]:
    if not LOCK.exists():
        return []
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    problems = []
    if _sha(REPORTS / "heldout.json") != lock["report"]:
        problems.append("reports/heldout.json changed after the held-out run")
    if data_file is not None and data_file.exists() and lock.get("data") and _sha(data_file) != lock["data"]:
        problems.append("the curated data changed after the held-out run")
    for rel, h in lock["decision_files"].items():
        p = Path(rel) if Path(rel).is_absolute() else ROOT / rel
        if not p.exists() or _sha(p) != h:
            problems.append(f"{rel} changed after the held-out run")
    for extra in sorted({_rel(p) for p in decision_files()} - set(lock["decision_files"])):
        problems.append(f"{extra} was added after the held-out run")
    return problems
