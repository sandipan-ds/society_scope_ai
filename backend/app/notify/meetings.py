"""Committee meeting-request service: submit, review (accept/modify/reject), and notify.

Security rules:
  - Resident identity and contact details always come from the authenticated
    user's flat in the workbook, never from free-form text.
  - Requests live in the JSON state store (data/app_state/meeting_requests.json),
    never in vector embeddings.
  - Accepted/preferred slots are validated against society office hours and
    checked for local + Google Calendar conflicts before booking.
"""
from __future__ import annotations

from datetime import datetime, timezone

from app.notify.calendar import (
    check_availability,
    create_calendar_meeting,
    parse_slot,
    validate_office_hours,
)
from app.notify.service import send_email
from app.statestore import (
    StateMeetingRequest,
    add_audit_log,
    create_meeting_request,
    get_meeting_request,
    list_users,
    update_meeting_request,
)
from app.workbook import WorkbookUser, get_resident_by_flat


def submit_meeting_request(
    user: WorkbookUser,
    *,
    topic: str,
    reason: str,
    preferred_date: str | None = None,
    preferred_time: str | None = None,
) -> StateMeetingRequest:
    """Create a meeting request for `user.flat_no` and notify committee admins."""
    if not user.flat_no:
        raise ValueError("Only residents linked to a flat can request a committee meeting.")

    resident = get_resident_by_flat(user.flat_no)
    if resident is None:
        raise ValueError(f"Resident record not found for flat {user.flat_no}.")

    clean_topic = topic.strip()[:200]
    clean_reason = reason.strip()[:1000]
    pref_date = preferred_date.strip() if preferred_date and preferred_date.strip() else None
    pref_time = preferred_time.strip() if preferred_time and preferred_time.strip() else None

    if pref_date and pref_time:
        start_dt, end_dt, norm_date, norm_time = parse_slot(pref_date, pref_time, duration_minutes=30)
        validate_office_hours(start_dt, 30)
        check_availability(start_dt, end_dt)
        pref_date, pref_time = norm_date, norm_time

    req = create_meeting_request(
        flat_no=resident.flat_no,
        resident_name=resident.resident_name,
        resident_email=resident.email,
        resident_phone=resident.phone,
        topic=clean_topic,
        reason=clean_reason,
        preferred_date=pref_date,
        preferred_time=pref_time,
    )

    pref_line = (
        f"Preferred slot: {pref_date or 'flexible'} {pref_time or ''}".strip()
        if (pref_date or pref_time)
        else "Preferred slot: not specified (committee to assign date & time)"
    )
    body = (
        f"New committee meeting request #{req.id}\n\n"
        f"Resident: {resident.resident_name} (Flat {resident.flat_no})\n"
        f"Topic: {clean_topic}\n"
        f"Reason: {clean_reason}\n"
        f"{pref_line}\n\n"
        "Please review and accept (with date, time, and duration) or reject in the admin console."
    )
    for admin in list_users():
        if admin.role == "admin" and admin.is_active and admin.email:
            send_email(admin.email, f"Meeting request #{req.id} from Flat {resident.flat_no}", body)

    add_audit_log(user.id, "meeting_request_create", f"req_id={req.id} flat={resident.flat_no}")
    return req


