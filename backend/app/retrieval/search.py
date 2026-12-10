"""Semantic and date-aware retrieval over the public document vector store."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from app.retrieval.vector_store import _get_collection
from app.statestore import list_documents

# top_k=16: the Act is ~90% of the corpus, so tangential provisions crowd
# the top ranks — the composer needs a wider pool to find the right one.
DEFAULT_TOP_K = 16

# Cosine distance threshold: results farther than this are treated as
# "weak retrieval" and trigger the safe-fallback path instead of an answer.
# Measured on the BGE-M3 int8 embedding space (2026-07, 399 chunks):
# answerable eval queries land at best-distance <= 0.537, junk control
# queries at >= 0.471 — 0.55 lets all answerable through while the
# keyword-overlap gate in composer.py blocks the off-topic ones (gym,
# lunar mining, weather have no distinctive keywords in the corpus).
# Re-measure on any corpus/chunking/model change
# (scripts/measure_threshold.py, docs/12_TROUBLESHOOTING.md).
MAX_DISTANCE = 0.55


@dataclass
class RetrievedChunk:
    chunk_id: str
    text: str
    distance: float
    document_id: int
    title: str
    document_type: str
    issue_date: str


def search(query: str, top_k: int = DEFAULT_TOP_K) -> list[RetrievedChunk]:
    """Return the top-k most similar public document chunks."""
    collection = _get_collection()
    if collection.count() == 0:
        return []

    result: dict[str, Any] = collection.query(
        query_texts=[query],
        n_results=min(top_k, collection.count()),
        include=["documents", "metadatas", "distances"],
    )

    chunks: list[RetrievedChunk] = []
    ids = result.get("ids", [[]])[0]
    docs = result.get("documents", [[]])[0]
    metas = result.get("metadatas", [[]])[0]
    dists = result.get("distances", [[]])[0]

    for cid, text, meta, dist in zip(ids, docs, metas, dists, strict=False):
        chunks.append(
            RetrievedChunk(
                chunk_id=cid,
                text=text,
                distance=float(dist),
                document_id=int(meta.get("document_id", 0)),
                title=str(meta.get("title", "")),
                document_type=str(meta.get("document_type", "")),
                issue_date=str(meta.get("issue_date", "")),
            )
        )
    return chunks


def filter_relevant(chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Keep only chunks close enough to be trustworthy."""
    return [c for c in chunks if c.distance <= MAX_DISTANCE]


_LATEST_MEETING_RE = re.compile(
    r"\b(?:latest|recent|last|newest|updated?)\s+(?:\w+\s+){0,2}(?:meeting|agm|minutes|gbm)\b"
    r"|\b(?:meeting|agm|minutes)\s+(?:updates?|changes?|summary|decisions?)\b",
    re.IGNORECASE,
)
_LATEST_DOCS_RE = re.compile(
    r"\b(?:latest|recent|newest|new|updated?)\s+(?:\w+\s+){0,2}(?:documents?|notices?|circulars?|updates?|changes?|rules?)\b"
    r"|\bwhat\s+(?:changed|updated|is\s+new)\s+(?:in\s+)?(?:the\s+)?(?:documents?|meetings?|notices?|rules?)\b"
    r"|\bupdates?\s+(?:to|in)\s+(?:the\s+)?documents?\b",
    re.IGNORECASE,
)
_MONTH_YEAR_RE = re.compile(
    r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{4})\b",
    re.IGNORECASE,
)


def is_latest_or_named_doc_query(query: str) -> bool:
    """True when the query asks for latest/recent meeting or document updates,
    or names a specific Month Year meeting (e.g. 'June 2026 AGM')."""
    q = query.strip()
    if _LATEST_MEETING_RE.search(q) or _LATEST_DOCS_RE.search(q):
        return True
    if _MONTH_YEAR_RE.search(q) and re.search(r"\b(agm|meeting|minutes|gbm)\b", q, re.IGNORECASE):
        return True
    return False


def _chunks_for_document(document_id: int, max_chunks: int = 6) -> list[RetrievedChunk]:
    """Load ordered chunks for a single document directly by metadata."""
    collection = _get_collection()
    if collection.count() == 0:
        return []
    res = collection.get(where={"document_id": document_id}, include=["documents", "metadatas"])
    ids = res.get("ids") or []
    docs = res.get("documents") or []
    metas = res.get("metadatas") or []
    rows = []
    for cid, text, meta in zip(ids, docs, metas, strict=False):
        rows.append(
            (
                int(meta.get("chunk_index", 0)),
                RetrievedChunk(
                    chunk_id=cid,
                    text=text,
                    distance=0.0,
                    document_id=int(meta.get("document_id", document_id)),
                    title=str(meta.get("title", "")),
                    document_type=str(meta.get("document_type", "")),
                    issue_date=str(meta.get("issue_date", "")),
                ),
            )
        )
    rows.sort(key=lambda item: item[0])
    return [chunk for _, chunk in rows[:max_chunks]]


def get_latest_documents_chunks(query: str, limit: int = 8) -> list[RetrievedChunk]:
    """Fetch chunks from the newest relevant documents by issue_date (and id)."""
    docs = list_documents()
    if not docs:
        return []

    q = query.strip().lower()
    wants_meeting = bool(re.search(r"\b(meeting|agm|minutes|gbm)\b", q))
    wants_docs = bool(_LATEST_DOCS_RE.search(q))

    # If a specific month+year is named ("June 2026"), prefer matching title first.
    m = _MONTH_YEAR_RE.search(q)
    if m and wants_meeting:
        month_name, year = m.group(1), m.group(2)
        named = [
            d for d in docs
            if d.document_type == "agm_minutes"
            and month_name in d.title.lower()
            and year in d.title.lower()
        ]
        if named:
            return _chunks_for_document(named[0].id, max_chunks=min(limit, 6))

    # Sort all documents newest first by issue_date, then id.
    sorted_docs = sorted(docs, key=lambda d: (d.issue_date, d.id), reverse=True)

    selected_docs = []
    if wants_meeting and not wants_docs:
        selected_docs = [d for d in sorted_docs if d.document_type == "agm_minutes"][:2]
    elif wants_meeting and wants_docs:
        agm = [d for d in sorted_docs if d.document_type == "agm_minutes"][:1]
        others = [d for d in sorted_docs if d.document_type != "agm_minutes"][:3]
        selected_docs = agm + others
    else:
        # "updates to documents" -> latest notices/circulars + latest AGM minutes
        notices = [d for d in sorted_docs if d.document_type in ("notice", "circular")][:3]
        agm = [d for d in sorted_docs if d.document_type == "agm_minutes"][:1]
        selected_docs = notices + agm
        if not selected_docs:
            selected_docs = sorted_docs[:3]

    chunks: list[RetrievedChunk] = []
    per_doc = 5 if len(selected_docs) <= 2 else 2
    for doc in selected_docs:
        chunks.extend(_chunks_for_document(doc.id, max_chunks=per_doc))
        if len(chunks) >= limit:
            break
    return chunks[:limit]
