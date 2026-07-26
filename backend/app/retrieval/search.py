"""Semantic retrieval over the public document vector store."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.retrieval.vector_store import _get_collection

# top_k=8 (not 5): with section-aware chunking, a document's content chunks
# often rank just below its header chunks — a wider candidate pool lets the
# composer reach them (e.g. "When is the next AGM?"). filter_relevant still
# guards quality via MAX_DISTANCE.
DEFAULT_TOP_K = 8

# Cosine distance threshold: results farther than this are treated as
# "weak retrieval" and trigger the safe-fallback path instead of an answer.
# Measured on the 2026-07 official PDF corpus (4 policy PDFs + Act + 3
# minutes + 3 notices, 399 chunks): answerable eval queries land at
# best-distance <= 0.651, the junk control query at 0.674 — 0.66 sits in
# the gap. Re-measure whenever the corpus, chunking, or embedding model
# changes (scripts/measure_threshold.py, docs/12_TROUBLESHOOTING.md);
# data/eval_queries guards this boundary.
MAX_DISTANCE = 0.66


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

    for cid, text, meta, dist in zip(ids, docs, metas, dists):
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
