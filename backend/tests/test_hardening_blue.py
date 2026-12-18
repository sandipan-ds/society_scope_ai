"""Tests for Blue-bucket production hardening checks:
auth token handling, prod startup guard, outbound LLM PII guard,
upload validation, ingestion atomicity, readiness, and X-Request-ID logging.
"""
from __future__ import annotations

import io
from unittest.mock import patch

from fastapi.testclient import TestClient
import pytest

from app.config.settings import Settings, validate_runtime_security
from app.main import app

client = TestClient(app)


def _login(email: str, password: str = "replace-on-first-login") -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def test_chat_rejects_invalid_bearer_instead_of_downgrading():
    resp = client.post(
        "/chat/query",
        json={"query": "What is the pet policy?"},
        headers={"Authorization": "Bearer not-a-valid-token"},
    )
    assert resp.status_code == 401


def test_prod_security_validation_fails_on_insecure_defaults():
    with pytest.raises(RuntimeError, match="allow_dev_password_placeholders"):
        validate_runtime_security(
            Settings(app_env="prod", allow_dev_password_placeholders=True, jwt_secret_key="x" * 40)
        )

    with pytest.raises(RuntimeError, match="jwt_secret_key"):
        validate_runtime_security(
            Settings(app_env="prod", allow_dev_password_placeholders=False, jwt_secret_key="change-me-in-prod")
        )

    validate_runtime_security(
        Settings(app_env="prod", allow_dev_password_placeholders=False, jwt_secret_key="a" * 32)
    )


def test_outbound_llm_guard_blocks_canary_and_private_ledger():
    from app.chat import llm

    with (
        patch.dict("os.environ", {"LLM_ENABLED": "true", "OPENROUTER_API_KEY_1": "sk-or-test-key"}),
        patch("app.chat.llm.httpx.post") as mock_post,
    ):
        from app.config.settings import get_settings

        get_settings.cache_clear()
        try:
            reply, model = llm.chat_completion_chain(
                [{"role": "user", "content": "Secret leak __PII_CANARY__"}]
            )
            assert (reply, model) == (None, None)
            mock_post.assert_not_called()

            reply2, model2 = llm.chat_completion_chain(
                [{"role": "user", "content": "Resident of flat 104. Outstanding maintenance: Rs 19500"}]
            )
            assert (reply2, model2) == (None, None)
            mock_post.assert_not_called()
        finally:
            get_settings.cache_clear()


def test_upload_validates_pdf_signature_nul_bytes_and_sha256():
    admin_hdrs = {"Authorization": f"Bearer {_login('admin1@society.in')}"}

    bad_pdf = client.post(
        "/admin/documents/upload",
        headers=admin_hdrs,
        files={"file": ("fake.pdf", io.BytesIO(b"not actually a pdf"), "application/pdf")},
        data={"title": "Fake PDF", "document_type": "notice", "issue_date": "2026-07-19"},
    )
    assert bad_pdf.status_code == 422

    bad_txt = client.post(
        "/admin/documents/upload",
        headers=admin_hdrs,
        files={"file": ("bad.txt", io.BytesIO(b"hello\x00world"), "text/plain")},
        data={"title": "Null Bytes", "document_type": "notice", "issue_date": "2026-07-19"},
    )
    assert bad_txt.status_code == 422

    good = client.post(
        "/admin/documents/upload",
        headers=admin_hdrs,
        files={"file": ("valid.txt", io.BytesIO(b"Annual fire drill on Sunday."), "text/plain")},
        data={"title": "Fire Drill", "document_type": "notice", "issue_date": "2026-07-19"},
    )
    assert good.status_code == 201
    body = good.json()
    try:
        assert len(body["content_sha256"]) == 64
    finally:
        client.delete(f"/admin/documents/{body['id']}", headers=admin_hdrs)


def test_reingest_failure_preserves_existing_chunks():
    from app.ingestion.pipeline import process_job
    from app.retrieval import vector_store
    from app.statestore import create_ingestion_job

    admin_hdrs = {"Authorization": f"Bearer {_login('admin1@society.in')}"}
    up = client.post(
        "/admin/documents/upload",
        headers=admin_hdrs,
        files={"file": ("good.txt", io.BytesIO(b"Water tank cleaning tomorrow 10 AM."), "text/plain")},
        data={"title": "Tank Cleaning", "document_type": "notice", "issue_date": "2026-07-19"},
    )
    assert up.status_code == 201
    doc_id = up.json()["id"]
    before = vector_store.count_chunks()
    try:
        ing = client.post("/admin/documents/ingest", headers=admin_hdrs)
        assert ing.status_code == 200
        after_first = vector_store.count_chunks()
        assert after_first > before

        # Simulate extraction failing during re-ingestion: old chunks must remain intact.
        retry_job = create_ingestion_job(doc_id)
        with patch("app.ingestion.pipeline.extract_pages", side_effect=RuntimeError("corrupt PDF")):
            finished = process_job(retry_job)
        assert finished.status == "failed"
        assert vector_store.count_chunks() == after_first
    finally:
        client.delete(f"/admin/documents/{doc_id}", headers=admin_hdrs)
        assert vector_store.count_chunks() == before


def test_readiness_request_id_and_sanitized_health_error():
    r = client.get("/ready", headers={"X-Request-ID": "trace-abc-123"})
    assert r.status_code == 200
    assert r.headers["X-Request-ID"] == "trace-abc-123"
    assert r.json()["status"] == "ready"

    with patch.dict("os.environ", {"MEMBERS_DATA_FILE": "nonexistent/secret_path.xlsx"}):
        from app.config.settings import get_settings

        get_settings.cache_clear()
        try:
            err = client.get("/health/data")
            assert err.status_code == 503
            assert "secret_path" not in err.text
            assert err.json()["detail"] == "data store unavailable"
        finally:
            get_settings.cache_clear()
