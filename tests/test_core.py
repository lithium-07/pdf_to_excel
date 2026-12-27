"""Unit tests for utils, mathematical reconciliation engine, and Excel exporter.

To also run full reconciliation integration tests on your local bank PDFs
(kept outside git), run:
    BANK_STATEMENT_DIR=/path/to/pdfs pytest
"""

from __future__ import annotations

import os
from datetime import date
from decimal import Decimal
from pathlib import Path

import openpyxl
import pytest

from pdf_to_excel.exporter import export_to_excel
from pdf_to_excel.models import (
    PageTotalCheck,
    ParsedStatement,
    StatementMetadata,
    StatementSummary,
    Transaction,
)
from pdf_to_excel.parsers import parse_statement
from pdf_to_excel.utils import clean_narration, clean_ref, extract_time, parse_amount, parse_date
from pdf_to_excel.verifier import verify_statement


class TestUtils:
    def test_parse_amount_indian_and_negative(self):
        assert parse_amount("43,87,796.32") == Decimal("4387796.32")
        assert parse_amount("-24,99,416.06") == Decimal("-2499416.06")
        assert parse_amount("Rs. 18,66,022.65") == Decimal("1866022.65")
        assert parse_amount("₹ 2,670.94") == Decimal("2670.94")
        assert parse_amount("-") is None
        assert parse_amount("") is None

    def test_parse_date_formats(self):
        assert parse_date("01-08-2026\n16:14:22") == date(2026, 8, 1)
        assert parse_date("01-07-2026 12:34:11") == date(2026, 7, 1)
        assert parse_date("'01-AUG-26 08:27:59") == date(2026, 8, 1)
        assert parse_date("01/06/26") == date(2026, 6, 1)
        assert parse_date("31/10/2026") == date(2026, 10, 31)
        assert parse_date("April 01, 2025") == date(2025, 4, 1)
        assert extract_time("'01-AUG-26 08:27:59") == "08:27:59"

    def test_clean_helpers(self):
        assert clean_narration("NEFT  DR\n  ACME   CORP  ") == "NEFT DR ACME CORP"
        assert clean_ref("'BARBV262133468\n29") == "BARBV26213346829"
        assert clean_ref("-") == ""


class TestVerifier:
    def _sample_statement(self, order: str = "chronological") -> ParsedStatement:
        txns = [
            Transaction(
                txn_date=date(2026, 8, 1),
                narration="Opening Credit",
                credit=Decimal("500.00"),
                balance=Decimal("1500.00"),
                page_number=1,
                row_index=1,
            ),
            Transaction(
                txn_date=date(2026, 8, 2),
                narration="Vendor Payment",
                debit=Decimal("250.50"),
                balance=Decimal("1249.50"),
                page_number=1,
                row_index=2,
            ),
            Transaction(
                txn_date=date(2026, 8, 3),
                narration="Sweep Negative Test",
                debit=Decimal("2000.00"),
                balance=Decimal("-750.50"),
                page_number=2,
                row_index=3,
            ),
        ]
        if order == "reverse":
            txns = list(reversed(txns))
            for i, t in enumerate(txns, start=1):
                t.row_index = i

        return ParsedStatement(
            metadata=StatementMetadata(
                bank_code="test",
                bank_name="Test Bank",
                account_number="1234567890",
                order=order,
                total_pages=2,
            ),
            transactions=txns,
            summary=StatementSummary(
                opening_balance=Decimal("1000.00"),
                closing_balance=Decimal("-750.50"),
                total_debits=Decimal("2250.50"),
                total_credits=Decimal("500.00"),
                debit_count=2,
                credit_count=1,
                total_records=3,
            ),
        )

    def test_chronological_passes(self):
        stmt = self._sample_statement("chronological")
        rep = verify_statement(stmt)
        assert rep.passed is True
        assert rep.row_checks_passed == 3
        assert rep.row_checks_total == 3
        assert rep.error_count == 0

    def test_reverse_chronological_passes(self):
        stmt = self._sample_statement("reverse")
        rep = verify_statement(stmt)
        assert rep.passed is True
        assert rep.row_checks_passed == 3
        assert rep.row_checks_total == 3

    def test_catches_missing_row(self):
        stmt = self._sample_statement("chronological")
        # Drop middle row
        stmt.transactions.pop(1)
        rep = verify_statement(stmt)
        assert rep.passed is False
        codes = {i.code for i in rep.issues}
        assert "BALANCE_CHAIN_BREAK" in codes
        assert "SUMMARY_DEBITS_MISMATCH" in codes

    def test_catches_swapped_debit_credit(self):
        stmt = self._sample_statement("chronological")
        # Swap debit/credit on row 2
        stmt.transactions[1].credit = stmt.transactions[1].debit
        stmt.transactions[1].debit = Decimal("0.00")
        rep = verify_statement(stmt)
        assert rep.passed is False
        assert any(i.code == "BALANCE_CHAIN_BREAK" for i in rep.issues)

    def test_catches_page_total_mismatch(self):
        stmt = self._sample_statement("chronological")
        stmt.page_totals.append(
            PageTotalCheck(
                page_number=1,
                expected_debits=Decimal("999.99"),
                expected_credits=Decimal("500.00"),
            )
        )
        rep = verify_statement(stmt)
        assert rep.passed is False
        assert any(i.code == "PAGE_DEBITS_MISMATCH" for i in rep.issues)


