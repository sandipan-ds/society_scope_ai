# 13_FUNCTION_DEPENDENCY_TREE.md

## Purpose

This document maps the **top-down hierarchical function dependencies** of **Society Scope AI**, along with exact file paths, leaf dependencies, and a reverse debugging index.

**How to read every tree below:**
- **Top node** = Entry point / caller (FastAPI route handler or CLI `main()`)
- **Downward arrow (`↓`) / child branch** = Function it depends on (calls below it)
- **Bottom `[leaf]` nodes** = Terminal storage, configuration, model inference, or external API functions (`settings.py`, `workbook/store.py`, `statestore.py`, `onnx_ef.py`, `calendar.py`, `service.py`, `llm.py`)

> When a runtime error occurs, either **follow the failing endpoint top-down** in Section 1–7 to trace what it calls, or **look up the failing leaf/error in Section 8–9** to see every caller that depends on it.

---

## 0. App Boot, Middleware & System Endpoints (`backend/app/main.py`)

```text
uvicorn app.main:app
  ├──→ _lifespan() → validate_runtime_security()  (backend/app/config/settings.py)  [blocks dev defaults in prod/staging]
  ├──→ request_context_and_logging()  (backend/app/main.py)  [attaches X-Request-ID, logs JSON telemetry]
  ├──→ health()  (GET /health) → get_settings()
  ├──→ health_data()  (GET /health/data) → get_settings().members_data_path + app_state_path  [sanitized 503 on error]
  └──→ readiness()  (GET /ready) → members_data_path + bge-m3-int8 check + count_chunks() (vector_store.py)
```

---

## 1. Auth & Request-Time RBAC Dependency Tree

Every protected endpoint (`/auth/me`, `/me/*`, `/admin/*`, and optionally `/chat/query`) resolves the caller **before** route logic runs.

### Protected Endpoint Gate (`Depends(...)`)
```text
get_current_user() / get_optional_user() / require_role()  (backend/app/auth/dependencies.py)
        ↓
_load_verified_user()  (backend/app/auth/dependencies.py)  [never downgrades invalid Bearer token]
        ↓
get_subject_and_roles()  (backend/app/auth/jwt.py)
        ↓
decode_access_token()  (backend/app/auth/jwt.py)  [leaf: PyJWT + iss/aud + get_settings()]
        ↓
_resolve_user()  (backend/app/auth/dependencies.py)
        ↓
get_user_by_email()  (backend/app/workbook/store.py)
        ├──→ get_resident_by_email() → get_residents() → _get_resident_df() → _load_sheets() → _workbook_path() → get_settings()  [leaf: Excel workbook]
        └──→ get_user() → _ensure_admin_seeded() / _load() → _path() → _state_dir() → get_settings()  [leaf: data/app_state/users.json]
```

### `POST /auth/login` & `GET /auth/me`
```text
login()  (backend/app/auth/routes.py)  [Depends(rate_limit("login")) → SlidingWindowLimiter]
  ├──→ get_user_by_email()  (backend/app/workbook/store.py)  [leaf: Excel / users.json]
  ├──→ verify_password()  (backend/app/auth/passwords.py)
  │         ├──→ _truncate()  (backend/app/auth/passwords.py)
  │         └──→ get_settings()  (backend/app/config/settings.py)  [leaf]
  ├──→ _roles_for()  (backend/app/auth/routes.py)
  ├──→ create_access_token()  (backend/app/auth/jwt.py)  [leaf: PyJWT + iss/aud + get_settings()]
  └──→ add_audit_log()  (backend/app/statestore.py)  [leaf: data/app_state/audit_logs.json]

me()  (backend/app/auth/routes.py)
  ├──→ get_current_user()  (backend/app/auth/dependencies.py)
  ├──→ _roles_for()  (backend/app/auth/routes.py)
  └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]
```

---

## 2. Chat Orchestration Tree (`POST /chat/query`)

Single conversational entry point: `chat_query() (backend/app/api/chat_routes.py)` calls `handle_query() (backend/app/chat/orchestrator.py)`, which enforces routing and guardrails **deterministically before any LLM call**.

