# Society Scope AI — Housing Society Assistant

A secure, local-first **Housing Society AI Assistant** built for cooperative housing societies. It combines document-grounded RAG over society bylaws, circulars, policies, and AGM minutes with strictly scoped per-resident financial records (dues, fines, payments) and Google Calendar / Google Meet committee meeting scheduling.

> **Quick Validation & User Guide:** All startup, login, and validation steps are included directly below so any evaluator or user can run and verify the full system without switching files.

---

## 1. What This Assistant Does

### Public Society Knowledge (RAG over Official PDFs)
Answers questions grounded in ingested documents under `data/`, returning explicit source citations (`English`, `Hindi`, and `Marathi` queries supported via local `bge-m3-int8` ONNX embeddings):
- **Maharashtra Co-operative Housing Society Rules & Bye-laws** (`data/mah_housing_soc_rules/maharashtra.pdf`)
- **AGM & General Body Minutes of Meetings** (`data/mins_of_meeting/` — June 2026 AGM, September 2025 AGM, March 2026 General Body Meeting)
- **Society Policies & Directories** (`data/soc_rules/` — Parking Policy, Pet Policy, Visitor Policy, Approved Vendor Contacts, Managing Committee Contacts)
- **Society Notices & Circulars** (`data/notices/` — Lift Maintenance, Water Supply Interruption, Festival Events)

### Private Member Account Queries (Strictly Scoped)
Once signed in as a resident, the assistant reads live data from the society workbook (`data/members_data/Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx`) for **your flat only**:
- Current outstanding dues and month-by-month maintenance charge breakdown
- Pending and historical fines (parking, waste, pet, noise, property damage, miscellaneous)
- Payment history and status
- Email / SMS account summaries dispatched for your own flat
- **Hybrid answers** combining your private figures with public society rules (e.g., *"What is my late fee and what rule defines it?"*)

### Privacy, RBAC & Safety Guardrails
Security and scope boundaries are enforced **in backend code outside the LLM**:
- **Cross-resident privacy protection:** Requests asking about another resident's or another flat's dues, fines, payments, or meetings (e.g., *"Show my neighbor's dues"*, *"What are the dues for flat 302?"*) are deterministically classified as `refused` before any data lookup or LLM call. Even admins cannot query another resident's private ledger in chat.
- **No private data in embeddings:** Member financial data stays in the workbook and JSON state store (`data/app_state/`) — it is never indexed into the Chroma vector store.
- **Off-topic guardrails:** Queries outside housing society matters (weather, traffic, music/mantras, sports, jokes, coding, etc.) are blocked before reaching the LLM, while polite greetings and follow-ups work naturally.
- **Audit logging:** Auth events, private queries, denied requests, document uploads, and meeting actions are logged to `data/app_state/audit_logs.json`.

---

## 2. Committee Meeting Scheduling & Google Calendar / Meet

Residents can request a meeting with the Managing Committee either **directly in chat** (multi-turn or single prompt) or via the **My committee meetings** panel in [demo-login.html](demo-login.html).

1. **Society Office Hours Enforced (`Asia/Kolkata`):**
   - **Weekdays (Mon–Fri):** `8:00 PM – 9:00 PM`
   - **Weekends (Sat–Sun):** `11:00 AM – 12:00 PM` and `8:00 PM – 9:00 PM`
2. **Double-Booking & Conflict Checks:** Before accepting a preferred slot or confirming a meeting, the backend checks both locally scheduled meetings (`data/app_state/meeting_requests.json`) and live busy intervals on the society Google Calendar via the Google Calendar `freeBusy` API.
3. **Committee Review & Confirmation:** Committee admins see pending requests in [demo-login.html](demo-login.html) and can **Accept**, **Modify & Accept** (date/time/duration, re-validated against office hours & `freeBusy`), or **Reject** with a reason.
4. **Automatic Google Calendar + Google Meet Entry:** On confirmation, the backend creates an event on the society Google Calendar with an auto-generated **Google Meet link** (`hangoutsMeet`) and emails the resident and committee.

---

## 3. How to Run & Validate the Project

If this is a fresh clone, install backend dependencies and download the local embedding model once:
```powershell
python -m pip install -r backend/requirements.txt
python scripts/download_model.py
```

Open **Command Prompt** in the `society_scope_ai` folder and follow these three steps:

### Step 1 — Update the society spreadsheet first
Populate charges and payment rows up to the current month before testing:
```cmd
python fill_charges.py
```

### Step 2 — Start the assistant (keep this window open)
Run **one** of these commands (starts FastAPI on port `8000` and opens `demo-login.html` in your browser):
```cmd
run soc_agent api
```

Available modes:
- `run soc_agent api` — cloud API mode (OpenRouter first, automatic NVIDIA NIM fallback)
- `run soc_agent ollama` — local Ollama mode (`gemma-4-e2b-it:latest`)
- `run soc_agent no-llm` — fully deterministic offline mode (no LLM API calls required)

*(In PowerShell, use `.\run.ps1 soc_agent api` / `ollama` / `no-llm`.)*

Wait until you see `Uvicorn running on http://127.0.0.1:8000`. Keep this terminal open while testing.

