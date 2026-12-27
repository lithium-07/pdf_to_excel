"""IndusInd Bank statement parser (pdfmake grid-table format)."""

from __future__ import annotations

import os
import re

import pdfplumber
import pymupdf

from ..models import (
    ParsedStatement,
    StatementMetadata,
    StatementSummary,
    Transaction,
)
from ..utils import (
    clean_narration,
    clean_ref,
    extract_time,
    parse_amount,
    parse_amount_or_zero,
    parse_date,
)
from .base import BaseBankParser


class IndusIndBankParser(BaseBankParser):
    """Parser for IndusInd Bank statements (pdfmake grid-table format)."""

    bank_code = "indusind"
    bank_name = "IndusInd Bank"

    def parse(self, pdf_path: str) -> ParsedStatement:
        doc = pymupdf.open(pdf_path)
        try:
            page0_text = doc[0].get_text("text")
            total_pages = len(doc)
        finally:
            doc.close()

        metadata = self._extract_metadata(page0_text, pdf_path, total_pages)
        transactions: list[Transaction] = []
        row_counter = 0

        with pdfplumber.open(pdf_path) as pdf:
            for page_idx, page in enumerate(pdf.pages, start=1):
                tables = page.extract_tables()
                for table in tables:
                    col_map = None
                    for raw_row in table:
                        if not raw_row:
                            continue
                        cells = [(c or "").strip() for c in raw_row]
                        joined_upper = " ".join(cells).upper()

                        # Detect header row dynamically (Page 1 has 10 cols due to merged header,
                        # Page 2+ has 8 cols).
                        if "BANK REFERENCE" in joined_upper and "PAYMENT NARRATION" in joined_upper:
                            col_map = self._map_columns(cells)
                            continue

                        if col_map is None:
                            continue

                        # Extract fields using the mapped column indices
                        val_dt_str = cells[col_map["value_date"]] if col_map["value_date"] < len(cells) else ""
                        txn_dt_str = cells[col_map["txn_datetime"]] if col_map["txn_datetime"] < len(cells) else ""

                        txn_dt = parse_date(txn_dt_str) or parse_date(val_dt_str)
                        if txn_dt is None:
                            continue

                        val_dt = parse_date(val_dt_str)
                        txn_time = extract_time(txn_dt_str)
                        bank_ref = clean_ref(cells[col_map["bank_ref"]])
                        txn_type = clean_narration(cells[col_map["type"]])

                        # Narration may span extra empty merged columns on page 1
                        narr_start = col_map["narration"]
                        narr_end = col_map["debit"]
                        narration = clean_narration(" ".join(c for c in cells[narr_start:narr_end] if c))

                        debit = parse_amount_or_zero(cells[col_map["debit"]])
                        credit = parse_amount_or_zero(cells[col_map["credit"]])
                        balance = parse_amount(cells[col_map["balance"]])

                        row_counter += 1
                        transactions.append(
                            Transaction(
                                txn_date=txn_dt,
                                value_date=val_dt,
                                txn_time=txn_time,
                                narration=narration,
                                ref_no=bank_ref,
                                mode_or_branch=txn_type,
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
            summary=StatementSummary(),
        )

    @staticmethod
    def _map_columns(header_cells: list[str]) -> dict[str, int]:
        mapping: dict[str, int] = {}
        for idx, cell in enumerate(header_cells):
            up = clean_narration(cell).upper()
            if "BANK REFERENCE" in up:
                mapping["bank_ref"] = idx
            elif "VALUE DATE" in up:
                mapping["value_date"] = idx
            elif "TRANSACTION DATE" in up:
                mapping["txn_datetime"] = idx
            elif up == "TYPE":
                mapping["type"] = idx
            elif "NARRATION" in up:
                mapping["narration"] = idx
            elif up == "DEBIT":
                mapping["debit"] = idx
            elif up == "CREDIT":
                mapping["credit"] = idx
            elif "BALANCE" in up:
                mapping["balance"] = idx
        return mapping

    def _extract_metadata(self, text: str, pdf_path: str, total_pages: int) -> StatementMetadata:
        acc_m = re.search(r"Account\s+No\s*:\s*(\d+)", text, re.IGNORECASE)
        holder_m = re.search(
            r"\(Account Name\)\s*\n\s*(.+?)\s*\n\s*Account No",
            text,
            re.IGNORECASE | re.DOTALL,
        )
        from_m = re.search(r"From\s+Date\s*\n\s*([^\n]+)", text, re.IGNORECASE)
        to_m = re.search(r"To\s+Date\s*\n\s*([^\n]+)", text, re.IGNORECASE)

        return StatementMetadata(
            bank_code=self.bank_code,
            bank_name=self.bank_name,
            source_file=os.path.basename(pdf_path),
            account_number=acc_m.group(1) if acc_m else "",
            account_holder=clean_narration(holder_m.group(1)) if holder_m else "",
            period_from=parse_date(from_m.group(1)) if from_m else None,
            period_to=parse_date(to_m.group(1)) if to_m else None,
            order="chronological",
            total_pages=total_pages,
        )
