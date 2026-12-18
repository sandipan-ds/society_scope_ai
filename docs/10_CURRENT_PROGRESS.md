# 10_CURRENT_PROGRESS.md

## Purpose

This document tracks the current status of the Housing Society AI Assistant project.

It is meant to help:

- coding agents know what is already done
- stakeholders understand current project maturity
- collaborators see what to do next

Status markers used here:

- **✅ Done**
- **🟡 In progress / partially done**
- **⬜ Not started**

---

## Project snapshot

**Project:** Housing Society AI Assistant  
**Type:** Secure Hybrid RAG MVP  
**Current phase:** Feature-complete MVP — Excel-first runtime + multilingual RAG + greetings/off-topic guardrails + committee meeting workflow with live Google Calendar / Meet integration + `run soc_agent` (`api` OpenRouter→NIM / `ollama` / `no-llm`).
**Goal:** Build a strong MVP with login, RAG for public documents, Excel-backed private resident data, and role-based access control.

---

## High-level status

### Phase 0 — Planning and documentation

| Area | Status | Notes |
|---|---|---|
| Project concept defined | ✅ | Secure hybrid RAG assistant for housing society use cases |
| Resume-value direction defined | ✅ | Project aimed at strong MVP quality and recruiter appeal |
| Core repo overview created | ✅ | Root `README.md` + `docs/01_PROJECT_OVERVIEW.md` created |
| Function dependency tree written | ✅ | `docs/13_FUNCTION_DEPENDENCY_TREE.md` (AST-verified call trees + leaf impact map + debugging index) |
| Production hardening roadmap | ✅ | `docs/14_PRODUCTION_HARDENING_ROADMAP.md` (Blue tier implemented; Yellow/Red tracked) |
| Document index created | ✅ | INDEX created to guide reading order |
| Product requirements written | ✅ | PRD created |
| System architecture written | ✅ | Architecture doc created |
| Data schema written | ✅ | Simplified MVP schema documented; runtime source is the Excel workbook |
| API + RBAC spec written | ✅ | Endpoint and authorization behavior documented |
| RAG + ingestion spec written | ✅ | Retrieval and ingestion design documented |
| Prompt + guardrails written | ✅ | Grounding, privacy, and refusal rules documented |
| Synthetic data + tests written | ✅ | Demo data and test plan documented |
| Build order written | ✅ | Execution sequence documented |
| Agent operating guide written | ✅ | AGENTS.md created |

### Phase 1 — Backend foundation

| Area | Status | Notes |
|---|---|---|
| Backend repo scaffold | ✅ | `backend/app/{api,auth,chat,config,guardrails,ingestion,logging,notify,prompts,retrieval,workbook}` + `backend/tests` |
| FastAPI app entrypoint | ✅ | `backend/app/main.py` with `_lifespan` security check, `request_context_and_logging` middleware (`X-Request-ID` JSON logs), `/health`, `/ready`, and sanitized `/health/data` (`503` on failure) |
| Config management | ✅ | `backend/app/config/settings.py` (pydantic-settings, `cors_allowed_origins`, `jwt_issuer`/`jwt_audience`, `max_upload_bytes`, `validate_runtime_security()` for prod/staging) |
| Workbook + state store paths | ✅ | `members_data_file` and `app_state_dir` settings added |
| Health & readiness endpoints | ✅ | `/health`, `/ready`, and sanitized `/health/data` verified by `test_smoke.py` + `test_hardening_blue.py` |
| Base error handling | ✅ | Validation / generic exception handlers registered in `main.py`; SQLAlchemy handler removed |

### Phase 2 — Authentication and authorization

