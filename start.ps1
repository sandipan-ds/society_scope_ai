# Local dev run (no Docker). From the repo root:  .\start.ps1
Set-Location $PSScriptRoot
python -m pip install -r backend/requirements.txt
Set-Location backend
python -m uvicorn app.main:app --reload --port 8000
