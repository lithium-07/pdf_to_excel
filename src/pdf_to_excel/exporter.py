"""Accounting-grade Excel (.xlsx) exporter with Summary & Reconciliation audit sheet."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .models import ParsedStatement, Transaction
from .utils import ZERO

# Styling constants
_HEADER_FILL = PatternFill(start_color="1F4E78", end_color="1F4E78", fill_type="solid")
_HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
_TOTAL_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")
_TOTAL_FONT = Font(name="Calibri", size=11, bold=True, color="000000")
_ZEBRA_FILL = PatternFill(start_color="F7F9FC", end_color="F7F9FC", fill_type="solid")
_PASS_FILL = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
_PASS_FONT = Font(name="Calibri", size=11, bold=True, color="375623")
_FAIL_FILL = PatternFill(start_color="FCE4D6", end_color="FCE4D6", fill_type="solid")
_FAIL_FONT = Font(name="Calibri", size=11, bold=True, color="C00000")
_SECTION_FONT = Font(name="Calibri", size=12, bold=True, color="1F4E78")
_BOLD_FONT = Font(name="Calibri", size=11, bold=True)
_REGULAR_FONT = Font(name="Calibri", size=10)

_THIN_BORDER = Border(
    left=Side(style="thin", color="D9D9D9"),
    right=Side(style="thin", color="D9D9D9"),
    top=Side(style="thin", color="D9D9D9"),
    bottom=Side(style="thin", color="D9D9D9"),
)

_CURRENCY_FMT = "#,##0.00"
_DATE_FMT = "DD-MMM-YYYY"


def export_to_excel(
    statements: ParsedStatement | Sequence[ParsedStatement],
    output_path: str | Path,
    chronological: bool = True,
) -> Path:
    """Export one or more ParsedStatements into a clean, formatted Excel workbook.

    For a single statement:
      - Sheet 1: `Transactions` (all normalized rows + SUM formulas)
      - Sheet 2: `Summary & Audit` (metadata + mathematical reconciliation proof)

    For multiple statements (combined workbook):
      - Sheet 1: `Audit Overview` (one-line PASS/FAIL summary for every statement)
      - Sheet 2: `All Transactions` (combined ledger with Bank & Account columns)
      - Subsequent sheets: one dedicated sheet per statement
    """
    stmt_list = [statements] if isinstance(statements, ParsedStatement) else list(statements)
    if not stmt_list:
        raise ValueError("At least one ParsedStatement is required to export.")

    out_path = Path(output_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    # Remove default blank sheet
    wb.remove(wb.active)

    if len(stmt_list) == 1:
        stmt = stmt_list[0]
        _write_transactions_sheet(wb, "Transactions", stmt, chronological=chronological)
        _write_summary_sheet(wb, "Summary & Audit", stmt)
    else:
        _write_multi_overview_sheet(wb, stmt_list)
        _write_combined_transactions_sheet(wb, stmt_list, chronological=chronological)
        used_names = {"Audit Overview", "All Transactions"}
        for idx, stmt in enumerate(stmt_list, start=1):
            base_name = _safe_sheet_name(f"{stmt.metadata.bank_code.upper()}_{stmt.metadata.account_number[-4:] or idx}")
            name = base_name
            suffix = 2
            while name in used_names:
                name = _safe_sheet_name(f"{base_name[:28]}_{suffix}")
                suffix += 1
            used_names.add(name)
            _write_transactions_sheet(wb, name, stmt, chronological=chronological)

    wb.save(out_path)
    return out_path


def _ordered_transactions(stmt: ParsedStatement, chronological: bool) -> list[Transaction]:
    if chronological and stmt.metadata.order == "reverse":
        return list(reversed(stmt.transactions))
    return list(stmt.transactions)


def _write_transactions_sheet(
    wb: Workbook,
    title: str,
    stmt: ParsedStatement,
    chronological: bool,
) -> None:
    ws = wb.create_sheet(title=title)
    headers = [
        "S.No",
        "Txn Date",
        "Value Date",
        "Time",
        "Narration / Particulars",
        "Ref / Cheque No",
        "Mode / Branch",
        "Debit",
        "Credit",
        "Balance",
        "PDF Page",
    ]
    ws.append(headers)
    _style_header_row(ws, len(headers))

    txns = _ordered_transactions(stmt, chronological)
    for idx, t in enumerate(txns, start=1):
        row_num = idx + 1
        ws.append(
            [
                idx,
                t.txn_date,
                t.value_date,
                t.txn_time,
                t.narration,
                t.ref_no,
                t.mode_or_branch,
                float(t.debit) if t.debit != ZERO else None,
                float(t.credit) if t.credit != ZERO else None,
                float(t.balance) if t.balance is not None else None,
                t.page_number,
            ]
        )
        _style_data_row(
            ws,
            row_num,
            ncols=len(headers),
            date_cols=(2, 3),
            currency_cols=(8, 9, 10),
            wrap_cols=(5,),
            zebra=(idx % 2 == 0),
        )

    # Totals footer row using live Excel SUM formulas
    if txns:
        last_data_row = len(txns) + 1
        total_row = last_data_row + 1
        ws.cell(row=total_row, column=5, value="TOTAL")
        ws.cell(row=total_row, column=8, value=f"=SUM(H2:H{last_data_row})")
        ws.cell(row=total_row, column=9, value=f"=SUM(I2:I{last_data_row})")
        ws.cell(row=total_row, column=10, value=f"=J{last_data_row}")
        for col in range(1, len(headers) + 1):
            c = ws.cell(row=total_row, column=col)
            c.fill = _TOTAL_FILL
            c.font = _TOTAL_FONT
            c.border = _THIN_BORDER
            if col in (8, 9, 10):
                c.number_format = _CURRENCY_FMT
                c.alignment = Alignment(horizontal="right")

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(2, len(txns) + 1)}"

    widths = {
        1: 7,
        2: 13,
        3: 13,
        4: 10,
        5: 58,
        6: 24,
        7: 20,
        8: 15,
        9: 15,
        10: 17,
        11: 10,
    }
    for col, width in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = width


def _write_summary_sheet(wb: Workbook, title: str, stmt: ParsedStatement) -> None:
    ws = wb.create_sheet(title=title)
    rec = stmt.reconciliation
    meta = stmt.metadata

    ws.append(["Bank Statement Reconciliation & Audit Report"])
    ws["A1"].font = Font(name="Calibri", size=14, bold=True, color="1F4E78")
    ws.append([])

    # Audit status banner
    status_text = "PASS — 100% MATHEMATICALLY RECONCILED" if (rec and rec.passed) else "FAIL — DISCREPANCIES DETECTED"
    ws.append(["Reconciliation Status", status_text])
    status_cell = ws.cell(row=3, column=2)
    status_cell.fill = _PASS_FILL if (rec and rec.passed) else _FAIL_FILL
    status_cell.font = _PASS_FONT if (rec and rec.passed) else _FAIL_FONT
    ws.cell(row=3, column=1).font = _BOLD_FONT
    ws.append([])

    # Statement metadata
    ws.append(["Statement Metadata"])
    ws.cell(row=ws.max_row, column=1).font = _SECTION_FONT
    meta_rows = [
        ("Bank", meta.bank_name),
        ("Source PDF", meta.source_file),
        ("Account Holder", meta.account_holder),
        ("Account Number", meta.account_number),
        ("IFSC", meta.ifsc),
        ("Currency", meta.currency),
        ("Period From", meta.period_from),
        ("Period To", meta.period_to),
        ("Native Order", meta.order),
        ("PDF Pages", meta.total_pages),
        ("Parser Engine", stmt.parser_used),
    ]
    for label, val in meta_rows:
        ws.append([label, val])
        r = ws.max_row
        ws.cell(row=r, column=1).font = _BOLD_FONT
        if label in ("Period From", "Period To") and val is not None:
            ws.cell(row=r, column=2).number_format = _DATE_FMT

    ws.append([])

    # Financial totals
    if rec:
        ws.append(["Computed Financial Summary"])
        ws.cell(row=ws.max_row, column=1).font = _SECTION_FONT
        fin_rows = [
            ("Total Transactions", rec.transaction_count, None),
            ("Debit Transactions", rec.computed_debit_count, None),
            ("Credit Transactions", rec.computed_credit_count, None),
            ("Opening Balance", float(rec.computed_opening_balance) if rec.computed_opening_balance is not None else None, _CURRENCY_FMT),
            ("Total Debits", float(rec.computed_total_debits), _CURRENCY_FMT),
            ("Total Credits", float(rec.computed_total_credits), _CURRENCY_FMT),
            ("Closing Balance", float(rec.computed_closing_balance) if rec.computed_closing_balance is not None else None, _CURRENCY_FMT),
            ("Row-by-Row Balance Checks", f"{rec.row_checks_passed} / {rec.row_checks_total}", None),
        ]
        for label, val, num_fmt in fin_rows:
            ws.append([label, val])
            r = ws.max_row
            ws.cell(row=r, column=1).font = _BOLD_FONT
            if num_fmt and val is not None:
                ws.cell(row=r, column=2).number_format = num_fmt

        ws.append([])

        # Detailed verification checks
        if rec.summary_checks:
            ws.append(["Cross-Check", "Result", "Details"])
            hdr_r = ws.max_row
            for col in range(1, 4):
                c = ws.cell(row=hdr_r, column=col)
                c.fill = _HEADER_FILL
                c.font = _HEADER_FONT
            for check_name, ok, detail in rec.summary_checks:
                ws.append([check_name, "PASS" if ok else "FAIL", detail])
                r = ws.max_row
                res_cell = ws.cell(row=r, column=2)
                res_cell.fill = _PASS_FILL if ok else _FAIL_FILL
                res_cell.font = _PASS_FONT if ok else _FAIL_FONT

        if rec.issues:
            ws.append([])
            ws.append(["Discrepancy Log"])
            ws.cell(row=ws.max_row, column=1).font = _SECTION_FONT
            ws.append(["Severity", "Code", "Page", "Row", "Message"])
            hdr_r = ws.max_row
            for col in range(1, 6):
                c = ws.cell(row=hdr_r, column=col)
                c.fill = _HEADER_FILL
                c.font = _HEADER_FONT
            for issue in rec.issues:
                ws.append([issue.severity, issue.code, issue.page_number, issue.row_index, issue.message])

    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 40
    ws.column_dimensions["C"].width = 55
    ws.column_dimensions["D"].width = 12
    ws.column_dimensions["E"].width = 70


def _write_multi_overview_sheet(wb: Workbook, statements: list[ParsedStatement]) -> None:
    ws = wb.create_sheet(title="Audit Overview")
    headers = [
        "Bank",
        "Account Number",
        "Source File",
        "Period From",
        "Period To",
        "Txns",
        "Opening Balance",
        "Total Debits",
        "Total Credits",
        "Closing Balance",
        "Balance Checks",
        "Status",
    ]
    ws.append(headers)
    _style_header_row(ws, len(headers))

    for idx, stmt in enumerate(statements, start=1):
        rec = stmt.reconciliation
        meta = stmt.metadata
        row_num = idx + 1
        ws.append(
            [
                meta.bank_name,
                meta.account_number,
                meta.source_file,
                meta.period_from,
                meta.period_to,
                rec.transaction_count if rec else len(stmt.transactions),
                float(rec.computed_opening_balance) if (rec and rec.computed_opening_balance is not None) else None,
                float(rec.computed_total_debits) if rec else 0.0,
                float(rec.computed_total_credits) if rec else 0.0,
                float(rec.computed_closing_balance) if (rec and rec.computed_closing_balance is not None) else None,
                f"{rec.row_checks_passed}/{rec.row_checks_total}" if rec else "N/A",
                "PASS" if (rec and rec.passed) else "FAIL",
            ]
        )
        _style_data_row(
            ws,
            row_num,
            ncols=len(headers),
            date_cols=(4, 5),
            currency_cols=(7, 8, 9, 10),
            wrap_cols=(),
            zebra=(idx % 2 == 0),
        )
        status_cell = ws.cell(row=row_num, column=12)
        ok = bool(rec and rec.passed)
        status_cell.fill = _PASS_FILL if ok else _FAIL_FILL
        status_cell.font = _PASS_FONT if ok else _FAIL_FONT
        status_cell.alignment = Alignment(horizontal="center")

    ws.freeze_panes = "A2"
    widths = {1: 20, 2: 20, 3: 32, 4: 13, 5: 13, 6: 9, 7: 17, 8: 17, 9: 17, 10: 17, 11: 15, 12: 10}
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = w


def _write_combined_transactions_sheet(
    wb: Workbook,
    statements: list[ParsedStatement],
    chronological: bool,
) -> None:
    ws = wb.create_sheet(title="All Transactions")
    headers = [
        "Bank",
        "Account Number",
        "Txn Date",
        "Value Date",
        "Time",
        "Narration / Particulars",
        "Ref / Cheque No",
        "Mode / Branch",
        "Debit",
        "Credit",
        "Balance",
        "Source File",
        "PDF Page",
    ]
    ws.append(headers)
    _style_header_row(ws, len(headers))

    row_count = 0
    for stmt in statements:
        txns = _ordered_transactions(stmt, chronological)
        for t in txns:
            row_count += 1
            row_num = row_count + 1
            ws.append(
                [
                    stmt.metadata.bank_name,
                    stmt.metadata.account_number,
                    t.txn_date,
                    t.value_date,
                    t.txn_time,
                    t.narration,
                    t.ref_no,
                    t.mode_or_branch,
                    float(t.debit) if t.debit != ZERO else None,
                    float(t.credit) if t.credit != ZERO else None,
                    float(t.balance) if t.balance is not None else None,
                    stmt.metadata.source_file,
                    t.page_number,
                ]
            )
            _style_data_row(
                ws,
                row_num,
                ncols=len(headers),
                date_cols=(3, 4),
                currency_cols=(9, 10, 11),
                wrap_cols=(6,),
                zebra=(row_count % 2 == 0),
            )

    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(2, row_count + 1)}"
    widths = {1: 18, 2: 18, 3: 13, 4: 13, 5: 10, 6: 54, 7: 22, 8: 18, 9: 15, 10: 15, 11: 17, 12: 28, 13: 10}
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = w


def _style_header_row(ws, ncols: int) -> None:
    ws.row_dimensions[1].height = 24
    for col in range(1, ncols + 1):
        c = ws.cell(row=1, column=col)
        c.fill = _HEADER_FILL
        c.font = _HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        c.border = _THIN_BORDER


def _style_data_row(
    ws,
    row_num: int,
    ncols: int,
    date_cols: tuple[int, ...],
    currency_cols: tuple[int, ...],
    wrap_cols: tuple[int, ...],
    zebra: bool,
) -> None:
    for col in range(1, ncols + 1):
        c = ws.cell(row=row_num, column=col)
        c.font = _REGULAR_FONT
        c.border = _THIN_BORDER
        if zebra:
            c.fill = _ZEBRA_FILL
        if col in date_cols and c.value is not None:
            c.number_format = _DATE_FMT
            c.alignment = Alignment(horizontal="center", vertical="top")
        elif col in currency_cols:
            c.number_format = _CURRENCY_FMT
            c.alignment = Alignment(horizontal="right", vertical="top")
        elif col in wrap_cols:
            c.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
        else:
            c.alignment = Alignment(horizontal="left", vertical="top")


def _safe_sheet_name(name: str) -> str:
    cleaned = "".join(ch if ch not in r"[]:*?/\\" else "_" for ch in name)
    return cleaned[:31] or "Sheet"
