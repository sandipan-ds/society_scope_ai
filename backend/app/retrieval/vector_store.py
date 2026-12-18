"""Vector store wrapper (Chroma, persistent, local).

One collection holds all public document chunks. Private resident data
must NEVER be written here — see docs/06_RAG_INGESTION_SPEC.md.

Embeddings: BGE-M3 int8 (ONNX, torch-free, 1024-dim multilingual) so
Hindi/Marathi queries and Marathi document chunks share one space with
English text — see `app/retrieval/onnx_ef.py`.
"""
from __future__ import annotations

from typing import Any

from app.config.settings import get_settings
from app.retrieval.onnx_ef import bge_m3_ef

COLLECTION_NAME = "society_docs_m3"

_client = None
_collection = None
_ef = None


def _get_ef():
    global _ef
    if _ef is None:
        _ef = bge_m3_ef()
    return _ef


def _new_client():
    import chromadb
    from chromadb.config import Settings as ChromaSettings

    settings = get_settings()
    settings.chroma_path.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(
        path=str(settings.chroma_path),
        settings=ChromaSettings(anonymized_telemetry=False),
    )


def _get_collection():
    global _client, _collection
    if _collection is None:
        _client = _new_client()
        _collection = _client.get_or_create_collection(
            name=COLLECTION_NAME,
            metadata={"hnsw:space": "cosine"},
            embedding_function=_get_ef(),
        )
    return _collection


_store_version = 0


def store_version() -> int:
    """Monotonic counter bumped on any Chroma mutation (invalidates BM25 cache)."""
    return _store_version


def add_chunks(
    chunk_ids: list[str],
    texts: list[str],
    metadatas: list[dict[str, Any]],
) -> None:
    """Embed and store chunks."""
    global _store_version
    collection = _get_collection()
    collection.add(ids=chunk_ids, documents=texts, metadatas=metadatas)
    _store_version += 1


def delete_document_chunks(document_id: int) -> None:
    global _store_version
    collection = _get_collection()
    collection.delete(where={"document_id": document_id})
    _store_version += 1


def count_chunks() -> int:
    return _get_collection().count()


def reset_store() -> None:
    """Drop and recreate the collection (used by re-ingestion scripts)."""
    global _client, _collection, _store_version
    _client = _new_client()
    try:
        _client.delete_collection(COLLECTION_NAME)
    except Exception:  # NotFoundError on first creation, ValueError on older versions
        pass
    _collection = _client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
        embedding_function=_get_ef(),
    )
    _store_version += 1
