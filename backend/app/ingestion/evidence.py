"""Document Evidence Registry: deterministic page/paragraph/sentence provenance
and Excel/JSONL export for verifiable citations and eval ground-truthing.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re

from app.ingestion.chunker import (
    CHARS_PER_TOKEN,
    DEFAULT_CHUNK_TOKENS,
    DEFAULT_OVERLAP_TOKENS,
    _overlap_tail,
    _split_long_paragraph,
)
from app.ingestion.extractor import ExtractedPage

# Break paragraphs on blank lines, markdown headings, or explicit clause headers.
_CLAUSE_START_RE = re.compile(r"^(?:#{1,6}\s|\d{1,4}\.\s+\S|[(\[]?[a-zA-Z0-9]{1,3}[)\]]\s+[A-Z])")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?।])\s+")


@dataclass(frozen=True)
class EvidenceUnit:
    """One atomic sentence/line extracted from a document version."""

    evidence_id: str
    document_id: int
    title: str
    document_type: str
    source_file: str
    issue_date: str
    source_sha256: str
    page_number: int | None
    paragraph_number: int
    sentence_number: int
    line_number: int
    raw_text: str
    normalized_text: str


@dataclass(frozen=True)
class ChunkWithProvenance:
    """Retrieval chunk retaining exact span back to EvidenceUnits."""

    chunk_index: int
    text: str
    page_number: int | None
    page_end: int | None
    paragraph_start: int
    paragraph_end: int
    line_start: int
    line_end: int
    evidence_ids: list[str]


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _safe_excel_cell(value: str) -> str:
    """Prevent spreadsheet formula execution for untrusted PDF/text content."""
    if value and value[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + value
    return value


def _split_page_paragraphs(text: str) -> list[str]:
    """Split a cleaned page into paragraph blocks (preserving headings/clauses)."""
    raw_blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    paragraphs: list[str] = []
    for block in raw_blocks:
        lines = block.split("\n")
        current: list[str] = []
        for line in lines:
            stripped = line.strip()
            if not stripped:
                continue
            if current and _CLAUSE_START_RE.match(stripped):
                paragraphs.append("\n".join(current))
                current = [stripped]
            else:
                current.append(stripped)
        if current:
            paragraphs.append("\n".join(current))
    return paragraphs


def _split_paragraph_sentences(paragraph: str) -> list[str]:
    """Split a paragraph into clean sentences/clauses without dropping text."""
    lines = [ln.strip() for ln in paragraph.split("\n") if ln.strip()]
    joined = " ".join(lines)
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(joined) if p.strip()]
    return parts or [joined]


def _make_evidence_id(
    doc_id: int,
    source_sha256: str,
    page_number: int | None,
    paragraph_number: int,
    sentence_number: int,
    raw_text: str,
) -> str:
    canonical = f"{doc_id}|{source_sha256}|{page_number}|{paragraph_number}|{sentence_number}|{raw_text}"
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:8]
    page_tag = f"p{page_number}" if page_number is not None else "p0"
    return f"EV-{doc_id}-{page_tag}-para{paragraph_number}-s{sentence_number}-{digest}"


def build_evidence_units(
    pages: list[ExtractedPage],
    *,
    document_id: int,
    title: str,
    document_type: str,
    source_file: str,
    issue_date: str,
    source_sha256: str,
) -> list[EvidenceUnit]:
    """Build deterministic EvidenceUnits across all extracted pages."""
    units: list[EvidenceUnit] = []
    for page in pages:
        page_line_counter = 0
        paragraphs = _split_page_paragraphs(page.text)
        for para_idx, para in enumerate(paragraphs, start=1):
            sentences = _split_paragraph_sentences(para)
            for sent_idx, raw_sent in enumerate(sentences, start=1):
                page_line_counter += 1
                units.append(
                    EvidenceUnit(
                        evidence_id=_make_evidence_id(
                            document_id,
                            source_sha256,
                            page.page_number,
                            para_idx,
                            sent_idx,
                            raw_sent,
                        ),
                        document_id=document_id,
                        title=title,
                        document_type=document_type,
                        source_file=source_file,
                        issue_date=issue_date,
                        source_sha256=source_sha256,
                        page_number=page.page_number,
                        paragraph_number=para_idx,
                        sentence_number=sent_idx,
                        line_number=page_line_counter,
                        raw_text=raw_sent,
                        normalized_text=_normalize_text(raw_sent),
                    )
                )
    return units


def _group_paragraphs(units: list[EvidenceUnit]) -> list[tuple[int | None, int, int, int, str, list[str]]]:
    """Reassemble (page, para_no, line_start, line_end, text, evidence_ids) per paragraph."""
    grouped: list[tuple[int | None, int, int, int, str, list[str]]] = []
    current_key: tuple[int | None, int] | None = None
    buf_texts: list[str] = []
    buf_ids: list[str] = []
    line_start = 1
    line_end = 1

    for u in units:
        key = (u.page_number, u.paragraph_number)
        if key != current_key:
            if current_key is not None:
                grouped.append(
                    (current_key[0], current_key[1], line_start, line_end, " ".join(buf_texts), list(buf_ids))
                )
            current_key = key
            buf_texts = [u.raw_text]
            buf_ids = [u.evidence_id]
            line_start = u.line_number
            line_end = u.line_number
        else:
            buf_texts.append(u.raw_text)
            buf_ids.append(u.evidence_id)
            line_end = u.line_number

    if current_key is not None:
        grouped.append(
            (current_key[0], current_key[1], line_start, line_end, " ".join(buf_texts), list(buf_ids))
        )
    return grouped


def chunk_with_provenance(
    units: list[EvidenceUnit],
    *,
    chunk_tokens: int = DEFAULT_CHUNK_TOKENS,
    overlap_tokens: int = DEFAULT_OVERLAP_TOKENS,
) -> list[ChunkWithProvenance]:
    """Pack EvidenceUnits into retrieval chunks keeping page/para/line spans."""
    if not units:
        return []

    max_chars = chunk_tokens * CHARS_PER_TOKEN
    overlap_chars = overlap_tokens * CHARS_PER_TOKEN
    paragraphs = _group_paragraphs(units)

    chunks: list[ChunkWithProvenance] = []
    cur_text = ""
    cur_pages: list[int] = []
    cur_paras: list[int] = []
    cur_lines: list[int] = []
    cur_ids: list[str] = []

    def _flush() -> None:
        if not cur_text.strip():
            return
        chunks.append(
            ChunkWithProvenance(
                chunk_index=len(chunks),
                text=cur_text.strip(),
                page_number=min(cur_pages) if cur_pages else None,
                page_end=max(cur_pages) if cur_pages else None,
                paragraph_start=min(cur_paras),
                paragraph_end=max(cur_paras),
                line_start=min(cur_lines),
                line_end=max(cur_lines),
                evidence_ids=list(dict.fromkeys(cur_ids)),
            )
        )

    for page_no, para_no, l_start, l_end, para_text, ev_ids in paragraphs:
        # Heading section starts clean so topic boundaries remain tight.
        is_heading = para_text.startswith("#")
        if is_heading and cur_text.strip():
            _flush()
            cur_text, cur_pages, cur_paras, cur_lines, cur_ids = "", [], [], [], []

        if len(para_text) > max_chars:
            if cur_text.strip():
                _flush()
                cur_text, cur_pages, cur_paras, cur_lines, cur_ids = "", [], [], [], []
            for sub in _split_long_paragraph(para_text, max_chars, overlap_chars):
                chunks.append(
                    ChunkWithProvenance(
                        chunk_index=len(chunks),
                        text=sub.strip(),
                        page_number=page_no,
                        page_end=page_no,
                        paragraph_start=para_no,
                        paragraph_end=para_no,
                        line_start=l_start,
                        line_end=l_end,
                        evidence_ids=list(ev_ids),
                    )
                )
            continue

        candidate = f"{cur_text}\n\n{para_text}" if cur_text else para_text
        if len(candidate) <= max_chars:
            cur_text = candidate
            if page_no is not None:
                cur_pages.append(page_no)
            cur_paras.append(para_no)
            cur_lines.extend([l_start, l_end])
            cur_ids.extend(ev_ids)
        else:
            tail = _overlap_tail(cur_text, overlap_chars) if overlap_chars else ""
            _flush()
            cur_text = tail + para_text
            cur_pages = [page_no] if page_no is not None else []
            cur_paras = [para_no]
            cur_lines = [l_start, l_end]
            cur_ids = list(ev_ids)

    _flush()
    return chunks


def save_evidence_jsonl(units: list[EvidenceUnit], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for u in units:
            f.write(json.dumps(asdict(u), ensure_ascii=False) + "\n")


def export_evidence_workbook(
    doc_rows: list[dict],
    units: list[EvidenceUnit],
    chunk_rows: list[dict],
    out_path: Path,
) -> Path:
    """Export canonical evidence lines, documents, chunks, and eval template to Excel."""
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill

    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb = openpyxl.Workbook()
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")

    def _setup_sheet(ws, headers: list[str], widths: list[int]) -> None:
        ws.append(headers)
        ws.freeze_panes = "A2"
        for col_idx, width in enumerate(widths, start=1):
            cell = ws.cell(1, col_idx)
            cell.font = header_font
            cell.fill = header_fill
            col_letter = openpyxl.utils.get_column_letter(col_idx)
            ws.column_dimensions[col_letter].width = width

    # 1. Documents sheet
    ws_docs = wb.active
    ws_docs.title = "Documents"
    _setup_sheet(
        ws_docs,
        ["document_id", "title", "document_type", "source_file", "issue_date", "source_sha256", "pages", "evidence_lines", "chunks"],
        [12, 36, 15, 32, 14, 20, 10, 15, 10],
    )
    for d in doc_rows:
        ws_docs.append(
            [
                d["document_id"],
                _safe_excel_cell(str(d["title"])),
                d["document_type"],
                _safe_excel_cell(str(d["source_file"])),
                d["issue_date"],
                d["source_sha256"],
                d["pages"],
                d["evidence_lines"],
                d["chunks"],
            ]
        )

    # 2. Evidence_Lines sheet
    ws_ev = wb.create_sheet("Evidence_Lines")
    _setup_sheet(
        ws_ev,
        [
            "evidence_id",
            "document_id",
            "title",
            "page_number",
            "paragraph_number",
            "sentence_number",
            "line_number",
            "raw_text",
            "normalized_text",
        ],
        [28, 12, 30, 12, 16, 16, 12, 70, 70],
    )
    wrap = Alignment(wrap_text=True, vertical="top")
    for u in units:
        ws_ev.append(
            [
                u.evidence_id,
                u.document_id,
                _safe_excel_cell(u.title),
                u.page_number if u.page_number is not None else "",
                u.paragraph_number,
                u.sentence_number,
                u.line_number,
                _safe_excel_cell(u.raw_text),
                _safe_excel_cell(u.normalized_text),
            ]
        )
        r = ws_ev.max_row
        ws_ev.cell(r, 8).alignment = wrap
        ws_ev.cell(r, 9).alignment = wrap

    # 3. Chunks sheet
    ws_chunks = wb.create_sheet("Chunks")
    _setup_sheet(
        ws_chunks,
        ["chunk_id", "document_id", "page_number", "page_end", "paragraph_start", "paragraph_end", "line_start", "line_end", "evidence_ids", "text"],
        [18, 12, 12, 10, 15, 14, 10, 10, 40, 70],
    )
    for c in chunk_rows:
        ws_chunks.append(
            [
                c["chunk_id"],
                c["document_id"],
                c["page_number"] if c["page_number"] is not None else "",
                c["page_end"] if c["page_end"] is not None else "",
                c["paragraph_start"],
                c["paragraph_end"],
                c["line_start"],
                c["line_end"],
                ", ".join(c["evidence_ids"]),
                _safe_excel_cell(c["text"]),
            ]
        )
        ws_chunks.cell(ws_chunks.max_row, 10).alignment = wrap

    # 4. Eval_Gold_Template sheet
    ws_eval = wb.create_sheet("Eval_Gold_Template")
    _setup_sheet(
        ws_eval,
        ["case_id", "query", "language", "expected_route", "required_evidence_ids", "expected_answer", "reviewer_status"],
        [16, 45, 10, 16, 36, 55, 16],
    )
    ws_eval.append(
        [
            "pub-example-01",
            "What is the visitor timing?",
            "en",
            "public",
            units[0].evidence_id if units else "",
            "Visitor policy timings from official document.",
            "template",
        ]
    )

    wb.save(out_path)
    return out_path
