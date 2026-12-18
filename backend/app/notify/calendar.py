"""Society office-hours validation, schedule conflict checks, and Google Calendar/Meet client.

Office hours (IST / settings.society_timezone):
  - Weekdays (Mon-Fri): 8:00 PM - 9:00 PM
  - Weekends (Sat-Sun): 11:00 AM - 12:00 PM and 8:00 PM - 9:00 PM

Google Calendar integration uses OAuth 2.0 (google_client_secret.json +
google_calendar_token.json) over httpx — no extra Google SDK required. When
OAuth files are not yet present, office-hours validation and local overlap
checks still run, and calendar creation degrades gracefully to "not_configured".
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx

from app.config.settings import get_settings
from app.statestore import list_meeting_requests

OFFICE_HOURS_TEXT = (
    "Society office hours are Mon-Fri 8:00 PM-9:00 PM, "
    "and Sat-Sun 11:00 AM-12:00 PM & 8:00 PM-9:00 PM."
)

_WEEKDAY_WINDOWS = [(time(20, 0), time(21, 0))]
_WEEKEND_WINDOWS = [(time(11, 0), time(12, 0)), (time(20, 0), time(21, 0))]

_WEEKDAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
}


class OfficeHoursError(ValueError):
    """Raised when a requested/scheduled slot falls outside society office hours."""


class SlotConflictError(ValueError):
    """Raised when a slot overlaps an existing meeting or busy calendar block."""


class CalendarUnavailableError(RuntimeError):
    """Raised when Google Calendar is enabled but freeBusy cannot be verified."""


def _society_tz() -> tzinfo:
    tz_name = get_settings().society_timezone
    try:
        return ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        return timezone(timedelta(hours=5, minutes=30))


def _parse_date_str(raw: str) -> date:
    s = raw.strip()
    low = s.lower()
    today = datetime.now(_society_tz()).date()
    if low == "today":
        return today
    if low == "tomorrow":
        return today + timedelta(days=1)
    if low.startswith("next "):
        day_name = low[5:].strip()
        if day_name in _WEEKDAYS:
            delta = (_WEEKDAYS[day_name] - today.weekday()) % 7 or 7
            return today + timedelta(days=delta)

    # Compact DDMMYY (e.g. 201226 -> 2026-12-20)
    if re.fullmatch(r"\d{6}", s):
        return datetime.strptime(s, "%d%m%y").date()

    clean = re.sub(r",", "", s)
    for fmt in (
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d %b %Y",
        "%d %B %Y",
        "%b %d %Y",
        "%B %d %Y",
    ):
        try:
            return datetime.strptime(clean, fmt).date()
        except ValueError:
            continue

    for fmt in ("%d %b", "%d %B", "%b %d", "%B %d"):
        try:
            parsed = datetime.strptime(clean, fmt).date()
            return parsed.replace(year=today.year)
        except ValueError:
            continue

    raise ValueError(f"Could not understand date {raw!r}. Use YYYY-MM-DD (e.g. 2026-12-10).")


def _parse_time_str(raw: str) -> time:
    s = re.sub(r"\s+", " ", raw.strip().upper())
    s = re.sub(r"(\d)(AM|PM)$", r"\1 \2", s)
    for fmt in ("%I:%M %p", "%I %p", "%H:%M"):
        try:
            return datetime.strptime(s, fmt).time()
        except ValueError:
            continue
    raise ValueError(f"Could not understand time {raw!r}. Use e.g. 8:00 PM or 11:30 AM.")


def _format_time_label(t: time) -> str:
    hour = t.hour % 12 or 12
    ampm = "AM" if t.hour < 12 else "PM"
    return f"{hour}:{t.minute:02d} {ampm}"


def parse_slot(
    date_str: str,
    time_str: str,
    duration_minutes: int = 30,
) -> tuple[datetime, datetime, str, str]:
    """Parse date + time into timezone-aware (start, end, YYYY-MM-DD, '8:00 PM')."""
    if duration_minutes <= 0:
        raise ValueError("Duration must be a positive number of minutes.")
    d = _parse_date_str(date_str)
    t = _parse_time_str(time_str)
    tz = _society_tz()
    start_dt = datetime.combine(d, t, tzinfo=tz)
    end_dt = start_dt + timedelta(minutes=duration_minutes)
    return start_dt, end_dt, d.isoformat(), _format_time_label(t)


def validate_office_hours(start_dt: datetime, duration_minutes: int) -> None:
    """Verify [start_dt, start_dt + duration] fits inside society office hours."""
    end_dt = start_dt + timedelta(minutes=duration_minutes)
    windows = _WEEKEND_WINDOWS if start_dt.weekday() >= 5 else _WEEKDAY_WINDOWS
    if end_dt.date() != start_dt.date():
        raise OfficeHoursError(f"Meeting extends past midnight. {OFFICE_HOURS_TEXT}")

    s_time = start_dt.time()
    e_time = end_dt.time()
    for w_start, w_end in windows:
        if s_time >= w_start and e_time <= w_end:
            return

    raise OfficeHoursError(
        f"{start_dt.strftime('%a %Y-%m-%d')} {_format_time_label(s_time)} for "
        f"{duration_minutes} mins is outside society office hours. {OFFICE_HOURS_TEXT}"
    )


# ---------------------------------------------------------------------------
# Google Calendar OAuth 2.0 REST helpers
# ---------------------------------------------------------------------------


def is_google_calendar_configured() -> bool:
    s = get_settings()
    return (
        s.google_calendar_enabled
        and s.google_client_secret_path.exists()
        and s.google_token_path.exists()
    )


def _read_client_credentials(secret_path: Path) -> tuple[str, str, str]:
    raw = json.loads(secret_path.read_text(encoding="utf-8"))
    block = raw.get("installed") or raw.get("web") or raw
    return (
        block["client_id"],
        block["client_secret"],
        block.get("token_uri", "https://oauth2.googleapis.com/token"),
    )


def _get_access_token() -> str:
    s = get_settings()
    token_path = s.google_token_path
    token_data = json.loads(token_path.read_text(encoding="utf-8"))

    now_ts = datetime.now(timezone.utc).timestamp()
    if token_data.get("access_token") and float(token_data.get("expires_at", 0)) > now_ts + 60:
        return token_data["access_token"]

    refresh_token = token_data.get("refresh_token")
    if not refresh_token:
        raise RuntimeError("Google Calendar token missing refresh_token; re-run scripts/setup_google_calendar.py")

    client_id, client_secret, token_uri = _read_client_credentials(s.google_client_secret_path)
    resp = httpx.post(
        token_uri,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=20.0,
    )
    resp.raise_for_status()
    refreshed = resp.json()
    token_data["access_token"] = refreshed["access_token"]
    token_data["expires_at"] = now_ts + int(refreshed.get("expires_in", 3600))
    if refreshed.get("refresh_token"):
        token_data["refresh_token"] = refreshed["refresh_token"]
    token_path.write_text(json.dumps(token_data, indent=2), encoding="utf-8")
    return token_data["access_token"]


def _google_freebusy(start_dt: datetime, end_dt: datetime) -> list[tuple[datetime, datetime]]:
    """Return busy intervals from Google Calendar freeBusy API."""
    s = get_settings()
    cal_id = s.google_calendar_id or "primary"
    token = _get_access_token()
    resp = httpx.post(
        "https://www.googleapis.com/calendar/v3/freeBusy",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        json={
            "timeMin": start_dt.isoformat(),
            "timeMax": end_dt.isoformat(),
            "timeZone": s.society_timezone,
            "items": [{"id": cal_id}],
        },
        timeout=20.0,
    )
    resp.raise_for_status()
    cal_info = resp.json().get("calendars", {}).get(cal_id, {})
    intervals: list[tuple[datetime, datetime]] = []
    for item in cal_info.get("busy", []):
        b_start = datetime.fromisoformat(item["start"].replace("Z", "+00:00"))
        b_end = datetime.fromisoformat(item["end"].replace("Z", "+00:00"))
        intervals.append((b_start, b_end))
    return intervals


# ---------------------------------------------------------------------------
# Public schedule validation & event creation API
# ---------------------------------------------------------------------------


def check_availability(
    start_dt: datetime,
    end_dt: datetime,
    *,
    exclude_request_id: int | None = None,
) -> None:
    """Verify no local or Google Calendar conflict overlaps [start_dt, end_dt)."""
    for existing in list_meeting_requests():
        if existing.id == exclude_request_id:
            continue
        if existing.status not in ("accepted", "modified", "calendar_pending"):
            continue
        if not existing.scheduled_date or not existing.scheduled_time:
            continue
        try:
            b_start, b_end, _, _ = parse_slot(
                existing.scheduled_date,
                existing.scheduled_time,
                existing.duration_minutes or 30,
            )
        except ValueError:
            continue
        if start_dt < b_end and end_dt > b_start:
            raise SlotConflictError(
                f"Slot conflicts with an already scheduled meeting on "
                f"{existing.scheduled_date} at {existing.scheduled_time} "
                f"({existing.duration_minutes or 30} mins). Please choose another office-hours slot."
            )

    if is_google_calendar_configured():
        try:
            busy_list = _google_freebusy(start_dt, end_dt)
        except Exception as exc:
            raise CalendarUnavailableError(
                "Could not verify society Google Calendar availability right now. Please retry shortly."
            ) from exc
        for b_start, b_end in busy_list:
            if start_dt < b_end and end_dt > b_start:
                raise SlotConflictError(
                    "The society Google Calendar is already busy during that slot. "
                    "Please choose another office-hours slot."
                )


def create_calendar_meeting(
    *,
    request_id: int,
    flat_no: str,
    resident_name: str,
    resident_email: str,
    topic: str,
    reason: str,
    start_dt: datetime,
    end_dt: datetime,
) -> dict[str, Any]:
    """Create a Google Calendar event with a Google Meet link for the scheduled slot."""
    if not is_google_calendar_configured():
        return {"status": "not_configured", "event_id": None, "meet_link": None}

    s = get_settings()
    cal_id = s.google_calendar_id or "primary"
    try:
        token = _get_access_token()
        payload: dict[str, Any] = {
            "summary": f"Society Committee Meeting — Flat {flat_no}: {topic}",
            "description": (
                f"Resident: {resident_name} (Flat {flat_no})\n"
                f"Topic: {topic}\n"
                f"Reason: {reason}"
            ),
            "start": {"dateTime": start_dt.isoformat(), "timeZone": s.society_timezone},
            "end": {"dateTime": end_dt.isoformat(), "timeZone": s.society_timezone},
            "conferenceData": {
                "createRequest": {
                    "requestId": f"soc-mtg-{request_id}-{uuid.uuid4().hex[:8]}",
                    "conferenceSolutionKey": {"type": "hangoutsMeet"},
                }
            },
        }
        if resident_email and "@" in resident_email:
            payload["attendees"] = [{"email": resident_email}]

        resp = httpx.post(
            f"https://www.googleapis.com/calendar/v3/calendars/{cal_id}/events",
            params={"conferenceDataVersion": "1", "sendUpdates": "all"},
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json=payload,
            timeout=25.0,
        )
        resp.raise_for_status()
        data = resp.json()
        meet_link = data.get("hangoutLink")
        if not meet_link:
            for ep in data.get("conferenceData", {}).get("entryPoints", []):
                if ep.get("entryPointType") == "video" and ep.get("uri"):
                    meet_link = ep["uri"]
                    break
        return {
            "status": "created",
            "event_id": data.get("id"),
            "meet_link": meet_link,
        }
    except Exception:
        return {"status": "failed", "event_id": None, "meet_link": None}
