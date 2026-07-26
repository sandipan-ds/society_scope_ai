"""Tests for the notification flow: member self-service intents, the admin
broadcast endpoint, RBAC, and the dev outbox."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.testclient import TestClient

from app.config.settings import get_settings
from app.main import app

client = TestClient(app)

RESIDENT_104_EMAIL = "shreya_sisodia@demogmail.com"
RESIDENT_104_PHONE = None  # resolved from workbook in the test


def _login(email: str, password: str = "replace-on-first-login") -> str:
    resp = client.post("/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


def _auth(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


def _outbox_entries() -> list[dict]:
    path = get_settings().app_state_path / "outbox.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


# ---------------------------------------------------------------------------
# Member self-service via chat
# ---------------------------------------------------------------------------


def test_email_me_my_dues_sends_to_own_email():
    token = _login(RESIDENT_104_EMAIL)
    before = len(_outbox_entries())
    resp = client.post("/chat/query", json={"query": "Email me my dues"}, headers=_auth(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["route_type"] == "private"
    assert "sent" in body["answer"].lower()
    assert RESIDENT_104_EMAIL in body["answer"]

    entries = _outbox_entries()
    assert len(entries) == before + 1
    entry = entries[-1]
    assert entry["channel"] == "email"
    assert entry["to"] == RESIDENT_104_EMAIL
    assert "19500" in entry["body"]  # flat 104 outstanding total


def test_sms_me_my_fines_sends_to_own_phone():
    from app.workbook import get_resident_by_flat

    resident = get_resident_by_flat("104")
    token = _login(RESIDENT_104_EMAIL)
    before = len(_outbox_entries())
    resp = client.post("/chat/query", json={"query": "SMS me my fines"}, headers=_auth(token))
    assert resp.status_code == 200
    body = resp.json()
    assert body["route_type"] == "private"
    assert "sent" in body["answer"].lower()

    entries = _outbox_entries()
    assert len(entries) == before + 1
    entry = entries[-1]
    assert entry["channel"] == "sms"
    assert entry["to"] == resident.phone
    assert "500" in entry["body"]  # flat 104 unpaid fines total


def test_notify_requires_login():
    resp = client.post("/chat/query", json={"query": "Email me my dues"})
    assert resp.status_code == 200
    assert resp.json()["refused"] is True


# ---------------------------------------------------------------------------
# Admin broadcast
# ---------------------------------------------------------------------------


def test_admin_broadcast_sends_per_member_reminders():
    """Broadcast is scoped to the CURRENT month: only members whose current
    month's charge is not marked paid in the Payments sheet get a reminder."""
    from datetime import date

    from app.workbook import get_month_charge, get_residents

    month_idx = date.today().month - 1
    expected_flats = {
        r.flat_no
        for r in get_residents()
        if (c := get_month_charge(r.flat_no, month_idx)) is not None and c.status != "paid"
    }
    assert expected_flats, "test expects at least one flat unpaid this month"

    token = _login("admin1@society.in")
    before = len(_outbox_entries())
    resp = client.post("/admin/notify/reminders", headers=_auth(token))
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["sent"] == len(expected_flats)
    assert body["sent"] + body["skipped"] == len(get_residents())

    new_entries = _outbox_entries()[before:]
    assert len(new_entries) == len(expected_flats)
    # Every send went to the member's own registered email.
    own_emails = {r.email for r in get_residents()}
    assert all(e["to"] in own_emails for e in new_entries)
    assert all(e["channel"] == "email" for e in new_entries)


def test_broadcast_requires_admin():
    token = _login(RESIDENT_104_EMAIL)
    resp = client.post("/admin/notify/reminders", headers=_auth(token))
    assert resp.status_code == 403
    assert client.post("/admin/notify/reminders").status_code == 401
