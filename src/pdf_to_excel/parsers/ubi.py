"""Union Bank of India (UBI) statement parser (JasperReports boxed-table format)."""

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
    clean_narration,
    clean_ref,
    extract_time,
    parse_amount,
    parse_amount_or_zero,
    parse_date,
)
from .base import BaseBankParser


class UnionBankParser(BaseBankParser):
    """Parser for Union Bank of India statements."""

    bank_code = "ubi"
    bank_name = "Union Bank of India"

    def parse(self, pdf_path: str) -> ParsedStatement:
        doc = pymupdf.open(pdf_path)
        try:
            page0_text = doc[0].get_text("text")
            total_pages = len(doc)
        finally:
            doc.close()

        metadata, summary = self._extract_metadata_and_summary(page0_text, pdf_path, total_pages)
        transactions: list[Transaction] = []
        row_counter = 0

        with pdfplumber.open(pdf_path) as pdf:
            for page_idx, page in enumerate(pdf.pages, start=1):
                tables = page.extract_tables()
                for table in tables:
                    for raw_row in table:
                        if not raw_row or len(raw_row) < 8:
                            continue
                        cells = [(c or "").strip() for c in raw_row]

                        # Skip column header row
                        if cells[0].upper() == "DATE" and "REMARKS" in cells[1].upper():
                            continue

                        txn_dt = parse_date(cells[0])
                        if txn_dt is None:
                            continue

                        txn_time = extract_time(cells[0])
                        remarks = clean_narration(cells[1])
                        tran_id = clean_ref(cells[2])
                        utr_raw = clean_narration(cells[3])
                        instr_id = clean_ref(cells[4])

                        # Build clean reference string without losing Tran ID / UTR / Instr ID
                        utr_clean = re.sub(r"^Sender\s*No\s*:\s*", "", utr_raw, flags=re.IGNORECASE)
                        utr_clean = clean_ref(utr_clean)
                        ref_parts = [p for p in (tran_id, utr_clean, instr_id) if p]
                        # Deduplicate if identical
                        dedup_refs: list[str] = []
                        for p in ref_parts:
                            if p not in dedup_refs:
                                dedup_refs.append(p)
                        ref_no = " | ".join(dedup_refs)

                        debit = parse_amount_or_zero(cells[5])
                        credit = parse_amount_or_zero(cells[6])
                        balance = parse_amount(cells[7])

                        row_counter += 1
                        transactions.append(
                            Transaction(
                                txn_date=txn_dt,
                                txn_time=txn_time,
                                narration=remarks,
                                ref_no=ref_no,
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

    def _extract_metadata_and_summary(
        self, text: str, pdf_path: str, total_pages: int
    ) -> tuple[StatementMetadata, StatementSummary]:
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        holder = ""
        for i, ln in enumerate(lines):
            if ln.upper() == "STATEMENT OF ACCOUNT" and i + 1 < len(lines):
                holder = lines[i + 1]
                break

        acc_m = re.search(r"Account\s+No\s*\n?\s*(\d+)", text, re.IGNORECASE)
        ifsc_m = re.search(r"IFSC\s+Code\s*\n?\s*([A-Z]{4}0[A-Z0-9]{6})", text, re.IGNORECASE)
        period_m = re.search(
            r"Statement\s+Period\s+From\s*-?\s*([\d/]+)\s+To\s*-?\s*([\d/]+)",
            text,
            re.IGNORECASE,
        )

        summary = StatementSummary()
        rec_m = re.search(r"Records\s+from\s+(\d+)\s+to\s+(\d+)", text, re.IGNORECASE)
        if rec_m:
            summary.total_records = int(rec_m.group(2)) - int(rec_m.group(1)) + 1

        metadata = StatementMetadata(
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
        return metadata, summary