| Area | Status | Notes |
|---|---|---|
| Users model | ✅ | Runtime auth resolves admins from `data/app_state/users.json` (`StateUser`) and residents from the Excel workbook (`WorkbookUser`) |
| JWT auth flow | ✅ | `backend/app/auth/jwt.py` (issue/verify with `iss` + `aud` + 60-min expiry via `get_settings()`) |
| Password hashing | ✅ | `app/auth/passwords.py` (raw `bcrypt`; truncates >72 bytes per spec; DEV placeholder gated by `validate_runtime_security()`) |
| Resident/admin roles | ✅ | `backend/app/auth/dependencies.py::require_role` / `require_admin` / `require_resident` |
| Route protection | ✅ | `_load_verified_user()` enforces valid Bearer tokens on both `get_current_user()` and `get_optional_user()` (returns `401`/`403` on bad tokens; never silently downgrades to anonymous) |
| Resident scoping rules | ✅ | Service layer (`app/api/me_service.py`) always queries by the authenticated flat number; no request-supplied ids |
| Auth routes | ✅ | `POST /auth/login`, `GET /auth/me` (audit-logged); registration disabled in Excel-only runtime |
| Auth tests | ✅ | `backend/tests/test_auth.py` — 9 tests covering login success/fail, /me, invalid token, DEV placeholder fallback |
| Resident self-service endpoints | ✅ | `GET /me/profile`, `/me/dues`, `/me/payments`, `/me/fines` — scoped, audit-logged, 10 tests in `test_me.py` |

### Phase 3 — Private data layer (Excel workbook)

| Area | Status | Notes |
|---|---|---|
| Workbook data layer | ✅ | `backend/app/workbook/store.py` reads `Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx`; mtime-cached; `Decimal(..., ROUND_HALF_UP)` currency normalization in `_as_float()` |
| Workbook normalization | ✅ | `scripts/normalize_workbook.py` added formula-driven Maintenance Charges and a zero-filled Payments sheet |
| JSON state store | ✅ | `backend/app/statestore.py` manages users, documents, ingestion_jobs, audit_logs in `data/app_state/*.json` |
| Migration script | ✅ | `scripts/migrate_to_statestore.py` one-off migration of admin users, documents, jobs, and audit logs from legacy `database/society.db` |
| Residents | ✅ | 108 flats in workbook (`Residents` sheet) |
| Maintenance charges | ✅ | Base ₹3,500/month, formula-driven total including fines |
| Fines | ✅ | Six fine sheets: parking, waste, pet, noise, property_damage, miscellaneous |
| Payments | ✅ | `Payments` sheet is the paid/unpaid tracker per month (`Paid`/`Unpaid`, `0` = unfilled/unpaid, or numeric amount); `fill_charges.py` populates unfilled months up to current month |
| Admin seed users | ✅ | `admin1@society.in`, `admin2@society.in` migrated to `data/app_state/users.json` |

### Phase 4 — RAG and ingestion

| Area | Status | Notes |
|---|---|---|
| Sample documents prepared | ✅ | 12 seeded metadata rows migrated to `data/app_state/documents.json` |
| Upload flow | ✅ | `POST /admin/documents/upload` (admin-only; .pdf/.txt/.md; 10 MiB max size, empty check, `%PDF-` signature & NUL-byte check, stores `content_sha256` on `StateDocument`) |
| Document list/delete | ✅ | `GET /admin/documents`, `DELETE /admin/documents/{id}` |
| Ingestion job tracking | ✅ | `data/app_state/ingestion_jobs.json` + `GET /admin/ingestion-jobs` |
| Audit log viewing | ✅ | `GET /admin/audit-logs` (admin-only) |
| Text extraction | ✅ | `app/ingestion/extractor.py` — `extract_pages()` preserves 1-based physical PDF page numbers (`None` for TXT/MD) + conservative cleaner |
| Evidence registry & Excel export | ✅ | `app/ingestion/evidence.py` + `scripts/build_evidence_registry.py` — deterministic `EV-*` SHA-256 IDs per page/paragraph/sentence/line; exports `data/evidence/evidence_registry.jsonl` (5,948 lines across 12 PDFs) & `document_evidence_registry.xlsx` (4 sheets, formula-injection protected) |
| Chunking logic | ✅ | `chunk_with_provenance()` (`evidence.py`) + `chunker.py` — ~600-token chunks, ~80-token overlap carrying page, paragraph, line, and `evidence_ids` metadata |
| Embedding/indexing | ✅ | Chroma persistent store (`data/chroma/`, collection `society_docs_m3`, 432 chunks) with `BGE-M3 int8` ONNX length-grouped batches (`onnx_ef.py`, `download_model.py` SHA-256 verified) |
| Vector + hybrid retrieval | ✅ | `app/retrieval/vector_store.py` + `app/retrieval/search.py` — **Hybrid BM25 + Dense Cosine RRF (`k=60`)** over `BGE-M3 int8` multilingual embeddings (1024-dim, English/Hindi/Marathi) + `RetrievedChunk` provenance fields |
| Ingestion pipeline | ✅ | `app/ingestion/pipeline.py` — atomic re-ingest (extracts pages, builds evidence units & chunks before `delete_document_chunks()`), writes page/para/line/`evidence_ids` to Chroma metadata |
| Ingest trigger | ✅ | `POST /admin/documents/ingest` processes all pending jobs |
| Official PDF corpus | ✅ | 12 PDFs across 4 folders — `data/soc_rules/` (5 policies incl. `Managing_Committee_Contacts.pdf`), `data/mah_housing_soc_rules/` (Act, 147 pages), `data/mins_of_meeting/` (3 minutes), `data/notices/` (3 notices); 432 provenance-annotated chunks ingested |
| Folder bulk registration | ✅ | `scripts/register_docs.py` — scans the 4 folders, registers + ingests new PDFs only (idempotent) |
| Stale corpus cleanup | ✅ | `scripts/purge_stale_docs.py` — removed 13 stale docs (deleted sample .md files + duplicate Act) with chunks and jobs |
| Retrieval threshold | ✅ | Calibrated on `BGE-M3 int8` (399 chunks): `MAX_DISTANCE=0.55` (`scripts/measure_threshold.py`) |

