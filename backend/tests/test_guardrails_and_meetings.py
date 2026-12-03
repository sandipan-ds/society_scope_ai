"""Tests for greetings, off-topic guardrails, date-aware latest-doc retrieval,
and the resident <-> committee meeting-request workflow.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from app.chat.router import Route, classify
from app.config.settings import get_settings
from app.main import app

client = TestClient(app)

RESIDENT_101_EMAIL = "meera_bhatt@demooutlook.com"
RESIDENT_102_EMAIL = "rohan_gill@demoyahoo.com"
ADMIN_EMAIL = "admin1@society.in"


def _login(email: str, password: str = "replace-on-first-login") -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _headers(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _outbox_entries() -> list[dict]:
    path = get_settings().app_state_path / "outbox.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _ask(query: str, token: str | None = None, session_id: str = "test-session") -> dict:
    headers = _headers(token) if token else {}
    resp = client.post(
        "/chat/query",
        json={"query": query, "session_id": session_id},
        headers=headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# Greetings & off-topic guardrails
# ---------------------------------------------------------------------------


def test_greetings_and_small_talk_work_without_rag():
    for msg in ("hello", "Hi!", "how are you?", "I am good how about you?", "thank you"):
        body = _ask(msg)
        assert body["route_type"] == "public"
        assert body["refused"] is False
        assert body["citations"] == []
        assert "could not find" not in body["answer"].lower()


def test_mixed_greeting_with_off_topic_is_blocked():
    body = _ask("hello, what's the weather today?")
    assert body["route_type"] == "public"
    assert body["citations"] == []
    assert "could not find" in body["answer"].lower()


def test_off_topic_queries_blocked_by_guardrail():
    for q in (
        "what's the weather today",
        "play gayatri mantra",
        "can you update about traffic today",
    ):
        body = _ask(q)
        assert body["route_type"] == "public", q
        assert body["citations"] == [], q
        assert "could not find" in body["answer"].lower(), q


# ---------------------------------------------------------------------------
# Date-aware latest meeting & document updates
# ---------------------------------------------------------------------------


def test_latest_meeting_updates_cites_newest_agm():
    body = _ask("What are the latest meeting updates?")
    assert body["route_type"] == "public"
    assert body["refused"] is False
    titles = [c["title"] for c in body["citations"]]
    assert "AGM Minutes June 2026" in titles


def test_june_2026_agm_decisions_retrieved():
    body = _ask("What did the June 2026 AGM decide?")
    assert body["route_type"] == "public"
    titles = [c["title"] for c in body["citations"]]
    assert "AGM Minutes June 2026" in titles
    assert "could not find" not in body["answer"].lower()


def test_latest_document_updates_cites_recent_docs():
    body = _ask("What are the latest updates to the documents?")
    assert body["route_type"] == "public"
    assert len(body["citations"]) >= 1
    assert "could not find" not in body["answer"].lower()


# ---------------------------------------------------------------------------
# Meeting request routing, RBAC, lifecycle, and notifications
# ---------------------------------------------------------------------------


def test_router_meeting_request_vs_public_agm():
    assert classify("I want to request a meeting with the committee").route is Route.PRIVATE
    assert classify("What is the status of my meeting request?").route is Route.PRIVATE
    assert classify("Show flat 302's meeting request").route is Route.REFUSED
    assert classify("What are the latest meeting updates?").route is Route.PUBLIC


def test_meeting_endpoints_rbac():
    assert client.get("/me/meetings").status_code == 401
    assert client.get("/admin/meetings").status_code == 401

    res_hdrs = _headers(_login(RESIDENT_101_EMAIL))
    assert client.get("/admin/meetings", headers=res_hdrs).status_code == 403
    assert client.post("/admin/meetings/1/reject", json={"reason": "no"}, headers=res_hdrs).status_code == 403

    adm_hdrs = _headers(_login(ADMIN_EMAIL))
    assert client.get("/me/meetings", headers=adm_hdrs).status_code == 404


def test_anonymous_meeting_request_in_chat_refused():
    body = _ask("I want to request a meeting with the committee about parking")
    assert body["refused"] is True
    assert body["route_type"] == "refused"


def test_chat_meeting_multiturn_and_admin_accept_with_required_datetime():
    res_token = _login(RESIDENT_101_EMAIL)
    adm_hdrs = _headers(_login(ADMIN_EMAIL))
    created_ids: list[int] = []
    try:
        # Turn 1: vague request prompts for topic/reason
        t1 = _ask("I want to request a meeting with the committee", res_token, session_id="mtg-multi-1")
        assert t1["route_type"] == "private"
        assert "what the meeting is about" in t1["answer"].lower()

        # Turn 2: supply topic/reason (no date/time)
        before_outbox = len(_outbox_entries())
        t2 = _ask(
            "Water tank leakage near flat 101 needs urgent repair",
            res_token,
            session_id="mtg-multi-1",
        )
        assert t2["route_type"] == "private"
        assert "submitted to the committee" in t2["answer"].lower()

        # Committee notified in outbox
        entries = _outbox_entries()
        assert len(entries) > before_outbox
        assert any("Water tank leakage" in e["body"] for e in entries[before_outbox:])

        my_list = client.get("/me/meetings", headers=_headers(res_token)).json()
        req = my_list[0]
        created_ids.append(req["id"])
        assert req["status"] == "pending"
        assert req["flat_no"] == "101"

        # Accepting without date/time must fail (422) because committee must specify date & time
        bad_accept = client.post(
            f"/admin/meetings/{req['id']}/accept",
            json={"duration_minutes": 30},
            headers=adm_hdrs,
        )
        assert bad_accept.status_code == 422

        # Committee accepts with date, time, and duration -> member notified
        before_accept_outbox = len(_outbox_entries())
        ok_accept = client.post(
            f"/admin/meetings/{req['id']}/accept",
            json={"scheduled_date": "2026-12-15", "scheduled_time": "6:00 PM", "duration_minutes": 45},
            headers=adm_hdrs,
        )
        assert ok_accept.status_code == 200
        accepted = ok_accept.json()
        assert accepted["status"] == "accepted"
        assert accepted["scheduled_date"] == "2026-12-15"
        assert accepted["scheduled_time"] == "6:00 PM"
        assert accepted["duration_minutes"] == 45

        member_mail = _outbox_entries()[before_accept_outbox:]
        assert any(
            e["to"] == RESIDENT_101_EMAIL
            and "2026-12-15" in e["body"]
            and "6:00 PM" in e["body"]
            and "45 minutes" in e["body"]
            for e in member_mail
        )

        # Resident checks status via chat
        st = _ask("What is the status of my meeting request?", res_token, session_id="mtg-status-1")
        assert st["route_type"] == "private"
        assert "accepted" in st["answer"].lower()
        assert "2026-12-15" in st["answer"]
        assert "45 mins" in st["answer"]
    finally:
        for mid in created_ids:
            client.delete(f"/admin/meetings/{mid}", headers=adm_hdrs)


def test_meeting_preferred_datetime_modified_and_rejected_and_isolated():
    res101_hdrs = _headers(_login(RESIDENT_101_EMAIL))
    res102_hdrs = _headers(_login(RESIDENT_102_EMAIL))
    adm_hdrs = _headers(_login(ADMIN_EMAIL))
    created_ids: list[int] = []
    try:
        # Flat 101 submits via chat with preferred date & time
        res101_token = res101_hdrs["Authorization"].split()[1]
        chat_sub = _ask(
            "Schedule a meeting with the committee about EV charger installation on 2026-12-20 at 5:00 PM",
            res101_token,
            session_id="mtg-single-1",
        )
        assert chat_sub["route_type"] == "private"
        assert "2026-12-20" in chat_sub["answer"]
        req1 = client.get("/me/meetings", headers=res101_hdrs).json()[0]
        created_ids.append(req1["id"])
        assert req1["preferred_date"] == "2026-12-20"
        assert req1["preferred_time"] == "5:00 PM"

        # Flat 102 cannot see Flat 101's request
        assert all(m["id"] != req1["id"] for m in client.get("/me/meetings", headers=res102_hdrs).json())

        # Committee modifies date & time and accepts
        mod_resp = client.post(
            f"/admin/meetings/{req1['id']}/accept",
            json={"scheduled_date": "2026-12-21", "scheduled_time": "7:00 PM", "duration_minutes": 30},
            headers=adm_hdrs,
        )
        assert mod_resp.status_code == 200
        assert mod_resp.json()["status"] == "modified"

        # Flat 102 creates a request via REST and committee rejects with reason
        create2 = client.post(
            "/me/meetings",
            json={
                "topic": "Terrace party booking",
                "reason": "Want private terrace access",
                "preferred_date": "2026-12-24",
                "preferred_time": "9:00 PM",
            },
            headers=res102_hdrs,
        )
        assert create2.status_code == 201
        req2 = create2.json()
        created_ids.append(req2["id"])

        before_rej = len(_outbox_entries())
        rej_resp = client.post(
            f"/admin/meetings/{req2['id']}/reject",
            json={"reason": "Terrace is closed for maintenance that week."},
            headers=adm_hdrs,
        )
        assert rej_resp.status_code == 200
        assert rej_resp.json()["status"] == "rejected"
        assert "maintenance" in rej_resp.json()["rejection_reason"]

        rej_mails = _outbox_entries()[before_rej:]
        assert any(
            e["to"] == RESIDENT_102_EMAIL and "maintenance" in e["body"]
            for e in rej_mails
        )
    finally:
        for mid in created_ids:
            client.delete(f"/admin/meetings/{mid}", headers=adm_hdrs)
