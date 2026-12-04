# Deployment Guide — Society Scope AI

The app is fully self-contained: Excel workbook + JSON state + Chroma vector
store, all under `data/`. No GPU, no database server, no PyTorch.

---

## Option A — Local run (no Docker)

```powershell
.\start.ps1        # Windows
bash start.sh      # Linux/macOS
```

Then open `http://localhost:8000/health` (should say `ok`) and use
`demo-login.html` for the UI.

## Option B — Docker (recommended for a dedicated machine)

Prereq: Docker Desktop (or Docker Engine) installed.

```powershell
docker compose up --build -d     # build + start in background
docker compose logs -f app       # watch logs
docker compose down              # stop
```

Data persists in `./data` across restarts/rebuilds (it's mounted, not baked
into the image).

## Fresh machine checklist

1. `git clone <repo>` (or copy the folder)
2. `python scripts/download_model.py` — fetch the BGE-M3 int8 embedding model
   (568MB, skipped automatically if already present). In Docker, run this on
   the host once — the container mounts `./data`.
3. Make sure the workbook exists at
   `data/members_data/Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx`
4. Copy/edit `.env` (see Production checklist below)
5. `docker compose up --build -d` or `.\start.ps1`

---

## Production checklist (flip these before real residents use it)

| Setting | Dev default | Production |
|---|---|---|
| `JWT_SECRET_KEY` | `change-me-in-prod` | long random string |
| `ALLOW_DEV_PASSWORD_PLACEHOLDERS` | `true` | `false` (requires real per-user passwords — see note) |
| `LLM_PROVIDER` | `openrouter` (or `ollama` in `backend/.env`) | `nim` (uses the NIM→Nemotron→OpenRouter-free chain; keep local `backend/.env` ignored via `**/.env` in `.dockerignore`) |
| `APP_ENV` | `local` | `prod` |

> Note: with `ALLOW_DEV_PASSWORD_PLACEHOLDERS=false`, the workbook-resident
> accounts (which use the shared dev placeholder) stop working. Real
> password management per resident is a separate feature — for the MVP demo
> with one committee machine, keeping the dev placeholder is acceptable.

## Cloud later (no code changes)

The same Docker image runs anywhere. Pick a host with **≥1.5GB RAM** (the
embedding model holds ~600MB in memory once warm):

- **GCP Cloud Run** (2GB free tier) / **Azure Container Apps** — good fit
- **Render free tier (512MB)** — too small
- **Any $5 VPS** — simplest

Push the image (or let the host build from the repo), mount/persist `data/`,
set the same `.env` vars, done.

## Backup

Everything that matters is in `data/` — back up that folder:
- `data/members_data/` — the workbook (source of truth)
- `data/app_state/` — users, documents, jobs, audit logs, outbox
- `data/chroma/` — embeddings (regenerable via `scripts/register_docs.py`)
- `data/models/` — embedding model (re-downloadable via `scripts/download_model.py`)
- `data/uploads/` — uploaded document files
