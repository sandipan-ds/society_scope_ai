"""Chat orchestrator: route → guard → retrieve/workbook → compose → respond.

Security flow (per docs/03_ARCHITECTURE.md and docs/07_PROMPT_GUARDRAILS.md):
  1. deterministic routing (refusal decided before any data access)
  2. pure greetings / off-topic guardrails enforced before any LLM call
  3. RBAC: private routes (including meeting requests) require an authenticated resident
  4. workbook data scoped to the authenticated resident only
  5. audit log for every request
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.chat import composer, private_context
from app.chat.citations import build_verified_citations
from app.chat.private_query import PrivateIntent, extract_meeting_details, parse as parse_private
from app.chat.router import Route, classify
from app.guardrails import classify_greeting, is_off_topic
from app.prompts import templates
from app.retrieval import search
from app.statestore import add_audit_log
from app.workbook import WorkbookUser

# In-memory multi-turn prompt state for incomplete meeting requests,
# keyed by (user_id, session_id).
_PENDING_MEETINGS: dict[tuple[int, str], dict] = {}
_CANCEL_RE = re.compile(r"^(?:cancel|abort|never\s*mind|stop|exit|no|nope|not\s+now|dismiss)[!.\s]*$", re.IGNORECASE)
_YES_RE = re.compile(r"^(?:yes|yeah|yep|sure|ok|okay|please|continue|go\s+ahead)[!.\s]*$", re.IGNORECASE)
_YES_PREFIX_RE = re.compile(r"^(?:yes|yeah|yep|sure|ok|okay)\s*[,:-]\s*", re.IGNORECASE)
_RESUME_REMINDER = (
    "\n\nYou were asking to request a committee meeting earlier — would you like to "
    "make a request for the same? (Reply \"yes\" or share what it's about, or \"no\" to cancel.)"
)
_QUESTION_START_RE = re.compile(
    r"^(?:what|when|where|who|whom|whose|which|how|why|can\s+i|could\s+i|may\s+i|"
    r"am\s+i|is\s+there|are\s+there|do\s+i|did\s+i|was\s+i|have\s+i|show|check|get|list|tell)\b",
    re.IGNORECASE,
)


def _should_pivot_away_from_pending_meeting(query: str, decision) -> bool:
    """Return True when the user asked a different question instead of providing
    meeting details, so we never hijack an unrelated query as a meeting topic."""
    q = query.strip()
    if classify_greeting(q) is not None or is_off_topic(q):
        return True
    if decision.route is Route.HYBRID:
        return True
    if decision.route is Route.PRIVATE:
        parsed = parse_private(q)
        if parsed.intent not in (PrivateIntent.MEETING_REQUEST, PrivateIntent.SUMMARY):
            return True
        if parsed.intent is PrivateIntent.SUMMARY and not re.search(
            r"\b(?:meeting|committee|discuss)\b", q, re.IGNORECASE
        ):
            if _QUESTION_START_RE.search(q) or q.endswith("?"):
                return True
    if decision.route is Route.PUBLIC:
        if search.is_latest_or_named_doc_query(q):
            return True
        if (_QUESTION_START_RE.search(q) or q.endswith("?")) and not re.search(
            r"\b(?:meeting|committee)\b", q, re.IGNORECASE
        ):
            return True
    return False


@dataclass
class ChatResponse:
    route_type: str
    answer: str
    citations: list[dict] = field(default_factory=list)
    refused: bool = False
    status: str = "answered"


def handle_query(query: str, user: WorkbookUser | None, session_id: str = "default") -> ChatResponse:
    user_flat = user.flat_no if user else None
    decision = classify(query, user_flat_no=user_flat)

    # ------------------------------------------------------------------
    # 1. REFUSED — never touches private data
    # ------------------------------------------------------------------
    if decision.route is Route.REFUSED:
        add_audit_log(user.id if user else None, "access_denied", f"query={query[:120]!r}")
        return ChatResponse(
            route_type="refused",
            answer=templates.REFUSAL_MESSAGE,
            refused=True,
            status="refused",
        )

    # ------------------------------------------------------------------
    # 2. Multi-turn meeting request follow-up (authenticated resident)
    # ------------------------------------------------------------------
    session_key = (user.id, session_id) if (user is not None and user.flat_no is not None) else None
    remind_pending_meeting = False

    if session_key is not None and session_key in _PENDING_MEETINGS:
        pending = _PENDING_MEETINGS[session_key]
        stage = pending.get("stage", "awaiting_details")
        raw = query.strip()

        if _CANCEL_RE.match(raw):
            _PENDING_MEETINGS.pop(session_key, None)
            return ChatResponse(route_type="private", answer="Cancelled the committee meeting request.")

        if stage == "confirm_resume":
            if _YES_RE.match(raw):
                pending["stage"] = "awaiting_details"
                return ChatResponse(
                    route_type="private",
                    answer=(
                        "Sure — please share what the meeting is about and why it is needed "
                        "(plus an optional preferred date and time, or say 'cancel' to abort)."
                    ),
                )
            if _should_pivot_away_from_pending_meeting(query, decision):
                # User moved on again after the reminder — clear so we don't nag.
                _PENDING_MEETINGS.pop(session_key, None)
            else:
                stripped = _YES_PREFIX_RE.sub("", raw).strip()
                topic, reason, pref_date, pref_time = extract_meeting_details(stripped)
                pref_date = pref_date or pending.get("preferred_date")
                pref_time = pref_time or pending.get("preferred_time")
                if topic and reason:
                    _PENDING_MEETINGS.pop(session_key, None)
                    answer = private_context.create_chat_meeting_request(
                        user,
                        topic=topic,
                        reason=reason,
                        preferred_date=pref_date,
                        preferred_time=pref_time,
                    )
                    add_audit_log(user.id, "query_private", f"chat meeting submit: {topic[:80]!r}")
                    return ChatResponse(route_type="private", answer=answer)
                _PENDING_MEETINGS.pop(session_key, None)
        elif _should_pivot_away_from_pending_meeting(query, decision):
            # User switched to another question without cancelling: answer it and remind once.
            pending["stage"] = "confirm_resume"
            remind_pending_meeting = True
        else:
            topic, reason, pref_date, pref_time = extract_meeting_details(query)
            pref_date = pref_date or pending.get("preferred_date")
            pref_time = pref_time or pending.get("preferred_time")

            if topic and reason:
                _PENDING_MEETINGS.pop(session_key, None)
                answer = private_context.create_chat_meeting_request(
                    user,
                    topic=topic,
                    reason=reason,
                    preferred_date=pref_date,
                    preferred_time=pref_time,
                )
                add_audit_log(user.id, "query_private", f"chat meeting submit: {topic[:80]!r}")
                return ChatResponse(route_type="private", answer=answer)

            if pref_date or pref_time:
                pending["preferred_date"] = pref_date
                pending["preferred_time"] = pref_time
                return ChatResponse(
                    route_type="private",
                    answer=(
                        "Got the preferred timing. Please also tell me what the meeting is about "
                        "and why it is needed (or say 'cancel' to abort)."
                    ),
                )

            _PENDING_MEETINGS.pop(session_key, None)

    # ------------------------------------------------------------------
    # 3. Pure greetings / polite conversational responses (no RAG needed)
    # ------------------------------------------------------------------
    greeting_reply = classify_greeting(query)
    if greeting_reply is not None:
        add_audit_log(user.id if user else None, "query_public", f"chat greeting: {query[:120]!r}")
        return _with_meeting_reminder(
            ChatResponse(route_type="public", answer=greeting_reply, citations=[]),
            remind_pending_meeting,
        )

    # ------------------------------------------------------------------
    # 4. PRIVATE — requires authenticated resident
    # ------------------------------------------------------------------
    if decision.route is Route.PRIVATE:
        if user is None or user.flat_no is None:
            add_audit_log(user.id if user else None, "access_denied", f"unauthenticated private query={query[:120]!r}")
            return ChatResponse(
                route_type="refused",
                answer="Please log in as a resident to view your account information or request a committee meeting.",
                refused=True,
                status="refused",
            )

        parsed = parse_private(query)
        if parsed.intent is PrivateIntent.MEETING_REQUEST:
            if not parsed.topic or not parsed.reason:
                _PENDING_MEETINGS[(user.id, session_id)] = {
                    "stage": "awaiting_details",
                    "preferred_date": parsed.preferred_date,
                    "preferred_time": parsed.preferred_time,
                }
                add_audit_log(user.id, "query_private", "chat meeting prompt for details")
                return ChatResponse(
                    route_type="private",
                    answer=(
                        "Sure — please share what the meeting is about and why it is needed "
                        "(plus an optional preferred date and time, or say 'cancel' to abort)."
                    ),
                )
            answer = private_context.create_chat_meeting_request(
                user,
                topic=parsed.topic,
                reason=parsed.reason,
                preferred_date=parsed.preferred_date,
                preferred_time=parsed.preferred_time,
            )
            add_audit_log(user.id, "query_private", f"chat meeting submit: {parsed.topic[:80]!r}")
            return ChatResponse(route_type="private", answer=answer)

        answer = private_context.answer_private(query, user.flat_no)
        add_audit_log(user.id, "query_private", f"chat private: {query[:120]!r}")
        return _with_meeting_reminder(
            ChatResponse(
                route_type="private",
                answer=composer.compose_private(query, answer),
            ),
            remind_pending_meeting,
        )

    # ------------------------------------------------------------------
    # 5. HYBRID — workbook + retrieval
    # ------------------------------------------------------------------
    if decision.route is Route.HYBRID:
        if user is None or user.flat_no is None:
            add_audit_log(user.id if user else None, "access_denied", f"unauthenticated hybrid query={query[:120]!r}")
            return ChatResponse(
                route_type="refused",
                answer="Please log in as a resident to combine your account data with society policies.",
                refused=True,
                status="refused",
            )
        summary = private_context.private_summary(user.flat_no)
        chunks = search.filter_relevant(search.search(query))
        add_audit_log(user.id, "query_private", f"chat hybrid: {query[:120]!r}")
        answer = composer.compose_hybrid(query, summary, chunks)
        policy_missing = _is_insufficient_answer(answer, chunks)
        resp_status = "partial" if policy_missing else "answered"
        citations = build_verified_citations(chunks, status="insufficient_evidence" if policy_missing else "answered")
        return _with_meeting_reminder(
            ChatResponse(
                route_type="hybrid",
                answer=answer,
                citations=citations,
                status=resp_status,
            ),
            remind_pending_meeting,
        )

    # ------------------------------------------------------------------
    # 6. Off-topic guardrail — blocked before retrieval or LLM
    # ------------------------------------------------------------------
    if is_off_topic(query):
        add_audit_log(user.id if user else None, "query_public", f"chat off-topic blocked: {query[:120]!r}")
        return _with_meeting_reminder(
            ChatResponse(
                route_type="public",
                answer=templates.MISSING_DOCUMENT_MESSAGE,
                citations=[],
                status="insufficient_evidence",
            ),
            remind_pending_meeting,
        )

    # ------------------------------------------------------------------
    # 7. PUBLIC — retrieval (date-aware for latest/named docs) + composer
    # ------------------------------------------------------------------
    is_latest = search.is_latest_or_named_doc_query(query)
    if is_latest:
        chunks = search.get_latest_documents_chunks(query)
        if not chunks:
            chunks = search.filter_relevant(search.search(query))
    else:
        chunks = search.filter_relevant(search.search(query))

    add_audit_log(user.id if user else None, "query_public", f"chat public: {query[:120]!r}")
    answer = composer.compose_public(query, chunks, allow_broad_summary=is_latest)
    resp_status = "insufficient_evidence" if _is_insufficient_answer(answer, chunks) else "answered"
    citations = build_verified_citations(chunks, status=resp_status)
    return _with_meeting_reminder(
        ChatResponse(
            route_type="public",
            answer=answer,
            citations=citations,
            status=resp_status,
        ),
        remind_pending_meeting,
    )


def _is_insufficient_answer(answer: str, chunks) -> bool:
    if not chunks:
        return True
    low = answer.strip().lower()
    return (
        answer == templates.MISSING_DOCUMENT_MESSAGE
        or low.startswith("i could not find that in the society documents")
        or "society rule: i could not find" in low
    )


def _with_meeting_reminder(resp: ChatResponse, remind: bool) -> ChatResponse:
    if remind and not resp.refused:
        resp.answer = resp.answer + _RESUME_REMINDER
    return resp