```text
chat_query()  (backend/app/api/chat_routes.py)  [Depends(rate_limit("chat")) → SlidingWindowLimiter]
        ↓  (auth optional via get_optional_user() in dependencies.py)
handle_query()  (backend/app/chat/orchestrator.py)  [returns status: answered | partial | insufficient_evidence | refused]
        │
        ├── 1. Route Classification (runs first)
        │         ↓
        │    classify()  (backend/app/chat/router.py)
        │         ├──→ _matches_any()  (backend/app/chat/router.py)
        │         └──→ _by_intent()  (backend/app/chat/router.py)
        │               ↳ Route.REFUSED → add_audit_log() (statestore.py) + templates.REFUSAL_MESSAGE  [leaf]
        │
        ├── 2. Pending Multi-Turn Meeting Follow-up (when user has flat_no & active session)
        │         ├──→ _should_pivot_away_from_pending_meeting()  (backend/app/chat/orchestrator.py)
        │         │         ├──→ parse()  (backend/app/chat/private_query.py)
        │         │         └──→ is_latest_or_named_doc_query()  (backend/app/retrieval/search.py)
        │         ├──→ extract_meeting_details()  (backend/app/chat/private_query.py)
        │         └──→ create_chat_meeting_request()  (backend/app/chat/private_context.py) → submit_meeting_request()  (notify/meetings.py)
        │
        ├── 3. Greeting Check
        │         ↓
        │    classify_greeting()  (backend/app/guardrails/__init__.py)  [leaf]
        │         └──→ add_audit_log()  (statestore.py) + _with_meeting_reminder()  (orchestrator.py)
        │
        ├── 4. Route.PRIVATE Branch (requires user + flat_no)
        │         ├──→ parse()  (backend/app/chat/private_query.py)
        │         │         ├──→ _extract_month()
        │         │         ├──→ _extract_fine_type()
        │         │         ├──→ _extract_channel()
        │         │         └──→ extract_meeting_details()
        │         ├──→ (if meeting request) create_chat_meeting_request()  (backend/app/chat/private_context.py)
        │         │         └──→ submit_meeting_request()  (backend/app/notify/meetings.py)
        │         └──→ (else account Q&A) answer_private()  (backend/app/chat/private_context.py)
        │                   ├──→ answer_meeting_status() → list_meeting_requests()  (statestore.py)  [leaf]
        │                   ├──→ private_summary() → get_dues_for(), get_fines_for()  (me_service.py → workbook/store.py)  [leaf]
        │                   ├──→ _answer_payment_history() → get_payments_for()  (me_service.py → workbook/store.py)  [leaf]
        │                   ├──→ _answer_fine_type() / _answer_any_fine() / _answer_payment_status() / _answer_total_charges()
        │                   └──→ _answer_notify() → send_email() / send_sms()  (notify/service.py)  [leaf: SMTP / outbox.jsonl]
        │                             ↓
        │                        compose_private()  (backend/app/chat/composer.py)
        │
        ├── 5. Route.HYBRID Branch (requires user + flat_no)
        │         ├──→ private_summary()  (backend/app/chat/private_context.py)  [leaf: workbook/store.py]
        │         ├──→ search() → filter_relevant()  (backend/app/retrieval/search.py)  [see RAG Retrieval subtree]
        │         ├──→ compose_hybrid() → _extract_relevant_sentences()  (backend/app/chat/composer.py)
        │         └──→ _is_insufficient_answer() → build_verified_citations()  (chat/citations.py) + add_audit_log()  (statestore.py)
        │
        ├── 6. Off-Topic Guardrail
        │         ↓
        │    is_off_topic()  (backend/app/guardrails/__init__.py)  [leaf]
        │         └──→ add_audit_log()  (statestore.py) + templates.MISSING_DOCUMENT_MESSAGE
        │
        └── 7. Route.PUBLIC Branch (RAG + optional LLM)
                  ├──→ is_latest_or_named_doc_query()  (backend/app/retrieval/search.py)
                  ├──→ (if latest/named) get_latest_documents_chunks()  (backend/app/retrieval/search.py)
                  │         ├──→ list_documents()  (backend/app/statestore.py)  [leaf: documents.json]
                  │         └──→ _chunks_for_document() → _get_collection()  (backend/app/retrieval/vector_store.py)
                  ├──→ (else) search() → filter_relevant()  (backend/app/retrieval/search.py)  [Hybrid BM25 + dense RRF]
                  │         ├──→ _get_collection() → _new_client()  (backend/app/retrieval/vector_store.py, telemetry disabled)
                  │         ├──→ _get_bm25_index() → _BM25Index.rank()  (search.py)
                  │         └──→ _get_ef() → bge_m3_ef() → OnnxSentenceEF.__call__()  (onnx_ef.py, length-sorted batches)  [leaf: ONNX BGE-M3 + ChromaDB]
                  ├──→ compose_public()  (backend/app/chat/composer.py)
                  │         ├──→ _extract_relevant_sentences()  (backend/app/chat/composer.py)
                  │         ├──→ is_configured()  (backend/app/chat/llm.py)
                  │         └──→ _compose_public_llm() → _chunk_context_header()  (backend/app/chat/composer.py)
                  │                   ↓
                  │              chat_completion_chain()  (backend/app/chat/llm.py)
                  │                   ├──→ _assert_public_safe()  (backend/app/chat/llm.py)  [blocks canary/secret/private-ledger leaks]
                  │                   ├──→ _chain_steps() → _openrouter_steps() / _nim_steps()  (llm.py)
                  │                   └──→ get_settings()  (config/settings.py)  [leaf: httpx OpenRouter/NIM/Ollama]
                  └──→ _is_insufficient_answer() → build_verified_citations()  (chat/citations.py)  [page/para/line/evidence_ids/excerpt]
```

