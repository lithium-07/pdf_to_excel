"""ICICI Bank statement parser (PDF content-stream ordered row parser + per-page total verification).

ICICI Bank statements vertically center DATE, DEPOSITS, WITHDRAWALS, and BALANCE
against multi-line PARTICULARS, which breaks naive Y-line extraction. However, the
PDF content stream emits every transaction strictly in sequence:
  DATE -> [MODE] -> PARTICULARS lines -> DEPOSITS/WITHDRAWALS -> BALANCE
Parsing in PDF content-stream order with X-band column classification guarantees
exact row boundaries even for multi-line narrations across 100+ pages, and every
page's printed `Total:` footer is captured for per-page mathematical cross-checks.
"""

from __future__ import annotations

import os
import re

import pymupdf

from ..models import (
    PageTotalCheck,
    ParsedStatement,
    StatementMetadata,
    StatementSummary,
    Transaction,
)
from ..utils import (
    ZERO,
    clean_narration,
    parse_amount,
    parse_date,
)
from .base import BaseBankParser

_DATE_LINE_RE = re.compile(r"^(\d{2}-\d{2}-\d{4})(?:\s+(.+))?$")


class ICICIBankParser(BaseBankParser):
    """Parser for ICICI Bank email/PDF statements (multi-page stream-ordered format)."""

    bank_code = "icici"
    bank_name = "ICICI Bank"

    # Column X-bands on standard A4 portrait (595pt width)
    DEFAULT_BANDS = {
        "date": (20.0, 72.0),
        "mode": (72.0, 136.0),
        "particulars": (136.0, 355.0),
        "deposits": (355.0, 422.0),
        "withdrawals": (422.0, 502.0),
        "balance": (502.0, 585.0),
    }

    def parse(self, pdf_path: str) -> ParsedStatement:
        doc = pymupdf.open(pdf_path)
        try:
            total_pages = len(doc)
            metadata = self._extract_metadata(doc, pdf_path, total_pages)
            summary = StatementSummary()
            page_totals: list[PageTotalCheck] = []
            transactions: list[Transaction] = []
            row_counter = 0

            # Also check summary closing balance from page 1 if present
            p0_text = doc[0].get_text("text")
            sum_bal_m = re.search(
                r"Current\s+Account\s+Balance\s*\n\s*([-\d,]+\.\d{2})",
                p0_text,
                re.IGNORECASE,
            )
            if sum_bal_m:
                summary.closing_balance = parse_amount(sum_bal_m.group(1))

            for page_idx in range(total_pages):
                page = doc[page_idx]
                page_num = page_idx + 1
                page_dict = page.get_text("dict", sort=False)

                # Extract stream-ordered line primitives: (x0, y0, x1, y1, text)
                stream_lines: list[tuple[float, float, float, float, str]] = []
                for blk in page_dict.get("blocks", []):
                    if blk.get("type") != 0:
                        continue
                    for ln in blk.get("lines", []):
                        txt = "".join(sp.get("text", "") for sp in ln.get("spans", [])).strip()
                        if not txt:
                            continue
                        x0, y0, x1, y1 = ln["bbox"]
                        stream_lines.append((x0, y0, x1, y1, txt))

                # Find transaction table header ("DATE", "MODE", "PARTICULARS", "DEPOSITS", "WITHDRAWALS", "BALANCE")
                header_idx = self._find_header_end_index(stream_lines)
                if header_idx is None:
                    continue

                bands = self._calibrate_bands(stream_lines, header_idx) or self.DEFAULT_BANDS

                current: dict | None = None
                in_total = False
                total_dep = None
                total_wd = None
                total_bal = None

                def flush_current() -> None:
                    nonlocal row_counter, current
                    if current is None:
                        return
                    narr = clean_narration(" ".join(current["particulars"]))
                    if narr.upper() == "B/F":
                        # Brought-forward opening balance row
                        if summary.opening_balance is None and current["balance"] is not None:
                            summary.opening_balance = current["balance"]
                        current = None
                        return

                    row_counter += 1
                    transactions.append(
                        Transaction(
                            txn_date=current["date"],
                            narration=narr,
                            mode_or_branch=clean_narration(" ".join(current["mode"])),
                            debit=current["withdrawal"] or ZERO,
                            credit=current["deposit"] or ZERO,
                            balance=current["balance"],
                            page_number=page_num,
                            row_index=row_counter,
                        )
                    )
                    current = None

                for x0, y0, x1, y1, txt in stream_lines[header_idx:]:
                    # Stop at page footer or post-table sections
                    if txt.startswith("Page ") and " of " in txt:
                        break
                    if txt.startswith("Account Related Other Information"):
                        break

                    if txt.startswith("Total:"):
                        flush_current()
                        in_total = True
                        continue

                    if in_total:
                        col = self._classify_x(x0, x1, bands)
                        amt = parse_amount(txt)
                        if amt is not None:
                            if col == "deposits":
                                total_dep = amt
                            elif col == "withdrawals":
                                total_wd = amt
                            elif col == "balance":
                                total_bal = amt
                        continue

                    col = self._classify_x(x0, x1, bands)

                    if col == "date":
                        dm = _DATE_LINE_RE.match(txt)
                        if dm:
                            flush_current()
                            txn_dt = parse_date(dm.group(1))
                            if txn_dt is not None:
                                inline_mode = dm.group(2).strip() if dm.group(2) else ""
                                current = {
                                    "date": txn_dt,
                                    "mode": [inline_mode] if inline_mode else [],
                                    "particulars": [],
                                    "deposit": None,
                                    "withdrawal": None,
                                    "balance": None,
                                }
                            continue

                    if current is None:
                        continue

                    if col == "mode":
                        current["mode"].append(txt)
                    elif col == "particulars":
                        current["particulars"].append(txt)
                    elif col == "deposits":
                        amt = parse_amount(txt)
                        if amt is not None:
                            current["deposit"] = amt
                    elif col == "withdrawals":
                        amt = parse_amount(txt)
                        if amt is not None:
                            current["withdrawal"] = amt
                    elif col == "balance":
                        amt = parse_amount(txt)
                        if amt is not None:
                            current["balance"] = amt

                flush_current()

                if in_total and (total_dep is not None or total_wd is not None):
                    page_totals.append(
                        PageTotalCheck(
                            page_number=page_num,
                            expected_credits=total_dep or ZERO,
                            expected_debits=total_wd or ZERO,
                            expected_closing_balance=total_bal,
                        )
                    )
        finally:
            doc.close()

        return ParsedStatement(
            metadata=metadata,
            transactions=transactions,
            summary=summary,
            page_totals=page_totals,
        )

    @staticmethod
    def _find_header_end_index(lines: list[tuple[float, float, float, float, str]]) -> int | None:
        """Return index right after the DATE..BALANCE header tokens, or None if not a txn page."""
        for i, (_, y0, _, _, txt) in enumerate(lines):
            if txt == "DATE":
                # Verify BALANCE appears within next 8 lines on roughly the same Y
                for j in range(i + 1, min(i + 10, len(lines))):
                    if lines[j][4] == "BALANCE" and abs(lines[j][1] - y0) <= 5.0:
                        return j + 1
        return None

    @staticmethod
    def _calibrate_bands(
        lines: list[tuple[float, float, float, float, str]],
        header_end_idx: int,
    ) -> dict[str, tuple[float, float]] | None:
        hdr = lines[max(0, header_end_idx - 8) : header_end_idx]
        pos = {txt: (x0, x1) for x0, _, x1, _, txt in hdr}
        if not {"DATE", "MODE", "PARTICULARS", "DEPOSITS", "WITHDRAWALS", "BALANCE"}.issubset(pos):
            return None

        return {
            "date": (0.0, pos["MODE"][0] - 4.0),
            "mode": (pos["MODE"][0] - 4.0, pos["PARTICULARS"][0] - 4.0),
            "particulars": (pos["PARTICULARS"][0] - 4.0, pos["DEPOSITS"][0] - 18.0),
            "deposits": (pos["DEPOSITS"][0] - 18.0, pos["WITHDRAWALS"][0] - 10.0),
            "withdrawals": (pos["WITHDRAWALS"][0] - 10.0, pos["BALANCE"][0] - 26.0),
            "balance": (pos["BALANCE"][0] - 26.0, 620.0),
        }

    @staticmethod
    def _classify_x(x0: float, x1: float, bands: dict[str, tuple[float, float]]) -> str:
        # Right-aligned numeric columns (deposits, withdrawals, balance) are best classified by x1
        # Left-aligned text columns (date, mode, particulars) are best classified by x0
        if x0 < bands["date"][1]:
            return "date"
        if x0 < bands["mode"][1]:
            return "mode"
        if x0 < bands["particulars"][1]:
            return "particulars"
        if x1 <= bands["deposits"][1]:
            return "deposits"
        if x1 <= bands["withdrawals"][1]:
            return "withdrawals"
        return "balance"

    def _extract_metadata(
        self, doc: pymupdf.Document, pdf_path: str, total_pages: int
    ) -> StatementMetadata:
        sample_text = "\n".join(doc[i].get_text("text") for i in range(min(4, total_pages)))

        holder_m = re.search(r"ACCOUNT\s+HOLDERS\s*:\s*([^\n]+)", sample_text, re.IGNORECASE)
        acc_m = re.search(
            r"Current\s+Account\s+([X\d]+)|Current\s+A/c\s+([X\d]+)",
            sample_text,
            re.IGNORECASE,
        )
        period_m = re.search(
            r"for\s+the\s+period\s+([A-Za-z]+\s+\d{1,2},\s+\d{4})\s*-\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})",
            sample_text,
            re.IGNORECASE,
        )

        # Also check last 2 pages for IFS CODE
        ifsc = ""
        for idx in range(max(0, total_pages - 2), total_pages):
            m = re.search(r"\b(ICIC0[A-Z0-9]{6})\b", doc[idx].get_text("text"))
            if m:
                ifsc = m.group(1)
                break

        acc_num = ""
        if acc_m:
            acc_num = acc_m.group(1) or acc_m.group(2) or ""

        return StatementMetadata(
            bank_code=self.bank_code,
            bank_name=self.bank_name,
            source_file=os.path.basename(pdf_path),
            account_number=acc_num,
            account_holder=holder_m.group(1).strip() if holder_m else "",
            ifsc=ifsc,
            period_from=parse_date(period_m.group(1)) if period_m else None,
            period_to=parse_date(period_m.group(2)) if period_m else None,
            order="chronological",
            total_pages=total_pages,
        )
