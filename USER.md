# User Guide — Society Scope AI

A simple, step-by-step guide to starting and testing the Housing Society AI Assistant. No technical background needed.

> **Managing documents or server settings?** See **[ADMIN.md](ADMIN.md)** or **[DEPLOY.md](DEPLOY.md)**.

---

## How to Start and Open the App (3 Steps)

Open **Command Prompt** in the `society_scope_ai` folder and follow these three steps in order:

### Step 1 — Update the society spreadsheet first

Run this command once before testing so charges and payment records are up to date for the current month:

```cmd
python fill_charges.py
```

### Step 2 — Start the assistant (keep this window open)

Run **one** of these commands depending on how you want to test (it starts the server and automatically opens `demo-login.html` in your browser):

```cmd
run soc_agent api
```

Other modes you can use:
- `run soc_agent api` — uses your API key (OpenRouter first, automatic NVIDIA NIM fallback)
- `run soc_agent ollama` — uses your local Ollama model (`gemma-4-e2b-it:latest`)
- `run soc_agent no-llm` — runs offline without any AI model

*(In PowerShell, type `.\run.ps1 soc_agent api` / `ollama` / `no-llm`.)*

Wait a few seconds until you see `Uvicorn running on http://127.0.0.1:8000` — the browser opens automatically.

**Important:** Leave this Command Prompt window open in the background while you use the app. Closing it turns the assistant off.

### Step 3 — Using the app in your browser

If `demo-login.html` did not open automatically, go to the main `society_scope_ai` folder in File Explorer and **double-click `demo-login.html`**.

It opens in Edge, Chrome, or Firefox with two panels:
- **Left side:** Sign in (plus your account summary & committee meeting controls)
- **Right side:** Chat

> **Note:** Open `demo-login.html` directly from the folder — do **not** type `http://localhost:8000/demo-login.html` into your browser, because that address will show a "Not Found" page.

---

## Demo Logins

Every test account below uses the same password:

```text
replace-on-first-login
```

*(The password is already filled in for you on the demo screen — just pick an email from the dropdown and click **Sign in**.)*

### Resident Accounts (see your own dues & fines)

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

- **Residents** can ask general society questions, check their own dues/fines/payments, and request email/SMS summaries for their own flat.
- **Admins** can ask general society questions, but do not have a personal flat account.
- **No one** (not even admins or other residents) can ask the chat for another resident's private dues or fines.

---

## What to Try in the Chat

You can click the quick-question buttons above the chat box or type your own questions.

### 1. General Society Questions (no sign-in needed)
Say hello or ask in **English, Hindi, or Marathi**:
- *"Hello"* / *"I am good, how about you?"*
- *"What are the visitor timings?"*
- *"What are the latest meeting updates?"*
- *"What is the pet policy?"*
- *"Where can visitors park?"*
- *"When is the lift maintenance scheduled?"*

Answers show **Source** tags underneath telling you which notice, policy, or meeting minutes the answer came from. Off-topic questions (like weather, traffic, or playing music/mantras) are blocked so the assistant stays focused on society matters.

### 2. Your Own Account Questions & Meeting Requests (sign in as a Resident first)
- *"What are my outstanding dues?"*
- *"Do I have any pending fines?"*
- *"How much noise fine do I have this month?"*
- *"What was my parking fine in March?"*
- *"Show my payment history"*
- *"Email me my dues"* (or *"SMS me my fines"*)
- *"I want to request a meeting with the committee about water leakage on 2026-12-15 at 6:00 PM"* (or use the **My committee meetings** form on the left)
- *"What is the status of my meeting request?"*

> **Committee / Admin users:** Sign in as `admin1@society.in` to view incoming **Committee meeting requests** on the left panel, confirm or modify the date/time/duration, or reject with a reason (the resident is notified automatically).

### 3. Combined Questions (sign in as a Resident first)
- *"What is my late fee and what rule defines it?"*

### 4. Privacy Check (should be refused)
Try asking for someone else's information:
- *"Show my neighbor's dues"*
- *"What are the dues for flat 302?"*

The box will turn red with a **`refused`** badge — this confirms private resident data stays protected.

---

## Updating Resident Data in Excel

Resident names, fines, and payments live in:
`data\members_data\Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx`

If you edit and save this file in Excel, the assistant reads your changes automatically — no restart needed.

---

## Quick Troubleshooting

| What you see | How to fix it |
|---|---|
| Browser shows `{"detail":"Not Found"}` at `localhost:8000` | Don't open `demo-login.html` through `localhost:8000`. Double-click `demo-login.html` directly in the `society_scope_ai` folder. |
| Chat says *"Request failed... Is the backend running on http://localhost:8000?"* | The Step 2 window isn't running. Run `cd backend` and `python -m uvicorn app.main:app --reload --port 8000`, and keep that window open. |
| `No module named 'app'` when starting the server | You ran `uvicorn` from the wrong folder. Run `cd backend` first, then run the `uvicorn` command. |
| A double-clicked file doesn't open or browser blocks requests | Open Command Prompt in `society_scope_ai` and run `python -m http.server 3000`, then visit `http://localhost:3000/demo-login.html` in your browser. |
| Sign-in fails even with `replace-on-first-login` | Make sure you picked an email from the dropdown and that the backend window in Step 2 is running. |
