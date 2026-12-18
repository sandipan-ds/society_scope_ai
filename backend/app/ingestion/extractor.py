"""Text and per-page extraction for supported document types (.txt, .md, .pdf)."""
from __future__ import annotations

from dataclasses import dataclass
import re
from pathlib import Path


class ExtractionError(Exception):
    pass


@dataclass(frozen=True)
class ExtractedPage:
    """One cleaned page of extracted text (1-based for PDF, None for TXT/MD)."""

    page_number: int | None
    text: str


def extract_pages(path: Path) -> list[ExtractedPage]:
    """Extract cleaned pages with 1-based physical page numbers where applicable."""
    suffix = path.suffix.lower()
    if suffix in (".txt", ".md"):
        cleaned = clean_text(_extract_text_file(path))
        if not cleaned:
            raise ExtractionError("Document produced no extractable text")
        return [ExtractedPage(page_number=None, text=cleaned)]
    if suffix == ".pdf":
        return _extract_pdf_pages(path)
    raise ExtractionError(f"Unsupported file type: {suffix}")


def extract_text(path: Path) -> str:
    """Extract cleaned full-document text as a single string."""
    return "\n\n".join(page.text for page in extract_pages(path))


def _extract_text_file(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return path.read_text(encoding="latin-1")


def _extract_pdf_pages(path: Path) -> list[ExtractedPage]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ExtractionError("pypdf is required for PDF extraction") from exc

    reader = PdfReader(str(path))
    pages: list[ExtractedPage] = []
    for idx, page in enumerate(reader.pages, start=1):
        cleaned = clean_text(page.extract_text() or "")
        if cleaned:
            pages.append(ExtractedPage(page_number=idx, text=cleaned))
    if not pages:
        raise ExtractionError("PDF produced no extractable text")
    return pages


def clean_text(text: str) -> str:
    """Light cleaning: normalize whitespace, strip control chars, collapse
    repeated blank lines. Deliberately conservative — over-cleaning hurts
    retrieval quality."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()
