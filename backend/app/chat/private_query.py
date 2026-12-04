"""Deterministic parser for private (account) questions.

Extracts structured intent from resident questions so the private flow can
answer granularly instead of always dumping the full account summary:

  - fine_type      : "how much noise fine do I have this month?"
  - payment_status : "was my total due in the month of Feb paid?"
  - any_fine       : "do I have any type of fine this month?"
  - total_charges  : "what are my total charges this month?"
  - summary        : fallback — full account summary (existing behavior)

This is deliberately rule-based: the question space is small and structured,
so no LLM is needed to understand it. Deterministic parsing also cannot
hallucinate and keeps the security boundary simple.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from enum import Enum


class PrivateIntent(str, Enum):
    FINE_TYPE = "fine_type"            # specific fine type (+ optional month)
    PAYMENT_STATUS = "payment_status"  # was month X paid / did I pay month X
    PAYMENT_HISTORY = "payment_history"  # payments made so far / last payment
    ANY_FINE = "any_fine"              # any/all fines (+ optional month)
    TOTAL_CHARGES = "total_charges"    # total charges for a month
    NOTIFY = "notify"                  # email/SMS me my account summary
    MEETING_REQUEST = "meeting_request"  # request a meeting with committee
    MEETING_STATUS = "meeting_status"    # check my meeting requests
    SUMMARY = "summary"                # full account summary


@dataclass
class PrivateQuery:
    intent: PrivateIntent
    fine_type: str | None = None
    month: int | None = None  # 0-11, 2026
    channel: str | None = None  # 'email' | 'sms' for NOTIFY
    topic: str | None = None
    reason: str | None = None
    preferred_date: str | None = None
    preferred_time: str | None = None


_MONTH_NAMES = {
    "jan": 0, "january": 0,
    "feb": 1, "february": 1,
    "mar": 2, "march": 2,
    "apr": 3, "april": 3,
    "may": 4,
    "jun": 5, "june": 5,
    "jul": 6, "july": 6,
    "aug": 7, "august": 7,
    "sep": 8, "sept": 8, "september": 8,
    "oct": 9, "october": 9,
    "nov": 10, "november": 10,
    "dec": 11, "december": 11,
}

_FINE_TYPE_PATTERNS: list[tuple[str, str]] = [
    ("noise", r"\bnoise\b"),
    ("parking", r"\bparking\b"),
    ("waste", r"\b(waste|garbage|trash|segregation)\b"),
    ("pet", r"\bpet\b"),
    ("property_damage", r"\bproperty\s+damage\b|\bdamage\b"),
    ("miscellaneous", r"\bmisc(?:ellaneous)?\b"),
]

_FINE_WORD_RE = re.compile(r"\bfines?\b|\bfined\b", re.IGNORECASE)


def _extract_month(q: str) -> int | None:
    """Return 0-based month index or None. 'this month' resolves to today."""
    if re.search(r"\b(this|current)\s+month\b", q):
        return date.today().month - 1
    if re.search(r"\blast\s+month\b", q):
        return (date.today().month - 2) % 12
    # "may" is ambiguous (modal verb) — require a leading preposition.
    if re.search(r"\b(?:in|of|for|month\s+of)\s+may\b", q):
        return 4
    names = [n for n in _MONTH_NAMES if n != "may"]
    names.sort(key=len, reverse=True)  # longest first ("march" before "mar")
    for name in names:
        if re.search(rf"\b{name}\b", q):
            return _MONTH_NAMES[name]
    return None


def _extract_fine_type(q: str) -> str | None:
    for fine_type, pattern in _FINE_TYPE_PATTERNS:
        if re.search(pattern, q):
            return fine_type
    return None


_ACCOUNT_NOUN_RE = re.compile(r"\b(dues?|fines?|charges?|payments?|status|summary|account|balance)\b")


def _extract_channel(q: str) -> str | None:
    """'email me my dues' -> 'email'; 'sms me my fines' -> 'sms'."""
    if _ACCOUNT_NOUN_RE.search(q):
        if re.search(r"\b(e-?mail|mail)\b", q):
            return "email"
        if re.search(r"\b(sms|text)\b", q):
            return "sms"
    return None


_DATE_PATTERNS = [
    r"\b(\d{4}-\d{2}-\d{2})\b",
    r"\b(\d{1,2}\s+(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)(?:\s+\d{4})?)\b",
    r"\b((?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s+\d{1,2}(?:,?\s+\d{4})?)\b",
    r"\b(tomorrow|today|next\s+(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday))\b",
]
_TIME_PATTERNS = [
    r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm))\b",
    r"\b([01]?\d:\d{2}|2[0-3]:\d{2})\b",
]


def extract_meeting_details(raw_query: str) -> tuple[str | None, str | None, str | None, str | None]:
    """Extract (topic, reason, preferred_date, preferred_time) from a meeting message."""
    text = raw_query.strip()

    pref_date: str | None = None
    for pat in _DATE_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            pref_date = m.group(1).strip()
            break

    pref_time: str | None = None
    for pat in _TIME_PATTERNS:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            pref_time = m.group(1).strip()
            break

    # Strip lead-in phrasing ("I want to request a meeting with the committee")
    # and trailing date/time phrases to isolate the topic/reason.
    cleaned = text
    cleaned = re.sub(
        r"^(?:i\s+(?:would\s+like|want|need)\s+to\s+|please\s+|can\s+(?:i|you)\s+)?"
        r"(?:request|schedule|book|arrange|set\s+up)\s+(?:a\s+)?(?:committee\s+)?meeting"
        r"(?:\s+with\s+(?:the\s+)?(?:society\s+)?committee)?\s*",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()
    cleaned = re.sub(
        r"^(?:about|regarding|for|on|because(?:\s+of)?|since|due\s+to|reason\s*[:\-]?)\s+",
        "",
        cleaned,
        flags=re.IGNORECASE,
    ).strip()

    # Remove extracted date/time tokens + prepositions right before them.
    if pref_date:
        cleaned = re.sub(
            rf"(?:\b(?:on|for|date|preferably(?:\s+on)?)\b\s*[:\-]?\s*)?{re.escape(pref_date)}",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
    if pref_time:
        cleaned = re.sub(
            rf"(?:\b(?:at|around|by|time)\b\s*[:\-]?\s*)?{re.escape(pref_time)}",
            "",
            cleaned,
            flags=re.IGNORECASE,
        )
    cleaned = re.sub(r"[\s,;:\-]+$", "", re.sub(r"\s{2,}", " ", cleaned)).strip()

    # If nothing meaningful remains after stripping boilerplate/date/time, signal missing reason.
    if not cleaned or re.fullmatch(r"(?:with\s+(?:the\s+)?committee|committee|meeting|please)", cleaned, re.IGNORECASE):
        return None, None, pref_date, pref_time

    # If user explicitly gave both topic and reason ("about X because Y"), split them.
    split_m = re.search(r"\b(?:because(?:\s+of)?|reason\s*[:\-]|since|as\s+it\s+is)\b", cleaned, re.IGNORECASE)
    if split_m and split_m.start() > 2:
        topic = cleaned[: split_m.start()].strip(" ,.;:-")
        reason = cleaned
    else:
        topic = cleaned[:120]
        reason = cleaned

    return topic or None, reason or None, pref_date, pref_time


def parse(query: str) -> PrivateQuery:
    q = query.strip().lower()
    fine_type = _extract_fine_type(q)
    month = _extract_month(q)
    has_fine_word = bool(_FINE_WORD_RE.search(q))

    # 0) Meeting status vs meeting request
    if re.search(r"\bmy\s+(?:\w+\s+){0,2}meeting(?:\s+requests?)?\b", q) and re.search(
        r"\b(status|check|show|list|view|when|what|any)\b", q
    ):
        return PrivateQuery(PrivateIntent.MEETING_STATUS)

    if re.search(
        r"\b(?:request|schedule|book|arrange|set\s+up)\s+(?:a\s+)?(?:\w+\s+){0,2}meeting\b"
        r"|\bmeeting\s+with\s+(?:the\s+)?committee\b",
        q,
    ):
        topic, reason, pref_date, pref_time = extract_meeting_details(query)
        return PrivateQuery(
            PrivateIntent.MEETING_REQUEST,
            topic=topic,
            reason=reason,
            preferred_date=pref_date,
            preferred_time=pref_time,
        )

    # 0b) Notification request: "email me my dues", "sms me my fines"
    channel = _extract_channel(q)
    if channel is not None:
        return PrivateQuery(PrivateIntent.NOTIFY, channel=channel)

    # 1) Specific fine type: "how much noise fine this month",
    #    "what was my parking fine in march", "was I fined for wrong parking"
    if fine_type is not None and has_fine_word:
        return PrivateQuery(PrivateIntent.FINE_TYPE, fine_type=fine_type, month=month)

    # 2) Payment status for a specific month: "was my total due in feb paid",
    #    "did I pay my jan charges", "have I paid march"
    if month is not None and re.search(r"\b(paid|pay|payment|settled|cleared)\b", q):
        return PrivateQuery(PrivateIntent.PAYMENT_STATUS, month=month)

    # 2b) Payment history: "show my payment history", "when did I last pay?"
    if re.search(r"\bpayments?\s+(history|record)\b", q) or re.search(
        r"\bwhen\s+did\s+i\s+(last\s+)?pay\b", q
    ):
        return PrivateQuery(PrivateIntent.PAYMENT_HISTORY)

    # 3) Any/all fines: "do I have any type of fine this month", "show my fines"
    if has_fine_word and re.search(r"\b(any|all)\b", q):
        return PrivateQuery(PrivateIntent.ANY_FINE, month=month)
    if re.search(r"\b(my|show|list)\b[^.]{0,20}\bfines\b", q) and fine_type is None:
        return PrivateQuery(PrivateIntent.ANY_FINE, month=month)

    # 4) Total charges for a month: "what are my total charges this month",
    #    "what was my total due in feb"
    if re.search(r"\btotal\s+(charges?|dues?|amount)\b", q):
        return PrivateQuery(PrivateIntent.TOTAL_CHARGES, month=month)

    return PrivateQuery(PrivateIntent.SUMMARY)
