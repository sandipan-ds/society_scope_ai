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


def test_committee_contacts_and_water_seepage_queries():
    assert classify("whom shall I contact on water seepage through my flat wall?").route is Route.PUBLIC
    assert classify("what is my flat number?").route is Route.PRIVATE

    chair = _ask("what is the chairman name?")
    assert chair["route_type"] == "public"
    assert "Sandipan Dutta" in chair["answer"]
    assert "sandipanarnab@hotmail.com" in chair["answer"]

    sec = _ask("who is the secretary and what is her email?")
    assert sec["route_type"] == "public"
    assert "Manisha Dutta" in sec["answer"]
    assert "manishadutta1805@gmail.com" in sec["answer"]

    seep1 = _ask("whom shall I contact on water seepage through my flat wall?")
    assert seep1["route_type"] == "public"
    assert seep1["refused"] is False
    assert "Manisha Dutta" in seep1["answer"] or "Sandipan Dutta" in seep1["answer"]

    seep2 = _ask("I have water seepage problem, how shall I reach the committee on that?")
    assert seep2["route_type"] == "public"
    assert "manishadutta1805@gmail.com" in seep2["answer"]
    assert "sandipanarnab@hotmail.com" in seep2["answer"]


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


def test_pivoting_from_pending_meeting_to_dues_or_hybrid_does_not_create_meeting():
    res_token = _login(RESIDENT_101_EMAIL)
    adm_hdrs = _headers(_login(ADMIN_EMAIL))
    before = client.get("/me/meetings", headers=_headers(res_token)).json()
    created_ids: list[int] = []
    try:
        # Start a vague meeting request (enters pending follow-up state)
        p1 = _ask("I want to request a meeting with the committee", res_token, session_id="pivot-test-1")
        assert p1["route_type"] == "private"
        assert "what the meeting is about" in p1["answer"].lower()

        # Pivot directly to dues without typing 'cancel' -> answers dues AND asks whether to continue meeting
        dues = _ask("What are my outstanding dues?", res_token, session_id="pivot-test-1")
        assert dues["route_type"] == "private"
        assert "submitted to the committee" not in dues["answer"].lower()
        assert "101" in dues["answer"]
        assert "request a committee meeting earlier" in dues["answer"].lower()

        # Reply "yes" -> resumes the meeting prompt, then submit details
        resumed = _ask("yes", res_token, session_id="pivot-test-1")
        assert "what the meeting is about" in resumed["answer"].lower()
        sub = _ask("Lift intercom repair needed urgently", res_token, session_id="pivot-test-1")
        assert "submitted to the committee" in sub["answer"].lower()
        after_sub = client.get("/me/meetings", headers=_headers(res_token)).json()
        assert len(after_sub) == len(before) + 1
        created_ids.append(after_sub[0]["id"])

        # Pivot to a hybrid question, then dismiss with "no"
        _ask("I want to request a meeting with the committee", res_token, session_id="pivot-test-2")
        hyb = _ask("What is my late fee and what rule defines it?", res_token, session_id="pivot-test-2")
        assert hyb["route_type"] == "hybrid"
        assert "Your account:" in hyb["answer"]
        assert "request a committee meeting earlier" in hyb["answer"].lower()
        dismissed = _ask("no", res_token, session_id="pivot-test-2")
        assert "cancelled" in dismissed["answer"].lower()

        after = client.get("/me/meetings", headers=_headers(res_token)).json()
        assert len(after) == len(before) + 1
    finally:
        for mid in created_ids:
            client.delete(f"/admin/meetings/{mid}", headers=adm_hdrs)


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

        # Committee accepts with a valid weekday office-hours slot (2026-12-15 Tue 8:00 PM)
        before_accept_outbox = len(_outbox_entries())
        ok_accept = client.post(
            f"/admin/meetings/{req['id']}/accept",
            json={"scheduled_date": "2026-12-15", "scheduled_time": "8:00 PM", "duration_minutes": 45},
            headers=adm_hdrs,
        )
        assert ok_accept.status_code == 200
        accepted = ok_accept.json()
        assert accepted["status"] == "accepted"
        assert accepted["scheduled_date"] == "2026-12-15"
        assert accepted["scheduled_time"] == "8:00 PM"
        assert accepted["duration_minutes"] == 45

        member_mail = _outbox_entries()[before_accept_outbox:]
        assert any(
            e["to"] == RESIDENT_101_EMAIL
            and "2026-12-15" in e["body"]
            and "8:00 PM" in e["body"]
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
        # Flat 101 submits via chat with valid Sunday morning office-hours slot
        res101_token = res101_hdrs["Authorization"].split()[1]
        chat_sub = _ask(
            "Schedule a meeting with the committee about EV charger installation on 2026-12-20 at 11:00 AM",
            res101_token,
            session_id="mtg-single-1",
        )
        assert chat_sub["route_type"] == "private"
        assert "2026-12-20" in chat_sub["answer"]
        req1 = client.get("/me/meetings", headers=res101_hdrs).json()[0]
        created_ids.append(req1["id"])
        assert req1["preferred_date"] == "2026-12-20"
        assert req1["preferred_time"] == "11:00 AM"

        # Flat 102 cannot see Flat 101's request
        assert all(m["id"] != req1["id"] for m in client.get("/me/meetings", headers=res102_hdrs).json())

        # Committee modifies date & time to Monday evening office hours and accepts
        mod_resp = client.post(
            f"/admin/meetings/{req1['id']}/accept",
            json={"scheduled_date": "2026-12-21", "scheduled_time": "8:30 PM", "duration_minutes": 30},
            headers=adm_hdrs,
        )
        assert mod_resp.status_code == 200
        assert mod_resp.json()["status"] == "modified"

        # Flat 102 creates a request via REST (valid Saturday evening) and committee rejects with reason
        create2 = client.post(
            "/me/meetings",
            json={
                "topic": "Terrace party booking",
                "reason": "Want private terrace access",
                "preferred_date": "2026-12-26",
                "preferred_time": "8:00 PM",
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


def test_office_hours_conflict_checks_and_google_meet_creation():
    from unittest.mock import patch
    from app.notify import calendar as cal

    res101_hdrs = _headers(_login(RESIDENT_101_EMAIL))
    res102_hdrs = _headers(_login(RESIDENT_102_EMAIL))
    adm_hdrs = _headers(_login(ADMIN_EMAIL))
    created_ids: list[int] = []
    try:
        # 1) Outside weekday office hours (6 PM Tue) -> 422
        bad_pref = client.post(
            "/me/meetings",
            json={
                "topic": "Parking issue",
                "reason": "Need slot check",
                "preferred_date": "2026-12-22",
                "preferred_time": "6:00 PM",
            },
            headers=res101_hdrs,
        )
        assert bad_pref.status_code == 422
        assert "office hours" in bad_pref.json()["detail"].lower()

        # 2) Valid request without time, then admin tries 8:45 PM for 30 mins (spills past 9 PM) -> 422
        r1 = client.post(
            "/me/meetings",
            json={"topic": "Water tank valve", "reason": "Pressure low"},
            headers=res101_hdrs,
        ).json()
        created_ids.append(r1["id"])

        spill = client.post(
            f"/admin/meetings/{r1['id']}/accept",
            json={"scheduled_date": "2026-12-22", "scheduled_time": "8:45 PM", "duration_minutes": 30},
            headers=adm_hdrs,
        )
        assert spill.status_code == 422

        # 3) Mock Google Calendar free (empty busy list) + Meet link creation
        with patch.object(cal, "is_google_calendar_configured", return_value=True), \
             patch.object(cal, "_google_freebusy", return_value=[]), \
             patch.object(cal, "_get_access_token", return_value="fake-token"), \
             patch.object(cal.httpx, "post") as mock_post:
            mock_post.return_value.raise_for_status.return_value = None
            mock_post.return_value.json.return_value = {
                "id": "gcal-evt-99",
                "hangoutLink": "https://meet.google.com/abc-defg-hij",
            }
            before_mail = len(_outbox_entries())
            acc = client.post(
                f"/admin/meetings/{r1['id']}/accept",
                json={"scheduled_date": "2026-12-22", "scheduled_time": "8:00 PM", "duration_minutes": 30},
                headers=adm_hdrs,
            )
            assert acc.status_code == 200
            body = acc.json()
            assert body["calendar_status"] == "created"
            assert body["calendar_event_id"] == "gcal-evt-99"
            assert body["meet_link"] == "https://meet.google.com/abc-defg-hij"
            assert any("https://meet.google.com/abc-defg-hij" in e["body"] for e in _outbox_entries()[before_mail:])

        # 4) Second resident requesting overlapping slot (8:15 PM on 2026-12-22) -> 409 Conflict
        conflict_req = client.post(
            "/me/meetings",
            json={
                "topic": "Garden light",
                "reason": "Broken pole",
                "preferred_date": "2026-12-22",
                "preferred_time": "8:15 PM",
            },
            headers=res102_hdrs,
        )
        assert conflict_req.status_code == 409

        # 5) Requesting a free weekend slot (Sat 2026-12-26 11:00 AM), but Google Calendar reports busy -> 409
        r2 = client.post(
            "/me/meetings",
            json={"topic": "Intercom", "reason": "Not ringing"},
            headers=res102_hdrs,
        ).json()
        created_ids.append(r2["id"])

        b_start, b_end, _, _ = cal.parse_slot("2026-12-26", "11:00 AM", 30)
        with patch.object(cal, "is_google_calendar_configured", return_value=True), \
             patch.object(cal, "_google_freebusy", return_value=[(b_start, b_end)]):
            busy_resp = client.post(
                f"/admin/meetings/{r2['id']}/accept",
                json={"scheduled_date": "2026-12-26", "scheduled_time": "11:00 AM", "duration_minutes": 30},
                headers=adm_hdrs,
            )
            assert busy_resp.status_code == 409
    finally:
        for mid in created_ids:
            client.delete(f"/admin/meetings/{mid}", headers=adm_hdrs)