### Phase 5 — Chat and orchestration

| Area | Status | Notes |
|---|---|---|
| Query router | ✅ | `app/chat/router.py` — deterministic rule-based classify → public/private/hybrid/refused BEFORE any data access or LLM call; plain 3-4 digit flat numbers; guarded "another resident" policy-language false positive; committee meeting requests routed to private |
| Greetings & off-topic guardrails | ✅ | `app/guardrails/__init__.py` — pure greetings/small-talk allowed; off-topic requests (weather, traffic, music/mantras, sports, coding) blocked deterministically before retrieval or LLM |
| Date-aware latest-doc retrieval | ✅ | `app/retrieval/search.py` — latest meeting/document update and named Month+Year AGM queries pull chunks sorted by `issue_date` descending |
| Committee meeting workflow | ✅ | `app/notify/meetings.py` + `app/notify/calendar.py` + `app/statestore.py` (`meeting_requests.json`) + `/me/meetings` + `/admin/meetings/{id}/{accept,reject}` + multi-turn chat flow; enforces society office hours (Mon–Fri 8–9 PM, Sat–Sun 11 AM–12 PM & 8–9 PM IST), fail-closed Google Calendar `freeBusy` (`503` `CalendarUnavailableError` when unreachable), idempotent confirmation + `calendar_pending` fallback status, creates live Google Meet links via OAuth 2.0 |
| Local vs. cloud LLM split & launcher | ✅ | Default `.env` uses `LLM_PROVIDER=openrouter` (OpenRouter → NVIDIA NIM fallback → deterministic); `soc_agent.py` + `run.bat` / `run.ps1` launch backend + `demo-login.html` with `run soc_agent api` / `ollama` / `no-llm` / `nim` flags (`**/.env` excluded in `.dockerignore`) |
| Public answer flow | ✅ | `app/chat/orchestrator.py` + `composer.py` — LLM-phrased grounded answers with deterministic two-stage extractor (chunk-coverage + max-IDF + coverage bonus + next-sentence continuation) as fallback; keyword-overlap domain guard; citations stripped on fallback |
| LLM integration | ✅ | `app/chat/llm.py` — OpenRouter primary + `:free` models → NVIDIA NIM fallback (symmetric when `LLM_PROVIDER=nim`), plus local Ollama; `_assert_public_safe()` outbound guard blocks canary/token/private-ledger leaks |
| Private answer flow | ✅ | `app/chat/private_context.py` + `private_query.py` — scoped workbook answers; granular intents: fine type × month, any-fine, total charges, payment status, payment history, notify |
| Notifications | ✅ | `app/notify/service.py` + `app/notify/reminders.py` — email/SMS with SMTP/Twilio providers + dev outbox default; member self-service chat intents ("email me my dues"); admin broadcast `POST /admin/notify/reminders` scoped to current-month unpaid; **Gmail SMTP live** (July reminders delivered to flats 603 + 702) |
| Scheduled monthly reminders | ✅ | `scripts/send_monthly_reminders.py` (+ `--dry-run`) registered as Windows task `SocietyDuesReminder` — 25th monthly 10:00 AM, logged to `data/app_state/monthly_reminders.log`; setup script `scripts/setup_monthly_reminder_task.ps1` |
| Hybrid answer flow | ✅ | Workbook summary + retrieved policy chunks, clearly separated ("Your account:" / "Society rule:") |
| Refusal handling | ✅ | Deterministic refusal for other-resident/flat references + login-required refusal for anonymous private queries; audit-logged |
| Citation formatting | ✅ | `app/chat/citations.py` (`build_verified_citations`) + structured response `status` (`answered` / `partial` / `insufficient_evidence` / `refused`) returning `{document_id, title, document_type, issue_date, page_number, page_end, paragraph_number, line_start, line_end, evidence_ids, excerpt}`; `demo-login.html` renders page/para/line badges + excerpt tooltip |
| Rate limiting | ✅ | `app/auth/rate_limit.py` (`SlidingWindowLimiter`) protecting `/auth/login`, `/chat/query`, and `/admin/documents/upload` (`429` + `Retry-After`) |
| Chat endpoint | ✅ | `POST /chat/query` (`app/api/chat_routes.py`) — auth optional for public, required for private/hybrid |
| Answer composition | ✅ | LLM phrasing for public answers (`OpenRouter -> NIM` / `Ollama`) with deterministic two-stage extractor fallback; prompt templates in `app/prompts/templates.py` |

