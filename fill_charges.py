"""Fill empty fine cells, update Total Charges, and mark Payments up to the current month.

Usage (from the repo root):
    python fill_charges.py              # apply changes to the workbook
    python fill_charges.py --dry-run    # preview changes without saving
    python fill_charges.py --formulas   # write =SUM(...) formulas in Total Charges instead of numbers
"""
from __future__ import annotations

import argparse
from datetime import date, datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

DEFAULT_WORKBOOK = (
    Path(__file__).resolve().parent
    / "data"
    / "members_data"
    / "Housing_Society_Charges_and_Fines_Template_108_Residents.xlsx"
)
DEFAULT_BASE_MAINTENANCE = 3500
CURRENT_AND_LAST_UNPAID_FLATS = {"603"}
CURRENT_ONLY_UNPAID_FLATS = {"702"}


def _normalize_flat(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (int, float)):
        return str(int(value)).lstrip("0") or "0"
    return str(value).strip().lstrip("0") or "0"


def _is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() == "")


def _is_unfilled_payment(value: Any) -> bool:
    if _is_empty(value):
        return True
    if isinstance(value, (int, float)) and value == 0:
        return True
    if isinstance(value, str) and value.strip() == "0":
        return True
    return False


def _as_number(value: Any, default: float = 0.0) -> float:
    if _is_empty(value):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("="):
            return default
        try:
            return float(text.replace(",", ""))
        except ValueError:
            return default
    return default


def _parse_month_header(header: Any) -> date | None:
    if not isinstance(header, str):
        return None
    try:
        return datetime.strptime(header.strip(), "%b-%y").date().replace(day=1)
    except ValueError:
        return None


def _month_columns(ws: Worksheet, current_month: date) -> list[tuple[int, str, date]]:
    """Return (col_idx, header_label, month_date) for month headers <= current_month."""
    cols: list[tuple[int, str, date]] = []
    for cell in ws[1]:
        parsed = _parse_month_header(cell.value)
        if parsed is not None and parsed <= current_month:
            cols.append((cell.column, str(cell.value).strip(), parsed))
    return cols


def _fine_sheet_names(sheetnames: list[str]) -> list[str]:
    """Return all worksheets whose name relates to fines (e.g., '* Fines')."""
    return [name for name in sheetnames if "fines" in name.strip().lower()]


def _flat_row_map(ws: Worksheet) -> dict[str, int]:
    """Map normalized flat number -> 1-based Excel row index."""
    headers = {str(c.value).strip(): c.column for c in ws[1] if c.value is not None}
    flat_col = headers.get("Flat No.", 1)
    mapping: dict[str, int] = {}
    for row in range(2, ws.max_row + 1):
        flat = _normalize_flat(ws.cell(row=row, column=flat_col).value)
        if flat:
            mapping[flat] = row
    return mapping


def _fill_empty_fines(
    wb,
    fine_sheets: list[str],
    current_month: date,
) -> int:
    """Fill blank/empty cells with 0 in every '* Fines' sheet up to current_month."""
    filled = 0
    for name in fine_sheets:
        ws = wb[name]
        for col_idx, _label, _dt in _month_columns(ws, current_month):
            for row in range(2, ws.max_row + 1):
                cell = ws.cell(row=row, column=col_idx)
                if _is_empty(cell.value):
                    cell.value = 0
                    filled += 1
    return filled


def _unfilled_payment_months(
    payments_ws: Worksheet,
    month_cols: list[tuple[int, str, date]],
) -> tuple[list[tuple[int, str, date]], int]:
    """Identify months <= current_month that have unfilled (0/blank) cells in Payments."""
    unfilled_cols: list[tuple[int, str, date]] = []
    unfilled_cell_count = 0
    for col_idx, label, dt in month_cols:
        col_unfilled = 0
        for row in range(2, payments_ws.max_row + 1):
            if _is_unfilled_payment(payments_ws.cell(row=row, column=col_idx).value):
                col_unfilled += 1
        if col_unfilled > 0:
            unfilled_cols.append((col_idx, label, dt))
            unfilled_cell_count += col_unfilled
    return unfilled_cols, unfilled_cell_count


def _update_total_charges(
    wb,
    fine_sheets: list[str],
    target_months: list[tuple[int, str, date]],
    *,
    use_formulas: bool = False,
) -> int:
    """Calculate and fill Total Charges for each member across target_months."""
    mc_ws = wb["Maintenance Charges"]
    tc_ws = wb["Total Charges"]
    mc_rows = _flat_row_map(mc_ws)
    tc_rows = _flat_row_map(tc_ws)
    fine_rows = {name: _flat_row_map(wb[name]) for name in fine_sheets}

    mc_cols = {str(c.value).strip(): c.column for c in mc_ws[1] if c.value is not None}
    tc_cols = {str(c.value).strip(): c.column for c in tc_ws[1] if c.value is not None}
    fine_cols = {
        name: {str(c.value).strip(): c.column for c in wb[name][1] if c.value is not None}
        for name in fine_sheets
    }

    updated = 0
    for flat, tc_row in tc_rows.items():
        mc_row = mc_rows.get(flat)
        for _col_idx, label, _dt in target_months:
            tc_col = tc_cols.get(label)
            if tc_col is None:
                continue
            tc_cell = tc_ws.cell(row=tc_row, column=tc_col)

            if use_formulas:
                col_letter = tc_cell.column_letter
                refs = [f"'Maintenance Charges'!{col_letter}{mc_row or tc_row}"] + [
                    f"'{name}'!{col_letter}{fine_rows[name].get(flat, tc_row)}"
                    for name in fine_sheets
                ]
                tc_cell.value = "=SUM(\n" + ",\n".join(refs) + "\n)"
            else:
                base = (
                    _as_number(
                        mc_ws.cell(row=mc_row, column=mc_cols[label]).value,
                        default=DEFAULT_BASE_MAINTENANCE,
                    )
                    if mc_row and label in mc_cols
                    else float(DEFAULT_BASE_MAINTENANCE)
                )
                fine_sum = sum(
                    _as_number(wb[name].cell(row=fine_rows[name][flat], column=fine_cols[name][label]).value)
                    for name in fine_sheets
                    if flat in fine_rows[name] and label in fine_cols[name]
                )
                total = base + fine_sum
                tc_cell.value = int(total) if total.is_integer() else round(total, 2)
            updated += 1
    return updated


