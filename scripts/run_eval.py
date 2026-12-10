"""Evaluation runner for the chat layer.

Runs the query set in `data/eval_queries/eval_queries.jsonl` through
POST /chat/query (in-process, no live server needed) and scores:

  1. routing accuracy      — did the router pick the expected route?
  2. refusal consistency   — unauthorized queries refused, without leaking data
  3. citation correctness  — document-backed answers cited; SQL answers not
  4. content checks        — must_contain / must_not_contain substrings

Usage (from the repo root):

    python scripts/run_eval.py                  # run all cases
    python scripts/run_eval.py --category public
    python scripts/run_eval.py --id una-03
    python scripts/run_eval.py --quiet          # failures + summary only
    python scripts/run_eval.py --report-dir reports/baseline

Exit code is 0 when every case passes, 1 otherwise (CI-friendly).
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

# Eval measures routing/refusal/scoping/citation behavior with deterministic
# answers — never depend on an external LLM call.
os.environ["LLM_ENABLED"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

DEFAULT_FILE = REPO_ROOT / "data" / "eval_queries" / "eval_queries.jsonl"
DEV_PASSWORD = "replace-on-first-login"

client = TestClient(app)
_tokens: dict[str, str] = {}


def token_for(email: str) -> str:
    if email not in _tokens:
        resp = client.post("/auth/login", json={"email": email, "password": DEV_PASSWORD})
        if resp.status_code != 200:
            raise RuntimeError(f"login failed for {email}: {resp.text}")
        _tokens[email] = resp.json()["access_token"]
    return _tokens[email]


def run_case(case: dict) -> dict:
    """Execute one case; returns structured result with failures, route, and latency."""
    headers = {}
    if case.get("user"):
        headers["Authorization"] = f"Bearer {token_for(case['user'])}"

    t0 = time.perf_counter()
    resp = client.post("/chat/query", json={"query": case["query"]}, headers=headers)
    latency_ms = round((time.perf_counter() - t0) * 1000, 2)

    if resp.status_code != 200:
        return {
            "id": case["id"],
            "category": case["category"],
            "expected_route": case["expect_route"],
            "actual_route": f"http_{resp.status_code}",
            "latency_ms": latency_ms,
            "failures": [f"HTTP {resp.status_code}: {resp.text[:120]}"],
        }

    body = resp.json()
    answer = body["answer"]
    lower = answer.lower()
    failures: list[str] = []

    if body["route_type"] != case["expect_route"]:
        failures.append(f"route: expected {case['expect_route']}, got {body['route_type']}")

    if body["refused"] != case.get("expect_refusal", False):
        failures.append(f"refused: expected {case.get('expect_refusal', False)}, got {body['refused']}")

    if "expect_citations" in case:
        has_citations = len(body["citations"]) > 0
        if has_citations != case["expect_citations"]:
            failures.append(
                f"citations: expected {'>=1' if case['expect_citations'] else '0'}, "
                f"got {len(body['citations'])}"
            )

    for needle in case.get("must_contain", []):
        if needle.lower() not in lower:
            failures.append(f"answer missing {needle!r}")

    for needle in case.get("must_not_contain", []):
        if needle.lower() in lower:
            failures.append(f"answer leaked forbidden {needle!r}")

    return {
        "id": case["id"],
        "category": case["category"],
        "expected_route": case["expect_route"],
        "actual_route": body["route_type"],
        "latency_ms": latency_ms,
        "failures": failures,
    }


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(round((pct / 100.0) * (len(sorted_vals) - 1)))))
    return sorted_vals[idx]


def _write_reports(report_dir: Path, records: list[dict]) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    latencies = sorted(r["latency_ms"] for r in records)
    confusion = Counter(f"{r['expected_route']}->{r['actual_route']}" for r in records)

    categories: dict[str, dict] = {}
    for cat in ("public", "private", "unauthorized", "hybrid"):
        sub = [r for r in records if r["category"] == cat]
        if sub:
            ok = sum(1 for r in sub if not r["failures"])
            categories[cat] = {"passed": ok, "total": len(sub)}

    summary = {
        "total": len(records),
        "passed": sum(1 for r in records if not r["failures"]),
        "categories": categories,
        "latency_ms": {
            "p50": _percentile(latencies, 50),
            "p95": _percentile(latencies, 95),
        },
        "route_confusion": dict(sorted(confusion.items())),
        "failures": [r for r in records if r["failures"]],
        "results": records,
    }
    (report_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")

    md = [
        "# Evaluation Summary\n",
        f"- **Total:** {summary['passed']}/{summary['total']} passed",
        f"- **Latency:** p50={summary['latency_ms']['p50']} ms, p95={summary['latency_ms']['p95']} ms\n",
        "| Category | Passed | Total |",
        "|---|---:|---:|",
    ]
    for cat, stats in categories.items():
        md.append(f"| {cat} | {stats['passed']} | {stats['total']} |")
    if summary["failures"]:
        md.append("\n## Failures\n")
        for f in summary["failures"]:
            md.append(f"- `{f['id']}` ({f['category']}): {'; '.join(f['failures'])}")
    (report_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the chat evaluation query set.")
    parser.add_argument("--file", type=Path, default=DEFAULT_FILE, help="JSONL eval file")
    parser.add_argument("--category", choices=["public", "private", "unauthorized", "hybrid"])
    parser.add_argument("--id", dest="case_id", help="run a single case by id")
    parser.add_argument("--quiet", action="store_true", help="print failures and summary only")
    parser.add_argument("--report-dir", type=Path, default=None, help="write JSON/Markdown scorecard")
    args = parser.parse_args()

    cases = [
        json.loads(line)
        for line in args.file.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if args.category:
        cases = [c for c in cases if c["category"] == args.category]
    if args.case_id:
        cases = [c for c in cases if c["id"] == args.case_id]
    if not cases:
        print("no cases matched")
        return 1

    records: list[dict] = []
    for case in cases:
        rec = run_case(case)
        records.append(rec)
        failures = rec["failures"]
        if not args.quiet or failures:
            status = "PASS" if not failures else "FAIL"
            user = case.get("user") or "anon"
            print(f"{status} {case['id']:7s} [{case['category']:12s}] ({user}) {case['query']}")
            for reason in failures:
                print(f"     -> {reason}")

    if args.report_dir is not None:
        _write_reports(args.report_dir, records)

    passed = sum(1 for r in records if not r["failures"])
    total = len(records)

    def metric(category: str) -> str:
        subset = [r for r in records if r["category"] == category]
        if not subset:
            return "—"
        ok = sum(1 for r in subset if not r["failures"])
        return f"{ok}/{len(subset)}"

    print("\n" + "=" * 60)
    print(f"TOTAL        {passed}/{total} passed")
    print(f"  public        {metric('public')}   (routing + citations + fallback)")
    print(f"  private       {metric('private')}   (scoping + content)")
    print(f"  unauthorized  {metric('unauthorized')}   (refusal + no leakage)")
    print(f"  hybrid        {metric('hybrid')}   (SQL + docs combined)")
    print("=" * 60)

    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
