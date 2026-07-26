"""Monthly dues-reminder sender — designed for Windows Task Scheduler.

Sends a personalized reminder email to every member whose CURRENT month is
not marked paid in the workbook's Payments sheet. Intended to run once a
month, a few days before the month-end due date.

Usage:
    python scripts/send_monthly_reminders.py            # send real emails
    python scripts/send_monthly_reminders.py --dry-run  # preview only, no sends

Exit code is 0 on success, 1 on failure (so the scheduler can flag it).
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "backend"))


def main() -> int:
    parser = argparse.ArgumentParser(description="Send monthly dues reminders to unpaid members.")
    parser.add_argument("--dry-run", action="store_true", help="preview recipients without sending")
    args = parser.parse_args()

    from app.notify.reminders import send_current_month_reminders
    from app.statestore import add_audit_log

    result = send_current_month_reminders(dry_run=args.dry_run)
    mode = "DRY RUN" if args.dry_run else "SENT"
    print(f"[{mode}] {result['month']}: {len(result['sent'])} member(s) with unpaid current-month charges")
    for item in result["sent"]:
        print(f"  flat {item['flat_no']} -> {item['email']}")
        print(f"    {item['subject']}")

    if not args.dry_run:
        add_audit_log(None, "notify_monthly_reminders", f"{result['month']}: sent={len(result['sent'])}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:  # noqa: BLE001 — scheduler needs a nonzero exit on failure
        print(f"ERROR: {exc}", file=sys.stderr)
        sys.exit(1)
