"""Answer composition layer.

Default: deterministic composer — builds answers directly from retrieved
chunks and workbook summaries with no generative model, so the MVP works
fully offline and cannot hallucinate account data. When an LLM provider is
configured, public answers are phrased by it under a strict grounding
prompt; this file remains the fallback.

Domain guard: an English question whose distinctive keywords have no overlap
with the corpus is off-topic — the answer is the safe-fallback message and
the orchestrator strips citations (gym timings, lunar mining, weather...).
"""
from __future__ import annotations

from app.chat import llm
from app.prompts import templates
from app.retrieval.search import RetrievedChunk

_STOPWORDS = {
    "the", "a", "an", "is", "are", "was", "were", "what", "when", "where",
    "how", "do", "does", "did", "i", "my", "me", "we", "our", "you", "your",
    "of", "in", "on", "at", "to", "for", "and", "or", "any", "there",
    "this", "that", "it", "its", "be", "been", "can", "could", "tell",
    "who", "whom", "whose", "why", "which",
    "about", "would", "should", "their", "these", "those", "have",
    "has", "had", "being", "also", "just", "only", "even", "more", "most",
    "some", "such", "into", "than", "then", "them", "they", "with", "from",
    "while", "after", "before", "between", "under", "over", "again", "once",
    "here", "made", "make", "makes", "many", "much", "take", "takes", "give",
    "gives", "gets", "get", "use", "used", "using", "may", "might", "must",
    "shall", "will", "done", "goes", "know", "lets", "let", "per", "via",
    "write", "written", "writing", "code",
    # question/function words that carry no domain signal
    "until", "defines", "define", "break", "breaks", "anything",
    "something", "mention", "mentions", "like",
}

# Words that appear in nearly every society document — matching them tells
# us nothing about relevance. Only distinctive keywords count.
_GENERIC_WORDS = {
    "society", "act", "law", "laws", "rule", "rules", "policy", "member",
    "members", "committee", "resident", "residents", "document", "meeting",
    "agm", "say", "says", "said", "decide", "decided", "decision", "flat",
    "notice", "circular", "minutes", "maharashtra", "provision", "section",
    "timing", "timings", "rights", "list",
}


def _keywords(text: str) -> set[str]:
    """Content words in ANY script (Latin, Devanagari, ...), keeping
    hyphenated compounds as single terms ("by-laws", "three-fourths")."""
    import re

    return {
        w
        for w in re.findall(r"[^\W\d_]+(?:-[^\W\d_]+)*", text.lower())
        if w not in _STOPWORDS and len(w) > 2
    }


def _distinctive(words: set[str]) -> set[str]:
    return words - _GENERIC_WORDS


def _root(word: str) -> str:
    """Light recursive suffix stripping so word families match: payment/
    paying/pay, charges/charge, fined/fine, resolved/resolve. Deliberately
    conservative — no full stemmer dependency."""
    w = word
    for _ in range(3):
        stripped = w
        for suffix, min_len in (("ication", 7), ("ing", 5), ("ement", 6), ("ment", 6),
                                ("ation", 7), ("ed", 4), ("es", 4), ("s", 3), ("ly", 6),
                                ("e", 5)):
            if stripped.endswith(suffix) and len(stripped) > min_len:
                stripped = stripped[: -len(suffix)]
                break
        if stripped == w:
            break
        w = stripped
    return w


def _sentences_of(text: str) -> list[str]:
    import re

    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text.replace("\n", " ")) if s.strip()]


def _has_latin_keywords(question: str) -> bool:
    """True when the question has English content words — i.e. the keyword
    gate can be applied. Non-Latin (e.g. Marathi) questions against an
    English corpus can't be keyword-gated; multilingual retrieval handles them."""
    import re

    return bool(
        {
            w
            for w in re.findall(r"[a-z]+", question.lower())
            if w not in _STOPWORDS and len(w) > 2
        }
    )


