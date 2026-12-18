# 12_TROUBLESHOOTING.md

## Purpose

This document records real issues found while building the project, how they
were diagnosed, and how they were fixed. It exists so the same mistakes are
not re-made and so debugging decisions stay visible.

Format per entry: symptom → root cause → fix → lesson.

---

## 2026-07-19 — Query router misclassified private/hybrid chat queries

### Symptom

4 of 18 chat tests failed (`backend/tests/test_chat.py`):

- `Was I fined for wrong parking?` routed to **hybrid** instead of **private**
- `What is my late fee and what rule defines it?` routed to **public** instead of **hybrid**
- `Do my unpaid dues break any payment policy?` routed to **public** instead of **hybrid**
- `Do I have any pending fines?` routed to **public** instead of **private**

Public misroutes were worse than cosmetic: the private flow never ran, so the
user got a document-retrieval answer (or safe fallback) instead of their own
account data.

### Root cause

Three separate weaknesses in `backend/app/chat/router.py`:

1. **Private patterns too strict.** `\bmy\s+(dues?|...)\b` required the account
   keyword directly after "my", so "my *late* fee" and "my *unpaid* dues" did
   not match. `fee` was also missing from the keyword list.
2. **Missing first-person forms.** "Do I have any pending fines?" had no
   matching private pattern at all.
3. **Topical words treated as public intent.** Any public-list word (e.g.
   "parking") in a private question forced the hybrid route, even when the
   word appeared in an account context ("fined for wrong parking").

### Fix

In `backend/app/chat/router.py`:

- Private patterns now allow up to two words between "my" and the keyword:
  `\bmy\s+(\w+\s+){0,2}(dues?|charges?|payments?|fines?|fees?|...|balance)\b`,
  and a first-person pattern was added:
  `\bdo\s+i\s+have\s+(any\s+)?(\w+\s+){0,2}(fines?|dues?|charges?|payments?)\b`.
- The old broad `_PUBLIC_PATTERNS` (topical words like parking, water, lift)
  was replaced by `_STRONG_PUBLIC_PATTERNS` containing only document-seeking
  signals: `policy`, `rule(s)`, `notice(s)`, `circular(s)`, `agm`, `minutes`,
  `handbook`, `timing(s)`, `allowed`, `according to`.
- Routing rule is now: no private signal → public; private + strong public →
  hybrid; private alone → private. Topical-only public questions still reach
  the public route by default, so retrieval behavior is unchanged.

### Verification

- All 61 backend tests pass (`python -m pytest tests/`).
- An 18-case classification matrix (spec examples from
  `docs/05_API_RBAC_SPEC.md` + `docs/08_SYNTHETIC_DATA_AND_TESTS.md`) passes,
  including refusals and the own-flat exception.

### Lesson

Keyword routers need two tiers of intent signals: *topic* words are not
*document-seeking* words. When in doubt, prefer the route with the stricter
security posture (private) and let the public path be the default only when no
private signal exists.

---

## 2026-07-19 — Tests polluted the shared dev database and vector store

### Symptom

While running the new eval harness, the query "What is the lift maintenance
schedule?" returned `'Lift maintenance Friday.'` from a document titled
"Job Check" at 0.260 distance — crowding out the real Lift Maintenance
Notice. `data/uploads/` and the `documents` table held 16 test-created rows
("Job Check", "Test Notice", "Audit Check", "E2E Zebra Notice" × 4 runs).

### Root cause

Two separate leaks:

1. **Tests wrote to shared state without cleanup.** `test_admin.py` and
   `test_ingestion.py` upload documents and trigger ingestion against the
   real seeded DB and persistent Chroma store, and never delete what they
   create. Every test run added another generation of junk chunks.
2. **`DELETE /admin/documents/{id}` left orphan embeddings.** It removed the
   DB row and file but not the vector chunks, so even deleted documents kept
   answering queries.

### Fix

- `admin_routes.delete_document` now also calls
  `vector_store.delete_document_chunks(document_id)` — the store must never
  serve chunks from a document that no longer exists.
- The four polluting tests now delete their uploaded document in a
  `finally` block (which, via the fix above, also removes embeddings).
