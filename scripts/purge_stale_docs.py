"""One-off cleanup: purge stale document metadata + embeddings.

The old sample-docs corpus (data/sample_docs/*.md) was deleted and replaced
by official PDFs in data/soc_rules, data/mah_housing_soc_rules,
data/mins_of_meeting, data/notices. Doc 33 (uploads/33.pdf) is the same Act
as mah_housing_soc_rules/maharashtra.pdf — a duplicate.

This script removes every document whose source file no longer exists:
  - statestore document metadata + ingestion jobs
  - Chroma vector chunks for that document
  - leaves physical files alone (33.pdf is archived to uploads/_archive/)
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config.settings import get_settings  # noqa: E402
from app.retrieval import vector_store  # noqa: E402
from app.statestore import delete_document, list_documents  # noqa: E402


def main() -> None:
    settings = get_settings()
    removed = []
    for doc in list_documents():
        candidates = [
            settings.upload_path / doc.file_name,
            settings.sample_docs_path / doc.file_name,
        ]
        if any(p.exists() for p in candidates):
            continue
        vector_store.delete_document_chunks(doc.id)
        delete_document(doc.id)  # cascades ingestion jobs
        removed.append((doc.id, doc.file_name))

    # Archive the duplicate Act PDF (kept on disk, out of the upload path).
    dup = settings.upload_path / "33.pdf"
    if dup.exists():
        archive = settings.upload_path / "_archive"
        archive.mkdir(exist_ok=True)
        shutil.move(str(dup), str(archive / "33.pdf"))
        print("archived uploads/33.pdf -> uploads/_archive/33.pdf")

    print(f"removed {len(removed)} stale documents:")
    for doc_id, name in removed:
        print(f"  doc {doc_id}: {name}")
    print(f"chunks remaining in store: {vector_store.count_chunks()}")


if __name__ == "__main__":
    main()