---

## 3. Resident Self-Service Tree (`/me/*`)

```text
my_profile() / my_dues() / my_payments() / my_fines()  (backend/app/api/me_routes.py)
  ├──→ get_current_user()  (backend/app/auth/dependencies.py)
  ├──→ _flat_no_or_404()  (backend/app/api/me_routes.py)
  ├──→ get_profile() / get_dues_for() / get_payments_for() / get_fines_for()  (backend/app/api/me_service.py)
  │         ↓
  │    get_resident_by_flat() / get_dues() / get_payments() / get_fines()  (backend/app/workbook/store.py)
  │         ├──→ get_monthly_charges() / _get_resident_df() / _get_fine_df() / _get_payments_df()
  │         ├──→ _load_sheets() → _workbook_path() → get_settings()  [leaf: .xlsx]
  │         └──→ _maintenance_base_amount() → get_settings()  [leaf]
  └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]

my_meetings()  (backend/app/api/me_routes.py)
  ├──→ _flat_no_or_404()  (backend/app/api/me_routes.py)
  ├──→ list_meeting_requests()  (backend/app/statestore.py)  [leaf: meeting_requests.json]
  ├──→ _meeting_out()  (backend/app/api/me_routes.py)
  └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]
```

---

## 4. Committee Meeting Scheduling & Google Calendar / Meet Tree

Used by **both** resident chat (`POST /chat/query`), resident portal (`POST /me/meetings`), and admin portal (`/admin/meetings/*`).

### Resident Submission (`POST /me/meetings` or chat)
```text
create_my_meeting()  (backend/app/api/me_routes.py)
   [or create_chat_meeting_request()  (backend/app/chat/private_context.py)]
        ↓
submit_meeting_request()  (backend/app/notify/meetings.py)
        ├──→ get_resident_by_flat()  (backend/app/workbook/store.py)  [leaf: .xlsx]
        ├──→ (if date & time given) parse_slot()  (backend/app/notify/calendar.py)
        │         ├──→ _parse_date_str() → _society_tz() → get_settings()  (settings.py)
        │         ├──→ _parse_time_str()
        │         └──→ _format_time_label()
        ├──→ validate_office_hours()  (backend/app/notify/calendar.py)  [raises OfficeHoursError]
        ├──→ check_availability()  (backend/app/notify/calendar.py)  [raises SlotConflictError or CalendarUnavailableError]
        │         ├──→ list_meeting_requests()  (backend/app/statestore.py)  [checks accepted, modified, calendar_pending]
        │         ├──→ is_google_calendar_configured()  (calendar.py → settings.py)
        │         └──→ _google_freebusy()  (backend/app/notify/calendar.py)  [fail-closed 503 on Calendar API failure]
        │                   └──→ _get_access_token() → _read_client_credentials()  [leaf: Google OAuth + freeBusy API]
        ├──→ create_meeting_request()  (backend/app/statestore.py)  [leaf: meeting_requests.json]
        ├──→ list_users() → send_email()  (backend/app/notify/service.py)  [leaf: notify admins]
        └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]
```