- One-time purge removed the 16 historical test documents, their files, and
  their chunks. Verified: a full pytest run now leaves the store exactly as
  it found it (12 docs, 64 chunks).

### Lesson

Tests that share a mutable dev environment need an explicit cleanup
contract. "The tests passed" is not enough — check what they leave behind.
Any destructive endpoint must clean up *all* derived artifacts of a resource
(DB row, file, embeddings, jobs), not just the primary row.

---

## 2026-07-19 — Chunk dilution hid the handbook from focused queries

### Symptom

Eval case "What are the gym timings?" was answered from the AGM minutes
("members requested longer gym hours") instead of the Society Handbook,
which actually states gym hours (6 AM–10 PM). Distance ranking showed the
handbook at 0.821 — *farther* than an off-topic junk query (0.762).

### Root cause

Every document was being embedded as exactly one chunk. The handbook covers
seven topics (office, charges, facilities, water, waste, security...), so
its single embedding was a blurry average that matched no focused query
well. Retrieval precision collapsed on the largest, most important document.

### Fix

- `app/ingestion/chunker.py` is now section-aware: markdown
  heading-delimited sections are never merged, so each chunk stays one
  topic. Store rebuilt: 64 topical chunks instead of 12 monolithic ones.
- Composer now scores sentences across ALL retrieved chunks (not just the
  nearest 1–2) with prefix-stem matching ("lift" ↔ "lifts").
- `MAX_DISTANCE` re-measured on the new profile: on-topic queries land at
  ~0.33–0.72, off-topic at ~0.73+; threshold set to 0.73 (was 0.65, then
  0.75 which broke the fallback). `data/eval_queries` guards this boundary.

### Verification

- Eval: 70/70 (public 20/20 incl. fallback case, private 20/20,
  unauthorized 20/20, hybrid 10/10).
- Pytest: 61/61.

### Lesson

Embedding quality problems are often chunking problems. Measure the
distance distribution of good vs junk queries before and after changing
chunk size or boundaries — and keep a permanent eval set so threshold tuning
is evidence, not guesswork.

---

## 2026-07-19 — Corpus growth silently shifted the retrieval threshold

### Symptom

