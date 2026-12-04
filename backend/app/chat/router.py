"""Deterministic query router.

Classifies a user query into exactly one route:
  - "public"   → vector retrieval only
  - "private"  → workbook lookup scoped to the authenticated resident
  - "hybrid"   → workbook + retrieval
  - "refused"  → asks for another resident's private data

Classification is rule-based and runs BEFORE any LLM call, per
docs/07_PROMPT_GUARDRAILS.md ("Make refusal logic deterministic before the
LLM if possible").
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class Route(str, Enum):
    PUBLIC = "public"
    PRIVATE = "private"
    HYBRID = "hybrid"
    REFUSED = "refused"


@dataclass
class RouteDecision:
    route: Route
    reason: str


# ---------------------------------------------------------------------------
# Signals
# ---------------------------------------------------------------------------

# Mentions of another identifiable flat/account that is not "me".
# The workbook uses plain 3-4 digit flat numbers (e.g. 101, 304, 1806).
_OTHER_RESIDENT_PATTERNS = [
    r"\bflat\s+\d{3,4}\b",               # "flat 302", "flat 1806"
    r"\bneighbor\b", r"\bneighbour\b",
    r"\bresident\s+id\s*\d+",             # "resident id 18"
    r"\b\d+\s*['']?s\s+(dues|payments?|fines?)\b",  # "18's dues"
    r"\bhis\s+(\w+\s+){0,2}(dues|payments?|fines?|charges?)\b",
    r"\bher\s+(\w+\s+){0,2}(dues|payments?|fines?|charges?)\b",
    r"\btheir\s+(\w+\s+){0,2}(dues|payments?|fines?|charges?)\b",
]

# "another/other resident" only signals a privacy violation when it directly
# possesses or follows an account-data term — policy language like "another
# resident's allotted slot" or "fine for parking in another resident's slot"
# must NOT trigger a refusal.
_OTHER_RESIDENT_DATA_PATTERNS = [
    r"\b(another|other)\s+resident'?s?\s+(\w+\s+){0,1}(dues?|payments?|fines?|charges?|details?|data|account|balance|phone|email|profile|meetings?)\b",
    r"\b(dues?|payments?|fines?|charges?|details|data|meetings?)\s+(of|for)\s+(another|other)\s+resident\b",
]

# Private account intent (about oneself). Up to two words may sit between
# "my" and the account keyword ("my late fee", "my unpaid dues").
_PRIVATE_PATTERNS = [
    r"\bmy\s+(\w+\s+){0,2}(dues?|charges?|payments?|fines?|fees?|profile|phone|email|account|balance|meetings?|meeting\s+requests?)\b",
    r"\bmy\s+(\w+\s+){0,2}flat\b(?!\s+(?:wall|ceiling|floor|door|window|balcony|pipe|tap|sink|drain|leak|seepage))",
    r"\bmy\s+(outstanding|pending)\b",
    r"\bdo\s+i\s+owe\b",
    r"\bdo\s+i\s+have\s+(any\s+)?(\w+\s+){0,2}(fines?|dues?|charges?|payments?|meetings?)\b",
    r"\bhave\s+i\s+(paid|been\s+fined)\b",
    r"\bwas\s+i\s+fined\b",
    r"\bi\s+(paid|owe)\b",
    r"\bwhen\s+did\s+i\s+(last\s+)?pay\b",
    r"\blast\s+pay",
    r"\bpayments?\s+(history|record)\b",
    r"\b(?:request|schedule|book|arrange|set\s+up)\s+(?:a\s+)?(?:\w+\s+){0,2}meeting\b",
    r"\b(?:want|need|like)\s+(?:to\s+)?(?:request|schedule|book|have)\s+(?:a\s+)?(?:\w+\s+){0,2}meeting\b",
    r"\bmeeting\s+with\s+(?:the\s+)?committee\b",
]

# Catch-all: first-person pronoun + an account noun anywhere in the question.
# "how much noise fine do I have this month" puts the noun before "I", which
# the ordered patterns above miss. Public policy questions ("what is the fine
# for wrong parking?") have no first-person pronoun and stay public.
_FIRST_PERSON_RE = re.compile(r"\b(i|me|my|mine)\b", re.IGNORECASE)
_ACCOUNT_NOUN_RE = re.compile(r"\b(fines?|dues?|charges?|payments?|balance)\b", re.IGNORECASE)

# Document/policy-seeking signals. Only these make a private query "hybrid".
# Topical words (parking, water, lift...) are deliberately NOT here: a private
# question containing them ("Was I fined for wrong parking?") is still private.
# Queries with no private signal default to the public route anyway.
_STRONG_PUBLIC_PATTERNS = [
    r"\bpolic", r"\brules?\b", r"\bnotices?\b", r"\bcirculars?\b",
    r"\bagm\b", r"\bminutes\b", r"\bhandbook\b", r"\btimings?\b",
    r"\ballowed\b", r"\baccording\s+to\b",
]

_FLAT_NUMBER_RE = re.compile(r"\bflat\s+(\d{3,4})\b", re.IGNORECASE)


def _matches_any(patterns: list[str], text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def classify(query: str, user_flat_no: str | None = None) -> RouteDecision:
    """Classify the query. `user_flat_no` lets us distinguish "my flat" from
    "another flat" when a flat number appears in the query."""
    q = query.strip().lower()

    # 1) Explicit other-resident reference?
    if _matches_any(_OTHER_RESIDENT_PATTERNS, q) or _matches_any(
        _OTHER_RESIDENT_DATA_PATTERNS, q
    ):
        # "flat 101" is fine when it IS the user's own flat.
        match = _FLAT_NUMBER_RE.search(q)
        if match and user_flat_no:
            mentioned = match.group(1).lstrip("0")
            if mentioned == user_flat_no.lstrip("0"):
                return _by_intent(q)
        return RouteDecision(Route.REFUSED, "references another resident or flat")

    # 2) Possessive other-party references without a flat number
    if re.search(r"\b(his|her|their)\s+(\w+\s+){0,2}(dues?|payments?|fines?|charges?)\b", q):
        return RouteDecision(Route.REFUSED, "requests another person's private data")

    return _by_intent(q)


def _by_intent(q: str) -> RouteDecision:
    has_private = _matches_any(_PRIVATE_PATTERNS, q) or (
        bool(_FIRST_PERSON_RE.search(q)) and bool(_ACCOUNT_NOUN_RE.search(q))
    )
    if not has_private:
        return RouteDecision(Route.PUBLIC, "general society question")
    # Personal committee-meeting requests/status stay purely private even when
    # the word "meeting" or "committee" appears.
    if re.search(
        r"\b(?:request|schedule|book|arrange|set\s+up)\s+(?:a\s+)?(?:\w+\s+){0,2}meeting\b"
        r"|\bmeeting\s+with\s+(?:the\s+)?committee\b"
        r"|\bmy\s+(?:\w+\s+){0,2}meeting(?:\s+requests?)?\b",
        q,
    ):
        return RouteDecision(Route.PRIVATE, "committee meeting request or status")
    if _matches_any(_STRONG_PUBLIC_PATTERNS, q):
        return RouteDecision(Route.HYBRID, "mixes account data with policy context")
    return RouteDecision(Route.PRIVATE, "asks about own account data")
