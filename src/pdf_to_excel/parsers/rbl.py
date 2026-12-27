"""RBL Bank statement parser (JasperReports horizontal-grid table format).

Note: RBL Bank statements list transactions in reverse chronological order
(newest first). This parser preserves native order in metadata (`order="reverse"`)
so the balance-chain verifier validates exact reverse-order continuity.
"""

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
    parse_amount,
    parse_amount_or_zero,
    parse_date,
)
from .base import BaseBankParser, words_in_x_range


class RBLBankParser(BaseBankParser):
    """Parser for RBL Bank Current/Savings statements (JasperReports format)."""

    bank_code = "rbl"
    bank_name = "RBL Bank"

    # Default X-bands derived from RBL header (782pt page width), overridden dynamically if header found
    DEFAULT_BANDS = {
        "txn_date": (0.0, 92.0),
        "details": (92.0, 308.0),
        "cheque_id": (308.0, 366.0),
        "value_date": (366.0, 440.0),
        "withdrawal": (440.0, 550.0),
        "deposit": (550.0, 660.0),
        "balance": (660.0, 800.0),
    }

    def parse(self, pdf_path: str) -> ParsedStatement:
        doc = pymupdf.open(pdf_path)
        try:
            total_pages = len(doc)
            full_texts = [p.get_text("text") for p in doc]
            page_words = [p.get_text("words") for p in doc]
        finally:
            doc.close()

        metadata = self._extract_metadata(full_texts[0], pdf_path, total_pages)
        summary = self._extract_summary("\n".join(full_texts))
        transactions: list[Transaction] = []
        row_counter = 0

        bands = dict(self.DEFAULT_BANDS)

        with pdfplumber.open(pdf_path) as pdf:
            for page_idx, page in enumerate(pdf.pages, start=1):
                words = page_words[page_idx - 1]
                # Dynamically calibrate column X-bands if header appears on this page
                calibrated = self._calibrate_bands(words)
                if calibrated:
                    bands = calibrated

                # RBL draws crisp horizontal borders for every row box
                tables = page.find_tables()
                for tbl in tables:
                    for row in tbl.rows:
                        top, bottom = row.bbox[1], row.bbox[3]
                        if bottom - top < 8.0:
                            continue

                        # Collect all words strictly inside this row's vertical box
                        row_words = [
                            w for w in words
                            if ((w[1] + w[3]) / 2.0) >= top - 1.0
                            and ((w[1] + w[3]) / 2.0) <= bottom + 1.0
                        ]
                        if not row_words:
                            continue

                        txn_date_str = words_in_x_range(row_words, *bands["txn_date"])
                        txn_dt = parse_date(txn_date_str)
                        if txn_dt is None:
                            continue

                        details_str = words_in_x_range(row_words, *bands["details"])
                        cheque_str = words_in_x_range(row_words, *bands["cheque_id"])
                        val_date_str = words_in_x_range(row_words, *bands["value_date"])
                        withdrawal_str = words_in_x_range(row_words, *bands["withdrawal"])
                        deposit_str = words_in_x_range(row_words, *bands["deposit"])
                        balance_str = words_in_x_range(row_words, *bands["balance"])

                        row_counter += 1
                        transactions.append(
                            Transaction(
                                txn_date=txn_dt,
                                value_date=parse_date(val_date_str),
                                narration=clean_narration(details_str),
                                ref_no=clean_ref(cheque_str),
                                debit=parse_amount_or_zero(withdrawal_str),
                                credit=parse_amount_or_zero(deposit_str),
                                balance=parse_amount(balance_str),
                                page_number=page_idx,
                                row_index=row_counter,
                            )
                        )

        return ParsedStatement(
            metadata=metadata,
            transactions=transactions,
            summary=summary,
        )

    @staticmethod
    def _calibrate_bands(words: list[tuple]) -> dict[str, tuple[float, float]] | None:
        """Calibrate column X boundaries from the table header line if present."""
        header_y = None
        for w in words:
            if w[4] == "Withdrawal":
                header_y = w[1]
                break
        if header_y is None:
            return None

        hdr = [w for w in words if abs(w[1] - header_y) <= 4.0]
        x_details = next((w[0] for w in hdr if w[4] == "Details"), None)
        x_cheque = next((w[0] for w in hdr if w[4] == "Cheque"), None)
        x_value = next((w[0] for w in hdr if w[4] == "Value"), None)
        x_withdrawal = next((w[0] for w in hdr if w[4] == "Withdrawal"), None)
        x_deposit = next((w[0] for w in hdr if w[4] == "Deposit"), None)
        x_balance = next((w[0] for w in hdr if w[4] == "Balance"), None)

        if not all([x_details, x_cheque, x_value, x_withdrawal, x_deposit, x_balance]):
            return None

        # Transaction Details starts at second "Transaction" word (x ~ 100)
        txn_words = sorted([w[0] for w in hdr if w[4] == "Transaction"])
        details_start = txn_words[1] - 6.0 if len(txn_words) >= 2 else 92.0

        return {
            "txn_date": (0.0, details_start),
            "details": (details_start, x_cheque - 5.0),
            "cheque_id": (x_cheque - 5.0, x_value - 5.0),
            "value_date": (x_value - 5.0, x_withdrawal - 18.0),
            "withdrawal": (x_withdrawal - 18.0, x_deposit - 18.0),
            "deposit": (x_deposit - 18.0, x_balance - 40.0),
            "balance": (x_balance - 40.0, 900.0),
        }

    def _extract_metadata(self, text: str, pdf_path: str, total_pages: int) -> StatementMetadata:
        holder_m = re.search(r"Accountholder\s+Name:\s*\n?\s*([^\n]+)", text, re.IGNORECASE)
        acc_m = re.search(r"Account\s+Number:\s*(\d+)", text, re.IGNORECASE)
        period_m = re.search(r"Period:\s*([\d/]+)\s+to\s+([\d/]+)", text, re.IGNORECASE)

        return StatementMetadata(
            bank_code=self.bank_code,
            bank_name=self.bank_name,
            source_file=os.path.basename(pdf_path),
            account_number=acc_m.group(1) if acc_m else "",
            account_holder=holder_m.group(1).strip() if holder_m else "",
            period_from=parse_date(period_m.group(1)) if period_m else None,
            period_to=parse_date(period_m.group(2)) if period_m else None,
            order="reverse",
            total_pages=total_pages,
        )

    @staticmethod
    def _extract_summary(full_text: str) -> StatementSummary:
        summary = StatementSummary()
        open_m = re.search(r"Opening\s+Balance:\s*\n?\s*₹?\s*([-\d,]+\.\d{2})", full_text, re.IGNORECASE)
        close_m = re.search(r"Closing\s+Balance:\s*\n?\s*₹?\s*([-\d,]+\.\d{2})", full_text, re.IGNORECASE)
        dr_cnt_m = re.search(r"Count\s+Of\s+Debit:\s*\n?\s*(\d+)", full_text, re.IGNORECASE)
        cr_cnt_m = re.search(r"Count\s+Of\s+Credit:\s*\n?\s*(\d+)", full_text, re.IGNORECASE)

        if open_m:
            summary.opening_balance = parse_amount(open_m.group(1))
        if close_m:
            summary.closing_balance = parse_amount(close_m.group(1))
        if dr_cnt_m:
            summary.debit_count = int(dr_cnt_m.group(1))
        if cr_cnt_m:
            summary.credit_count = int(cr_cnt_m.group(1))
        return summary