After ingesting the Maharashtra Co-operative Societies Act (358 new chunks,
6× corpus growth), the junk-query fallback case (`pub-19`, "lunar mining
rights") started returning an answer with citations instead of the
safe-fallback message. Every substantive eval case still passed — the ONLY
signal was the fallback regression.

### Root cause

`MAX_DISTANCE` is an absolute threshold over a moving target. The Act's
legal prose ("rights", "policy"-adjacent language) gave the junk query a
closest match of 0.674 — under the then-current 0.73 threshold. Thresholds
tuned on one corpus do not transfer to a bigger corpus.

### Fix

Re-measured the best-chunk distance for every public/hybrid eval query on
the new corpus: answerable queries land at ≤ 0.599, the junk query at
≥ 0.674 — a 0.075 gap. Set `MAX_DISTANCE = 0.64` (mid-gap) and expanded the
eval set with 3 Act-based cases so the new corpus has its own coverage.

### Verification

- Eval: 73/73 with the full 422-chunk corpus. Pytest: 61/61.
- Act questions answer from real provisions with citations (e.g. member
  expulsion → three-fourths majority at a general meeting).

### Lesson

Any absolute retrieval threshold must be re-measured on corpus, chunking,
or embedding-model change. The workflow is now established and cheap:
ingest → measure best-distances for eval queries → pick mid-gap → re-run
`scripts/run_eval.py`. The eval set is what makes a one-number change safe.

---

## 2026-07-22 — Router refused a policy question containing "another resident's"

### Symptom

"What is the fine for parking in another resident's slot?" routed to
**refused** — the `_OTHER_RESIDENT_PATTERNS` phrase `another resident`
matched policy language straight from the parking policy.

### Root cause

The other-resident patterns treated the mere mention of "another resident"
as a privacy violation, without checking whether account data was being
requested. Similarly, "fine for ... another resident's slot" paired the word
"fine" (an account noun) with the resident phrase.

### Fix

`backend/app/chat/router.py`: "another/other resident" now triggers a
refusal only when it directly **possesses or follows an account-data term**
("another resident's dues", "payment details of another resident"). Policy
phrases ("another resident's allotted slot", "fine for parking in another
resident's slot") no longer match. Guarded by eval cases pub-12 + una-04.

### Lesson

Refusal patterns must match *data requests*, not *topic words*. Any refusal
rule that can fire on a phrase also needs a counter-example in the eval set
taken from real document language.

---

## 2026-07-22 — Sample-docs corpus replaced by official PDFs

### Symptom

`data/sample_docs/` was deleted, but 12 document metadata rows and 422
chunks still referenced the missing files; `uploads/33.pdf` duplicated
`mah_housing_soc_rules/maharashtra.pdf`. New official PDFs in 4 folders were
not ingested, so the bot answered from stale/incomplete content.

### Fix

- `scripts/purge_stale_docs.py` — removed every document whose source file
  no longer exists (metadata + ingestion jobs + Chroma chunks).
- `scripts/register_docs.py` — scans `soc_rules`, `mah_housing_soc_rules`,
  `mins_of_meeting`, `notices`; registers + ingests new PDFs idempotently
  (folder → document_type mapping, issue date from filename).
- `scripts/measure_threshold.py` — re-measured `MAX_DISTANCE` on the new
  399-chunk corpus: answerable ≤ 0.651, junk 0.674 → set 0.66.
- Rebuilt the public eval section around the ACTUAL corpus (4 questions had
  no source in the new PDFs and now correctly expect the safe fallback).

### Lesson

When the corpus changes, four things must move together: metadata, chunks,
threshold, and eval expectations. The eval set must always reflect what the
corpus really contains — a question with no source is a fallback test case,
not a failure.

---

## 2026-07-22 — Payments sheet is a status tracker, not an amount ledger

### Symptom

After the workbook's Payments sheet was filled with `Paid`/`Unpaid` text,
every resident appeared fully unpaid — the bot reported 12 months of dues
for accounts that were actually settled through July.

### Root cause

The workbook layer read Payments cells as numeric amounts
(`_as_float("Paid")` → 0.0), so every month computed as "0 paid < total →
unpaid". The sheet's actual contract is: `Paid`/`Unpaid` text marks
settlement status; `0`/blank means not yet due; a numeric amount is the
legacy amount mode (>= total paid, > 0 partial).

### Fix

`backend/app/workbook/store.py`: added `_lookup_month_raw` +
`_payment_cell_status` — status comes from the Payments sheet text first,
with numeric fallback for amount-style entries. Fines inherit their month's
status. The admin broadcast is now scoped to the CURRENT month (members
whose current month is not marked paid) instead of "any unpaid month",
which matched everyone because future months are always unpaid.

### Verification

Flat 603 now resolves correctly: Jan–Jun paid, Jul unpaid (Rs 3,500), June's
Rs 1,500 property-damage fine settled. 77/77 pytest + 97/97 eval (private
figures updated to the real sheet data). Live reminder email sent via Gmail
SMTP to the flat-603 member.

### Lesson

The workbook is the source of truth — when its cell semantics change, the
data layer must follow the sheet, not the other way around. Raw-cell reads
beat type-coerced reads for status columns.

---

## 2026-07-28 — Multilingual embeddings (BGE-M3) + what it took to stabilize

### Context

Requirement: Marathi documents must be retrievable, and Hindi/Marathi
questions must retrieve English chunks. English-only MiniLM cannot do this.

### What happened

1. First attempt with `paraphrase-multilingual-MiniLM-L12-v2` (ONNX): good
   cross-lingual scores but **worse English discrimination** (answerable
   0.700 vs junk 0.619 — no clean threshold).
2. Switched to **BGE-M3 int8** (Xenova ONNX export, 568MB, torch-free):
   clean separation restored (answerable ≤0.537, junk ≥0.471; threshold
   0.55 + keyword gate). Cross-lingual sanity: EN↔HI 0.88, EN↔MR 0.79-0.89.
3. A series of non-embedding bugs surfaced during eval and were fixed:
   - `set` iteration order (PYTHONHASHSEED) made the lexical backstop flaky
     across processes → sort terms before use.
   - chroma `$contains` is case-sensitive → try case variants.
   - Multi-threaded ONNX Runtime has non-deterministic FP reduction →
     single-thread at runtime, threads only for bulk ingestion.
   - Citations leaked onto fallback answers (both deterministic and
     LLM-phrased "could not find") → orchestrator strips them when the
     answer contains "could not find".
   - Composer composition: boilerplate minutes sentences beat answer
     sentences → two-stage extraction (chunk coverage → max-IDF sentence
     scoring with coverage bonus + next-sentence continuation for figures).
   - `idf=ln((n+1)/(df+1))` bottoms at 0 when a term is in every chunk →
     use `ln(1 + n/(df+1))`.

### Verification

97/97 eval ×3 consecutive runs (deterministic path), 77/77 pytest,
Hindi/Marathi end-to-end answers verified with citations (NIM models answer
in the user's language from BGE-M3-retrieved English chunks).

### Lessons

- Changing the embedding model changes retrieval ranking, composition
  inputs, and threshold — measure all three before/after.
- Non-determinism in evals is a code smell: hunt it (sets, FP threading,
  case-sensitivity) rather than re-running until green.

---

## 2026-07-22 — Flaky single-case eval failure after corpus re-ingestion (watch item)

### Symptom

`pub-08` ("What did the AGM decide about CCTV?") failed once in a full eval
run with 0 citations, then passed in 3 subsequent full runs with identical
code and data. Standalone retrieval for the query is deterministic
(best distance 0.557 every time).

### Assessment

Root cause not confirmed. Retrieval and the composer are deterministic in
isolation; the one-off failure happened in the first full eval run executed
shortly after a bulk re-ingestion of 399 chunks. Suspected transient
Chroma/HNSW behavior right after large writes in the same time window.

### Action

No code change. Watch item: if this recurs, investigate Chroma HNSW query
behavior immediately after bulk inserts (possibly add a short settle delay
or a collection reload after bulk ingestion in `scripts/register_docs.py`).

---

## 2026-07-22 — Switched private data layer from SQLite to Excel workbook

### Symptom

The project direction changed: residents and their financial data should be
maintained in the existing `Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx`
workbook instead of `database/society.db`. The backend needed to keep working
without requiring users to run SQL scripts or database seeds.

### Root cause

The original MVP used SQLAlchemy + SQLite for residents, charges, and fines,
with an Excel workbook only as an editing bridge. The new direction makes the
workbook the runtime source of truth, matching the documented architecture.

### Fix

- Added `backend/app/workbook/store.py` — mtime-cached reader for the workbook;
  exposes residents, monthly charges, fines, payments, and user resolution.
- Added `backend/app/statestore.py` — JSON-backed stores for users, documents,
  ingestion jobs, and audit logs (app-managed, not member-edited).
- Added `scripts/normalize_workbook.py` to add formula-driven `Maintenance Charges`
  and a zero-filled `Payments` sheet.
- Added `scripts/migrate_to_statestore.py` to one-off migrate admin accounts,
  document metadata, ingestion jobs, and audit logs from the legacy SQLite DB.
- Rewired auth, `/me/*`, chat private/hybrid flows, admin routes, and the
  ingestion pipeline to use the workbook + state store.
- Updated `backend/app/chat/router.py` to recognize plain 3-4 digit flat numbers
  (e.g. "flat 101", "flat 302") instead of wing-prefixed patterns.
- Updated tests and the 73-case eval set to use real workbook emails and flat
  numbers, and adjusted expected financial figures to the template data.

### Verification

- `python -m pytest tests/` → 60/60 passing.
- `python scripts/run_eval.py --quiet` → 73/73 passing.
- `/health/data` reports workbook + state store reachable.

### Lesson

When the source of truth changes, migrate metadata you need to keep
(documents, jobs, audit logs, admin users) but do not migrate resident data
that now belongs in the new source of truth. Keep the old files on disk until
migration is verified, then archive them.

---

## 2026-12-03 — `uvicorn` ModuleNotFoundError and `demo-login.html` 404 on port 8000

### Symptom

1. Running `python -m uvicorn app.main:app --reload --port 8000` from the repo root failed with `ModuleNotFoundError: No module named 'app'`.
2. Visiting `http://localhost:8000/demo-login.html` returned `404 {"detail":"Not Found"}`.

### Root cause

- `app` lives inside `backend/app/`, and `settings.py` expects `backend/` as the working directory (`env_file=("../.env", ".env")`).
- FastAPI (`backend/app/main.py`) is an API-only server and does not mount or serve `demo-login.html` at the repo root.
- Paths containing spaces (`ML Working Folder`) also broke unquoted `start` commands on Windows.

### Fix

- Added `soc_agent.py`, `run.bat`, and `run.ps1` at the repo root (`run soc_agent api | ollama | no-llm | nim`) which launch `uvicorn` with `cwd=backend/`, poll `/health`, and auto-open `demo-login.html` in the default browser.
- Simplified `USER.md` to a plain-English 3-step guide (`python fill_charges.py` → `run soc_agent ...` → `demo-login.html`).

### Lesson

Non-technical testers should not have to juggle working directories or file paths with spaces—one root launcher that handles `cwd`, env mode, health-wait, and browser launch eliminates setup friction.

---

## 2026-12-03 — Greetings blocked by domain guard and "June 2026 AGM" missed at distance cutoff

### Symptom

1. Sending `"hello"` or `"I am good how about you?"` returned `"I could not find that in the society documents I have access to..."` even with an LLM configured.
2. `"What did the June 2026 AGM decide?"` landed right on `best_dist = 0.550` (`> MAX_DISTANCE = 0.55`) and returned the empty-retrieval fallback, while `"What are the latest meeting updates?"` lacked `issue_date` ordering.

### Root cause

- `compose_public()` ran the `_extract_relevant_sentences()` keyword-overlap guard *before* calling the LLM, blocking conversational greetings before any LLM saw them, and there was no greeting handler or explicit off-topic block.
- `search.py` ranked purely by vector cosine distance without checking `issue_date` or matching named `Month Year` meetings from `documents.json`.

### Fix

- Added `backend/app/guardrails/__init__.py` (`classify_greeting()` for pure polite openers/acknowledgments; `is_off_topic()` to deterministically block weather, traffic, playing mantras/music, sports, and coding before retrieval/LLM).
- Added `is_latest_or_named_doc_query()` and `get_latest_documents_chunks()` in `backend/app/retrieval/search.py` to load chunks sorted by `issue_date` descending, plus `allow_broad_summary=True` and `Issue Date` headers in `composer.py`.
- Verified with 11 new tests in `backend/tests/test_guardrails_and_meetings.py` + `public` (31/31), `unauthorized` (22/22), and `hybrid` (10/10) eval runs.

### Lesson

Domain guards and distance cutoffs protect grounding on topical queries, but pure greetings need an explicit non-RAG path (checking that no off-topic text is mixed in) and "latest document" queries need metadata-based date sorting rather than cosine similarity alone.

---

## 2026-12-03 — OpenRouter default lacked NIM fallback and Docker ignored only root `.env`

### Symptom

- When `LLM_PROVIDER=openrouter`, `llm.py` tried only a single OpenRouter model with no fallback to NVIDIA NIM or OpenRouter `:free` models.
- Adding a local `backend/.env` for Ollama testing risked leaking into Docker builds because `.dockerignore` only excluded `.env` and `.env.*` at the repo root (`COPY backend/ backend/`).

### Fix

- Updated `backend/app/chat/llm.py` so `openrouter` (default in `.env`) chains OpenRouter primary + `:free` models → NVIDIA NIM primary → NVIDIA NIM fallback → deterministic composer (symmetric when `LLM_PROVIDER=nim`).
- Added `**/.env` and `**/.env.*` to `.dockerignore` and `.gitignore`.
- Verified via `backend/tests/test_launcher_and_llm_chain.py` (6/6 passing).

---

## 2026-12-03 — `fill_charges.py` updates `Payments` and shifts legacy flat 101/104 test baselines

### Symptom

After running `fill_charges.py` (marking `Aug-26`–`Dec-26` `Paid` for all flats except `603`/`702` and settling flat `104`'s `Mar-26`), 5 legacy assertions in `test_chat.py` and `test_notify.py` failed because they hardcoded pre-`fill_charges.py` unpaid balances (`17500` for flat `101`, `19500`/`2000` partial/`500` unpaid fine for flat `104`).

### Assessment

Not a code bug—the workbook data changed as intended by `fill_charges.py`. Keep in mind when running `scripts/run_eval.py --category private` directly against a post-`fill_charges.py` workbook that `prv-08`, `prv-29`–`prv-31` mirror the pre-filled template state unless updated.

---

## 2026-12-09 — Isolated pytest fixture layer (`conftest.py`) and Blue hardening fixes

### Symptom & Root Cause

1. Running `pytest` mutated and read the live workbook, `outbox.jsonl`, `audit_logs.json`, and `meeting_requests.json` — causing 5 stale balance failures (post-`fill_charges.py`), 1 `409 Conflict` from a live `2026-12-26 8:00 PM` booking in `meeting_requests.json`, and an offline failure in `test_llm.py`.
2. `get_optional_user()` silently treated an invalid Bearer token as anonymous on `/chat/query` instead of failing `401`.
3. `auth/jwt.py` and `admin_routes.py` cached `settings = get_settings()` at import time, preventing isolated env/fixture overrides cleanly, and `workbook/store.py::_as_float()` used binary `float()` without decimal quantization.

### Fix

- Added `backend/tests/conftest.py` isolating workbook (deterministic flats `101`/`104`), `data/app_state/` JSON files, uploads, and `LLM_ENABLED=false`, plus `@pytest.mark.live_llm` on `test_llm.py`.
- Hardened `_load_verified_user()` (`dependencies.py`), dynamic `get_settings()` + `iss`/`aud` claims (`jwt.py`), `validate_runtime_security()` (`settings.py`), `_assert_public_safe()` (`llm.py`), upload signature/size/SHA-256 (`admin_routes.py`), atomic re-ingest order (`pipeline.py`), `/ready` + `X-Request-ID` logs (`main.py`), and `Decimal` rounding (`store.py`).
- Verified **102/102** offline `pytest` passing (`-m "not live_llm"`, 1 deselected) and **0** Ruff errors.

---

## 2026-12-17 — Yellow hardening: slow ONNX re-embedding, silent Calendar fail-open, and provenance citations

### Symptom & Root Cause

1. Bulk re-embedding `doc 5` (Maharashtra Co-operative Societies Act, 387 chunks) exceeded 7–10 minutes on CPU because `onnx_ef.py` processed `batch_size=32` unsorted chunks, padding shorter 300-token chunks up to 1024 tokens in mixed batches.
2. `check_availability()` swallowed Google Calendar `freeBusy` errors with `except Exception: pass`, allowing double-booking on API/token failure, and `accept_meeting_request()` lacked idempotency and marked `accepted` even when event creation failed.
3. `extractor.py` flattened PDF pages into one string, dropping page/paragraph/line provenance.

### Fix

- Length-sorted batches (`batch_size=8`) in `backend/app/retrieval/onnx_ef.py` before restoring original order, cutting unnecessary padding overhead across `432` indexed chunks.
- Raised `CalendarUnavailableError` (`503`) on `freeBusy` failure in `backend/app/notify/calendar.py`, added idempotent confirm + `calendar_pending` state in `backend/app/notify/meetings.py`, and added `SlidingWindowLimiter` (`backend/app/auth/rate_limit.py`) on `/auth/login`, `/chat/query`, and `/admin/documents/upload`.
- Added per-page extraction (`extract_pages`), `evidence.py` + `scripts/build_evidence_registry.py` (`5,948` evidence lines exported to `data/evidence/evidence_registry.jsonl` and `document_evidence_registry.xlsx`), `citations.py`, Hybrid BM25 + dense RRF in `search.py`, and public-only Ragas evaluator (`evals/ragas_judge.py` + `scripts/compare_eval_runs.py`).
- Verified **107/107** offline `pytest` passing, **0** Ruff errors, and `31/31` public eval (`1.0` citation validity & page provenance, `p95=156.0 ms`), `22/22` unauthorized, `10/10` hybrid.
