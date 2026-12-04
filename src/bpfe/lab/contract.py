"""Check the committed held-out report against the eval contract in config/evals.yml.

Each check reads one number from the report by a dotted path and compares it with a fixed value or another number."""
from __future__ import annotations

OPS = {"gt": lambda a, b: a > b, "lt": lambda a, b: a < b, "ge": lambda a, b: a >= b, "le": lambda a, b: a <= b}


def get(report: dict, path: str):
    cur = report
    for part in path.split("."):
        cur = cur[part]
    return cur


def evaluate(report: dict, contract: dict) -> list[dict]:
    out = []
    for chk in contract["checks"]:
        a = get(report, chk["metric"])
        b = get(report, chk["compare"]) if "compare" in chk else chk["value"]
        ok = a is not None and b is not None and bool(OPS[chk["op"]](a, b))
        out.append({"id": chk["id"], "owner": chk["owner"], "claim": chk["claim"], "value": a, "against": b, "passed": ok})
    return out