### Committee Accept / Modify & Reject (`POST /admin/meetings/{id}/accept|reject`)
```text
accept_committee_meeting()  (backend/app/api/admin_routes.py)
        ↓
accept_meeting_request()  (backend/app/notify/meetings.py)
        ├──→ get_meeting_request()  (backend/app/statestore.py)  [leaf]
        ├──→ parse_slot() → validate_office_hours() → check_availability()  (backend/app/notify/calendar.py)
        ├──→ create_calendar_meeting()  (backend/app/notify/calendar.py)
        │         ├──→ is_google_calendar_configured()  (calendar.py)
        │         └──→ _get_access_token()  (calendar.py)  [leaf: Google Calendar events.insert + Google Meet]
        ├──→ update_meeting_request()  (backend/app/statestore.py)  [leaf: saves event_id, meet_link, status]
        ├──→ send_email()  (backend/app/notify/service.py)  [leaf: emails resident with Meet link]
        └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]

reject_committee_meeting()  (backend/app/api/admin_routes.py)
        ↓
reject_meeting_request()  (backend/app/notify/meetings.py)
        ├──→ get_meeting_request() → update_meeting_request()  (backend/app/statestore.py)  [leaf]
        ├──→ send_email()  (backend/app/notify/service.py)  [leaf: emails resident reason]
        └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]

list_committee_meetings() / delete_committee_meeting()  (backend/app/api/admin_routes.py)
        └──→ list_meeting_requests() / delete_meeting_request()  (backend/app/statestore.py)  [leaf]
```

---

## 5. Document Management & RAG Ingestion Tree

Used by `/admin/documents/*` endpoints and offline ingestion CLI scripts.

### Admin Document Routes
```text
upload_document()  (backend/app/api/admin_routes.py)
  ├──→ get_settings()  (config/settings.py)  [size cap, %PDF- / NUL-byte validation, SHA-256]
  ├──→ create_document() / update_document()  (backend/app/statestore.py)  [leaf: documents.json + data/uploads/]
  ├──→ create_ingestion_job()  (backend/app/statestore.py)  [leaf: ingestion_jobs.json]
  └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]

trigger_ingestion()  (backend/app/api/admin_routes.py)
  ├──→ process_pending_jobs()  (backend/app/ingestion/pipeline.py)
  │         ├──→ list_ingestion_jobs()  (backend/app/statestore.py)
  │         └──→ process_job()  (backend/app/ingestion/pipeline.py)
  │                   ├──→ update_ingestion_job() / get_document() / add_audit_log()  (statestore.py)
  │                   ├──→ _resolve_file() → get_settings()  (pipeline.py → settings.py)
  │                   ├──→ extract_pages() → _extract_pdf_pages() / _extract_text_file()  (ingestion/extractor.py)
  │                   ├──→ build_evidence_units() → _split_page_paragraphs() / _split_paragraph_sentences()  (ingestion/evidence.py)
  │                   ├──→ chunk_with_provenance() → _group_paragraphs() / _split_long_paragraph() / _overlap_tail()  (evidence.py + chunker.py)
  │                   ├──→ delete_document_chunks()  (retrieval/vector_store.py)  [runs only after extract+chunk succeed]
  │                   └──→ add_chunks() → _get_collection() → OnnxSentenceEF.__call__()  (vector_store.py → onnx_ef.py)  [leaf: ChromaDB]
  └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]

delete_doc()  (backend/app/api/admin_routes.py)
  ├──→ get_document() → delete_document()  (backend/app/statestore.py)  [leaf]
  ├──→ delete_document_chunks()  (backend/app/retrieval/vector_store.py)  [leaf: ChromaDB]
  └──→ add_audit_log()  (backend/app/statestore.py)  [leaf]

list_docs() / list_jobs() / list_logs()  (backend/app/api/admin_routes.py)
  └──→ list_documents() / list_ingestion_jobs() / list_audit_logs()  (backend/app/statestore.py)  [leaf]
```

