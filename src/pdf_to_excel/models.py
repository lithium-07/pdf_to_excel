"""Strict data models for parsed bank statements and reconciliation reports."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal, Optional


@dataclass
class Transaction:
    """A single normalized bank transaction row."""

    txn_date: date
    narration: str
    debit: Decimal = Decimal("0.00")
    credit: Decimal = Decimal("0.00")
    balance: Optional[Decimal] = None
    value_date: Optional[date] = None
    ref_no: str = ""
    mode_or_branch: str = ""
    txn_time: str = ""
    page_number: int = 0
    row_index: int = 0  # 1-based index in native statement order

    @property
    def is_debit(self) -> bool:
        return self.debit > 0

    @property
    def is_credit(self) -> bool:
        return self.credit > 0


@dataclass
class StatementMetadata:
    """Metadata extracted from the statement header."""

    bank_code: str  # axis, canara, hdfc, icici, indusind, rbl, ubi
    bank_name: str
    source_file: str = ""
    account_number: str = ""
    account_holder: str = ""
    ifsc: str = ""
    currency: str = "INR"
    period_from: Optional[date] = None
    period_to: Optional[date] = None
    order: Literal["chronological", "reverse"] = "chronological"
    total_pages: int = 0


@dataclass
class StatementSummary:
    """Summary values printed directly on the bank statement (used for cross-checks)."""

    opening_balance: Optional[Decimal] = None
    closing_balance: Optional[Decimal] = None
    total_debits: Optional[Decimal] = None
    total_credits: Optional[Decimal] = None
    debit_count: Optional[int] = None
    credit_count: Optional[int] = None
    total_records: Optional[int] = None


@dataclass
class PageTotalCheck:
    """Optional per-page totals printed on statements (e.g., ICICI Bank)."""

    page_number: int
    expected_debits: Optional[Decimal] = None
    expected_credits: Optional[Decimal] = None
    expected_closing_balance: Optional[Decimal] = None


@dataclass
class ReconciliationIssue:
    """A single detected discrepancy during balance-chain or summary verification."""

    severity: Literal["ERROR", "WARNING"]
    code: str
    message: str
    page_number: Optional[int] = None
    row_index: Optional[int] = None


@dataclass
class ReconciliationReport:
    """Mathematical audit result proving whether every parsed row reconciles."""

    passed: bool
    transaction_count: int
    computed_opening_balance: Optional[Decimal]
    computed_closing_balance: Optional[Decimal]
    computed_total_debits: Decimal
    computed_total_credits: Decimal
    computed_debit_count: int
    computed_credit_count: int
    row_checks_passed: int
    row_checks_total: int
    summary_checks: list[tuple[str, bool, str]] = field(default_factory=list)
    issues: list[ReconciliationIssue] = field(default_factory=list)

    @property
    def error_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "ERROR")

    @property
    def warning_count(self) -> int:
        return sum(1 for i in self.issues if i.severity == "WARNING")


@dataclass
class ParsedStatement:
    """Complete parsed bank statement with metadata, transactions, summary, and audit report."""

    metadata: StatementMetadata
    transactions: list[Transaction]
    summary: StatementSummary = field(default_factory=StatementSummary)
    page_totals: list[PageTotalCheck] = field(default_factory=list)
    reconciliation: Optional[ReconciliationReport] = None
    parser_used: str = "deterministic"
