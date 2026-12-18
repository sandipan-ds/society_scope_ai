"""Admin routes: document upload, ingestion jobs, audit logs.

Uses the JSON state store instead of SQL.
"""
from __future__ import annotations

from datetime import date, datetime
import hashlib
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel, Field

from app.auth.dependencies import require_admin
from app.auth.rate_limit import rate_limit
from app.config.settings import get_settings
from app.notify.calendar import CalendarUnavailableError, SlotConflictError
from app.notify.meetings import accept_meeting_request, reject_meeting_request
from app.statestore import (
    StateDocument,
    StateIngestionJob,
    StateMeetingRequest,
    add_audit_log,
    create_document,
    create_ingestion_job,
    delete_document,
    delete_meeting_request,
    get_document,
    list_audit_logs,
    list_documents,
    list_ingestion_jobs,
    list_meeting_requests,
    update_document,
)
from app.workbook import WorkbookUser

router = APIRouter(prefix="/admin", tags=["admin"])

ALLOWED_EXTENSIONS = {".pdf", ".txt", ".md"}
ALLOWED_DOC_TYPES = {"notice", "policy", "agm_minutes", "circular"}

AdminUser = Depends(require_admin)


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------


class DocumentOut(BaseModel):
    id: int
    title: str
    document_type: str
    file_name: str
    issue_date: date
    uploaded_by: int | None
    content_sha256: str | None = None


class IngestionJobOut(BaseModel):
    id: int
    document_id: int
    status: str
    error_message: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime


class AuditLogOut(BaseModel):
    id: int
    user_id: int | None
    action: str
    details: str | None
    created_at: datetime


# ---------------------------------------------------------------------------
# Document upload
# ---------------------------------------------------------------------------


@router.post(
    "/documents/upload",
    response_model=DocumentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("upload"))],
)
def upload_document(
    admin: WorkbookUser = AdminUser,
    file: UploadFile = File(...),
    title: str = Form(...),
    document_type: str = Form(...),
    issue_date: date = Form(...),
) -> StateDocument:
    if document_type not in ALLOWED_DOC_TYPES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"document_type must be one of {sorted(ALLOWED_DOC_TYPES)}",
        )

    suffix = Path(file.filename or "").suffix.lower()
    if suffix not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unsupported file type {suffix!r}; allowed: {sorted(ALLOWED_EXTENSIONS)}",
        )

    s = get_settings()
    raw_bytes = file.file.read(s.max_upload_bytes + 1)
    if len(raw_bytes) > s.max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds max allowed size of {s.max_upload_bytes // (1024 * 1024)} MiB",
        )
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Uploaded file is empty",
        )
    if suffix == ".pdf" and not raw_bytes.lstrip().startswith(b"%PDF-"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid PDF signature (file does not start with %PDF-)",
        )
    if suffix in (".txt", ".md") and b"\x00" in raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Binary NUL bytes are not allowed in text/markdown uploads",
        )

    sha256 = hashlib.sha256(raw_bytes).hexdigest()
    s.upload_path.mkdir(parents=True, exist_ok=True)

    doc = create_document(
        title=title,
        document_type=document_type,
        file_name="",  # placeholder until we know the id
        issue_date=issue_date.isoformat(),
        uploaded_by=admin.id,
        content_sha256=sha256,
    )

    stored_name = f"{doc.id}{suffix}"
    dest = s.upload_path / stored_name
    dest.write_bytes(raw_bytes)

    # Update document record with the stored file name.
    doc.file_name = stored_name
    update_document(doc)

    # Every upload creates a pending ingestion job; the pipeline picks it up.
    create_ingestion_job(doc.id)

    add_audit_log(admin.id, "upload_document", f"doc_id={doc.id} title={title!r}")
    return doc


