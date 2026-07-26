"""Monthly dues-reminder logic, shared by the admin endpoint and the
scheduled CLI script (scripts/send_monthly_reminders.py).

Rule: remind every member whose CURRENT month is not marked paid in the
Payments sheet. Each member receives only their own figures at their own
registered email.
"""
from __future__ import annotations

from datetime import date

from app.api import me_service
from app.notify import send_email
from app.workbook import get_month_charge, get_residents

MONTH_NAMES = ["January", "February", "March", "April", "May", "June",
               "July", "August", "September", "October", "November", "December"]


def current_month_unpaid(month_idx: int | None = None) -> list[dict]:
    """Members whose current month's charge is not marked paid."""
    if month_idx is None:
        month_idx = date.today().month - 1
    due = []
    for resident in get_residents():
        charge = get_month_charge(resident.flat_no, month_idx)
        if charge is None or charge.status == "paid":
            continue
        dues = me_service.get_dues_for(resident.flat_no)
        due.append(
            {
                "flat_no": resident.flat_no,
                "name": resident.resident_name,
                "email": resident.email,
                "current_due": round(charge.amount - charge.paid, 2),
                "total_outstanding": round(sum(c.amount - c.paid for c in dues), 2),
                "charge_year": charge.charge_year,
            }
        )
    return due


def _reminder_body(member: dict, month_idx: int) -> str:
    month_name = MONTH_NAMES[month_idx]
    return (
        f"Dear {member['name']},\n\n"
        f"This is a friendly reminder from the Society Committee.\n\n"
        f"Our records show that the maintenance charge for {month_name} "
        f"{member['charge_year']}, Rs {member['current_due']:,.0f}, is currently "
        f"unpaid for your flat {member['flat_no']}.\n\n"
        f"Your total outstanding is Rs {member['total_outstanding']:,.0f}.\n\n"
        f"Please pay at the society office by the end of {month_name}.\n"
        "If you have already paid, please share the payment details with the "
        "office so the records can be updated.\n\n"
        "Regards,\nSociety Committee\n"
    )


def send_current_month_reminders(*, dry_run: bool = False, month_idx: int | None = None) -> dict:
    """Send (or preview, with dry_run=True) the monthly reminders.

    Returns {"month": "July 2026", "sent": [...], "dry_run": bool}.
    """
    if month_idx is None:
        month_idx = date.today().month - 1
    month_label = f"{MONTH_NAMES[month_idx]} {date.today().year}"
    due = current_month_unpaid(month_idx)

    sent = []
    for member in due:
        subject = (
            f"Society dues reminder — flat {member['flat_no']} — "
            f"Rs {member['current_due']:,.0f} due by end of {month_label}"
        )
        body = _reminder_body(member, month_idx)
        if not dry_run:
            send_email(member["email"], subject, body)
        sent.append({"flat_no": member["flat_no"], "email": member["email"], "subject": subject})

    return {"month": month_label, "sent": sent, "dry_run": dry_run}
