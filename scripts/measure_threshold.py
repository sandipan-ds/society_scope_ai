"""Measure best-chunk distances for eval queries on the current corpus.

Used to set MAX_DISTANCE in backend/app/retrieval/search.py after any
corpus/chunking/embedding change (see docs/12_TROUBLESHOOTING.md).
Prints answerable vs junk-query distance distributions.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.retrieval import search  # noqa: E402

EVAL_FILE = REPO_ROOT / "data" / "eval_queries" / "eval_queries.jsonl"


def main() -> None:
    cases = [json.loads(line) for line in EVAL_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
    public_hybrid = [c for c in cases if c["category"] in ("public", "hybrid")]

    answerable: list[float] = []
    junk: list[float] = []
    for case in public_hybrid:
        chunks = search.search(case["query"])
        if not chunks:
            print(f"NO CHUNKS: {case['id']} {case['query']}")
            continue
        best = chunks[0].distance
        expect_answer = case.get("expect_citations", True)
        label = "ans" if expect_answer else "junk"
        (answerable if expect_answer else junk).append(best)
        print(f"[{label}] {best:.3f}  {case['id']:7s} {case['query'][:70]}")

    print()
    if answerable:
        print(f"answerable: n={len(answerable)} max={max(answerable):.3f}")
    if junk:
        print(f"junk:       n={len(junk)} min={min(junk):.3f}")
    if answerable and junk:
        gap_lo, gap_hi = max(answerable), min(junk)
        print(f"gap: {gap_lo:.3f} .. {gap_hi:.3f}  -> suggested MAX_DISTANCE = {(gap_lo + gap_hi) / 2:.3f}")


if __name__ == "__main__":
    main()
