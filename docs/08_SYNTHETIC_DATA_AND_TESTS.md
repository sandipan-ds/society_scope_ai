# Synthetic Data and Test Specification

## Purpose

This document defines the synthetic/demo data used for local development and the baseline test scenarios for validating Society Scope AI.

## Private workbook & JSON state data

### Excel workbook (`data/members_data/Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx`)
- **108 residents / flats** (109 rows including header)
- **10 worksheets:** `Residents`, `Maintenance Charges` (₹3,500 base/month), 6 category fine sheets (`Parking`, `Waste Management`, `Pet Policy`, `Noise Violation`, `Property Damage`, `Miscellaneous`), formula-driven `Total Charges`, and `Payments` (`Paid` / `Unpaid` / `0` / numeric)
- **Workbook setup scripts:**
  - `fill_charges.py` — checks the current month, fills blank fine cells with `0`, updates `Total Charges`, and marks unfilled (`0`) `Payments` cells up to the current month as `Paid` (keeping `603` unpaid for current + last month and `702` unpaid for current month)
  - `scripts/add_demo_fines.py` — seeds demo fines/payments for flat `104`

### JSON state store (`data/app_state/`)
- `users.json` — seeded admin accounts (`admin1@society.in`, `admin2@society.in`)
- `documents.json` & `ingestion_jobs.json` — 11 registered documents and job history
- `meeting_requests.json` — committee meeting requests (empty between clean test runs)
- `audit_logs.json` — auth, query, refusal, upload, notification, and meeting events
- `outbox.jsonl` — dev email/SMS outbox & audit log

## Official document corpus (`data/`)

12 PDFs registered via `scripts/register_docs.py` (`400` chunks in `data/chroma/`, collection `society_docs_m3`):

- `data/soc_rules/` — `Approved_Vendor_Contacts.pdf`, `Managing_Committee_Contacts.pdf`, `Parking_Policy.pdf`, `Pet_Policy.pdf`, `Visitor_Policy.pdf`
- `data/mah_housing_soc_rules/` — `maharashtra.pdf` (Maharashtra Co-operative Societies Act, 1960)
- `data/mins_of_meeting/` — `AGM_Minutes_June_2026_Detailed.pdf`, `AGM_Minutes_September_2025_Detailed.pdf`, `General_Body_Meeting_March_2026_Detailed.pdf`
- `data/notices/` — `Festival_Event_Circular.pdf`, `Lift_Maintenance_Notice.pdf`, `Water_Supply_Interruption_Notice.pdf`

## Demo user accounts (password: `replace-on-first-login` when `ALLOW_DEV_PASSWORD_PLACEHOLDERS=true`)

### Resident accounts (shown in `demo-login.html`)
- `meera_bhatt@demooutlook.com` — flat `101`
- `rohan_gill@demoyahoo.com` — flat `102`
- `mansi_khanna@demooutlook.com` — flat `103`
- `arjun_nair@demogmail.com` — flat `304`
- `tanmay_mhatre@demooutlook.com` — flat `505`
- `neha_das@demooutlook.com` — flat `606`
- `nandini_nair@demogmail.com` — flat `1806`
- Additional workbook accounts used in tests/evals: `shreya_sisodia@demogmail.com` (flat `104`), plus flats `603` & `702`

### Admin accounts
- `admin1@society.in` — role: `admin`
- `admin2@society.in` — role: `admin`

## Automated test suites (`backend/tests/`)

1. `test_smoke.py` — `/health` and `/health/data`
2. `test_auth.py` — disabled registration (`501`), login success/failure, `/auth/me`, dev placeholder guard
3. `test_me.py` — `/me/profile`, `/me/dues`, `/me/payments`, `/me/fines` scoping & admin `404`
4. `test_admin.py` — `/admin/*` RBAC (`401`/`403`), upload, delete, ingestion job tracking, audit logs
5. `test_ingestion.py` — extraction, section-aware chunking, job lifecycle, Chroma write/delete
6. `test_chat.py` — routing, public+citations, anonymous public, private scoping/isolation, hybrid, refusals
7. `test_notify.py` — self-service email/SMS intents, outbox writes, admin reminder broadcast
8. `test_llm.py` — optional live LLM smoke test (skipped when unconfigured)
9. `test_guardrails_and_meetings.py` — greetings, mixed/off-topic blocking, date-aware latest-meeting/doc retrieval, resident ↔ committee meeting workflow, RBAC, and outbox notifications
10. `test_launcher_and_llm_chain.py` — OpenRouter → NVIDIA NIM fallback chain, Ollama/no-LLM settings, and `run soc_agent` CLI/env behavior

## Evaluation query set (`data/eval_queries/eval_queries.jsonl`)

**97 cases** run via `python scripts/run_eval.py`:
- 31 public queries (including Hindi/Marathi & safe-fallback controls)
- 34 private authorized queries
- 22 unauthorized private queries (must refuse without leaking `Rs` figures)
- 10 hybrid queries

> **Note:** Several private tests in `test_chat.py` / `test_notify.py` and 4 private eval cases (`prv-08`, `prv-29`, `prv-30`, `prv-31`) assume the pre-`fill_charges.py` payment state for flats `101`/`104` (unpaid `Aug–Dec` and partial `Mar-26`). Update those expected figures if running the full private suite after `fill_charges.py`.
