"""Compare two evaluation run scorecards (`summary.json`) for regressions."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys


def _load(path: Path) -> dict:
    p = path / "summary.json" if path.is_dir() else path
    return json.loads(p.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Compare baseline vs candidate eval runs.")
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--fail-on-regression", action="store_true")
    args = parser.parse_args()

    base = _load(args.baseline)
    cand = _load(args.candidate)

    b_rate = base["passed"] / max(1, base["total"])
    c_rate = cand["passed"] / max(1, cand["total"])
    print(f"Overall pass: {base['passed']}/{base['total']} ({b_rate:.1%}) -> {cand['passed']}/{cand['total']} ({c_rate:.1%})")
    print(
        f"Latency p95 : {base['latency_ms']['p95']} ms -> {cand['latency_ms']['p95']} ms"
    )

    regressed = c_rate < b_rate
    for cat in sorted(set(base.get("categories", {})) | set(cand.get("categories", {}))):
        bs = base.get("categories", {}).get(cat, {})
        cs = cand.get("categories", {}).get(cat, {})
        bp, bt = bs.get("passed", 0), bs.get("total", 0)
        cp, ct = cs.get("passed", 0), cs.get("total", 0)
        if bt and ct and (cp / ct) < (bp / bt):
            regressed = True
        print(f"  {cat:12s}: {bp}/{bt} -> {cp}/{ct}")

    b_ragas = (base.get("ragas") or {}).get("metrics") or {}
    c_ragas = (cand.get("ragas") or {}).get("metrics") or {}
    if b_ragas or c_ragas:
        print("Ragas metrics:")
        for k in sorted(set(b_ragas) | set(c_ragas)):
            print(f"  {k:18s}: {b_ragas.get(k, '—')} -> {c_ragas.get(k, '—')}")

    return 1 if (args.fail_on_regression and regressed) else 0


if __name__ == "__main__":
    sys.exit(main())
