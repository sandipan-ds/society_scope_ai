"""Deterministic conversational guardrails: pure greetings and off-topic blocking.

Rules:
  - Pure polite greetings / small talk ("hello", "how are you?", "I am good,
    how about you?", "thank you") get a warm assistant reply without hitting RAG.
  - Mixed prompts ("hello, what's the weather today?") are NOT treated as pure
    greetings and fall through to off-topic / document grounding checks.
  - Explicit off-topic queries (weather, traffic, music/mantras, sports, jokes,
    coding) are blocked before reaching any LLM so the assistant stays grounded
    strictly in society documents and resident account workflows.
"""
from __future__ import annotations

import re

# Order matters: check multi-word conversational phrases before single words.
_HOW_ARE_YOU_RE = re.compile(
    r"^(?:(?:hi|hello|hey|namaste)\s*[,!.]?\s*)?"
    r"(?:how\s+are\s+you(?:\s+doing)?|how(?:'s|\s+is)\s+it\s+going|how\s+do\s+you\s+do)"
    r"[?!.\s]*$",
    re.IGNORECASE,
)

_GOOD_AND_YOU_RE = re.compile(
    r"^(?:i\s*(?:am|'m)\s+(?:doing\s+)?(?:good|fine|great|well|okay|ok)"
    r"|(?:doing\s+)?(?:good|fine|great|well))"
    r"(?:\s*,?\s*(?:thank(?:s|\s+you))?)?"
    r"(?:\s*,?\s*(?:and\s+you|how\s+about\s+you|what\s+about\s+you|how\s+are\s+you))?"
    r"[?!.\s]*$",
    re.IGNORECASE,
)

_PURE_GREETING_RE = re.compile(
    r"^(?:hi|hii+|hello+|hey+|namaste|namaskar|good\s+(?:morning|afternoon|evening)|greetings)"
    r"(?:\s+(?:there|everyone|assistant|bot|all))?"
    r"[!.\s]*$",
    re.IGNORECASE,
)

_THANKS_BYE_RE = re.compile(
    r"^(?:thanks?(?:\s+you)?(?:\s+very\s+much|\s+a\s+lot)?|ok(?:ay)?\s+thanks?|bye|goodbye|see\s+you)"
    r"[!.\s]*$",
    re.IGNORECASE,
)

# Off-topic domains that must never slip into open-ended LLM chat.
_OFF_TOPIC_PATTERNS = [
    r"\b(?:weather|forecast|temperature|rain(?:ing)?\s+today|sunny|humidity)\b",
    r"\b(?:traffic(?:\s+today|\s+update|\s+jam|\s+status)?|commute)\b",
    r"\b(?:play|sing|recite|stream)\s+(?:a\s+)?(?:song|music|mantra|bhajan|gayatri|hanuman|video|podcast|radio)\b",
    r"\b(?:gayatri\s+mantra|spotify|youtube|netflix|cricket\s+score|world\s+cup|match\s+score)\b",
    r"\b(?:tell\s+(?:me\s+)?a\s+joke|write\s+(?:python|java|javascript|c\+\+|html|code)|sort\s+a\s+list)\b",
    r"\b(?:recipe|horoscope|stock\s+price|bitcoin|crypto)\b",
]

# Society/account anchor words that keep a query eligible for document/account routing
# (e.g. "What is the society policy on gate traffic?").
_SOCIETY_ANCHOR_RE = re.compile(
    r"\b(?:society|committee|resident|flat|dues?|fines?|maintenance|parking|pet|visitor|"
    r"agm|minutes|notice|circular|policy|policies|rules?|handbook|act|by-?laws?|meeting)\b",
    re.IGNORECASE,
)


def classify_greeting(query: str) -> str | None:
    """Return a polite reply for pure greetings/small-talk, else None."""
    text = query.strip()
    if not text or len(text) > 120:
        return None

    if _GOOD_AND_YOU_RE.match(text):
        return (
            "I am doing good, thank you! How may I help you today? "
            "You can ask about society rules, notices, latest meeting updates, "
            "your dues/fines, or request a meeting with the committee."
        )
    if _HOW_ARE_YOU_RE.match(text):
        return (
            "I am doing good, thank you! How may I help you today? "
            "You can ask about society rules, notices, latest meeting updates, "
            "your dues/fines, or request a meeting with the committee."
        )
    if _PURE_GREETING_RE.match(text):
        return (
            "Hello! I am doing well — how are you? "
            "I can help with society policies, notices, latest meeting updates, "
            "your own dues/fines, or scheduling a committee meeting."
        )
    if _THANKS_BYE_RE.match(text):
        return "You're welcome! Let me know anytime if you need help with society matters or your account."
    return None


def is_off_topic(query: str) -> bool:
    """Return True when the query clearly asks for unrelated non-society tasks."""
    text = query.strip()
    if not text:
        return False
    if _SOCIETY_ANCHOR_RE.search(text):
        return False
    return any(re.search(pat, text, re.IGNORECASE) for pat in _OFF_TOPIC_PATTERNS)
