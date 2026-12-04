"""Re-embed the whole corpus with the BGE-M3 multilingual model.

Resets the vector collection and re-ingests every registered document.
Run once after switching embedding models. Afterwards, re-measure the
retrieval threshold with scripts/measure_threshold.py.
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

# Bulk-ingestion throughput: use more ONNX threads here (stored vectors are
# constants afterwards; runtime queries stay single-threaded/deterministic).
import os  # noqa: E402

os.environ.setdefault("EMBEDDING_NUM_THREADS", "6")

from app.ingestion.pipeline import process_job  # noqa: E402
from app.retrieval import vector_store  # noqa: E402
from app.statestore import create_ingestion_job, list_documents  # noqa: E402


def main() -> None:
    print("resetting vector store (BGE-M3 EF)...")
    vector_store.reset_store()
    print("chunks after reset:", vector_store.count_chunks())

    docs = list_documents()
    print(f"re-ingesting {len(docs)} documents with BGE-M3 embeddings...")
    t0 = time.time()
    for doc in docs:
        job = create_ingestion_job(doc.id)
        result = process_job(job)
        mark = "OK" if result.status == "completed" else f"FAILED: {result.error_message}"
        print(f"  [{mark}] doc {doc.id}: {doc.title}")

    print(f"\ndone in {time.time() - t0:.0f}s — chunks: {vector_store.count_chunks()}")
    print("next: python scripts/measure_threshold.py")


if __name__ == "__main__":
    main()
