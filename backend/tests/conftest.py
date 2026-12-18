"""Shared pytest fixtures isolating workbook, JSON state, uploads, and LLM calls.

Never mutates live `data/members_data/*.xlsx`, `data/app_state/*.json`,
`data/app_state/outbox.jsonl`, or live Google Calendar tokens during tests.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys
import tempfile

import openpyxl
import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

_TMP_ROOT = Path(tempfile.mkdtemp(prefix="soc_scope_pytest_"))
_STATE_DIR = _TMP_ROOT / "app_state"
_UPLOAD_DIR = _TMP_ROOT / "uploads"
_WORKBOOK_PATH = _TMP_ROOT / "test_members.xlsx"


def _seed_isolated_state() -> None:
    src_state = REPO_ROOT / "data" / "app_state"
    _STATE_DIR.mkdir(parents=True, exist_ok=True)
    _UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

    for fname in ("users.json", "documents.json", "ingestion_jobs.json"):
        src = src_state / fname
        if src.exists():
            shutil.copy2(src, _STATE_DIR / fname)
        else:
            (_STATE_DIR / fname).write_text("[]", encoding="utf-8")

    (_STATE_DIR / "meeting_requests.json").write_text("[]", encoding="utf-8")
    (_STATE_DIR / "audit_logs.json").write_text("[]", encoding="utf-8")
    (_STATE_DIR / "outbox.jsonl").write_text("", encoding="utf-8")


def _seed_isolated_workbook() -> None:
    src_wb = REPO_ROOT / "data" / "members_data" / "Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx"
    shutil.copy2(src_wb, _WORKBOOK_PATH)
    wb = openpyxl.load_workbook(_WORKBOOK_PATH)

    # Set deterministic fixture state for flats 101 and 104 (matching spec fixtures)
    # without altering the live workbook on disk.
    ws_pay = wb["Payments"]
    flat_rows: dict[str, int] = {}
    for r in range(2, ws_pay.max_row + 1):
        val = ws_pay.cell(r, 1).value
        if val is not None:
            flat_rows[str(val).strip()] = r

    if "101" in flat_rows:
        r = flat_rows["101"]
        vals = ["Paid"] * 7 + [0] * 5  # Jan-Jul paid, Aug-Dec unpaid => 17,500 due
        for i, v in enumerate(vals):
            ws_pay.cell(r, 9 + i).value = v

    if "104" in flat_rows:
        r = flat_rows["104"]
        vals = ["Paid", "Paid", 2000, "Paid", "Paid", "Paid", "Paid", 0, 0, 0, 0, 0]
        for i, v in enumerate(vals):
            ws_pay.cell(r, 9 + i).value = v

    # Ensure deterministic fines on flat 101 (none) and 104 (Mar Parking 500, Apr Noise 300).
    for sheet_name in (
        "Parking Violation Fines",
        "Waste Management Fines",
        "Pet Policy Fines",
        "Noise Violation Fines",
        "Property Damage Fines",
        "Miscellaneous Fines",
    ):
        ws_f = wb[sheet_name]
        for flat in ("101", "104"):
            if flat in flat_rows:
                fr = flat_rows[flat]
                for i in range(12):
                    ws_f.cell(fr, 9 + i).value = 0

    if "104" in flat_rows:
        wb["Parking Violation Fines"].cell(flat_rows["104"], 9 + 2).value = 500  # Mar
        wb["Noise Violation Fines"].cell(flat_rows["104"], 9 + 3).value = 300    # Apr

    wb.save(_WORKBOOK_PATH)


_seed_isolated_state()
_seed_isolated_workbook()

# Pin deterministic offline/isolated settings BEFORE test modules import app.main.
os.environ["LLM_ENABLED"] = "false"
os.environ["GOOGLE_CALENDAR_ENABLED"] = "false"
os.environ["SMTP_HOST"] = ""
os.environ["TWILIO_SID"] = ""
os.environ["APP_STATE_DIR"] = str(_STATE_DIR)
os.environ["UPLOAD_DIR"] = str(_UPLOAD_DIR)
os.environ["MEMBERS_DATA_FILE"] = str(_WORKBOOK_PATH)
os.environ["CHROMA_DIR"] = str(REPO_ROOT / "data" / "chroma")
os.environ["MODELS_DIR"] = str(REPO_ROOT / "data" / "models")
os.environ["SAMPLE_DOCS_DIR"] = str(REPO_ROOT / "data" / "sample_docs")

from app.config.settings import get_settings  # noqa: E402
from app.workbook import store as wb_store  # noqa: E402

get_settings.cache_clear()
wb_store.invalidate_cache()


@pytest.fixture(scope="session", autouse=True)
def _cleanup_temp_test_env():
    yield
    shutil.rmtree(_TMP_ROOT, ignore_errors=True)


@pytest.fixture(autouse=True)
def _reset_rate_limiter():
    from app.auth.rate_limit import rate_limiter

    rate_limiter.reset()
    yield
    rate_limiter.reset()
