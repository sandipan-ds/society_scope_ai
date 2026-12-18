"""Tests for Yellow-tier hardening:
rate limiting, fail-closed Google Calendar/idempotency, evidence registry &
Excel export, structured citations, hybrid BM25+RRF search, and Ragas privacy.
"""
from __future__ import annotations

import io
from pathlib import Path
import sys
from unittest.mock import patch

from fastapi.testclient import TestClient
import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.ingestion.evidence import (  # noqa: E402
    build_evidence_units,
    chunk_with_provenance,
    export_evidence_workbook,
)
from app.ingestion.extractor import ExtractedPage, extract_pages  # noqa: E402
from app.main import app  # noqa: E402
from evals.ragas_judge import judge_public_case, score_citation_quality  # noqa: E402

client = TestClient(app)


def _login(email: str, password: str = "replace-on-first-login") -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def test_rate_limit_blocks_excess_login_attempts():
    with patch.dict("os.environ", {"RATE_LIMIT_LOGIN_PER_MIN": "3"}):
        from app.config.settings import get_settings

        get_settings.cache_clear()
        try:
            for _ in range(3):
                r = client.post("/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
                assert r.status_code == 401
            blocked = client.post("/auth/login", json={"email": "nobody@example.com", "password": "wrong"})
            assert blocked.status_code == 429
            assert "Retry-After" in blocked.headers
        finally:
            get_settings.cache_clear()


def test_calendar_fail_closed_pending_state_and_idempotency():
    from app.notify import calendar as cal

    res_hdrs = _headers(_login("meera_bhatt@demooutlook.com"))
    adm_hdrs = _headers(_login("admin1@society.in"))
    created_ids: list[int] = []
    try:
        # 1) freeBusy fails while Google Calendar configured -> 503 (never silently bypasses)
        with (
            patch.object(cal, "is_google_calendar_configured", return_value=True),
            patch.object(cal, "_google_freebusy", side_effect=RuntimeError("token expired")),
        ):
            r = client.post(
                "/me/meetings",
                json={
                    "topic": "Gate security",
                    "reason": "Night shift check",
                    "preferred_date": "2026-12-23",
                    "preferred_time": "8:00 PM",
                },
                headers=res_hdrs,
            )
            assert r.status_code == 503

        # 2) Valid submission offline -> pending -> calendar insert fails -> status=calendar_pending
        req = client.post(
            "/me/meetings",
            json={
                "topic": "Water pressure",
                "reason": "Low flow in morning",
                "preferred_date": "2026-12-23",
                "preferred_time": "8:00 PM",
            },
            headers=res_hdrs,
        ).json()
        created_ids.append(req["id"])

        with (
            patch.object(cal, "is_google_calendar_configured", return_value=True),
            patch.object(cal, "_google_freebusy", return_value=[]),
            patch.object(
                cal,
                "create_calendar_meeting",
                return_value={"status": "failed", "event_id": None, "meet_link": None},
            ),
        ):
            pending_cal = client.post(f"/admin/meetings/{req['id']}/accept", json={}, headers=adm_hdrs)
            assert pending_cal.status_code == 200
            assert pending_cal.json()["status"] == "calendar_pending"

        # 3) Confirm cleanly -> accepted, then repeated accept is idempotent (1 calendar call only)
        with (
            patch.object(cal, "is_google_calendar_configured", return_value=True),
            patch.object(cal, "_google_freebusy", return_value=[]),
            patch("app.notify.meetings.create_calendar_meeting") as mock_create,
        ):
            mock_create.return_value = {
                "status": "created",
                "event_id": "evt-idemp-1",
                "meet_link": "https://meet.google.com/abc-defg-hij",
            }
            first = client.post(f"/admin/meetings/{req['id']}/accept", json={}, headers=adm_hdrs)
            assert first.status_code == 200
            assert first.json()["status"] == "accepted"
            second = client.post(f"/admin/meetings/{req['id']}/accept", json={}, headers=adm_hdrs)
            assert second.status_code == 200
            assert mock_create.call_count == 1
    finally:
        for mid in created_ids:
            client.delete(f"/admin/meetings/{mid}", headers=adm_hdrs)


def test_evidence_units_determinism_excel_export_and_formula_escape(tmp_path: Path):
    txt_file = tmp_path / "policy.txt"
    txt_file.write_text("Visitor pass mandatory.\n\n=1+1 dangerous formula line.", encoding="utf-8")
    pages = extract_pages(txt_file)
    assert len(pages) == 1
    assert pages[0].page_number is None

    u1 = build_evidence_units(
        [ExtractedPage(page_number=2, text="Rule 1.\n\n=SUM(A1:A2) tricky cell.")],
        document_id=9,
        title="Sample Rules",
        document_type="policy",
        source_file="9.pdf",
        issue_date="2026-07-01",
        source_sha256="abc123",
    )
    u2 = build_evidence_units(
        [ExtractedPage(page_number=2, text="Rule 1.\n\n=SUM(A1:A2) tricky cell.")],
        document_id=9,
        title="Sample Rules",
        document_type="policy",
        source_file="9.pdf",
        issue_date="2026-07-01",
        source_sha256="abc123",
    )
    assert [u.evidence_id for u in u1] == [u.evidence_id for u in u2]
    chunks = chunk_with_provenance(u1)
    assert chunks[0].page_number == 2
    assert chunks[0].paragraph_start == 1
    assert chunks[0].paragraph_end == 2
    assert chunks[0].line_start == 1
    assert chunks[0].line_end == 2

    xlsx_path = tmp_path / "evidence.xlsx"
    export_evidence_workbook(
        [
            {
                "document_id": 9,
                "title": "Sample Rules",
                "document_type": "policy",
                "source_file": "9.pdf",
                "issue_date": "2026-07-01",
                "source_sha256": "abc123",
                "pages": 1,
                "evidence_lines": len(u1),
                "chunks": len(chunks),
            }
        ],
        u1,
        [
            {
                "chunk_id": "doc9_chunk0",
                "document_id": 9,
                "page_number": chunks[0].page_number,
                "page_end": chunks[0].page_end,
                "paragraph_start": chunks[0].paragraph_start,
                "paragraph_end": chunks[0].paragraph_end,
                "line_start": chunks[0].line_start,
                "line_end": chunks[0].line_end,
                "evidence_ids": chunks[0].evidence_ids,
                "text": chunks[0].text,
            }
        ],
        xlsx_path,
    )
    wb = openpyxl.load_workbook(xlsx_path)
    assert set(wb.sheetnames) >= {"Documents", "Evidence_Lines", "Chunks", "Eval_Gold_Template"}
    ws_ev = wb["Evidence_Lines"]
    # Second extracted sentence begins with '=' and must be escaped with leading apostrophe.
    assert ws_ev.cell(3, 8).value == "'=SUM(A1:A2) tricky cell."


def test_bm25_rrf_boosts_exact_clause_and_upload_populates_citations():
    admin_hdrs = _headers(_login("admin1@society.in"))
    files = {
        "file": (
            "section99_test.txt",
            io.BytesIO(b"Bye-law Section 998B sets roof solar fine to Rs 750."),
            "text/plain",
        )
    }
    data = {"title": "Solar Guideline 998B", "document_type": "policy", "issue_date": "2026-08-01"}
    up = client.post("/admin/documents/upload", headers=admin_hdrs, files=files, data=data)
    assert up.status_code == 201
    doc_id = up.json()["id"]
    try:
        ing = client.post("/admin/documents/ingest", headers=admin_hdrs)
        assert ing.status_code == 200

        ans = client.post("/chat/query", json={"query": "What is the solar fine under Section 998B?"})
        assert ans.status_code == 200
        body = ans.json()
        assert body["status"] == "answered"
        assert body["citations"]
        top_cite = body["citations"][0]
        assert top_cite["paragraph_number"] == 1
        assert top_cite["line_start"] == 1
        assert top_cite["evidence_ids"]
        assert "998B" in (top_cite["excerpt"] or "")

        missing = client.post("/chat/query", json={"query": "What are the gym timings?"})
        assert missing.status_code == 200
        assert missing.json()["status"] == "insufficient_evidence"
        assert missing.json()["citations"] == []
    finally:
        client.delete(f"/admin/documents/{doc_id}", headers=admin_hdrs)


def test_ragas_judge_blocks_private_leaks_and_scores_public():
    import pytest

    with pytest.raises(ValueError, match="Blocked potential private"):
        judge_public_case(
            question="Check Resident of flat 104 dues",
            answer="Rs 19500",
            contexts=[],
            expected_terms=[],
        )

    c_stats = score_citation_quality(
        [
            {
                "category": "public",
                "status": "answered",
                "citations": [{"document_id": 1, "title": "Visitor Policy", "excerpt": "7 AM to 10 PM", "page_number": 1}],
            }
        ]
    )
    assert c_stats["citation_validity_rate"] == 1.0
    assert c_stats["page_provenance_rate"] == 1.0

    with (
        patch("evals.ragas_judge.llm.is_configured", return_value=True),
        patch(
            "evals.ragas_judge.llm.chat_completion_chain",
            return_value=(
                '{"faithfulness": 0.95, "context_precision": 0.9, "context_recall": 1.0, "answer_relevancy": 0.92}',
                "judge-mock",
            ),
        ),
    ):
        scores = judge_public_case(
            question="What are visitor timings?",
            answer="Visitors are allowed from 7 AM to 10 PM.",
            contexts=["Visitor timing is 7 AM to 10 PM daily."],
            expected_terms=["7 AM", "10 PM"],
        )
        assert scores == {
            "faithfulness": 0.95,
            "context_precision": 0.9,
            "context_recall": 1.0,
            "answer_relevancy": 0.92,
        }
