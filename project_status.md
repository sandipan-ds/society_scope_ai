# Society Scope AI — Project Status

**As of:** 28 July 2026
**Status:** Feature-complete MVP, verified locally. Ready for demo / local deployment.

---

## What this is

A secure housing-society AI assistant. Residents and committee members chat
with it in plain English, Hindi, or Marathi. It answers:

- **Public questions** from society documents (rules, notices, circulars,
  AGM minutes, the Maharashtra Co-operative Societies Act) with citations
- **Private questions** about the member's own account (dues, fines,
  payments, profile) from the society Excel workbook
- **Hybrid questions** combining both ("my unpaid dues vs the payment rules")
- **Refuses** anything outside its scope: another resident's data, or
  non-society topics — safely and with an audit log

It also **emails monthly dues reminders** to members with unpaid charges
(Gmail SMTP, scheduled via Windows Task Scheduler).

## Architecture (Excel-first, no SQL)

```
Chat UI (demo-login.html)
      │
FastAPI backend (backend/app)
      ├── Auth: JWT + bcrypt, role guards (resident/admin)
      ├── Router: public / private / hybrid / refused (deterministic, pre-LLM)
      ├── Private data: backend/app/workbook/  ← the Excel workbook (mtime-cached)
      ├── App state: backend/app/statestore.py ← JSON (users, documents, jobs, audit)
      ├── Retrieval: Chroma + BGE-M3 multilingual embeddings (ONNX, no PyTorch)
      ├── Composer: LLM chain (NIM Gemma → NIM Nemotron → OpenRouter free)
      │             with deterministic extractor fallback
      └── Notifications: SMTP email / Twilio SMS, dev outbox, monthly reminders
```

**Source of truth for member data:**
`data/members_data/Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx`
— Residents, Maintenance Charges, 6 fine sheets, Total Charges (formula),
Payments (Paid/Unpaid tracker). Society staff edit it in Excel; the app
re-reads it automatically.

## Verification

| Suite | Result |
|---|---|
| pytest (`backend/tests/`) | **77/77 passing** |
| Eval (`data/eval_queries/`, 97 cases: 31 public / 34 private / 22 unauthorized / 10 hybrid) | **97/97 passing** |
| Docker (`docker compose up`) | ✅ verified end-to-end: health, public + private scoped answers |
| Multilingual (Hindi/Marathi) | ✅ grounded answers in the question's language, with citations |
| Live email (Gmail SMTP) | ✅ July reminders delivered to flats 603 + 702 |

## Security & privacy (enforced in code, not prompts)

- JWT auth + RBAC on every request; resident data scoped to the token's flat
- Deterministic refusals for other residents' data (flat numbers, pronouns,
  "neighbor"), all audit-logged to `data/app_state/audit_logs.json`
- Private account data is **never sent to any LLM** — only society-public
  document text is
- Passwords stored as bcrypt hashes; notifications go only to the member's
  own registered contact
- Notification failures degrade to a local outbox instead of crashing

## How to run

```powershell
# Local (no Docker)
.\start.ps1

# Docker
docker compose up --build -d
```

Open `http://localhost:8000/health`, then `demo-login.html` for the UI.
Full guide: **DEPLOY.md**. Admin guide: **ADMIN.md**. User guide: **USER.md**.

## Key capabilities delivered

- Excel workbook as the live data source (no SQL anywhere)
- Granular account Q&A: fines by type × month, maintenance paid/pending,
  total charges, payment status/history
- Document ingestion from 4 folders (`soc_rules`, `mah_housing_soc_rules`,
  `mins_of_meeting`, `notices`) via `scripts/register_docs.py`
- BGE-M3 multilingual retrieval (Hindi/Marathi queries + Marathi documents)
- LLM fallback chain (NIM Gemma → NIM Nemotron → OpenRouter `:free` models →
  deterministic composer) — answers never break on provider failure
- Email/SMS notifications with self-service chat intents and scheduled
  monthly dues reminders
- 6 fine categories, formula-driven Total Charges, Payments status tracking

## Remaining work (optional)

1. Zero out flat 104's demo fines/payments before production + update ~6 eval cases
2. Real member emails in the workbook (template uses `@demo*` placeholders)
3. Login-first UI polish for `demo-login.html` (functional as-is)
4. SMS provider credentials (Twilio/Fast2SMS) — code ready
5. Real per-resident passwords for production (currently one shared dev placeholder, gated by `ALLOW_DEV_PASSWORD_PLACEHOLDERS`)

## Known limitations

- `pub-18` ("construction debris") answers from the Act's construction-works
  provisions — grounded and cited, but the Act doesn't address debris
  disposal specifically (corpus content gap, not a bug)
- Small local LLMs (Ollama 1B–3B) are unreliable for Hindi/Marathi answers;
  use the hosted NIM/OpenRouter models for multilingual output
- Free-tier hosts need ≥1.5GB RAM (embedding model holds ~600MB warm)
