/**
 * Exact mathematical reconciliation engine (integer paise, zero tolerance).
 * Proves row-by-row balance continuity, aggregate equation, statement summary
 * cross-checks, and per-page totals (e.g., ICICI).
 */

import { paiseToDecimalString } from "./utils.js";

/**
 * Verify a parsed statement object and return its ReconciliationReport.
 * @param {object} statement
 */
export function verifyStatement(statement) {
  const txns = statement.transactions || [];
  const summary = statement.summary || {};
  const isReverse = statement.metadata?.order === "reverse";
  const issues = [];
  const summaryChecks = [];

  if (txns.length === 0) {
    issues.push({
      severity: "ERROR",
      code: "NO_TRANSACTIONS",
      message: "Zero transactions were extracted from the statement.",
      page_number: null,
      row_index: null,
    });
    return {
      passed: false,
      transaction_count: 0,
      debit_count: 0,
      credit_count: 0,
      opening_balance_paise: summary.opening_balance_paise ?? null,
      closing_balance_paise: summary.closing_balance_paise ?? null,
      total_debits_paise: 0,
      total_credits_paise: 0,
      row_checks_passed: 0,
      row_checks_total: 0,
      summary_checks: summaryChecks,
      issues,
    };
  }

  const ordered = isReverse ? [...txns].reverse() : [...txns];

  let totalDebits = 0;
  let totalCredits = 0;
  let debitCount = 0;
  let creditCount = 0;

  for (const t of ordered) {
    totalDebits += t.debit_paise;
    totalCredits += t.credit_paise;
    if (t.debit_paise > 0) debitCount++;
    if (t.credit_paise > 0) creditCount++;

    if (t.debit_paise < 0 || t.credit_paise < 0) {
      issues.push({
        severity: "ERROR",
        code: "NEGATIVE_AMOUNT",
        message: `Row ${t.row_index} (page ${t.page_number}) has negative debit or credit.`,
        page_number: t.page_number,
        row_index: t.row_index,
      });
    }
    if (t.debit_paise > 0 && t.credit_paise > 0) {
      issues.push({
        severity: "ERROR",
        code: "BOTH_DEBIT_AND_CREDIT",
        message: `Row ${t.row_index} (page ${t.page_number}) has both debit and credit populated.`,
        page_number: t.page_number,
        row_index: t.row_index,
      });
    }
    if (t.balance_paise === null || t.balance_paise === undefined) {
      issues.push({
        severity: "ERROR",
        code: "MISSING_BALANCE",
        message: `Row ${t.row_index} (page ${t.page_number}) is missing running balance.`,
        page_number: t.page_number,
        row_index: t.row_index,
      });
    }
  }

  const first = ordered[0];
  const last = ordered[ordered.length - 1];
  const impliedOpening =
    first.balance_paise !== null && first.balance_paise !== undefined
      ? first.balance_paise + first.debit_paise - first.credit_paise
      : null;
  const computedClosing = last.balance_paise ?? null;

  let rowChecksTotal = 0;
  let rowChecksPassed = 0;

  if (
    summary.opening_balance_paise !== null &&
    summary.opening_balance_paise !== undefined &&
    first.balance_paise !== null &&
    first.balance_paise !== undefined
  ) {
    rowChecksTotal++;
    const expectedFirst = summary.opening_balance_paise - first.debit_paise + first.credit_paise;
    if (expectedFirst === first.balance_paise) {
      rowChecksPassed++;
    } else {
      issues.push({
        severity: "ERROR",
        code: "OPENING_ROW_MISMATCH",
        message: `First row ${first.row_index} (page ${first.page_number}): expected ${paiseToDecimalString(expectedFirst)}, got ${paiseToDecimalString(first.balance_paise)}.`,
        page_number: first.page_number,
        row_index: first.row_index,
      });
    }
  }

  for (let i = 1; i < ordered.length; i++) {
    const prev = ordered[i - 1];
    const curr = ordered[i];
    if (prev.balance_paise === null || curr.balance_paise === null) continue;
    rowChecksTotal++;
    const expected = prev.balance_paise - curr.debit_paise + curr.credit_paise;
    if (expected === curr.balance_paise) {
      rowChecksPassed++;
    } else {
      const diff = curr.balance_paise - expected;
      issues.push({
        severity: "ERROR",
        code: "BALANCE_CHAIN_BREAK",
        message: `Row ${curr.row_index} (page ${curr.page_number}, ${curr.txn_date}): expected ${paiseToDecimalString(expected)}, actual ${paiseToDecimalString(curr.balance_paise)} (diff ${diff >= 0 ? "+" : ""}${paiseToDecimalString(diff)}).`,
        page_number: curr.page_number,
        row_index: curr.row_index,
      });
    }
  }

  const openingRef =
    summary.opening_balance_paise !== null && summary.opening_balance_paise !== undefined
      ? summary.opening_balance_paise
      : impliedOpening;

  if (openingRef !== null && computedClosing !== null) {
    const expectedClose = openingRef - totalDebits + totalCredits;
    const ok = expectedClose === computedClosing;
    summaryChecks.push({
      label: "Accounting Equation (Open - Debits + Credits = Close)",
      passed: ok,
      detail: `${paiseToDecimalString(openingRef)} - ${paiseToDecimalString(totalDebits)} + ${paiseToDecimalString(totalCredits)} = ${paiseToDecimalString(expectedClose)}`,
    });
    if (!ok) {
      issues.push({
        severity: "ERROR",
        code: "ACCOUNTING_EQUATION_MISMATCH",
        message: `Aggregate mismatch: expected ${paiseToDecimalString(expectedClose)} != ${paiseToDecimalString(computedClosing)}.`,
        page_number: null,
        row_index: null,
      });
    }
  }

  const checkMoney = (label, expected, actual, code) => {
    if (expected === null || expected === undefined) return;
    const ok = expected === actual;
    summaryChecks.push({
      label,
      passed: ok,
      detail: `statement=${paiseToDecimalString(expected)}, parsed=${paiseToDecimalString(actual)}`,
    });
    if (!ok) {
      issues.push({
        severity: "ERROR",
        code,
        message: `${label} mismatch: statement=${paiseToDecimalString(expected)}, parsed=${paiseToDecimalString(actual)}.`,
        page_number: null,
        row_index: null,
      });
    }
  };

  const checkCount = (label, expected, actual, code) => {
    if (expected === null || expected === undefined) return;
    const ok = expected === actual;
    summaryChecks.push({
      label,
      passed: ok,
      detail: `statement=${expected}, parsed=${actual}`,
    });
    if (!ok) {
      issues.push({
        severity: "ERROR",
        code,
        message: `${label} mismatch: statement=${expected}, parsed=${actual}.`,
        page_number: null,
        row_index: null,
      });
    }
  };

  checkMoney("Opening Balance", summary.opening_balance_paise, impliedOpening, "SUMMARY_OPENING_MISMATCH");
  checkMoney("Closing Balance", summary.closing_balance_paise, computedClosing, "SUMMARY_CLOSING_MISMATCH");
  checkMoney("Total Debits", summary.total_debits_paise, totalDebits, "SUMMARY_DEBITS_MISMATCH");
  checkMoney("Total Credits", summary.total_credits_paise, totalCredits, "SUMMARY_CREDITS_MISMATCH");
  checkCount("Debit Count", summary.debit_count, debitCount, "SUMMARY_DEBIT_COUNT_MISMATCH");
  checkCount("Credit Count", summary.credit_count, creditCount, "SUMMARY_CREDIT_COUNT_MISMATCH");
  checkCount("Total Record Count", summary.total_records, ordered.length, "SUMMARY_RECORD_COUNT_MISMATCH");

  const pageTotals = statement.page_totals || [];
  if (pageTotals.length > 0) {
    const byPage = new Map();
    for (const t of ordered) {
      if (!byPage.has(t.page_number)) byPage.set(t.page_number, []);
      byPage.get(t.page_number).push(t);
    }

    let pagesMatched = 0;
    for (const pt of pageTotals) {
      const pTxns = byPage.get(pt.page_number) || [];
      const pDebits = pTxns.reduce((s, t) => s + t.debit_paise, 0);
      const pCredits = pTxns.reduce((s, t) => s + t.credit_paise, 0);
      const pClose = pTxns.length ? pTxns[pTxns.length - 1].balance_paise : null;
      let ok = true;

      if (pt.expected_debits_paise !== null && pDebits !== pt.expected_debits_paise) {
        ok = false;
        issues.push({
          severity: "ERROR",
          code: "PAGE_DEBITS_MISMATCH",
          message: `Page ${pt.page_number} debits mismatch: statement=${paiseToDecimalString(pt.expected_debits_paise)}, parsed=${paiseToDecimalString(pDebits)}.`,
          page_number: pt.page_number,
          row_index: null,
        });
      }
      if (pt.expected_credits_paise !== null && pCredits !== pt.expected_credits_paise) {
        ok = false;
        issues.push({
          severity: "ERROR",
          code: "PAGE_CREDITS_MISMATCH",
          message: `Page ${pt.page_number} credits mismatch: statement=${paiseToDecimalString(pt.expected_credits_paise)}, parsed=${paiseToDecimalString(pCredits)}.`,
          page_number: pt.page_number,
          row_index: null,
        });
      }
      if (pt.expected_closing_balance_paise !== null && pClose !== null && pClose !== pt.expected_closing_balance_paise) {
        ok = false;
        issues.push({
          severity: "ERROR",
          code: "PAGE_BALANCE_MISMATCH",
          message: `Page ${pt.page_number} closing balance mismatch: statement=${paiseToDecimalString(pt.expected_closing_balance_paise)}, parsed=${paiseToDecimalString(pClose)}.`,
          page_number: pt.page_number,
          row_index: null,
        });
      }
      if (ok) pagesMatched++;
    }

    summaryChecks.push({
      label: "Per-Page Totals",
      passed: pagesMatched === pageTotals.length,
      detail: `${pagesMatched}/${pageTotals.length} pages matched`,
    });
  }

  const passed = !issues.some((i) => i.severity === "ERROR");
  return {
    passed,
    transaction_count: ordered.length,
    debit_count: debitCount,
    credit_count: creditCount,
    opening_balance_paise: impliedOpening,
    closing_balance_paise: computedClosing,
    total_debits_paise: totalDebits,
    total_credits_paise: totalCredits,
    row_checks_passed: rowChecksPassed,
    row_checks_total: rowChecksTotal,
    summary_checks: summaryChecks,
    issues,
  };
}
