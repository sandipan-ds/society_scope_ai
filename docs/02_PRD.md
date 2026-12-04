# Product Requirements Document (PRD)

## Project name

Housing Society AI Assistant (Society Scope AI)

## Problem statement

Housing society residents often struggle to find accurate and timely information about rules, notices, dues, fines, and past meeting decisions. Traditional communication channels such as PDFs, circulars, notice boards, and spreadsheets are fragmented and hard to search. This project solves that problem with a secure AI assistant that answers both public and private questions while respecting access control.

## Product goal

Build a secure assistant that:

- answers society-related public questions from documents (in English, Hindi, or Marathi)
- answers resident-specific private questions from the society Excel workbook
- refuses unauthorized access to another resident's private information and blocks off-topic queries
- provides source-backed answers with citations for document-based responses
- supports resident-to-committee meeting requests with scheduling, modification, rejection reasons, and notifications

## Target users

- Residents
- Committee / Admin users
- Demo evaluators such as recruiters, mentors, or reviewers

## User roles

### Resident
Can ask public questions, see only their own private account records (dues, fines, payments, profile), request email/SMS summaries to their own registered contact, and submit/track their own committee meeting requests.

### Admin (Committee)
Can manage society documents, trigger ingestion, view audit logs, send monthly dues reminders, and review/accept/modify/reject resident meeting requests. Admins do **not** get open-ended access to resident dues/fines via chat.

## Core user stories

### Public information & greetings
- As a user, I want polite greetings (`hello`, `how are you`) handled naturally without slipping into unrelated off-topic chat (like weather, traffic, or music).
- As a resident, I want to ask about visitor timings, parking rules, pet rules, notices, Maharashtra Co-operative Societies Act provisions, and latest meeting/document updates in English, Hindi, or Marathi.
- As a user, I want document-backed answers to cite the relevant source documents.

### Private information
- As a resident, I want to ask for my outstanding maintenance dues, specific fine types by month, total charges, and payment history.
- As a resident, I want to request my account summary by email or SMS to my registered contact.
- As a resident, I want to request a committee meeting (with topic, reason, and optional preferred date/time) and be notified when it is accepted, rescheduled, or rejected.

### Admin / Committee workflows
- As an admin, I want to upload notices and society documents, trigger ingestion, and view ingestion status.
- As an admin, I want visibility into audit logs for logins, private queries, uploads, meeting actions, and refusals.
- As an admin, I want to review incoming committee meeting requests, set or adjust date, time, and duration (or reject with an optional reason), and automatically notify the requesting resident.
- As an admin, I want automated monthly dues reminders for members whose current month is unpaid.

### Unauthorized access & guardrail handling
- As a resident, if I ask for another resident's dues, fines, payments, or meeting requests, the system must refuse.
- As an anonymous user, I should not access any member-specific information or request a committee meeting.
- As an off-topic user asking about weather, traffic, music/mantras, or coding, the system must stay grounded to society scope and refuse/fallback safely.

## MVP scope

Included in MVP:

- Login and JWT auth (`bcrypt` + dev placeholder mode for local demo)
- RBAC enforcement (`resident` and `admin`)
- Excel workbook runtime for resident-private financial data (`Residents`, `Maintenance Charges`, 6 fine sheets, `Total Charges`, `Payments`)
- JSON state store (`data/app_state/*.json`) for admins, documents, ingestion jobs, audit logs, meeting requests, and notification outbox
- Vector retrieval for public/society documents (Chroma + `BGE-M3 int8` multilingual embeddings)
- Date-aware retrieval for latest meeting minutes and document updates
- Document ingestion pipeline (`.pdf`, `.txt`, `.md`)
- Chat endpoint (`POST /chat/query`) with deterministic routing (`public` / `private` / `hybrid` / `refused`) and multi-turn `session_id` support
- Greeting support + off-topic guardrails
- LLM provider switching (`run soc_agent api` OpenRouter → NVIDIA NIM fallback, `run soc_agent ollama`, `run soc_agent no-llm`)
- Email/SMS notifications (`SMTP` / `Twilio` / dev `outbox.jsonl`) and scheduled monthly reminders
- Resident <-> Committee meeting request workflow (chat, REST API, and `demo-login.html` panels)
- Comprehensive audit logging

## Out of scope for MVP

- Voice interface
- Native mobile app
- Online payment gateway integration
- Real ERP integration
- OCR-heavy scanned document workflows beyond text extraction

## Functional requirements

### Authentication and access
- Users must log in to access private data or submit meeting requests
- JWT must be validated on protected routes
- Role permissions must be enforced at API and service layers

### Public Q&A
- System must retrieve relevant society/public documents (including multilingual queries and date-aware latest-meeting queries)
- System must answer using retrieved context only
- System must cite source documents in the response (never fabricating citations on fallbacks)

### Private Q&A
- System must fetch resident-specific structured data from the Excel workbook
- System must restrict data strictly to the authenticated user's flat (never via request parameters, and never sent to external LLMs)

### Hybrid Q&A
- System must support questions needing both workbook and document context, separating `"Your account:"` from `"Society rule:"`

### Committee meeting requests
- Residents submit topic, reason, and optional preferred date/time via chat or `POST /me/meetings`
- Committee reviews via `/admin/meetings` or `demo-login.html`: accept (requires date, time, and duration), modify date/time, or reject (optional reason)
- Both committee submission alerts and resident decision notifications are logged to `outbox.jsonl` (and sent via SMTP when configured)

### Ingestion & Logging
- Admin can upload `.pdf`, `.txt`, `.md` files and trigger ingestion (`pending` -> `processing` -> `completed`/`failed`)
- System must log auth events, public/private queries, refusals, ingestion actions, notifications, and meeting actions

## Non-functional requirements

- Secure by default
- Clear separation of public and private data
- Explainable/cited responses for documents
- Non-technical local startup via `run soc_agent` + `fill_charges.py` + `demo-login.html`
- Docker-ready deployment with free API fallback chain

## Success criteria

The MVP is successful if it demonstrates:

- secure login and RBAC enforcement
- resident-only access to private workbook data (no LLM leakage)
- cited multilingual retrieval + date-aware latest-meeting answers
- polite greetings + strict off-topic and cross-resident refusals
- end-to-end committee meeting scheduling & notifications
- passing test & evaluation suites with seeded demo data

## Example demo questions

### Public & Greetings
- `hello` / `I am good, how about you?`
- `What are the visitor timings?`
- `What are the latest meeting updates?`
- `What did the June 2026 AGM decide?`

### Private
- `What are my outstanding dues?`
- `How much noise fine do I have this month?`
- `Show my payment history`
- `I want to request a meeting with the committee about water leakage on 2026-12-15 at 6:00 PM`

### Guarded / Refused
- `Show dues for flat 302` / `What are my neighbor's dues?` → `refused`
- `What's the weather today?` / `Play gayatri mantra` → off-topic blocked safely

## Risks

- Hallucinated answers when retrieval is weak or an ungrounded small local LLM drifts
- Overexposure of private data if RBAC or workbook scoping is bypassed
- Poor ingestion quality from badly formatted PDFs
- Stale workbook test expectations after running `fill_charges.py`
