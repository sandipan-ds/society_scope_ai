"""Semantic retrieval over the public document vector store."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.retrieval.vector_store import _get_collection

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