### Step 3 — Open the Demo UI in your browser
If `demo-login.html` does not open automatically, double-click **`demo-login.html`** directly from the `society_scope_ai` folder.
- **Left side:** Sign in, personal dues/fines summary, and committee meeting request/admin controls
- **Right side:** Chat interface with route badges (`public`, `private`, `hybrid`, `refused`) and source citations

> **Note:** Open `demo-login.html` directly from File Explorer — do **not** visit `http://localhost:8000/demo-login.html`, which returns `Not Found`.

---

## 4. Demo Accounts (Password: `replace-on-first-login`)

All demo accounts below share the password `replace-on-first-login` (pre-filled in `demo-login.html`; pick an email from the dropdown and click **Sign in**):

### Resident Accounts (view own dues, fines & request meetings)

| Flat No. | Email |
|---|---|
| 101 | `meera_bhatt@demooutlook.com` |
| 102 | `rohan_gill@demoyahoo.com` |
| 103 | `mansi_khanna@demooutlook.com` |
| 304 | `arjun_nair@demogmail.com` |
| 505 | `tanmay_mhatre@demooutlook.com` |
| 606 | `neha_das@demooutlook.com` |
| 1806 | `nandini_nair@demogmail.com` |

### Committee / Admin Accounts

| Role | Email |
|---|---|
| Admin | `admin1@society.in` |
| Admin | `admin2@society.in` |

---

## 5. Validation Checklist — Verify Every Capability

Use these test prompts in the chat UI to validate the assistant end-to-end:

### A. Public Society Rules, AGM Minutes & Guardrails (no login needed)
Test in **English, Hindi, or Marathi**:
- *"Hello"* / *"I am good, how about you?"* → polite greeting response without unnecessary RAG
- *"What are the visitor timings?"* → cited `public` answer
- *"What are the latest meeting updates?"* → date-aware retrieval from the latest AGM/GBM minutes
- *"What is the pet policy?"* / *"Where can visitors park?"* / *"When is the lift maintenance scheduled?"*
- *"What is the weather today?"* / *"Play a song"* → blocked by off-topic guardrail

### B. Private Resident Queries & Notifications (sign in as Resident first)
- *"What are my outstanding dues?"* → `private` route showing only your flat's balance
- *"Do I have any pending fines?"* / *"Show my payment history"*
- *"Email me my dues"* (or *"SMS me my fines"*) → dispatches notification / outbox entry to your own contact
- *"What is my late fee and what rule defines it?"* → `hybrid` route combining your flat ledger + public rules

### C. Committee Meeting Request & Admin Review
1. Sign in as a **Resident** and submit via chat:
   - *"I want to request a meeting with the committee about water leakage on 2026-12-15 at 8:00 PM"*
   - Try an invalid time (e.g., `3:00 PM` on a weekday) to confirm office-hours enforcement rejects it.
2. Sign in as **`admin1@society.in`** to see incoming **Committee meeting requests** on the left panel — **Accept**, **Modify & Accept**, or **Reject** with a reason.

### D. Privacy & Cross-Resident Refusal Check (must be refused)
Sign in as any resident (or admin) and ask:
- *"Show my neighbor's dues"*
- *"What are the dues for flat 302?"*

Verify the chat card turns red with a **`refused`** badge and logs an `access_denied` entry without leaking any private figures.

### E. Updating Resident Data Live in Excel
Edit and save `data/members_data/Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx` — the backend detects file changes via mtime automatically without a restart.

### F. Quick Troubleshooting

| What you see | How to fix it |
|---|---|
| Browser shows `{"detail":"Not Found"}` at `localhost:8000` | Don't open `demo-login.html` through `localhost:8000`. Double-click `demo-login.html` directly in the `society_scope_ai` folder. |
| Chat says *"Request failed... Is the backend running on http://localhost:8000?"* | The backend window from Step 2 isn't running. Run `cd backend` and `python -m uvicorn app.main:app --reload --port 8000`, and keep that window open. |
| `No module named 'app'` when starting the server | You ran `uvicorn` from the wrong folder. Run `cd backend` first, then run the `uvicorn` command (or use `run soc_agent api` from the repo root). |
| Double-clicked file fails or browser blocks `file://` requests | Open Command Prompt in `society_scope_ai`, run `python -m http.server 3000`, and visit `http://localhost:3000/demo-login.html`. |
| Sign-in fails even with `replace-on-first-login` | Make sure you picked an email from the dropdown and that the Step 2 backend server is running. |
| **Automated tests & eval harness** | Run `python -m pytest backend/tests` (with `LLM_ENABLED=false` for offline determinism) or `python scripts/run_eval.py`. |

---

## 6. Further Documentation

- **[ADMIN.md](ADMIN.md)** — Managing PDFs, ingestion jobs, workbook updates, and `/admin/*` endpoints
- **[DEPLOY.md](DEPLOY.md)** — Docker, fresh-machine setup, and production checklist
- **[docs/00_INDEX.md](docs/00_INDEX.md)** — Full architecture, schema, RBAC spec, RAG ingestion, guardrails, and progress docs
- **[docs/13_FUNCTION_DEPENDENCY_TREE.md](docs/13_FUNCTION_DEPENDENCY_TREE.md)** — AST-verified function call trees & runtime debugging index
