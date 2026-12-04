# System Architecture

## Overview

The Housing Society AI Assistant uses a **secure hybrid architecture**:

- **RAG pipeline** for public and society documents (`Chroma` + `BGE-M3 int8` multilingual ONNX embeddings)
- **Excel workbook** (`mtime`-cached) for private member financial data
- **JSON state store** (`data/app_state/*.json`) for admins, documents, ingestion jobs, audit logs, meeting requests, and notification outbox
- **JWT + bcrypt + RBAC** for authentication and authorization
- **Guardrails & deterministic router** before any data access or LLM call
- **LLM orchestration layer** (`OpenRouter -> NVIDIA NIM` fallback, local `Ollama`, or deterministic fallback) for public answer phrasing only

## High-level modules

### 1. Frontend (`demo-login.html`)

Zero-build static console for login, resident account summary (dues & unpaid fines), chat with route badges/citations/refusals, resident meeting request form/status, and committee meeting review panel.

### 2. Backend API

Handles auth, chat requests, document ingestion, protected data access, and admin operations.

### 3. Auth module

Issues and validates JWTs, loads roles, and enforces route-level protection.

### 4. Excel workbook & JSON state layers

- **Workbook (`app/workbook/`):** Stores residents, maintenance charges, 6 fine sheets, total charges, and monthly payment statuses (`Paid`/`Unpaid`/`0`/numeric).
- **State store (`app/statestore.py`):** Stores admin users, document metadata, ingestion jobs, audit logs, and committee meeting requests in `data/app_state/*.json`.

### 5. Vector retrieval layer

Stores embeddings of public housing documents and society-specific documents.

### 6. Ingestion pipeline

Parses documents, chunks them, attaches metadata, embeds them, and stores them for retrieval.

### 7. Query router

Classifies a query as one of:

- public-document query
- private-Excel query
- hybrid query
- unauthorized or unsupported query

### 8. LLM orchestration layer

Builds the final prompt using retrieved document chunks, Excel workbook results, role context, and guardrails.

### 9. Response formatter

Formats the final answer, citations, safe fallback messages, and refusal responses.

### 10. Logging and audit layer

Tracks auth events, private-data access, ingestion jobs, failures, and admin actions.

## Core design rule

Do **not** store private member-specific data as embeddings. Keep resident-private information in the Excel workbook and access it only after authentication and role checks.

## Data separation

### Public / document knowledge

Stored in vector search:

- society handbook
- AGM minutes
- notices and circulars
- parking policy
- pet policy
- vendor and maintenance announcements

### Private resident data

Stored in the Excel workbook:

- resident details & flat occupancy (`Owner` / `Rental`)
- maintenance charges (`₹3,500` base)
- 6 category fine sheets & formula-driven total charges
- monthly payment status (`Paid` / `Unpaid` / partial)
- committee meeting requests & audit logs (in `data/app_state/*.json`, also kept outside embeddings)

## Request flow

```text
User -> Frontend -> Backend API -> JWT validation -> Query Router
If public:
  -> Vector retrieval -> LLM -> Response formatter -> User
If private:
  -> RBAC check -> Excel workbook lookup -> LLM -> Response formatter -> User
If hybrid:
  -> RBAC check + Vector retrieval + Excel workbook lookup -> LLM -> Response formatter -> User
Always:
  -> Audit/logging layer
```

## Recommended backend structure

```text
backend/app/
├── api/              # /me/*, /admin/*, /chat/query route definitions
├── auth/             # JWT, bcrypt hashing, role dependencies
├── chat/             # router, orchestrator, composer, llm client, private query/context
├── config/           # pydantic-settings loading ../.env and backend/.env
├── guardrails/       # pure greeting handler + off-topic blocker
├── ingestion/        # PDF/TXT/MD extraction, section-aware chunking, job runner
├── notify/           # SMTP/Twilio/outbox notifications, monthly reminders, meeting workflow
├── prompts/          # grounded system prompts and deterministic refusal/fallback strings
├── retrieval/        # Chroma store, BGE-M3 ONNX EF, semantic + date-aware search
├── workbook/         # mtime-cached openpyxl/pandas reader
├── statestore.py     # JSON state persistence under data/app_state/
└── main.py           # FastAPI app entrypoint
```

## Query routing logic

The router should decide which path to use based on intent.

### Public query examples

- What are the visitor timings?
- What is the parking rule for guests?

### Private query examples

- What are my dues?
- Show my payment history.

### Hybrid query examples

- What is my late fee and what rule defines it?
- Did I miss any maintenance notice relevant to my flat?

## Security enforcement points

Security should be enforced in multiple layers:

- API route protection
- JWT validation
- role permission checks
- query-time resident scoping
- LLM prompt guardrails
- refusal handling
- audit log creation

## Logging requirements

At minimum log:

- login success/failure
- private query attempts
- unauthorized access attempts
- document upload and ingestion status
- chat request metadata
- system errors

## Suggested stack

- FastAPI backend (`uvicorn`) + `run soc_agent` CLI (`api` / `ollama` / `no-llm` / `nim`)
- Excel workbook as the primary private data source + JSON state store
- Chroma + local `BGE-M3 int8` ONNX embeddings (torch-free)
- OpenRouter -> NVIDIA NIM fallback chain (cloud), local Ollama (`gemma-4-e2b-it:latest`), or deterministic composer
- Static HTML/JS console (`demo-login.html`)
- Docker + Docker Compose (`./data` mounted, `**/.env` excluded)

## Deployment shape

### Local development

- frontend on one port
- backend on one port
- Excel workbook available to the backend locally or through controlled file access
- vector store locally

### Hosted demo

- frontend deployed separately
- backend API deployed with env vars
- securely managed workbook access for private data
- persistent document/vector storage

## Architecture goals

- simple enough for a student to build
- modular enough for future production hardening
- secure enough to demonstrate privacy-aware system design
- clear enough for recruiters and reviewers to understand quickly