class TestExporter:
    def test_single_and_combined_workbook_export(self, tmp_path: Path):
        stmt = TestVerifier()._sample_statement("reverse")
        stmt.reconciliation = verify_statement(stmt)

        single_xlsx = tmp_path / "single.xlsx"
        export_to_excel(stmt, single_xlsx, chronological=True)
        wb = openpyxl.load_workbook(single_xlsx)
        assert wb.sheetnames == ["Transactions", "Summary & Audit"]
        ws = wb["Transactions"]
        # Header + 3 rows + TOTAL row = 5 rows
        assert ws.max_row == 5
        # Chronological ordering puts 2026-08-01 first
        assert ws["B2"].value.date() == date(2026, 8, 1)
        assert ws["H5"].value == "=SUM(H2:H4)"
        assert ws["I5"].value == "=SUM(I2:I4)"

        combined_xlsx = tmp_path / "combined.xlsx"
        export_to_excel([stmt, stmt], combined_xlsx, chronological=True)
        wb2 = openpyxl.load_workbook(combined_xlsx)
        assert wb2.sheetnames[0] == "Audit Overview"
        assert wb2.sheetnames[1] == "All Transactions"
        assert wb2["All Transactions"].max_row == 7  # header + 6 rows


class TestWebAPI:
    def test_index_and_banks_endpoints(self):
        from fastapi.testclient import TestClient
        from pdf_to_excel.web import app

        client = TestClient(app)
        resp = client.get("/")
        assert resp.status_code == 200
        assert "Statement Ledger" in resp.text

        banks_resp = client.get("/api/banks")
        assert banks_resp.status_code == 200
        codes = {b["code"] for b in banks_resp.json()["banks"]}
        assert codes == {"axis", "canara", "hdfc", "icici", "indusind", "rbl", "ubi"}

    def test_rejects_non_pdf_upload(self):
        from fastapi.testclient import TestClient
        from pdf_to_excel.web import app

        client = TestClient(app)
        resp = client.post(
            "/api/convert",
            files={"files": ("notes.txt", b"hello", "text/plain")},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["statements"] == []
        assert len(body["errors"]) == 1
        assert "Only PDF" in body["errors"][0]["error"]


@pytest.mark.skipif(
    not os.getenv("BANK_STATEMENT_DIR"),
    reason="Set BANK_STATEMENT_DIR to run integration reconciliation tests against local PDFs.",
)
def test_local_bank_pdfs_reconcile_100_percent():
    pdf_dir = Path(os.environ["BANK_STATEMENT_DIR"])
    pdfs = sorted(pdf_dir.glob("*.pdf"))
    assert pdfs, f"No PDFs found in {pdf_dir}"
    for pdf in pdfs:
        stmt = parse_statement(str(pdf))
        assert stmt.reconciliation is not None
        assert stmt.reconciliation.passed, (
            f"{pdf.name} ({stmt.metadata.bank_name}) failed reconciliation: "
            f"{[i.message for i in stmt.reconciliation.issues[:5]]}"
        )