### Ingestion & Maintenance Scripts (`scripts/`)
```text
main()  (scripts/register_docs.py)
  ├──→ get_settings()  (backend/app/config/settings.py)
  ├──→ list_documents() / create_document() / update_document() / create_ingestion_job()  (statestore.py)
  └──→ process_pending_jobs()  (backend/app/ingestion/pipeline.py)

main()  (scripts/reembed_multilingual.py)
  ├──→ reset_store() / count_chunks()  (backend/app/retrieval/vector_store.py)
  ├──→ list_documents() / create_ingestion_job()  (backend/app/statestore.py)
  └──→ process_job()  (backend/app/ingestion/pipeline.py)

main()  (scripts/purge_stale_docs.py)
  ├──→ get_settings()  (backend/app/config/settings.py)
  └──→ list_documents() / delete_document() (statestore.py) + delete_document_chunks() / count_chunks() (vector_store.py)

main()  (scripts/measure_threshold.py)
  └──→ search()  (backend/app/retrieval/search.py)
```

---

## 6. Dues Reminders & Notifications Tree

Shared by the admin endpoint `POST /admin/notify/reminders` and Windows Task Scheduler script `scripts/send_monthly_reminders.py`.

```text
send_due_reminders()  (backend/app/api/admin_routes.py)
   [or main()  (scripts/send_monthly_reminders.py)]
        ↓
send_current_month_reminders()  (backend/app/notify/reminders.py)
        ├──→ current_month_unpaid()  (backend/app/notify/reminders.py)
        │         ├──→ get_residents()  (backend/app/workbook/store.py)  [leaf: .xlsx]
        │         ├──→ get_month_charge() → get_monthly_charges()  (workbook/store.py)  [leaf: .xlsx]
        │         └──→ get_dues_for() → get_dues() → get_monthly_charges()  (me_service.py → workbook/store.py)
        ├──→ _reminder_body()  (backend/app/notify/reminders.py)
        └──→ send_email()  (backend/app/notify/service.py)
                  ├──→ get_settings()  (config/settings.py)  [leaf: SMTP if configured]
                  └──→ _record() → _outbox_path()  (notify/service.py)  [leaf: data/app_state/outbox.jsonl]
```

---

## 7. Standalone Launcher, Workbook Prep, Setup & Eval Scripts

