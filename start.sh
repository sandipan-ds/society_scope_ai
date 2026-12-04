#!/usr/bin/env bash
# Local dev run (no Docker). From the repo root:  bash start.sh
set -e
cd "$(dirname "$0")"
python -m pip install -r backend/requirements.txt
cd backend
python -m uvicorn app.main:app --reload --port 8000
