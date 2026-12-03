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
_CANCEL_RE = re.compile(r"^(?:cancel|abort|never\s*mind|stop|exit)$", re.IGNORECASE)


@dataclass
class ChatResponse:
    route_type: str
    answer: str
    citations: list[dict] = field(default_factory=list)
    refused: bool = False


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
        )

    # ------------------------------------------------------------------
    # 2. Multi-turn meeting request follow-up (authenticated resident)
    # ------------------------------------------------------------------
    session_key = (user.id, session_id) if (user is not None and user.flat_no is not None) else None
    if session_key is not None and session_key in _PENDING_MEETINGS:
        if _CANCEL_RE.match(query.strip()):
            _PENDING_MEETINGS.pop(session_key, None)
            return ChatResponse(route_type="private", answer="Cancelled the committee meeting request.")

        # If the user switched to a clear public/off-topic/greeting query, clear pending
        # unless it looks like they are supplying meeting details/dates.
        pending = _PENDING_MEETINGS[session_key]
        topic, reason, pref_date, pref_time = extract_meeting_details(query)
        pref_date = pref_date or pending.get("preferred_date")
        pref_time = pref_time or pending.get("preferred_time")

        if topic and reason and not is_off_topic(query) and classify_greeting(query) is None:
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

        # Otherwise drop stale pending state and handle the new message normally.
        _PENDING_MEETINGS.pop(session_key, None)

    # ------------------------------------------------------------------
    # 3. Pure greetings / polite conversational responses (no RAG needed)
    # ------------------------------------------------------------------
    greeting_reply = classify_greeting(query)
    if greeting_reply is not None:
        add_audit_log(user.id if user else None, "query_public", f"chat greeting: {query[:120]!r}")
        return ChatResponse(route_type="public", answer=greeting_reply, citations=[])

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
            )

        parsed = parse_private(query)
        if parsed.intent is PrivateIntent.MEETING_REQUEST:
            if not parsed.topic or not parsed.reason:
                _PENDING_MEETINGS[(user.id, session_id)] = {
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
        return ChatResponse(
            route_type="private",
            answer=composer.compose_private(query, answer),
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
            )
        summary = private_context.private_summary(user.flat_no)
        chunks = search.filter_relevant(search.search(query))
        add_audit_log(user.id, "query_private", f"chat hybrid: {query[:120]!r}")
        answer = composer.compose_hybrid(query, summary, chunks)
        citations = [] if "could not find" in answer.lower() else _citations(chunks)
        return ChatResponse(
            route_type="hybrid",
            answer=answer,
            citations=citations,
        )

    # ------------------------------------------------------------------
    # 6. Off-topic guardrail — blocked before retrieval or LLM
    # ------------------------------------------------------------------
    if is_off_topic(query):
        add_audit_log(user.id if user else None, "query_public", f"chat off-topic blocked: {query[:120]!r}")
        return ChatResponse(
            route_type="public",
            answer=templates.MISSING_DOCUMENT_MESSAGE,
            citations=[],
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
    citations = [] if "could not find" in answer.lower() else _citations(chunks)
    return ChatResponse(
        route_type="public",
        answer=answer,
        citations=citations,
    )


def _citations(chunks) -> list[dict]:
    seen: dict[int, dict] = {}
    for c in chunks:
        if c.document_id not in seen:
            seen[c.document_id] = {
                "document_id": c.document_id,
                "title": c.title,
                "document_type": c.document_type,
                "issue_date": c.issue_date,
            }
    return list(seen.values())
