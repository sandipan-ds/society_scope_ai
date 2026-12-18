"""Semantic and date-aware retrieval over the public document vector store."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
import math
import re
from typing import Any

from app.retrieval.vector_store import _get_collection, store_version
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
    page_number: int | None = None
    page_end: int | None = None
    paragraph_start: int | None = None
    paragraph_end: int | None = None
    line_start: int | None = None
    line_end: int | None = None
    evidence_ids: list[str] = field(default_factory=list)


def _opt_int(val: Any) -> int | None:
    return int(val) if val is not None else None


def _chunk_from_meta(
    cid: str,
    text: str,
    meta: dict[str, Any],
    distance: float,
    default_doc_id: int = 0,
) -> RetrievedChunk:
    raw_evs = str(meta.get("evidence_ids", "")).strip()
    ev_list = [e for e in raw_evs.split(",") if e] if raw_evs else []
    return RetrievedChunk(
        chunk_id=cid,
        text=text,
        distance=float(distance),
        document_id=int(meta.get("document_id", default_doc_id)),
        title=str(meta.get("title", "")),
        document_type=str(meta.get("document_type", "")),
        issue_date=str(meta.get("issue_date", "")),
        page_number=_opt_int(meta.get("page_number")),
        page_end=_opt_int(meta.get("page_end")),
        paragraph_start=_opt_int(meta.get("paragraph_start")),
        paragraph_end=_opt_int(meta.get("paragraph_end")),
        line_start=_opt_int(meta.get("line_start")),
        line_end=_opt_int(meta.get("line_end")),
        evidence_ids=ev_list,
    )


class _BM25Index:
    """Lightweight Okapi BM25 index over stored Chroma chunks (English + Devanagari tokens)."""

    def __init__(self, doc_ids: list[str], texts: list[str]) -> None:
        self.doc_ids = doc_ids
        self.k1 = 1.5
        self.b = 0.75
        self.tf: list[Counter[str]] = []
        self.doc_len: list[int] = []
        df: Counter[str] = Counter()

        for text in texts:
            toks = _bm25_tokens(text)
            c = Counter(toks)
            self.tf.append(c)
            self.doc_len.append(len(toks))
            for tok in c:
                df[tok] += 1

        n_docs = len(texts) or 1
        self.avg_dl = (sum(self.doc_len) / n_docs) or 1.0
        self.idf = {
            tok: math.log((n_docs - freq + 0.5) / (freq + 0.5) + 1.0)
            for tok, freq in df.items()
        }

    def rank(self, query: str) -> dict[str, int]:
        q_toks = _bm25_tokens(query)
        if not q_toks:
            return {}
        scores: list[tuple[float, str]] = []
        for idx, cid in enumerate(self.doc_ids):
            tf_doc = self.tf[idx]
            dl = self.doc_len[idx]
            score = 0.0
            for t in q_toks:
                f = tf_doc.get(t, 0)
                if f == 0:
                    continue
                idf = self.idf.get(t, 0.0)
                denom = f + self.k1 * (1.0 - self.b + self.b * (dl / self.avg_dl))
                score += idf * ((f * (self.k1 + 1.0)) / denom)
            if score > 0.0:
                scores.append((score, cid))
        scores.sort(reverse=True)
        return {cid: rank_idx for rank_idx, (_, cid) in enumerate(scores)}


_BM25_CACHE: tuple[int, int, _BM25Index] | None = None


def _bm25_tokens(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def _get_bm25_index(collection) -> _BM25Index:
    global _BM25_CACHE
    ver = store_version()
    cnt = collection.count()
    if _BM25_CACHE is not None and _BM25_CACHE[0] == ver and _BM25_CACHE[1] == cnt:
        return _BM25_CACHE[2]
    res = collection.get(include=["documents"])
    ids = res.get("ids") or []
    docs = res.get("documents") or []
    idx = _BM25Index(ids, docs)
    _BM25_CACHE = (ver, cnt, idx)
    return idx


def search(query: str, top_k: int = DEFAULT_TOP_K) -> list[RetrievedChunk]:
    """Return top-k public chunks ranked via Hybrid BM25 + dense cosine RRF."""
    collection = _get_collection()
    total = collection.count()
    if total == 0:
        return []

    candidate_k = min(max(top_k * 3, 48), total)
    result: dict[str, Any] = collection.query(
        query_texts=[query],
        n_results=candidate_k,
        include=["documents", "metadatas", "distances"],
    )

    ids = result.get("ids", [[]])[0]
    docs = result.get("documents", [[]])[0]
    metas = result.get("metadatas", [[]])[0]
    dists = result.get("distances", [[]])[0]

    candidates = [
        _chunk_from_meta(cid, text, meta, dist)
        for cid, text, meta, dist in zip(ids, docs, metas, dists, strict=False)
    ]
    if not candidates:
        return []

    bm25_ranks = _get_bm25_index(collection).rank(query)
    if bm25_ranks:
        # Fuse dense cosine rank and BM25 lexical rank via Reciprocal Rank Fusion (k=60),
        # while retaining exact Chroma cosine distance for threshold gating.
        rrf_k = 60.0
        scored: list[tuple[float, int, RetrievedChunk]] = []
        for dense_rank, chunk in enumerate(candidates):
            rrf = 1.0 / (rrf_k + dense_rank)
            if chunk.chunk_id in bm25_ranks:
                rrf += 1.0 / (rrf_k + bm25_ranks[chunk.chunk_id])
            scored.append((rrf, -dense_rank, chunk))
        scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
        candidates = [c for _, _, c in scored]

    return candidates[:top_k]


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
                _chunk_from_meta(cid, text, meta, 0.0, default_doc_id=document_id),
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
