"""Committee meeting-request service: submit, review (accept/modify/reject), and notify.

Security rules:
  - Resident identity and contact details always come from the authenticated
    user's flat in the workbook, never from free-form text.
  - Requests live in the JSON state store (data/app_state/meeting_requests.json),
    never in vector embeddings.
"""
from __future__ import annotations

from datetime import datetime, timezone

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
    """Accept (or modify date/time and accept) a meeting request and notify the member."""
    req = get_meeting_request(request_id)
    if req is None:
        raise LookupError(f"Meeting request {request_id} not found")

    final_date = (scheduled_date.strip() if scheduled_date else "") or (req.preferred_date or "")
    final_time = (scheduled_time.strip() if scheduled_time else "") or (req.preferred_time or "")

    if not final_date or not final_time:
        raise ValueError("Date and time are required when accepting a meeting request.")
    if duration_minutes <= 0:
        raise ValueError("Duration must be a positive number of minutes.")

    was_modified = bool(
        (req.preferred_date and final_date != req.preferred_date)
        or (req.preferred_time and final_time != req.preferred_time)
    )
    req.status = "modified" if was_modified else "accepted"
    req.scheduled_date = final_date
    req.scheduled_time = final_time
    req.duration_minutes = duration_minutes
    req.rejection_reason = None
    req.reviewed_by = admin.id
    req.reviewed_at = datetime.now(timezone.utc).isoformat()
    update_meeting_request(req)

    if req.resident_email:
        if was_modified:
            status_text = (
                f"accepted with a modified schedule (requested: "
                f"{req.preferred_date or 'not set'} {req.preferred_time or ''})".strip()
            )
            subject = f"Meeting request #{req.id} accepted (updated time) — {final_date} {final_time}"
        else:
            status_text = "accepted"
            subject = f"Meeting request #{req.id} accepted — {final_date} {final_time}"

        body = (
            f"Dear {req.resident_name},\n\n"
            f"Your committee meeting request #{req.id} regarding \"{req.topic}\" has been {status_text}.\n\n"
            f"Confirmed Date: {final_date}\n"
            f"Confirmed Time: {final_time}\n"
            f"Duration: {duration_minutes} minutes\n\n"
            "Regards,\nSociety Committee\n"
        )
        send_email(req.resident_email, subject, body)

    add_audit_log(
        admin.id,
        f"meeting_request_{req.status}",
        f"req_id={req.id} flat={req.flat_no} date={final_date} time={final_time} duration={duration_minutes}m",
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
