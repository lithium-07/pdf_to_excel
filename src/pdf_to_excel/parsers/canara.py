"""Canara Bank statement parser (Apache FOP grid-table format)."""

from __future__ import annotations

import os
import re

import pdfplumber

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


class CanaraBankParser(BaseBankParser):
    """Parser for Canara Bank Current & Saving Account statements."""

    bank_code = "canara"
    bank_name = "Canara Bank"

    def parse(self, pdf_path: str) -> ParsedStatement:
        summary = StatementSummary()
        transactions: list[Transaction] = []
        row_counter = 0

        meta_map: dict[str, str] = {}

        with pdfplumber.open(pdf_path) as pdf:
            total_pages = len(pdf.pages)

            for page_idx, page in enumerate(pdf.pages, start=1):
                tables = page.extract_tables()
                for table in tables:
                    if not table or not table[0]:
                        continue

                    ncols = len(table[0])

                    # Page 1 metadata table (2 columns: Key | Value)
                    if page_idx == 1 and ncols == 2:
                        for row in table:
                            if len(row) == 2 and row[0]:
                                k = clean_narration(row[0]).lower()
                                v = clean_narration(row[1] or "")
                                meta_map[k] = v
                        continue

                    # Transaction table (8 columns)
                    if ncols < 8:
                        continue

                    for raw_row in table:
                        if not raw_row or len(raw_row) < 8:
                            continue
                        cells = [(c or "").strip() for c in raw_row]

                        # Skip repeated column header rows
                        if cells[0].upper().startswith("TXN DATE"):
                            continue

                        txn_dt = parse_date(cells[0])
                        if txn_dt is None:
                            continue

                        txn_time = extract_time(cells[0])
                        val_dt = parse_date(cells[1])
                        chq_no = clean_ref(cells[2])
                        narration = clean_narration(cells[3])
                        branch_code = clean_ref(cells[4])
                        debit = parse_amount_or_zero(cells[5])
                        credit = parse_amount_or_zero(cells[6])
                        balance = parse_amount(cells[7])

                        row_counter += 1
                        transactions.append(
                            Transaction(
                                txn_date=txn_dt,
                                value_date=val_dt,
                                txn_time=txn_time,
                                narration=narration,
                                ref_no=chq_no,
                                mode_or_branch=f"Branch {branch_code}" if branch_code else "",
                                debit=debit,
                                credit=credit,
                                balance=balance,
                                page_number=page_idx,
                                row_index=row_counter,
                            )
                        )

        # Populate metadata & summary from Page 1 key-value table
        if "opening balance" in meta_map:
            summary.opening_balance = parse_amount(meta_map["opening balance"])
        if "closing balance" in meta_map:
            summary.closing_balance = parse_amount(meta_map["closing balance"])

        period_from = None
        period_to = None
        searched = meta_map.get("searched by", "")
        pm = re.search(r"From\s+(.+?)\s+To\s+(.+)", searched, re.IGNORECASE)
        if pm:
            period_from = parse_date(pm.group(1))
            period_to = parse_date(pm.group(2))

        metadata = StatementMetadata(
            bank_code=self.bank_code,
            bank_name=self.bank_name,
            source_file=os.path.basename(pdf_path),
            account_number=meta_map.get("account number", ""),
            account_holder=meta_map.get("account holders name", ""),
            ifsc=meta_map.get("ifsc code", ""),
            currency=meta_map.get("account currency", "INR") or "INR",
            period_from=period_from,
            period_to=period_to,
            order="chronological",
            total_pages=total_pages,
        )

        return ParsedStatement(
            metadata=metadata,
            transactions=transactions,
            summary=summary,
        )
