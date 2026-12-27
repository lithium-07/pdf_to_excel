"""Axis Bank statement parser (OpenPDF cell-rectangle table format)."""

from __future__ import annotations

import os
import re

import pymupdf
import pdfplumber

from ..models import (
    ParsedStatement,
    StatementMetadata,
    StatementSummary,
    Transaction,
)
from ..utils import (
    ZERO,
    clean_narration,
    clean_ref,
    parse_amount,
    parse_amount_or_zero,
    parse_date,
)
from .base import BaseBankParser


class AxisBankParser(BaseBankParser):
    """Parser for Axis Bank statements (OpenPDF boxed-table format)."""

    bank_code = "axis"
    bank_name = "Axis Bank"

    def parse(self, pdf_path: str) -> ParsedStatement:
        doc = pymupdf.open(pdf_path)
        try:
            page0_text = doc[0].get_text("text")
            total_pages = len(doc)
        finally:
            doc.close()

        metadata = self._extract_metadata(page0_text, pdf_path, total_pages)
        summary = StatementSummary()
        transactions: list[Transaction] = []
        row_counter = 0

        with pdfplumber.open(pdf_path) as pdf:
            for page_idx, page in enumerate(pdf.pages, start=1):
                tables = page.extract_tables()
                for table in tables:
                    for raw_row in table:
                        if not raw_row or len(raw_row) < 7:
                            continue
                        cells = [(c or "").strip() for c in raw_row]
                        first_cell = cells[0]
                        part_cell = cells[2]
                        part_upper = part_cell.upper()

                        # Skip table header row
                        if first_cell.upper() == "TRAN DATE" or part_upper == "TRANSACTION PARTICULARS":
                            continue

                        # Summary / balance marker rows inside the table
                        if "OPENING BALANCE" in part_upper:
                            bal = parse_amount(cells[6])
                            if bal is not None:
                                summary.opening_balance = bal
                            continue

                        if "CLOSING BALANCE" in part_upper:
                            bal = parse_amount(cells[6])
                            if bal is not None:
                                summary.closing_balance = bal
                            continue

                        if "TRANSACTION TOTAL" in part_upper:
                            # Format: "3899731.02/2238225.00" or separated across cells
                            joined_amt = " ".join(cells[3:])
                            m = re.search(r"([\d,]+\.\d{2})\s*/\s*([\d,]+\.\d{2})", joined_amt)
                            if m:
                                summary.total_debits = parse_amount(m.group(1))
                                summary.total_credits = parse_amount(m.group(2))
                            continue

                        txn_dt = parse_date(first_cell)
                        if txn_dt is None:
                            continue

                        val_dt = parse_date(cells[1])
                        narration = clean_narration(part_cell)
                        chq_no = clean_ref(cells[3])
                        amount = parse_amount_or_zero(cells[4])
                        drcr = cells[5].strip().upper()
                        balance = parse_amount(cells[6])
                        branch = clean_narration(cells[7]) if len(cells) > 7 else ""

                        debit = amount if drcr == "DR" else ZERO
                        credit = amount if drcr == "CR" else ZERO

                        row_counter += 1
                        transactions.append(
                            Transaction(
                                txn_date=txn_dt,
                                value_date=val_dt,
                                narration=narration,
                                ref_no=chq_no,
                                mode_or_branch=branch,
                                debit=debit,
                                credit=credit,
                                balance=balance,
                                page_number=page_idx,
                                row_index=row_counter,
                            )
                        )

        return ParsedStatement(
            metadata=metadata,
            transactions=transactions,
            summary=summary,
        )

    def _extract_metadata(self, text: str, pdf_path: str, total_pages: int) -> StatementMetadata:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        holder = lines[0] if lines else ""

        acc_m = re.search(r"Account\s+No\s*:\s*(\d+)", text, re.IGNORECASE)
        ifsc_m = re.search(r"IFSC\s+Code\s*:\s*([A-Z0-9]+)", text, re.IGNORECASE)
        period_m = re.search(
            r"From\s*:\s*([\d/-]+)\s+To\s*:\s*([\d/-]+)",
            text,
            re.IGNORECASE,
        )

        return StatementMetadata(
            bank_code=self.bank_code,
            bank_name=self.bank_name,
            source_file=os.path.basename(pdf_path),
            account_number=acc_m.group(1) if acc_m else "",
            account_holder=holder,
            ifsc=ifsc_m.group(1) if ifsc_m else "",
            period_from=parse_date(period_m.group(1)) if period_m else None,
            period_to=parse_date(period_m.group(2)) if period_m else None,
            order="chronological",
            total_pages=total_pages,
        )