### Phase 6 — UI and demo experience

| Area | Status | Notes |
|---|---|---|
| Login page | ✅ | `demo-login.html` (static HTML + fetch, no build step) — sign in with any workbook/admin account, view `/auth/me` |
| Chat interface | ✅ | Chat panel in `demo-login.html` — route badges (public/private/hybrid/refused), citation chips, typing state, suggestion chips for all 4 routes, works anonymously for public questions |
| Resident payment/fine summary view | ✅ | Auto-loads after resident login — outstanding dues + unpaid fines totals with item lists from `/me/dues` + `/me/fines` |
| Committee meeting UI panels | ✅ | `demo-login.html` includes resident **My committee meetings** form/status and admin **Committee meeting requests** accept/modify/reject panel |
| Admin upload page | ⬜ | Not started (admin document API documented in `ADMIN.md`; curl/PowerShell flow works) |
| Error/refusal states | ✅ | Refused answers render in red with `refused` badge; login/401/403 errors shown clearly; backend-down note in chat |
| User guide | ✅ | Non-technical run, demo logins, and validation instructions merged into root `README.md` (duplicate `USER.md` removed) |
| Admin guide | ✅ | `ADMIN.md` in repo root updated for JSON state store |

### Phase 7 — Quality, security, and polish

| Area | Status | Notes |
|---|---|---|
| Auth tests | ✅ | `backend/tests/test_auth.py` — 9 passing |
| Smoke tests | ✅ | `backend/tests/test_smoke.py` — 2 passing (`/health`, `/health/data`) |
| RBAC tests | ✅ | `require_role` + 401/403 coverage in `test_admin.py` (resident blocked from all `/admin/*`) |
| Retrieval tests | ✅ | `test_ingestion.py` — extraction, chunking bounds, job lifecycle, admin guard, end-to-end upload→ingest→store (11 tests) |
| Chat tests | ✅ | `test_chat.py` — 19 tests: router unit cases, public+citations, anonymous public, private scoping/isolation, hybrid, all spec refusal examples, refusal audit entries |
| Refusal tests | ✅ | Covered in `test_chat.py` (neighbor dues, specific flat fine, other-resident payments, unauthenticated private) |
| Guardrails & meetings tests | ✅ | `backend/tests/test_guardrails_and_meetings.py` — 11 passing (greetings, off-topic blocking, date-aware retrieval, meeting workflow, RBAC, outbox) |
| Launcher & LLM chain tests | ✅ | `backend/tests/test_launcher_and_llm_chain.py` — 6 passing (OpenRouter -> NIM fallthrough, missing-key NIM fallback, Ollama/no-LLM, `run soc_agent` CLI) |
| Eval & Ragas harness | ✅ | `data/eval_queries/eval_queries.jsonl` (97 cases) + `evals/ragas_judge.py` (public-only Ragas rubric + citation/page metrics + private-leak guard) + `scripts/run_eval.py` (`--report-dir`, `--ragas`) + `scripts/compare_eval_runs.py`; `public` (`31/31`, citation validity `1.0`, page provenance `1.0`, `p95=156.0 ms`), `unauthorized` (`22/22`), `hybrid` (`10/10`) passing |
| Hardening tests | ✅ | `backend/tests/conftest.py` + `test_hardening_blue.py` + `test_hardening_yellow.py` (rate limiting, fail-closed `freeBusy` + idempotency, evidence determinism + Excel formula-injection escape, BM25+RRF + provenance citations, Ragas privacy guard) |
| Latest pytest & lint snapshot | ✅ | **107/107** offline `pytest` passing (`-m "not live_llm"`, 1 live-LLM test deselected in offline mode) and `ruff check` **0 errors**; CI configured in `.github/workflows/ci.yml` + `backend/pyproject.toml` |
| Notification tests | ✅ | `backend/tests/test_notify.py` — self-service intents, outbox writes, admin broadcast scoping, RBAC |
| Audit logging | ✅ | Login/me + `query_private`/`query_public` + `access_denied` + `upload_document`/`delete_document`/`ingest_trigger`/`ingestion_job` events all logged to `data/app_state/audit_logs.json` |
| Deployment prep | ✅ | Non-root `Dockerfile` (`appuser`, `${PORT:-8000}`), dynamic API base URL in `demo-login.html`, `docker-compose.yml`, `.dockerignore`, `start.ps1`/`start.sh`, `DEPLOY.md`, SHA-256 verified `scripts/download_model.py` |
| Notification resilience | ✅ | SMTP/Twilio failures degrade to outbox (`smtp_failed`/`twilio_failed`) instead of crashing the chat endpoint |
| Demo assets/screenshots | ⬜ | Not started |

