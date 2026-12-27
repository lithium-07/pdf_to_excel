"""Mathematical balance-chain and summary reconciliation engine.

Provides exact (Decimal, zero-tolerance) verification that no rows were
dropped, duplicated, split, merged, or had debit/credit columns swapped.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Optional

from .models import (
    ParsedStatement,
    ReconciliationIssue,
    ReconciliationReport,
)
from .utils import ZERO


def verify_statement(statement: ParsedStatement) -> ReconciliationReport:
    """Run full mathematical reconciliation on a ParsedStatement.

    Checks performed:
    1. Every transaction has valid non-negative debit/credit and doesn't have both > 0.
    2. Row-by-row running balance continuity (chronological or reverse-chronological).
    3. Aggregate equation: opening_balance - total_debits + total_credits == closing_balance.
    4. Cross-checks against statement-printed summary fields (opening/closing balance,
       total debits/credits, debit/credit counts, total record count).
    5. Per-page total checks (when printed on the statement, e.g. ICICI Bank).
    """
    txns = statement.transactions
    summary = statement.summary
    is_reverse = statement.metadata.order == "reverse"
    issues: list[ReconciliationIssue] = []
    summary_checks: list[tuple[str, bool, str]] = []

    if not txns:
        issues.append(
            ReconciliationIssue(
                severity="ERROR",
                code="NO_TRANSACTIONS",
                message="Zero transactions were extracted from the statement.",
            )
        )
        return ReconciliationReport(
            passed=False,
            transaction_count=0,
            computed_opening_balance=summary.opening_balance,
            computed_closing_balance=summary.closing_balance,
            computed_total_debits=ZERO,
            computed_total_credits=ZERO,
            computed_debit_count=0,
            computed_credit_count=0,
            row_checks_passed=0,
            row_checks_total=0,
            summary_checks=summary_checks,
            issues=issues,
        )

    # Order transactions chronologically for mathematical balance-chain verification
    ordered = list(reversed(txns)) if is_reverse else list(txns)

    total_debits = sum((t.debit for t in ordered), ZERO)
    total_credits = sum((t.credit for t in ordered), ZERO)
    debit_count = sum(1 for t in ordered if t.debit > ZERO)
    credit_count = sum(1 for t in ordered if t.credit > ZERO)

    # Validate each row's debit/credit sanity
    for t in ordered:
        if t.debit < ZERO or t.credit < ZERO:
            issues.append(
                ReconciliationIssue(
                    severity="ERROR",
                    code="NEGATIVE_AMOUNT",
                    message=f"Row {t.row_index} (page {t.page_number}) has negative debit ({t.debit}) or credit ({t.credit}).",
                    page_number=t.page_number,
                    row_index=t.row_index,
                )
            )
        if t.debit > ZERO and t.credit > ZERO:
            issues.append(
                ReconciliationIssue(
                    severity="ERROR",
                    code="BOTH_DEBIT_AND_CREDIT",
                    message=f"Row {t.row_index} (page {t.page_number}) has both debit ({t.debit}) and credit ({t.credit}) populated.",
                    page_number=t.page_number,
                    row_index=t.row_index,
                )
            )
        if t.balance is None:
            issues.append(
                ReconciliationIssue(
                    severity="ERROR",
                    code="MISSING_BALANCE",
                    message=f"Row {t.row_index} (page {t.page_number}) is missing running balance.",
                    page_number=t.page_number,
                    row_index=t.row_index,
                )
            )

    # Compute implied opening balance from first chronological transaction
    first = ordered[0]
    last = ordered[-1]
    implied_opening: Optional[Decimal] = None
    if first.balance is not None:
        implied_opening = first.balance + first.debit - first.credit
    computed_closing: Optional[Decimal] = last.balance

    # Row-by-row balance chain check
    row_checks_total = 0
    row_checks_passed = 0

    # If statement printed opening balance, verify first chronological row against it
    if summary.opening_balance is not None and first.balance is not None:
        row_checks_total += 1
        expected_first = summary.opening_balance - first.debit + first.credit
        if expected_first == first.balance:
            row_checks_passed += 1
        else:
            issues.append(
                ReconciliationIssue(
                    severity="ERROR",
                    code="OPENING_ROW_MISMATCH",
                    message=(
                        f"First chronological row {first.row_index} (page {first.page_number}): "
                        f"opening {summary.opening_balance} - debit {first.debit} + credit {first.credit} "
                        f"= {expected_first}, but statement shows {first.balance}."
                    ),
                    page_number=first.page_number,
                    row_index=first.row_index,
                )
            )

    for idx in range(1, len(ordered)):
        prev_t = ordered[idx - 1]
        curr_t = ordered[idx]
        if prev_t.balance is None or curr_t.balance is None:
            continue
        row_checks_total += 1
        expected = prev_t.balance - curr_t.debit + curr_t.credit
        if expected == curr_t.balance:
            row_checks_passed += 1
        else:
            diff = curr_t.balance - expected
            issues.append(
                ReconciliationIssue(
                    severity="ERROR",
                    code="BALANCE_CHAIN_BREAK",
                    message=(
                        f"Row {curr_t.row_index} (page {curr_t.page_number}, {curr_t.txn_date}): "
                        f"prev_bal {prev_t.balance} - debit {curr_t.debit} + credit {curr_t.credit} "
                        f"= {expected}, actual {curr_t.balance} (diff {diff:+})."
                    ),
                    page_number=curr_t.page_number,
                    row_index=curr_t.row_index,
                )
            )

    # Aggregate accounting equation check
    opening_ref = summary.opening_balance if summary.opening_balance is not None else implied_opening
    if opening_ref is not None and computed_closing is not None:
        expected_close = opening_ref - total_debits + total_credits
        ok = expected_close == computed_closing
        summary_checks.append(
            (
                "Accounting Equation (Open - Debits + Credits = Close)",
                ok,
                f"{opening_ref} - {total_debits} + {total_credits} = {expected_close} (actual {computed_closing})",
            )
        )
        if not ok:
            issues.append(
                ReconciliationIssue(
                    severity="ERROR",
                    code="ACCOUNTING_EQUATION_MISMATCH",
                    message=f"Aggregate mismatch: {opening_ref} - {total_debits} + {total_credits} = {expected_close} != {computed_closing}",
                )
            )

    # Cross-check against statement-printed summary values
    def _check_summary(label: str, expected, actual, code: str) -> None:
        if expected is None:
            return
        ok = expected == actual
        summary_checks.append((label, ok, f"statement={expected}, parsed={actual}"))
        if not ok:
            issues.append(
                ReconciliationIssue(
                    severity="ERROR",
                    code=code,
                    message=f"{label} mismatch: statement says {expected}, parsed {actual}.",
                )
            )

    _check_summary("Opening Balance", summary.opening_balance, implied_opening, "SUMMARY_OPENING_MISMATCH")
    _check_summary("Closing Balance", summary.closing_balance, computed_closing, "SUMMARY_CLOSING_MISMATCH")
    _check_summary("Total Debits", summary.total_debits, total_debits, "SUMMARY_DEBITS_MISMATCH")
    _check_summary("Total Credits", summary.total_credits, total_credits, "SUMMARY_CREDITS_MISMATCH")
    _check_summary("Debit Count", summary.debit_count, debit_count, "SUMMARY_DEBIT_COUNT_MISMATCH")
    _check_summary("Credit Count", summary.credit_count, credit_count, "SUMMARY_CREDIT_COUNT_MISMATCH")
    _check_summary("Total Record Count", summary.total_records, len(ordered), "SUMMARY_RECORD_COUNT_MISMATCH")

    # Per-page total checks (e.g., ICICI prints page totals on every transaction page)
    if statement.page_totals:
        by_page: dict[int, list] = {}
        for t in ordered:
            by_page.setdefault(t.page_number, []).append(t)

        page_checks_ok = 0
        for pt in statement.page_totals:
            p_txns = by_page.get(pt.page_number, [])
            p_debits = sum((t.debit for t in p_txns), ZERO)
            p_credits = sum((t.credit for t in p_txns), ZERO)
            p_close = p_txns[-1].balance if p_txns else None
            page_ok = True
            if pt.expected_debits is not None and p_debits != pt.expected_debits:
                page_ok = False
                issues.append(
                    ReconciliationIssue(
                        severity="ERROR",
                        code="PAGE_DEBITS_MISMATCH",
                        message=f"Page {pt.page_number} debits mismatch: statement={pt.expected_debits}, parsed={p_debits}.",
                        page_number=pt.page_number,
                    )
                )
            if pt.expected_credits is not None and p_credits != pt.expected_credits:
                page_ok = False
                issues.append(
                    ReconciliationIssue(
                        severity="ERROR",
                        code="PAGE_CREDITS_MISMATCH",
                        message=f"Page {pt.page_number} credits mismatch: statement={pt.expected_credits}, parsed={p_credits}.",
                        page_number=pt.page_number,
                    )
                )
            if pt.expected_closing_balance is not None and p_close is not None and p_close != pt.expected_closing_balance:
                page_ok = False
                issues.append(
                    ReconciliationIssue(
                        severity="ERROR",
                        code="PAGE_BALANCE_MISMATCH",
                        message=f"Page {pt.page_number} closing balance mismatch: statement={pt.expected_closing_balance}, parsed={p_close}.",
                        page_number=pt.page_number,
                    )
                )
            if page_ok:
                page_checks_ok += 1

        summary_checks.append(
            (
                "Per-Page Totals",
                page_checks_ok == len(statement.page_totals),
                f"{page_checks_ok}/{len(statement.page_totals)} pages matched",
            )
        )

    passed = not any(i.severity == "ERROR" for i in issues)
    return ReconciliationReport(
        passed=passed,
        transaction_count=len(ordered),
        computed_opening_balance=implied_opening,
        computed_closing_balance=computed_closing,
        computed_total_debits=total_debits,
        computed_total_credits=total_credits,
        computed_debit_count=debit_count,
        computed_credit_count=credit_count,
        row_checks_passed=row_checks_passed,
        row_checks_total=row_checks_total,
        summary_checks=summary_checks,
        issues=issues,
    )