```text
main()  (soc_agent.py)                     [launched by run.bat / run.ps1]
  ├──→ parse_args()  (soc_agent.py)
  ├──→ build_env()  (soc_agent.py)         [sets LLM_ENABLED, LLM_PROVIDER, OLLAMA_MODEL]
  ├──→ _check_ollama()  (soc_agent.py)     [when mode == "ollama"]
  ├──→ _open_demo_when_ready()             [polls /health, opens demo-login.html]
  └──→ subprocess uvicorn app.main:app     [boots FastAPI server]

main()  (fill_charges.py)                  [standalone Excel preparation]
        ↓
run()  (fill_charges.py)
  ├──→ _fine_sheet_names() / _month_columns() → _parse_month_header()
  ├──→ _fill_empty_fines() → _is_empty()
  ├──→ _unfilled_payment_months() → _is_unfilled_payment()
  ├──→ _update_total_charges() → _flat_row_map() → _as_number()
  └──→ _update_payments() → _flat_row_map()

main()  (scripts/setup_google_calendar.py) [one-time PKCE Google OAuth setup]
  ├──→ get_settings()  (backend/app/config/settings.py)
  ├──→ _pkce_pair()  (scripts/setup_google_calendar.py)
  └──→ CallbackHandler.do_GET()            [writes data/app_state/google_calendar_token.json]

main()  (scripts/build_evidence_registry.py) [exports canonical JSONL + Excel evidence workbook]
  ├──→ extract_pages()  (backend/app/ingestion/extractor.py)
  ├──→ build_evidence_units() → chunk_with_provenance()  (backend/app/ingestion/evidence.py)
  └──→ save_evidence_jsonl() / export_evidence_workbook()  [writes data/evidence/document_evidence_registry.xlsx]

main()  (scripts/run_eval.py)              [end-to-end accuracy, latency, citation & Ragas benchmark]
  ├──→ run_case() → token_for() → _write_reports() [calls live HTTP /auth/login & /chat/query]
  └──→ score_citation_quality() / run_public_ragas_suite() → judge_public_case()  (evals/ragas_judge.py)

main()  (scripts/compare_eval_runs.py)     [compares baseline vs candidate summary.json for regressions]

main()  (scripts/download_model.py)        [fetches & SHA-256 verifies bge-m3-int8 ONNX + tokenizer to data/models/]
  └──→ _sha256()  (scripts/download_model.py)

pytest session fixture  (backend/tests/conftest.py)
  ├──→ _seed_isolated_state() / _seed_isolated_workbook()  [temp copies; never mutates live workbook/outbox/meetings]
  └──→ _cleanup_temp_test_env()

main()  (scripts/normalize_workbook.py)    [normalizes workbook headers/sheets]
main()  (scripts/fix_maintenance_base.py)  [updates maintenance base formulas]
main()  (scripts/add_demo_fines.py)        [populates synthetic demo fines]
main()  (scripts/generate_sample_docs.py)  [generates sample society PDFs]
```

---

## 8. Leaf Nodes — Reverse Impact Map ("If This File Breaks, What Breaks?")

| Leaf Module | Key Functions | Everything Above That Depends On It |
|---|---|---|
| `backend/app/config/settings.py` | `get_settings()`, `validate_runtime_security()`, `*_path` properties | Virtually **every** backend module (`auth`, `workbook`, `statestore`, `retrieval`, `ingestion`, `llm`, `notify`, `main.py`, `scripts/`) |
| `backend/app/workbook/store.py` | `get_residents()`, `get_resident_by_flat()`, `get_dues()`, `get_payments()`, `get_fines()`, `get_user_by_email()` | Auth (`dependencies.py`, `routes.py`), `/me/*`, private/hybrid chat (`private_context.py`), reminders (`reminders.py`), meeting requests (`meetings.py`) |
| `backend/app/statestore.py` | `add_audit_log()`, `*_document()`, `*_ingestion_job()`, `*_meeting_request()`, `*_user()` | Every route & orchestrator audit log, admin upload/ingest, RAG latest-doc lookup, meeting workflows |
| `backend/app/retrieval/vector_store.py` & `onnx_ef.py` | `_get_collection()`, `add_chunks()`, `delete_document_chunks()`, `OnnxSentenceEF` | Public & hybrid chat (`search.py`), admin delete/ingest (`pipeline.py`, `admin_routes.py`), ingestion/eval scripts |
| `backend/app/chat/llm.py` | `is_configured()`, `_assert_public_safe()`, `chat_completion_chain()` | Only `compose_public()` / `_compose_public_llm()` in `backend/app/chat/composer.py` (blocks secret/canary/private-ledger leaks) |
| `backend/app/notify/calendar.py` | `parse_slot()`, `validate_office_hours()`, `check_availability()`, `create_calendar_meeting()` | Both resident chat/UI meeting submissions (`submit_meeting_request()`) and admin confirmations (`accept_meeting_request()`) |
| `backend/app/notify/service.py` | `send_email()`, `send_sms()` | Private chat email/SMS requests (`_answer_notify()`), monthly reminders (`reminders.py`), committee meeting emails (`meetings.py`) |

---

## 9. Bug-Debugging Quick Index ("Symptom → Where to Look First")

