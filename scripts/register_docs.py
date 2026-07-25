"""Bulk-register society documents from the official folders and ingest them.

Scans:
  data/soc_rules/             -> policy
  data/mah_housing_soc_rules/ -> policy
  data/mins_of_meeting/       -> agm_minutes
  data/notices/               -> notice (filenames containing 'circular' -> circular)

For each new PDF: registers metadata in the JSON state store, copies the file
into data/uploads/ under its document id, creates a pending ingestion job,
then runs the ingestion pipeline (extract -> chunk -> embed -> store).

Idempotent: files whose title is already registered are skipped, so re-runs
only pick up newly added PDFs.
"""
from __future__ import annotations

import re
import shutil
import sys
from datetime import date
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))

from app.config.settings import get_settings  # noqa: E402
from app.ingestion.pipeline import process_pending_jobs  # noqa: E402
from app.statestore import (  # noqa: E402
    create_document,
    create_ingestion_job,
    list_documents,
    update_document,
)

FOLDER_TYPES = {
    "soc_rules": "policy",
    "mah_housing_soc_rules": "policy",
    "mins_of_meeting": "agm_minutes",
    "notices": "notice",
}

TITLE_OVERRIDES = {
    "maharashtra.pdf": "Maharashtra Co-operative Societies Act, 1960",
}

_MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11, "december": 12,
}


def _title_for(path: Path) -> str:
    if path.name.lower() in TITLE_OVERRIDES:
        return TITLE_OVERRIDES[path.name.lower()]
    stem = re.sub(r"(?i)_detailed$", "", path.stem)
    words = stem.replace("_", " ").replace("-", " ").split()
    titled = " ".join(w if w.isupper() else w.capitalize() for w in words)
    return titled


def _issue_date_for(path: Path) -> date:
    m = re.search(r"(?i)(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{4})", path.stem.replace("_", " "))
    if m:
        return date(int(m.group(2)), _MONTHS[m.group(1).lower()], 1)
    # Fallback: file modification time.
    import datetime as _dt

    return _dt.date.fromtimestamp(path.stat().st_mtime)


def _doc_type_for(folder: str, path: Path) -> str:
    if folder == "notices" and "circular" in path.name.lower():
        return "circular"
    return FOLDER_TYPES[folder]


def main() -> None:
    settings = get_settings()
    settings.upload_path.mkdir(parents=True, exist_ok=True)
    existing_titles = {d.title for d in list_documents()}
    registered = []

    for folder in FOLDER_TYPES:
        folder_path = REPO_ROOT / "data" / folder
        if not folder_path.exists():
            print(f"skip missing folder: {folder}")
            continue
        for pdf in sorted(folder_path.glob("*.pdf")):
            title = _title_for(pdf)
            if title in existing_titles:
                print(f"already registered, skipping: {title}")
                continue

            doc = create_document(
                title=title,
                document_type=_doc_type_for(folder, pdf),
                file_name="",
                issue_date=_issue_date_for(pdf).isoformat(),
                uploaded_by=None,
            )
            stored_name = f"{doc.id}{pdf.suffix.lower()}"
            shutil.copy2(pdf, settings.upload_path / stored_name)
            doc.file_name = stored_name
            update_document(doc)
            create_ingestion_job(doc.id)
            existing_titles.add(title)
            registered.append((doc.id, title, doc.document_type))

    print(f"\nregistered {len(registered)} new documents:")
    for doc_id, title, dtype in registered:
        print(f"  doc {doc_id}: [{dtype}] {title}")

    print("\nrunning ingestion pipeline...")
    jobs = process_pending_jobs()
    for job in jobs:
        mark = "OK" if job.status == "completed" else "FAILED"
        print(f"  [{mark}] job {job.id} doc {job.document_id} {job.error_message or ''}")


if __name__ == "__main__":
    main()
