# Society Scope AI — Housing Society Assistant

A secure, local-first **Housing Society AI Assistant** built for cooperative housing societies. It combines document-grounded RAG over society bylaws, policies, circulars, and AGM minutes with strictly scoped per-resident financial records (dues, fines, and payments) and Google Calendar / Google Meet committee meeting scheduling.

> **Want to start using or testing the app right away?** Follow **[USER.md](USER.md)** for step-by-step non-technical instructions.

---

## 1. What This Assistant Does

### Public Society Knowledge (RAG over Official PDFs)
Answers questions grounded in ingested society documents under `data/`, returning explicit source citations (`English`, `Hindi`, and `Marathi` queries supported via local `bge-m3-int8` embeddings):
- **Maharashtra Co-operative Housing Society Rules & Bye-laws** (`data/mah_housing_soc_rules/maharashtra.pdf`)
- **AGM & General Body Minutes of Meetings** (`data/mins_of_meeting/` — June 2026 AGM, September 2025 AGM, March 2026 General Body Meeting)
- **Society Policies & Directories** (`data/soc_rules/` — Parking Policy, Pet Policy, Visitor Policy, Approved Vendor Contacts, Managing Committee Contacts)
- **Society Notices & Circulars** (`data/notices/` — Lift Maintenance, Water Supply Interruption, Festival Events)

### Private Member Account Queries (Strictly Scoped)
Once signed in as a resident, the assistant reads live data from the society workbook (`data/members_data/Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx`) for **your flat only**:
- Current outstanding dues and month-by-month maintenance charge breakdown
- Pending and historical fines (parking, noise, late payment, etc.)
- Payment history and receipts
- Email / SMS account summaries dispatched for your own flat
- **Hybrid answers** combining your private figures with public society rules (e.g., *"What is my late fee and what rule defines it?"*)

### Privacy, RBAC & Safety Guardrails
Security and scope boundaries are enforced **in backend code outside the LLM**:
- **Cross-resident privacy protection:** Requests asking about another resident's or another flat's dues, fines, payments, or meetings (e.g., *"Show my neighbor's dues"*, *"What are the dues for flat 302?"*) are deterministically classified as `refused` before any data lookup or LLM call. Even admins cannot query another resident's private ledger in chat.
- **No private data in embeddings:** Member financial data stays in the workbook and JSON state store (`data/app_state/`) — it is never indexed into the Chroma vector store.
- **Off-topic guardrails:** Queries outside housing society matters (weather, traffic, music/mantras, sports, jokes, coding, etc.) are blocked before reaching the LLM, while polite greetings and follow-ups work naturally.
- **Audit logging:** Auth events, private queries, denied requests, and meeting actions are logged to `data/app_state/audit_logs.json`.

---

## 2. Committee Meeting Scheduling & Google Calendar / Meet

Residents can request a meeting with the Managing Committee either **directly in chat** (multi-turn or single prompt) or via the **My committee meetings** panel in [demo-login.html](demo-login.html).

### How Scheduling & Availability Checks Work
1. **Society Office Hours Enforced:** All requested and scheduled slots must fall inside society office hours (`SOCIETY_TIMEZONE=Asia/Kolkata`):
   - **Weekdays (Mon–Fri):** `8:00 PM – 9:00 PM`
   - **Weekends (Sat–Sun):** `11:00 AM – 12:00 PM` and `8:00 PM – 9:00 PM`
2. **Double-Booking & Conflict Checks:** Before accepting a preferred slot or confirming a meeting, the backend checks both:
   - Existing accepted/modified committee meetings in `data/app_state/meeting_requests.json`
   - Live busy intervals on the society Google Calendar (`mycoopsoc@gmail.com`) via the Google Calendar `freeBusy` API
3. **Committee Review & Confirmation:** Committee admins (`admin1@society.in`, `admin2@society.in`) see pending requests in the left panel of [demo-login.html](demo-login.html) and can:
   - **Accept** as requested
   - **Modify & Accept** (change date, start time, or duration — re-validated against office hours & `freeBusy`)
   - **Reject** with a reason
4. **Automatic Google Calendar + Google Meet Entry:** On confirmation, the backend creates an event on the society Google Calendar with an auto-generated **Google Meet link** (`hangoutsMeet`) and sends confirmation emails to the resident and committee.

### One-Time Google Calendar OAuth 2.0 Setup
If setting up on a fresh machine for `mycoopsoc@gmail.com`:
1. Enable **Google Calendar API** in Google Cloud Console, add `mycoopsoc@gmail.com` under **Audience → Test users**, add `https://www.googleapis.com/auth/calendar` under **Data access**, and save the Desktop App OAuth JSON to `data/app_state/google_client_secret.json`.
2. Run:
   ```powershell
   python scripts/setup_google_calendar.py
   ```
3. Sign in as `mycoopsoc@gmail.com` in the browser prompt to save `data/app_state/google_calendar_token.json`.

*(If OAuth files are absent, office-hours validation and local overlap checks still run and calendar creation degrades gracefully.)*

---

## 3. How to Use It

- **End-User & Tester Guide:** **[USER.md](USER.md)** — step-by-step setup (`python fill_charges.py`, `run soc_agent api` / `ollama` / `no-llm`, opening `demo-login.html`, demo resident/admin logins, and sample questions to try).
- **Committee / Admin API Guide:** **[ADMIN.md](ADMIN.md)** — managing documents, ingestion jobs, workbook data, and `/admin/*` endpoints.
- **Deployment Guide:** **[DEPLOY.md](DEPLOY.md)** — Docker, fresh-machine setup, and production checklist.
- **Architecture & Contracts:** **[docs/00_INDEX.md](docs/00_INDEX.md)** — system architecture, RBAC spec, ingestion spec, guardrails, and progress tracking.
