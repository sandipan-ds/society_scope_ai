"""Public-only RAG evaluation metrics (deterministic citation metrics + Ragas rubric).

Security invariant (docs/14_PRODUCTION_HARDENING_ROADMAP.md Section 3.2):
  Never pass resident financial records, personal emails, flat balances, or
  committee meeting reasons to any external LLM judge. Only anonymized public
  questions, retrieved public document excerpts, and public answers are judged.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.chat import llm

_PRIVATE_LEAK_RE = re.compile(
    r"(?:Resident of flat\s+\d+|Outstanding maintenance:|Unpaid fines:|@demo|\bflat\s+\d{3,4}\b)",
    re.IGNORECASE,
)

_RAGAS_SYSTEM_PROMPT = """You are an impartial RAG evaluator scoring a PUBLIC housing-society Q&A response.
Score the response strictly on these four [0.0, 1.0] metrics and return ONLY valid JSON:
{
  "faithfulness": <float 0..1>,
  "context_precision": <float 0..1>,
  "context_recall": <float 0..1>,
  "answer_relevancy": <float 0..1>
}
Definitions:
- faithfulness: fraction of factual claims in the answer supported by the retrieved context.
- context_precision: whether the retrieved snippets actually contain relevant evidence for the question.
- context_recall: whether the retrieved snippets cover the required facts/expected terms.
- answer_relevancy: whether the answer directly answers the question without fluff or off-topic content.
Return JSON only with no markdown fences."""


def _assert_no_private_judge_payload(text: str) -> None:
    if _PRIVATE_LEAK_RE.search(text):
        raise ValueError("Blocked potential private resident payload from external judge.")


def score_citation_quality(records: list[dict[str, Any]]) -> dict[str, float | int]:
    """Deterministic citation structural metrics across public eval records."""
    answered = [r for r in records if r.get("status") == "answered" and r.get("category") == "public"]
    with_valid_cites = sum(
        1
        for r in answered
        if r.get("citations")
        and all(c.get("document_id") and c.get("title") and c.get("excerpt") for c in r["citations"])
    )
    with_page_provenance = sum(
        1
        for r in answered
        if r.get("citations") and any(c.get("page_number") is not None for c in r["citations"])
    )
    total = len(answered)
    return {
        "answered_public_cases": total,
        "citation_validity_rate": round(with_valid_cites / total, 4) if total else 0.0,
        "page_provenance_rate": round(with_page_provenance / total, 4) if total else 0.0,
    }


def _parse_scores(raw: str) -> dict[str, float] | None:
    cleaned = re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.IGNORECASE).strip()
    m = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    keys = ("faithfulness", "context_precision", "context_recall", "answer_relevancy")
    out: dict[str, float] = {}
    for k in keys:
        val = data.get(k)
        if not isinstance(val, (int, float)):
            return None
        out[k] = round(min(1.0, max(0.0, float(val))), 4)
    return out


def judge_public_case(
    *,
    question: str,
    answer: str,
    contexts: list[str],
    expected_terms: list[str],
) -> dict[str, float] | None:
    """Score one public Q&A case using the configured LLM judge, or None on error/disabled."""
    combined = "\n".join([question, answer, *contexts])
    _assert_no_private_judge_payload(combined)

    if not llm.is_configured():
        return None

    ctx_block = "\n---\n".join(contexts[:5]) if contexts else "(none retrieved)"
    expected_block = ", ".join(expected_terms) if expected_terms else "(not specified)"
    reply, _model = llm.chat_completion_chain(
        [
            {"role": "system", "content": _RAGAS_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": (
                    f"Question: {question}\n"
                    f"Expected concepts: {expected_block}\n"
                    f"Retrieved contexts:\n{ctx_block}\n\n"
                    f"Model answer: {answer}"
                ),
            },
        ],
        temperature=0.0,
        max_tokens=160,
        timeout=30.0,
    )
    if not reply:
        return None
    return _parse_scores(reply)


def run_public_ragas_suite(records: list[dict[str, Any]], *, max_cases: int = 15) -> dict[str, Any]:
    """Run Ragas-rubric evaluation over public records when LLM judge is enabled."""
    public_cases = [r for r in records if r.get("category") == "public" and r.get("status") == "answered"][:max_cases]
    if not llm.is_configured():
        return {"status": "skipped_offline", "evaluated": 0, "metrics": {}}

    scored: list[dict[str, float]] = []
    errors = 0
    for rec in public_cases:
        contexts = [c.get("excerpt", "") for c in rec.get("citations", []) if c.get("excerpt")]
        scores = judge_public_case(
            question=rec.get("query", ""),
            answer=rec.get("answer", ""),
            contexts=contexts,
            expected_terms=rec.get("must_contain", []),
        )
        if scores is None:
            errors += 1
        else:
            scored.append(scores)

    if not scored:
        return {"status": "error", "evaluated": 0, "errors": errors, "metrics": {}}

    keys = ("faithfulness", "context_precision", "context_recall", "answer_relevancy")
    agg = {k: round(sum(s[k] for s in scored) / len(scored), 4) for k in keys}
    return {"status": "completed", "evaluated": len(scored), "errors": errors, "metrics": agg}
