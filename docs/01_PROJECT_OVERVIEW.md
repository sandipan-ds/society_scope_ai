# 01_PROJECT_OVERVIEW.md — Housing Society AI Assistant

A secure hybrid RAG project for answering housing society questions with a clear split between public document knowledge and private resident data.

## What this project does

This system answers:

- **Public questions** from housing rules, notices, circulars, and AGM minutes
- **Private questions** such as a resident's dues, fines, payment status, profile data, and committee meeting requests
- **Hybrid questions** that require both document retrieval and private Excel workbook lookup

The core design principle is:

- **RAG for public and society documents**
- **Excel for private resident data**
- **JWT + RBAC for access control**

## Why this repo exists

This repo is designed to help three groups understand and build the project:

- **Coding agents**: need implementation-ready specs and build order
- **Stakeholders / managers**: need scope, users, risks, and success criteria
- **Beginners / collaborators**: need a clear, structured explanation of how the system works

## Minimum required starter documents

Yes — most of the documents discussed earlier are genuinely useful. For a strong start, the minimum recommended set is:

1. `PRD.md`
2. `ARCHITECTURE.md`
3. `DB_SCHEMA.md`
4. `API_RBAC_SPEC.md`
5. `RAG_INGESTION_SPEC.md`
6. `PROMPT_GUARDRAILS.md`
7. `SYNTHETIC_DATA_AND_TESTS.md`
8. `BUILD_ORDER.md`

These are enough to let a coding agent build the project with much less back-and-forth.

## Suggested local repo structure

```text
society_scope_ai/
├── README.md / ADMIN.md / DEPLOY.md / AGENTS.md
├── demo-login.html
├── fill_charges.py
├── soc_agent.py / run.bat / run.ps1
├── start.ps1 / start.sh / Dockerfile / docker-compose.yml
├── docs/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   ├── auth/
│   │   ├── chat/
│   │   ├── config/
│   │   ├── guardrails/
│   │   ├── ingestion/
│   │   ├── notify/
│   │   ├── prompts/
│   │   ├── retrieval/
│   │   ├── workbook/
│   │   ├── statestore.py
│   │   └── main.py
│   ├── tests/
│   ├── requirements.txt
│   └── .env.example
├── data/
│   ├── app_state/
│   ├── chroma/
│   ├── eval_queries/
│   ├── mah_housing_soc_rules/
│   ├── members_data/
│   ├── mins_of_meeting/
│   ├── models/
│   ├── notices/
│   ├── soc_rules/
│   └── uploads/
└── scripts/
    ├── register_docs.py
    ├── run_eval.py
    └── send_monthly_reminders.py
```

## Recommended build stack

- **Backend**: Python + FastAPI
- **Primary private data source**: Excel workbook (`openpyxl` + `pandas`, mtime-cached)
- **App metadata store**: JSON files under `data/app_state/`
- **Vector DB**: Local persistent Chroma (`BGE-M3 int8` multilingual ONNX embeddings)
- **LLM layer**: OpenRouter -> NVIDIA NIM fallback chain, local Ollama (`gemma-4-e2b-it:latest`), and deterministic composer fallback
- **Auth**: JWT + bcrypt + RBAC
- **Frontend**: Zero-build demo console (`demo-login.html`); React SPA optional later
- **Launcher & Deployment**: `run soc_agent` (`api` / `ollama` / `no-llm` / `nim`) + Docker Compose

## Project phases

### Phase 0 — Docs and data model

Write the core specs before coding.

### Phase 1 — MVP

Build auth, Excel workbook handling, ingestion, vector retrieval, query router, and chat API.

### Phase 2 — Quality and safety

Add guardrails, audit logs, refusal behavior, and evaluations.

### Phase 3 — Resume polish

Deploy, add clean UI, provide demo data, screenshots, and a short demo video.

## What success looks like

A strong MVP should let a user:

- log in securely
- ask public questions with cited answers
- ask private questions and receive only their own data
- be denied access to unauthorized private information
- use a simple UI that clearly shows source-backed answers

## How to use these docs

Start in this order:

1. Read `PRD.md`
2. Read `ARCHITECTURE.md`
3. Read `DB_SCHEMA.md`
4. Read `API_RBAC_SPEC.md`
5. Read `RAG_INGESTION_SPEC.md`
6. Read `PROMPT_GUARDRAILS.md`
7. Read `SYNTHETIC_DATA_AND_TESTS.md`
8. Execute `BUILD_ORDER.md`

## Notes

- Use **synthetic data first** if real society data is not available.
- Keep **private resident workbook data out of vector embeddings**.
- Treat this as a **secure product system**, not just a chatbot.
- Keep auditability and refusal behavior visible in the implementation.
- Use **Excel as the primary admin-facing operational tool** for charges and fines.