---

## Current documents available

The following documents are now available in the repo:

1. `README.md`
2. `ADMIN.md`
3. `DEPLOY.md`
4. `AGENTS.md`
5. `coding-agent-workflow.md`
6. `docs/00_INDEX.md`
7. `docs/01_PROJECT_OVERVIEW.md`
8. `docs/02_PRD.md`
9. `docs/03_ARCHITECTURE.md`
10. `docs/04_DB_SCHEMA.md`
11. `docs/05_API_RBAC_SPEC.md`
12. `docs/06_RAG_INGESTION_SPEC.md`
13. `docs/07_PROMPT_GUARDRAILS.md`
14. `docs/08_SYNTHETIC_DATA_AND_TESTS.md`
15. `docs/09_BUILD_ORDER.md`
16. `docs/10_CURRENT_PROGRESS.md`
17. `docs/11_PERSONALIZATION.md`
18. `docs/12_TROUBLESHOOTING.md`
19. `docs/13_FUNCTION_DEPENDENCY_TREE.md`
20. `docs/14_PRODUCTION_HARDENING_ROADMAP.md`

---

## Important project decisions already made

### 1. The schema has been simplified
The project uses a simpler housing-society-sized design rather than a large enterprise schema.

### 2. Excel workbook is the runtime source of truth for resident data
- private resident data is read directly from the workbook
- public notices/policies go through RAG
- app-managed metadata (users, documents, jobs, audit logs) lives in JSON files

### 3. Monthly payments are tracked in a `Payments` sheet
Each cell holds the amount paid for that month; 0 = unpaid, full maintenance + fines = paid, anything between = partial.

### 4. Security is a core feature
The project must refuse unauthorized access to another resident's private data.

---

## Known limitations & production checklist

- **`pub-18` ("construction debris") corpus gap:** Answers from the Act's construction-works provisions — grounded and cited, though the ingested PDFs do not address debris disposal specifically.
- **Multilingual LLM quality:** Small local Ollama models (1B–3B) can be unreliable for Hindi/Marathi phrasing; use hosted OpenRouter / NVIDIA NIM (`run soc_agent api`) for multilingual output.
- **Cloud RAM requirement:** Free-tier hosts need **≥ 1.5 GB RAM** because the local `bge-m3-int8` embedding model holds ~600 MB warm in memory (or swap to an embedding API for scale-to-zero containers).
- **Google OAuth testing token expiry:** While the Google Cloud Auth app remains in **Testing** mode, refresh tokens expire after 7 days; re-run `python scripts/setup_google_calendar.py` if needed.
- **Production hardening items:** Replace template `@demo*` resident emails with real member emails, wire Twilio/Fast2SMS credentials for live SMS, and migrate off the shared dev password placeholder (`ALLOW_DEV_PASSWORD_PLACEHOLDERS=false`).