def accept_meeting_request(
    admin: WorkbookUser,
    request_id: int,
    *,
    scheduled_date: str | None = None,
    scheduled_time: str | None = None,
    duration_minutes: int = 30,
) -> StateMeetingRequest:
    """Validate office hours & schedule, create Google Calendar/Meet entry, and notify member."""
    req = get_meeting_request(request_id)
    if req is None:
        raise LookupError(f"Meeting request {request_id} not found")

    raw_date = (scheduled_date.strip() if scheduled_date else "") or (req.preferred_date or "")
    raw_time = (scheduled_time.strip() if scheduled_time else "") or (req.preferred_time or "")

    if not raw_date or not raw_time:
        raise ValueError("Date and time are required when accepting a meeting request.")

    start_dt, end_dt, final_date, final_time = parse_slot(raw_date, raw_time, duration_minutes)

    # Idempotency: repeated confirmation for the same confirmed slot is a no-op.
    if (
        req.status in ("accepted", "modified")
        and req.scheduled_date == final_date
        and req.scheduled_time == final_time
        and (req.duration_minutes or 30) == duration_minutes
    ):
        return req

    validate_office_hours(start_dt, duration_minutes)
    check_availability(start_dt, end_dt, exclude_request_id=req.id)

    was_modified = False
    if req.preferred_date and req.preferred_time:
        try:
            _, _, pref_norm_date, pref_norm_time = parse_slot(req.preferred_date, req.preferred_time, duration_minutes)
            was_modified = (final_date != pref_norm_date) or (final_time != pref_norm_time)
        except ValueError:
            was_modified = (final_date != req.preferred_date) or (final_time != req.preferred_time)
    elif req.preferred_date:
        was_modified = final_date != req.preferred_date
    elif req.preferred_time:
        was_modified = final_time != req.preferred_time

    cal_result = create_calendar_meeting(
        request_id=req.id,
        flat_no=req.flat_no,
        resident_name=req.resident_name,
        resident_email=req.resident_email,
        topic=req.topic,
        reason=req.reason,
        start_dt=start_dt,
        end_dt=end_dt,
    )

    cal_status = cal_result.get("status")
    cal_failed = cal_status == "failed"

    req.status = "calendar_pending" if cal_failed else ("modified" if was_modified else "accepted")
    req.scheduled_date = final_date
    req.scheduled_time = final_time
    req.duration_minutes = duration_minutes
    req.rejection_reason = None
    req.calendar_status = cal_status
    req.calendar_event_id = cal_result.get("event_id")
    req.meet_link = cal_result.get("meet_link")
    req.reviewed_by = admin.id
    req.reviewed_at = datetime.now(timezone.utc).isoformat()
    update_meeting_request(req)

    if req.resident_email and not cal_failed:
        if was_modified:
            status_text = (
                f"accepted with a modified schedule (requested: "
                f"{req.preferred_date or 'not set'} {req.preferred_time or ''})".strip()
            )
            subject = f"Meeting request #{req.id} accepted (updated time) — {final_date} {final_time}"
        else:
            status_text = "accepted"
            subject = f"Meeting request #{req.id} accepted — {final_date} {final_time}"

        meet_line = f"Google Meet Link: {req.meet_link}\n" if req.meet_link else ""
        body = (
            f"Dear {req.resident_name},\n\n"
            f"Your committee meeting request #{req.id} regarding \"{req.topic}\" has been {status_text}.\n\n"
            f"Confirmed Date: {final_date}\n"
            f"Confirmed Time: {final_time}\n"
            f"Duration: {duration_minutes} minutes\n"
            f"{meet_line}\n"
            "Regards,\nSociety Committee\n"
        )
        send_email(req.resident_email, subject, body)

    add_audit_log(
        admin.id,
        f"meeting_request_{req.status}",
        f"req_id={req.id} flat={req.flat_no} date={final_date} time={final_time} duration={duration_minutes}m cal={req.calendar_status}",
    )
    return req


def reject_meeting_request(
    admin: WorkbookUser,
    request_id: int,
    *,
    reason: str | None = None,
) -> StateMeetingRequest:
    """Reject a meeting request with an optional committee reason and notify the member."""
    req = get_meeting_request(request_id)
    if req is None:
        raise LookupError(f"Meeting request {request_id} not found")

    clean_reason = reason.strip()[:500] if reason and reason.strip() else None
    req.status = "rejected"
    req.rejection_reason = clean_reason
    req.reviewed_by = admin.id
    req.reviewed_at = datetime.now(timezone.utc).isoformat()
    update_meeting_request(req)

    if req.resident_email:
        reason_line = f"Reason: {clean_reason}\n\n" if clean_reason else ""
        body = (
            f"Dear {req.resident_name},\n\n"
            f"Your committee meeting request #{req.id} regarding \"{req.topic}\" could not be approved.\n\n"
            f"{reason_line}"
            "Regards,\nSociety Committee\n"
        )
        send_email(req.resident_email, f"Meeting request #{req.id} rejected", body)

    add_audit_log(admin.id, "meeting_request_rejected", f"req_id={req.id} flat={req.flat_no}")
    return req