def compose_public(
    question: str,
    chunks: list[RetrievedChunk],
    *,
    allow_broad_summary: bool = False,
) -> str:
    """Grounded public answer from retrieved chunks.

    LLM when configured (strict grounding prompt), deterministic extractor
    as fallback. Citations always come from retrieval metadata, never the LLM.
    """
    if not chunks:
        return templates.MISSING_DOCUMENT_MESSAGE

    body = _extract_relevant_sentences(question, chunks)
    if not body and not allow_broad_summary and _has_latin_keywords(question):
        # Domain guard: English question, no keyword overlap in the corpus.
        return templates.MISSING_DOCUMENT_MESSAGE

    if llm.is_configured():
        answer = _compose_public_llm(question, chunks)
        if answer:
            return answer

    if not body:
        # Cross-lingual (e.g. Marathi) or broad latest-document summary:
        # pull meaningful sentences from the retrieved chunks.
        sents = _sentences_of(chunks[0].text)
        if len(chunks) > 1 and len(sents) < 2:
            sents.extend(_sentences_of(chunks[1].text))
        body = " ".join(sents[:3])

    sources = ", ".join(dict.fromkeys(c.title for c in chunks[:3]))
    return f"{body}\n\n(Source: {sources})"


def _chunk_context_header(c: RetrievedChunk) -> str:
    loc = f" | Page {c.page_number}" if c.page_number is not None else ""
    para = f" Para {c.paragraph_start}" if c.paragraph_start is not None else ""
    return f"[{c.title} | Issue Date: {c.issue_date or 'unknown'}{loc}{para}]"


def _compose_public_llm(question: str, chunks: list[RetrievedChunk]) -> str | None:
    context = "\n\n".join(f"{_chunk_context_header(c)}\n{c.text}" for c in chunks[:6])
    messages = [
        {"role": "system", "content": templates.PUBLIC_PROMPT_SYSTEM},
        {"role": "user", "content": f"Question: {question}\n\nContext:\n{context}"},
    ]
    answer, _model = llm.chat_completion_chain(messages)
    return answer


def compose_private(question: str, sql_summary: str) -> str:
    if not sql_summary or sql_summary.startswith("No resident record"):
        return templates.MISSING_RECORD_MESSAGE
    return sql_summary


def compose_hybrid(question: str, sql_summary: str, chunks: list[RetrievedChunk]) -> str:
    sections: list[str] = []

    if sql_summary and not sql_summary.startswith("No resident record"):
        sections.append(f"Your account: {sql_summary}")
    else:
        sections.append(f"Your account: {templates.MISSING_RECORD_MESSAGE}")

    if chunks:
        policy = _extract_relevant_sentences(question, chunks)
        if policy:
            sections.append(f"Society rule: {policy} (Source: {chunks[0].title})")
        else:
            sections.append(f"Society rule: {templates.MISSING_DOCUMENT_MESSAGE}")
    else:
        sections.append(f"Society rule: {templates.MISSING_DOCUMENT_MESSAGE}")

    return "\n\n".join(sections)