@router.get("/documents", response_model=list[DocumentOut])
def list_docs(admin: WorkbookUser = AdminUser) -> list[StateDocument]:
    return list_documents()


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_doc(document_id: int, admin: WorkbookUser = AdminUser) -> Response:
    doc = get_document(document_id)
    if doc is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    stored = get_settings().upload_path / doc.file_name
    # Remove the document's embeddings too.
    from app.retrieval import vector_store

    vector_store.delete_document_chunks(document_id)
    delete_document(document_id)
    if stored.exists():
        stored.unlink()
    add_audit_log(admin.id, "delete_document", f"doc_id={document_id}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------------------------------------------------------------------------
# Ingestion jobs
# ---------------------------------------------------------------------------


@router.get("/ingestion-jobs", response_model=list[IngestionJobOut])
def list_jobs(admin: WorkbookUser = AdminUser) -> list[StateIngestionJob]:
    return list_ingestion_jobs()


@router.post("/documents/ingest", response_model=list[IngestionJobOut])
def trigger_ingestion(admin: WorkbookUser = AdminUser) -> list[StateIngestionJob]:
    """Process all pending ingestion jobs (extract → chunk → embed → store)."""
    from app.ingestion.pipeline import process_pending_jobs

    jobs = process_pending_jobs()
    add_audit_log(admin.id, "ingest_trigger", f"processed={len(jobs)}")
    return jobs


# ---------------------------------------------------------------------------
# Notifications
# ---------------------------------------------------------------------------


class NotifyResult(BaseModel):
    sent: int
    skipped: int
    channel: str


@router.post("/notify/reminders", response_model=NotifyResult)
def send_due_reminders(admin: WorkbookUser = AdminUser) -> NotifyResult:
    """Email a dues reminder to every member whose CURRENT month is unpaid.

    Intended to run once before the month-end due date (the same logic runs
    automatically via scripts/send_monthly_reminders.py on Windows Task
    Scheduler). Each member receives only THEIR OWN figures at THEIR OWN
    registered email.
    """
    from app.notify.reminders import current_month_unpaid, send_current_month_reminders
    from app.workbook import get_residents

    result = send_current_month_reminders()
    sent = len(result["sent"])
    skipped = len(get_residents()) - len(current_month_unpaid())

    add_audit_log(admin.id, "notify_broadcast", f"due reminders sent={sent} skipped={skipped}")
    return NotifyResult(sent=sent, skipped=skipped, channel="email")


# ---------------------------------------------------------------------------
# Audit logs
# ---------------------------------------------------------------------------


@router.get("/audit-logs", response_model=list[AuditLogOut])
def list_logs(admin: WorkbookUser = AdminUser, limit: int = 100) -> list[dict]:
    limit = min(max(limit, 1), 500)
    return list_audit_logs(limit)


# ---------------------------------------------------------------------------
# Committee meeting requests
# ---------------------------------------------------------------------------


class AdminMeetingOut(BaseModel):
    id: int
    flat_no: str
    resident_name: str
    resident_email: str
    topic: str
    reason: str
    preferred_date: str | None
    preferred_time: str | None
    status: str
    scheduled_date: str | None
    scheduled_time: str | None
    duration_minutes: int | None
    rejection_reason: str | None
    calendar_event_id: str | None = None
    meet_link: str | None = None
    calendar_status: str | None = None
    reviewed_by: int | None
    reviewed_at: str | None
    created_at: str


class MeetingAcceptIn(BaseModel):
    scheduled_date: str | None = Field(default=None, max_length=50)
    scheduled_time: str | None = Field(default=None, max_length=50)
    duration_minutes: int = Field(default=30, ge=5, le=480)


class MeetingRejectIn(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


def _admin_meeting_out(m: StateMeetingRequest) -> AdminMeetingOut:
    return AdminMeetingOut(
        id=m.id,
        flat_no=m.flat_no,
        resident_name=m.resident_name,
        resident_email=m.resident_email,
        topic=m.topic,
        reason=m.reason,
        preferred_date=m.preferred_date,
        preferred_time=m.preferred_time,
        status=m.status,
        scheduled_date=m.scheduled_date,
        scheduled_time=m.scheduled_time,
        duration_minutes=m.duration_minutes,
        rejection_reason=m.rejection_reason,
        calendar_event_id=m.calendar_event_id,
        meet_link=m.meet_link,
        calendar_status=m.calendar_status,
        reviewed_by=m.reviewed_by,
        reviewed_at=m.reviewed_at,
        created_at=m.created_at,
    )


@router.get("/meetings", response_model=list[AdminMeetingOut])
def list_committee_meetings(admin: WorkbookUser = AdminUser) -> list[AdminMeetingOut]:
    return [_admin_meeting_out(m) for m in list_meeting_requests()]


@router.post("/meetings/{request_id}/accept", response_model=AdminMeetingOut)
def accept_committee_meeting(
    request_id: int,
    payload: MeetingAcceptIn,
    admin: WorkbookUser = AdminUser,
) -> AdminMeetingOut:
    try:
        req = accept_meeting_request(
            admin,
            request_id,
            scheduled_date=payload.scheduled_date,
            scheduled_time=payload.scheduled_time,
            duration_minutes=payload.duration_minutes,
        )
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting request not found") from exc
    except SlotConflictError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except CalendarUnavailableError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    return _admin_meeting_out(req)


@router.post("/meetings/{request_id}/reject", response_model=AdminMeetingOut)
def reject_committee_meeting(
    request_id: int,
    payload: MeetingRejectIn,
    admin: WorkbookUser = AdminUser,
) -> AdminMeetingOut:
    try:
        req = reject_meeting_request(admin, request_id, reason=payload.reason)
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting request not found") from exc
    return _admin_meeting_out(req)


@router.delete("/meetings/{request_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_committee_meeting(request_id: int, admin: WorkbookUser = AdminUser) -> Response:
    if not delete_meeting_request(request_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting request not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
