"""Structured citation verification and provenance formatting."""
from __future__ import annotations

from app.retrieval.search import RetrievedChunk


def _best_excerpt(chunk: RetrievedChunk, max_chars: int = 220) -> str:
    text = " ".join(chunk.text.split())
    if len(text) <= max_chars:
        return text
    cut = text[:max_chars].rsplit(" ", 1)[0]
    return (cut or text[:max_chars]) + "..."


def build_verified_citations(
    chunks: list[RetrievedChunk],
    *,
    status: str = "answered",
    max_citations: int = 4,
) -> list[dict]:
    """Build canonical, grounded citation spans from retrieved chunks.

    Returns an empty list whenever status is not 'answered' (refused or
    insufficient evidence) so ungrounded answers never show misleading sources.
    """
    if status != "answered" or not chunks:
        return []

    seen_spans: set[tuple[int, int | None, int | None]] = set()
    citations: list[dict] = []
    for chunk in chunks:
        span_key = (chunk.document_id, chunk.page_number, chunk.paragraph_start)
        if span_key in seen_spans:
            continue
        seen_spans.add(span_key)
        citations.append(
            {
                "document_id": chunk.document_id,
                "title": chunk.title,
                "document_type": chunk.document_type,
                "issue_date": chunk.issue_date,
                "page_number": chunk.page_number,
                "page_end": chunk.page_end,
                "paragraph_number": chunk.paragraph_start,
                "line_start": chunk.line_start,
                "line_end": chunk.line_end,
                "evidence_ids": chunk.evidence_ids[:8],
                "excerpt": _best_excerpt(chunk),
            }
        )
        if len(citations) >= max_citations:
            break
    return citations