def _extract_relevant_sentences(
    question: str, chunks: list[RetrievedChunk], max_sentences: int = 3
) -> str:
    """Two-stage answer extraction:

    1. Rank CHUNKS by how many DISTINCT question keywords they cover
       (coverage desc, distance asc) — this stops single-term boilerplate
       like "The Secretary reviewed resolutions…" from beating the chunk
       that actually answers the question.
    2. Extract keyword-scored sentences from the best chunks, rarity-weighted.

    Returns "" when nothing shares a distinctive keyword with the question —
    the off-topic signal for the domain guard.
    """
    q_words = _distinctive(_keywords(question)) or _keywords(question)
    if not q_words:
        return ""

    # Stage 1: chunk coverage of distinctive question terms.
    chunk_words: list[set[str]] = []
    chunk_roots: list[set[str]] = []
    for chunk in chunks:
        words = _keywords(chunk.text)
        chunk_words.append(words)
        chunk_roots.append({_root(w) for w in words})

    def term_present(term: str, idx: int) -> bool:
        if term in chunk_words[idx]:
            return True
        r = _root(term)
        if r in chunk_roots[idx]:
            return True
        return len(term) >= 4 and any(
            len(w) >= 4 and (w.startswith(term) or term.startswith(w))
            for w in chunk_words[idx]
        )

    coverage = [
        (sum(1 for qw in q_words if term_present(qw, i)), chunks[i].distance, i)
        for i in range(len(chunks))
    ]
    coverage = [c for c in coverage if c[0] > 0]
    if not coverage:
        return ""
    coverage.sort(key=lambda x: (-x[0], x[1]))
    best_chunk_idx = {c[2] for c in coverage[:3]}

    # Stage 2: sentence scoring inside the best chunks. A sentence scores as
    # its SINGLE rarest matched term (max chunk-level IDF) — so a boilerplate
    # sentence matching three common words never beats the one sentence
    # matching the question's rare topic word ("charging" over
    # "march/general/body").
    import math

    doc_freq: dict[str, int] = {}
    for _i, chunk in enumerate(chunks):
        words = _keywords(chunk.text)
        roots = {_root(w) for w in words}
        for qw in q_words:
            if qw in words or _root(qw) in roots:
                doc_freq[qw] = doc_freq.get(qw, 0) + 1

    n_chunks = len(chunks)

    def idf(term: str) -> float:
        # ln(1 + N/(df+1)) is always positive, even when a term appears in
        # every retrieved chunk (the plain ratio bottoms out at 0 there and
        # silently blanks simple one-word questions like "pet policy").
        return math.log(1 + n_chunks / (doc_freq.get(term, 0) + 1))

    scored: list[tuple[float, float, int, int, str]] = []
    for chunk_pos in sorted(best_chunk_idx):
        chunk_sents = _sentences_of(chunks[chunk_pos].text)
        for sent_pos, sent in enumerate(chunk_sents):
            words = _keywords(sent)
            roots = {_root(w) for w in words}
            best = 0.0
            matches = 0
            for qw in q_words:
                if qw in words or _root(qw) in roots:
                    best = max(best, idf(qw))
                    matches += 1
                elif len(qw) >= 4 and any(
                    len(w) >= 4 and (w.startswith(qw) or qw.startswith(w)) for w in words
                ):
                    best = max(best, 0.5 * idf(qw))
                    matches += 1
            if best:
                # max-IDF decides the topic; a small coverage bonus breaks
                # ties toward sentences answering more of the question
                # (the Rs-500 penalty sentence over the policy title line).
                score = best + 0.01 * (matches - 1)
                scored.append((score, chunks[chunk_pos].distance, chunk_pos, sent_pos, sent))

    if not scored:
        return ""

    scored.sort(key=lambda x: (-x[0], x[1]))
    # Dedupe identical sentences (overlap between chunks).
    seen: set[str] = set()
    picked: list[tuple[float, float, int, int, str]] = []
    for item in scored:
        key = item[4].lower().strip()
        if key in seen:
            continue
        seen.add(key)
        picked.append(item)
        if len(picked) == max_sentences:
            break

    # Figures/times usually sit in the sentence AFTER the topical one
    # ("...allowed entry" -> "...not permitted after 8:00 PM"), so append the
    # following sentence of the same chunk to the top pick.
    top = picked[0]
    chunk_sents = _sentences_of(chunks[top[2]].text)
    if top[3] + 1 < len(chunk_sents):
        nxt = chunk_sents[top[3] + 1]
        if nxt.lower().strip() not in {p[4].lower().strip() for p in picked}:
            picked[0] = (top[0], top[1], top[2], top[3], f"{top[4]} {nxt}")

    picked.sort(key=lambda x: (x[2], x[3]))  # document order
    return " ".join(sent for _, _, _, _, sent in picked)
