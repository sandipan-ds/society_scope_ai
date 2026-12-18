"""Ingestion pipeline: pending job → extract pages → build evidence → chunk → embed → store.

Each run updates the ingestion job record so admins can see progress via
GET /admin/ingestion-jobs.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path

from app.config.settings import get_settings
from app.ingestion.evidence import build_evidence_units, chunk_with_provenance
from app.ingestion.extractor import ExtractionError, extract_pages
from app.retrieval import vector_store
from app.statestore import (
    StateDocument,
    StateIngestionJob,
    add_audit_log,
    get_document,
    list_ingestion_jobs,
    update_ingestion_job,
)

SOCIETY_NAME = "Society Scope Demo Society"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def process_job(job: StateIngestionJob) -> StateIngestionJob:
    """Process a single ingestion job. Never raises — failures are recorded."""
    job.status = "processing"
    job.started_at = datetime.now(timezone.utc).isoformat()
    update_ingestion_job(job)

    try:
        doc = get_document(job.document_id)
        if doc is None:
            raise ExtractionError(f"Document {job.document_id} not found")

        path = _resolve_file(doc)
        pages = extract_pages(path)
        source_sha256 = doc.content_sha256 or _file_sha256(path)
        units = build_evidence_units(
            pages,
            document_id=doc.id,
            title=doc.title,
            document_type=doc.document_type,
            source_file=doc.file_name,
            issue_date=doc.issue_date,
            source_sha256=source_sha256,
        )
        chunks = chunk_with_provenance(units)
        if not chunks:
            raise ExtractionError("No chunks produced from document")

        chunk_ids = [f"doc{doc.id}_chunk{c.chunk_index}" for c in chunks]
        texts = [c.text for c in chunks]
        metadatas = []
        for c in chunks:
            meta = {
                "document_id": doc.id,
                "title": doc.title,
                "document_type": doc.document_type,
                "source_file": doc.file_name,
                "issue_date": doc.issue_date,
                "chunk_index": c.chunk_index,
                "paragraph_start": c.paragraph_start,
                "paragraph_end": c.paragraph_end,
                "line_start": c.line_start,
                "line_end": c.line_end,
                "evidence_ids": ",".join(c.evidence_ids[:20]),
                "society_name": SOCIETY_NAME,
                "applicable_role": "all",
            }
            if c.page_number is not None:
                meta["page_number"] = c.page_number
            if c.page_end is not None:
                meta["page_end"] = c.page_end
            metadatas.append(meta)

        # Re-ingestion safety: extract & chunk completely before replacing prior chunks.
        vector_store.delete_document_chunks(doc.id)
        vector_store.add_chunks(chunk_ids, texts, metadatas)

        job.status = "completed"
        job.error_message = None
    except Exception as exc:  # noqa: BLE001
        job.status = "failed"
        job.error_message = str(exc)[:500]

    job.finished_at = datetime.now(timezone.utc).isoformat()
    update_ingestion_job(job)

    add_audit_log(
        None,
        "ingestion_job",
        details=f"job_id={job.id} doc_id={job.document_id} status={job.status}",
    )
    return job


def process_pending_jobs() -> list[StateIngestionJob]:
    """Process every pending job, oldest first."""
    jobs = [j for j in list_ingestion_jobs() if j.status == "pending"]
    jobs.sort(key=lambda j: j.id)
    return [process_job(job) for job in jobs]


def _resolve_file(doc: StateDocument) -> Path:
    """Locate the physical file: uploaded files first, then sample docs."""
    settings = get_settings()
    candidates = [
        settings.upload_path / doc.file_name,
        settings.sample_docs_path / doc.file_name,
    ]
    for path in candidates:
        if path.exists():
            return path
    raise ExtractionError(
        f"File not found for document {doc.id} ({doc.file_name}); "
        f"looked in: {', '.join(str(c) for c in candidates)}"
    )
