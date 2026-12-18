"""Build the canonical Document Evidence Registry (JSONL + Excel workbook).

Extracts every registered document's pages, paragraphs, sentences, line
numbers, normalized text, and deterministic SHA-256 evidence IDs, and
optionally exports `data/evidence/document_evidence_registry.xlsx`.

Usage (from the repo root):
    python scripts/build_evidence_registry.py --all --export-xlsx
    python scripts/build_evidence_registry.py --doc-id 1 --export-xlsx
"""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import sys

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config.settings import get_settings  # noqa: E402
from app.ingestion.evidence import (  # noqa: E402
    EvidenceUnit,
    build_evidence_units,
    chunk_with_provenance,
    export_evidence_workbook,
    save_evidence_jsonl,
)
from app.ingestion.extractor import extract_pages  # noqa: E402
from app.ingestion.pipeline import _resolve_file  # noqa: E402
from app.statestore import list_documents  # noqa: E402


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            h.update(block)
    return h.hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Build evidence registry & Excel export.")
    parser.add_argument("--all", action="store_true", help="Process all registered documents")
    parser.add_argument("--doc-id", type=int, default=None, help="Process a single document ID")
    parser.add_argument("--export-xlsx", action="store_true", help="Also export Excel workbook")
    parser.add_argument("--output", type=Path, default=None, help="Output directory (default: data/evidence)")
    args = parser.parse_args()

    if not args.all and args.doc_id is None:
        args.all = True

    s = get_settings()
    out_dir = args.output or s.evidence_path
    docs = list_documents()
    if args.doc_id is not None:
        docs = [d for d in docs if d.id == args.doc_id]
    if not docs:
        print("No matching registered documents found.")
        return 1

    all_units: list[EvidenceUnit] = []
    doc_rows: list[dict] = []
    chunk_rows: list[dict] = []

    for doc in sorted(docs, key=lambda d: d.id):
        path = _resolve_file(doc)
        pages = extract_pages(path)
        sha = doc.content_sha256 or _sha256(path)
        units = build_evidence_units(
            pages,
            document_id=doc.id,
            title=doc.title,
            document_type=doc.document_type,
            source_file=doc.file_name,
            issue_date=doc.issue_date,
            source_sha256=sha,
        )
        chunks = chunk_with_provenance(units)
        all_units.extend(units)
        doc_rows.append(
            {
                "document_id": doc.id,
                "title": doc.title,
                "document_type": doc.document_type,
                "source_file": doc.file_name,
                "issue_date": doc.issue_date,
                "source_sha256": sha[:16],
                "pages": len([p for p in pages if p.page_number is not None]) or 1,
                "evidence_lines": len(units),
                "chunks": len(chunks),
            }
        )
        for c in chunks:
            chunk_rows.append(
                {
                    "chunk_id": f"doc{doc.id}_chunk{c.chunk_index}",
                    "document_id": doc.id,
                    "page_number": c.page_number,
                    "page_end": c.page_end,
                    "paragraph_start": c.paragraph_start,
                    "paragraph_end": c.paragraph_end,
                    "line_start": c.line_start,
                    "line_end": c.line_end,
                    "evidence_ids": c.evidence_ids,
                    "text": c.text,
                }
            )
        print(f"doc {doc.id:2d}: {doc.title} -> {len(pages)} page(s), {len(units)} lines, {len(chunks)} chunks")

    jsonl_path = out_dir / "evidence_registry.jsonl"
    save_evidence_jsonl(all_units, jsonl_path)
    print(f"Saved JSONL registry: {jsonl_path} ({len(all_units)} evidence lines)")

    if args.export_xlsx:
        xlsx_path = out_dir / "document_evidence_registry.xlsx"
        export_evidence_workbook(doc_rows, all_units, chunk_rows, xlsx_path)
        print(f"Saved Excel registry: {xlsx_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