def _update_payments(
    payments_ws: Worksheet,
    month_cols: list[tuple[int, str, date]],
    current_label: str,
    last_label: str | None,
) -> dict[str, int]:
    """Fill unfilled (0/blank) Payments cells with 'Paid', keeping 603/702 exceptions 'Unpaid'."""
    flat_rows = _flat_row_map(payments_ws)
    stats = {"paid_filled": 0, "unpaid_kept": 0}

    for flat, row in flat_rows.items():
        for col_idx, label, _dt in month_cols:
            cell = payments_ws.cell(row=row, column=col_idx)
            keep_unpaid = (
                flat in CURRENT_ONLY_UNPAID_FLATS and label == current_label
            ) or (
                flat in CURRENT_AND_LAST_UNPAID_FLATS
                and label in {current_label, last_label}
            )
            if keep_unpaid:
                cell.value = "Unpaid"
                stats["unpaid_kept"] += 1
            elif _is_unfilled_payment(cell.value):
                cell.value = "Paid"
                stats["paid_filled"] += 1

    return stats


def run(
    workbook_path: Path,
    *,
    current_month: date | None = None,
    dry_run: bool = False,
    use_formulas: bool = False,
) -> dict[str, Any]:
    if current_month is None:
        current_month = date.today().replace(day=1)
    else:
        current_month = current_month.replace(day=1)

    wb = load_workbook(workbook_path)
    fine_sheets = _fine_sheet_names(wb.sheetnames)
    payments_ws = wb["Payments"]
    month_cols = _month_columns(payments_ws, current_month)

    if not month_cols:
        raise ValueError(f"No month columns found in Payments <= {current_month.strftime('%b-%y')}")

    current_label = month_cols[-1][1]
    last_label = month_cols[-2][1] if len(month_cols) >= 2 else None

    fines_filled = _fill_empty_fines(wb, fine_sheets, current_month)
    unfilled_cols, unfilled_cells = _unfilled_payment_months(payments_ws, month_cols)

    # Ensure Total Charges covers every unfilled month as well as the current month.
    target_map = {label: (col_idx, label, dt) for col_idx, label, dt in unfilled_cols}
    target_map.setdefault(current_label, month_cols[-1])
    target_months = sorted(target_map.values(), key=lambda item: item[2])

    totals_updated = _update_total_charges(
        wb,
        fine_sheets,
        target_months,
        use_formulas=use_formulas,
    )
    payment_stats = _update_payments(payments_ws, month_cols, current_label, last_label)

    if not dry_run:
        wb.save(workbook_path)

    return {
        "workbook": str(workbook_path),
        "current_month": current_label,
        "last_month": last_label,
        "fine_sheets": fine_sheets,
        "empty_fine_cells_filled": fines_filled,
        "unfilled_payment_months": [label for _, label, _ in unfilled_cols],
        "unfilled_payment_cells_found": unfilled_cells,
        "total_charges_updated": totals_updated,
        "payments_marked_paid": payment_stats["paid_filled"],
        "payments_kept_unpaid": payment_stats["unpaid_kept"],
        "dry_run": dry_run,
    }


def _parse_cli_month(raw: str | None) -> date | None:
    if not raw:
        return None
    for fmt in ("%Y-%m", "%b-%y"):
        try:
            return datetime.strptime(raw.strip(), fmt).date().replace(day=1)
        except ValueError:
            continue
    raise ValueError(f"Invalid --month {raw!r}; expected YYYY-MM or Mon-YY (e.g. 2026-12 or Dec-26)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Fill fines (0s), Total Charges, and Payments up to current month.")
    parser.add_argument("--file", type=Path, default=DEFAULT_WORKBOOK, help="Path to the Excel workbook.")
    parser.add_argument("--month", type=str, default=None, help="Override current month (YYYY-MM or Mon-YY).")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without saving the workbook.")
    parser.add_argument("--formulas", action="store_true", help="Write =SUM(...) formulas in Total Charges instead of numbers.")
    args = parser.parse_args()

    summary = run(
        args.file,
        current_month=_parse_cli_month(args.month),
        dry_run=args.dry_run,
        use_formulas=args.formulas,
    )
    mode = "DRY RUN (not saved)" if summary["dry_run"] else "SAVED"
    print(f"[{mode}] {summary['workbook']}")
    print(f"  Current month:               {summary['current_month']} (last month: {summary['last_month']})")
    print(f"  Fine sheets checked ({len(summary['fine_sheets'])}):     {', '.join(summary['fine_sheets'])}")
    print(f"  Empty fine cells -> 0:       {summary['empty_fine_cells_filled']}")
    print(f"  Unfilled Payments months:    {', '.join(summary['unfilled_payment_months']) or 'none'} ({summary['unfilled_payment_cells_found']} cells)")
    print(f"  Total Charges cells updated: {summary['total_charges_updated']}")
    print(f"  Payments marked Paid:        {summary['payments_marked_paid']}")
    print(f"  Payments kept Unpaid:        {summary['payments_kept_unpaid']} (flats 603 & 702)")


if __name__ == "__main__":
    main()
