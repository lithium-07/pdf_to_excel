"""HDFC Bank statement parser (coordinate-band + multi-line narration + full summary verification)."""

from __future__ import annotations

import os
import re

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
from .base import BaseBankParser, group_words_by_y, words_in_x_range

_DATE_RE = re.compile(r"^\d{2}/\d{2}/\d{2,4}$")


class HDFCBankParser(BaseBankParser):
    """Parser for HDFC Bank statements (PDFium coordinate-table format)."""

    bank_code = "hdfc"
    bank_name = "HDFC Bank"

    # Default X-bands for HDFC (638pt page width), calibrated per page when header is present
    DEFAULT_BANDS = {
        "date": (20.0, 66.0),
        "narration": (66.0, 275.0),
        "ref_no": (275.0, 358.0),
        "value_dt": (358.0, 396.0),
        "withdrawal": (396.0, 476.0),
        "deposit": (476.0, 558.0),
        "balance": (558.0, 640.0),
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
        summary = self._extract_summary(full_texts[-1])
        transactions: list[Transaction] = []
        row_counter = 0

        bands = dict(self.DEFAULT_BANDS)

        for page_idx, words in enumerate(page_words, start=1):
            visual_lines = group_words_by_y(words, y_tolerance=2.5)

            # Locate table header (Page 1) or Statement From anchor (Page 2+) and table bottom
            start_y = None
            bottom_y = None
            stmt_from_y = None

            for y, line_words in visual_lines:
                line_text = " ".join(w[4] for w in line_words)
                if (
                    "Date" in line_text
                    and "Narration" in line_text
                    and "Closing" in line_text
                    and "Balance" in line_text
                ):
                    start_y = y + 4.0
                    calibrated = self._calibrate_bands(line_words)
                    if calibrated:
                        bands = calibrated
                elif line_text.startswith("Statement From"):
                    stmt_from_y = y
                elif (
                    line_text.startswith("STATEMENT SUMMARY")
                    or line_text.startswith("Generated On:")
                    or line_text.startswith("*Closing balance")
                    or line_text.startswith("HDFC BANK LIMITED")
                ):
                    if y > 200.0 and (bottom_y is None or y < bottom_y):
                        bottom_y = y

            if start_y is None and stmt_from_y is not None:
                start_y = stmt_from_y + 6.0

            if start_y is None:
                continue

            # Parse visual lines strictly between table top and table bottom
            for y, line_words in visual_lines:
                if y <= start_y:
                    continue
                if bottom_y is not None and y >= bottom_y - 2.0:
                    break

                date_str = words_in_x_range(line_words, *bands["date"])
                narr_part = words_in_x_range(line_words, *bands["narration"])

                if _DATE_RE.match(date_str):
                    txn_dt = parse_date(date_str)
                    if txn_dt is None:
                        continue
                    ref_no = clean_ref(words_in_x_range(line_words, *bands["ref_no"]))
                    val_dt = parse_date(words_in_x_range(line_words, *bands["value_dt"]))
                    withdrawal_str = words_in_x_range(line_words, *bands["withdrawal"])
                    deposit_str = words_in_x_range(line_words, *bands["deposit"])
                    balance_str = words_in_x_range(line_words, *bands["balance"])

                    row_counter += 1
                    transactions.append(
                        Transaction(
                            txn_date=txn_dt,
                            value_date=val_dt,
                            narration=narr_part,
                            ref_no=ref_no,
                            debit=parse_amount_or_zero(withdrawal_str),
                            credit=parse_amount_or_zero(deposit_str),
                            balance=parse_amount(balance_str),
                            page_number=page_idx,
                            row_index=row_counter,
                        )
                    )
                else:
                    # Continuation line of previous transaction's narration (including across page breaks)
                    if narr_part and transactions:
                        prev = transactions[-1]
                        prev.narration = clean_narration(f"{prev.narration} {narr_part}")

        # Final cleanup of all narrations
        for t in transactions:
            t.narration = clean_narration(t.narration)

        return ParsedStatement(
            metadata=metadata,
            transactions=transactions,
            summary=summary,
        )

    @staticmethod
    def _calibrate_bands(header_words: list[tuple]) -> dict[str, tuple[float, float]] | None:
        x_date = next((w[0] for w in header_words if w[4] == "Date"), None)
        x_ref = next((w[0] for w in header_words if "Ref" in w[4] or "Chq" in w[4]), None)
        x_val = next((w[0] for w in header_words if w[4] == "Value"), None)
        x_wd = next((w[0] for w in header_words if w[4] == "Withdrawal"), None)
        x_dep = next((w[0] for w in header_words if w[4] == "Deposit"), None)
        x_bal = next((w[0] for w in header_words if w[4] == "Closing"), None)

        if not all([x_date, x_ref, x_val, x_wd, x_dep, x_bal]):
            return None

        return {
            "date": (x_date - 20.0, x_date + 26.0),
            "narration": (x_date + 26.0, x_ref - 8.0),
            "ref_no": (x_ref - 8.0, x_val - 4.0),
            "value_dt": (x_val - 4.0, x_wd - 8.0),
            "withdrawal": (x_wd - 8.0, x_dep - 12.0),
            "deposit": (x_dep - 12.0, x_bal - 8.0),
            "balance": (x_bal - 8.0, 660.0),
        }

    def _extract_metadata(self, text: str, pdf_path: str, total_pages: int) -> StatementMetadata:
        acc_m = re.search(r"Account\s+No\s*\n?\s*:\s*(\d+)", text, re.IGNORECASE)
        ifsc_m = re.search(r"IFSC\s*:\s*([A-Z0-9]+)", text, re.IGNORECASE)
        period_m = re.search(
            r"Statement\s+From\s*:\s*([\d/]+)\s*\n?\s*To\s*:\s*([\d/]+)",
            text,
            re.IGNORECASE,
        )
        holder = ""
        holder_m = re.search(
            r"Statement\s+of\s+account\s*\n\s*(?:M/S\.\s*\n\s*)?([^\n]+)",
            text,
            re.IGNORECASE,
        )
        if holder_m:
            holder = holder_m.group(1).strip()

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

    @staticmethod
    def _extract_summary(last_page_text: str) -> StatementSummary:
        summary = StatementSummary()
        m = re.search(
            r"STATEMENT\s+SUMMARY\s*:-\s*\n"
            r".*?Closing\s+Bal\s*\n"
            r"\s*([-\d,]+\.\d{2})\s*\n"
            r"\s*(\d+)\s*\n"
            r"\s*(\d+)\s*\n"
            r"\s*([-\d,]+\.\d{2})\s*\n"
            r"\s*([-\d,]+\.\d{2})\s*\n"
            r"\s*([-\d,]+\.\d{2})",
            last_page_text,
            re.IGNORECASE | re.DOTALL,
        )
        if m:
            summary.opening_balance = parse_amount(m.group(1))
            summary.debit_count = int(m.group(2))
            summary.credit_count = int(m.group(3))
            summary.total_debits = parse_amount(m.group(4))
            summary.total_credits = parse_amount(m.group(5))
            summary.closing_balance = parse_amount(m.group(6))
        return summary