---

## Immediate next steps

### Recommended next implementation order

1. ✅ Create the local repo/folder scaffold
2. ✅ Seed synthetic resident/payment/fine data (108 residents in workbook)
3. ✅ Create backend FastAPI app structure (foundation complete — config, health endpoints)
4. ✅ Add auth and JWT flow (bcrypt passwords, JWT issue/verify, `/auth/{login,me}`, role guards, audit logging)
5. ✅ Add `/me/*` resident endpoints (profile, dues, payments, fines — scoped to authenticated resident)
6. ✅ Add document metadata + ingestion pipeline (extract → clean → chunk → embed → Chroma; sample docs ingested)
7. ✅ Add vector retrieval and chat routing (`POST /chat/query` — public/private/hybrid/refused, citations, audit logging)
8. ✅ Build chat UI (extended `demo-login.html` — chat panel with route badges, citations, refusal states, suggestion chips, resident account summary)
9. ✅ Add evaluation harness (`data/eval_queries/` + `scripts/run_eval.py` — 73/73 passing)
10. ✅ Ingest real corpus (Maharashtra Co-operative Societies Act, 1960 — 422 chunks across 13 documents)
11. ✅ Switch to Excel-only runtime (`backend/app/workbook/`, `backend/app/statestore.py`, workbook normalization, migration script)
12. ✅ Plug OpenAI-compatible LLMs behind `app/chat/composer.py` (OpenRouter → NVIDIA NIM fallback, Ollama `gemma-4-e2b-it:latest`, and `run soc_agent` launcher)
13. ✅ Add greetings, strict off-topic guardrails, date-aware latest-meeting/document retrieval, and committee meeting workflow (with live Google Calendar + Google Meet creation)
14. ✅ Consolidated user/validation guide into root `README.md` (removed redundant `USER.md` & `project_status.md`) and added `docs/13_FUNCTION_DEPENDENCY_TREE.md` + `docs/14_PRODUCTION_HARDENING_ROADMAP.md`
15. ✅ Completed Phase 1/4/6/8/9 **Blue** hardening: `conftest.py` isolated tests (`102/102` offline pass), Ruff + GitHub CI, strict Bearer validation in `get_optional_user()`, prod startup secret check, outbound LLM PII guard, upload magic-byte/size/SHA-256 checks, atomic re-ingest order, `Decimal` workbook math, `/ready` + `X-Request-ID` structured logs, non-root `$PORT` `Dockerfile`, dynamic `demo-login.html` API URL, SHA-256 check in `download_model.py`, and `--report-dir` eval scorecards
16. ✅ Completed core **Yellow** hardening: rate limiting (`SlidingWindowLimiter`), fail-closed Google Calendar `freeBusy` + `calendar_pending` + idempotency, page/paragraph/sentence Evidence Registry (`evidence.py` + `scripts/build_evidence_registry.py` + `document_evidence_registry.xlsx`), structured `status` + verified `citations.py`, Hybrid BM25 + dense RRF retrieval (`search.py`), length-sorted ONNX batching (`onnx_ef.py`), public-only Ragas evaluation rubric (`evals/ragas_judge.py`) + `scripts/compare_eval_runs.py` (`107/107` offline pytest passing, `public` `31/31` with `1.0` page provenance)
17. ⬜ Remaining optional items (deferred until needed): per-user password invite/reset, strict `import_workbook.py`, admin upload UI in `demo-login.html`, PostgreSQL/`pgvector` migration for multi-instance Cloud Run

---

## What a coding agent should do next

If a coding agent starts from this repo now, the next action should be:

### First task
The MVP is complete end-to-end (auth → RBAC → Excel workbook → JSON state store → official-PDF corpus → LLM-phrased public answers → granular private answers → notifications → Google Calendar/Meet committee scheduling). Remaining work is optional deployment/production hardening and demo polish.

### Second task
Optionally configure real notification providers (SMTP/Twilio in `backend/.env`) — the dev outbox already demonstrates the full flow.

### Third task
Deployment prep and demo assets: Docker/local run scripts, screenshots, short demo notes, optional admin upload page.

---

## Update rule

Update this file whenever:

- a new major doc is added
- a new module is implemented
- a major bug blocks progress
- a phase changes from not started to in progress or done

Keep updates short, factual, and current.