| Runtime Bug / Symptom | Top-Down Entry Point | First Functions / Files to Inspect |
|---|---|---|
| `401 Unauthorized` / `User not found` on login or API calls | `login()` / `get_current_user()` | `verify_password()` (`auth/passwords.py`), `get_user_by_email()` (`workbook/store.py`), `get_subject_and_roles()` (`auth/jwt.py`) |
| Private question accidentally routed to public RAG or wrongly refused | `handle_query()` (`chat/orchestrator.py`) | `classify()` (`chat/router.py`), `parse()` (`chat/private_query.py`) |
| Resident gets wrong dues/fines numbers | `my_dues()` / `handle_query()` | `get_monthly_charges()` / `get_fines()` (`workbook/store.py`), `fill_charges.py`, workbook sheet column headers |
| Public question returns *"could not find"* when PDF exists | `handle_query()` (`chat/orchestrator.py`) | `search()` / `filter_relevant()` (`MAX_DISTANCE = 0.55` in `retrieval/search.py`), `_extract_relevant_sentences()` (`chat/composer.py`), `is_off_topic()` (`guardrails/__init__.py`) |
| LLM timeout / wrong provider fallback | `compose_public()` (`chat/composer.py`) | `_chain_steps()` / `chat_completion_chain()` (`chat/llm.py`), `build_env()` (`soc_agent.py`) |
| Document upload succeeds but isn't searchable | `upload_document()` / `trigger_ingestion()` | `process_job()` (`ingestion/pipeline.py`), `extract_text()` (`ingestion/extractor.py`), `add_chunks()` (`retrieval/vector_store.py`) |
| Meeting rejected with slot/office-hours error, or missing Google Meet link | `create_my_meeting()` / `accept_committee_meeting()` | `parse_slot()`, `validate_office_hours()`, `check_availability()`, `create_calendar_meeting()` (`notify/calendar.py`), `submit_meeting_request()` / `accept_meeting_request()` (`notify/meetings.py`) |
| Email/SMS summary didn't send (or only went to outbox) | `_answer_notify()` / `send_due_reminders()` | `send_email()` / `send_sms()` (`notify/service.py`), SMTP env vars in `.env`, `data/app_state/outbox.jsonl` |
| App fails startup in `prod`/`staging` | `_lifespan()` (`main.py`) | `validate_runtime_security()` (`config/settings.py`): check `ALLOW_DEV_PASSWORD_PLACEHOLDERS` and `JWT_SECRET_KEY` |
| `401` on `/chat/query` when testing anonymously | `chat_query()` (`chat_routes.py`) | `_load_verified_user()` / `get_optional_user()` (`auth/dependencies.py`): stale/invalid Bearer header returns `401` instead of falling back |
| `413` / `422` on admin upload | `upload_document()` (`admin_routes.py`) | File exceeds `max_upload_bytes` (10 MiB), lacks `%PDF-` signature, or has NUL bytes |
| Public LLM answer falls back unexpectedly | `compose_public()` (`chat/composer.py`) | `_assert_public_safe()` (`chat/llm.py`) blocked canary/secret/private-ledger string or provider failed |
| Model download/check fails | `main()` (`scripts/download_model.py`) | `_sha256()` detected corrupt/mismatched `model_int8.onnx` or `tokenizer.json` |
| `429 Too Many Requests` on login/chat/upload | `rate_limit()` (`auth/rate_limit.py`) | `SlidingWindowLimiter.check()` (`RATE_LIMIT_*_PER_MIN` in `settings.py`) |
| `503` or `calendar_pending` on meeting request/accept | `create_my_meeting()` / `accept_committee_meeting()` | `CalendarUnavailableError` in `check_availability()` (`notify/calendar.py`) or `create_calendar_meeting()` failure in `accept_meeting_request()` (`notify/meetings.py`) |
| Missing page/line numbers in `citations[]` | `handle_query()` (`chat/orchestrator.py`) | Re-ingest corpus via `scripts/reembed_multilingual.py`, check `chunk_with_provenance()` (`ingestion/evidence.py`) and `build_verified_citations()` (`chat/citations.py`) |
