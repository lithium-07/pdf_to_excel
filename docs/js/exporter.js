/**
 * Pure client-side Excel (.xlsx) workbook generator powered by ExcelJS.
 * Produces accounting-ready formatted workbooks with live Excel SUM formulas,
 * real Date and currency Number cells, and an Audit & Reconciliation sheet.
 */

import { paiseToDecimalString } from "./utils.js";

const HEADER_FILL = { type: "pattern", pattern: "solid", fgColor: { argb: "FF1F4E78" } };
const HEADER_FONT = { name: "Calibri", size: 11, bold: true, color: { argb: "FFFFFFFF" } };
const TOTAL_FILL = { type: "pattern", pattern: "solid", fgColor: { argb: "FFD9E1F2" } };
const TOTAL_FONT = { name: "Calibri", size: 11, bold: true, color: { argb: "FF000000" } };
const ZEBRA_FILL = { type: "pattern", pattern: "solid", fgColor: { argb: "FFF7F9FC" } };
const PASS_FILL = { type: "pattern", pattern: "solid", fgColor: { argb: "FFE2EFDA" } };
const PASS_FONT = { name: "Calibri", size: 11, bold: true, color: { argb: "FF375623" } };
const FAIL_FILL = { type: "pattern", pattern: "solid", fgColor: { argb: "FFFCE4D6" } };
const FAIL_FONT = { name: "Calibri", size: 11, bold: true, color: { argb: "FFC00000" } };
const SECTION_FONT = { name: "Calibri", size: 12, bold: true, color: { argb: "FF1F4E78" } };
const BOLD_FONT = { name: "Calibri", size: 11, bold: true };
const REGULAR_FONT = { name: "Calibri", size: 10 };

const THIN_BORDER = {
  top: { style: "thin", color: { argb: "FFD9D9D9" } },
  left: { style: "thin", color: { argb: "FFD9D9D9" } },
  bottom: { style: "thin", color: { argb: "FFD9D9D9" } },
  right: { style: "thin", color: { argb: "FFD9D9D9" } },
};

const CURRENCY_FMT = "#,##0.00";
const DATE_FMT = "DD-MMM-YYYY";

function isoToExcelDate(iso) {
  if (!iso) return null;
  const parts = iso.split("-").map(Number);
  if (parts.length !== 3 || parts.some(Number.isNaN)) return null;
  return new Date(Date.UTC(parts[0], parts[1] - 1, parts[2]));
}

function paiseToNum(paise) {
  if (paise === null || paise === undefined) return null;
  return paise / 100;
}

function orderedTransactions(stmt, chronological) {
  if (chronological && stmt.metadata.order === "reverse") {
    return [...stmt.transactions].reverse();
  }
  return [...stmt.transactions];
}

function safeSheetName(name) {
  return (name || "Sheet").replace(/[[\]:*?/\\]/g, "_").slice(0, 31) || "Sheet";
}

function styleHeaderRow(row) {
  row.height = 24;
  row.eachCell((cell) => {
    cell.fill = HEADER_FILL;
    cell.font = HEADER_FONT;
    cell.alignment = { horizontal: "center", vertical: "middle", wrapText: true };
    cell.border = THIN_BORDER;
  });
}

function styleDataRow(row, { dateCols, currencyCols, wrapCols, zebra }) {
  row.eachCell({ includeEmpty: true }, (cell, colNumber) => {
    cell.font = REGULAR_FONT;
    cell.border = THIN_BORDER;
    if (zebra) cell.fill = ZEBRA_FILL;
    if (dateCols.includes(colNumber) && cell.value instanceof Date) {
      cell.numFmt = DATE_FMT;
      cell.alignment = { horizontal: "center", vertical: "top" };
    } else if (currencyCols.includes(colNumber)) {
      cell.numFmt = CURRENCY_FMT;
      cell.alignment = { horizontal: "right", vertical: "top" };
    } else if (wrapCols.includes(colNumber)) {
      cell.alignment = { horizontal: "left", vertical: "top", wrapText: true };
    } else {
      cell.alignment = { horizontal: "left", vertical: "top" };
    }
  });
}

function writeTransactionsSheet(wb, title, stmt, chronological) {
  const ws = wb.addWorksheet(title, { views: [{ state: "frozen", ySplit: 1 }] });
  const headers = [
    "S.No",
    "Txn Date",
    "Value Date",
    "Time",
    "Narration / Particulars",
    "Ref / Cheque No",
    "Mode / Branch",
    "Debit",
    "Credit",
    "Balance",
    "PDF Page",
  ];
  const widths = [7, 13, 13, 10, 58, 24, 20, 15, 15, 17, 10];
  ws.columns = headers.map((h, i) => ({ header: h, width: widths[i] }));
  styleHeaderRow(ws.getRow(1));

  const txns = orderedTransactions(stmt, chronological);
  txns.forEach((t, i) => {
    const row = ws.addRow([
      i + 1,
      isoToExcelDate(t.txn_date),
      isoToExcelDate(t.value_date),
      t.txn_time || "",
      t.narration,
      t.ref_no || "",
      t.mode_or_branch || "",
      t.debit_paise > 0 ? paiseToNum(t.debit_paise) : null,
      t.credit_paise > 0 ? paiseToNum(t.credit_paise) : null,
      t.balance_paise !== null ? paiseToNum(t.balance_paise) : null,
      t.page_number,
    ]);
    styleDataRow(row, {
      dateCols: [2, 3],
      currencyCols: [8, 9, 10],
      wrapCols: [5],
      zebra: (i + 1) % 2 === 0,
    });
  });

  if (txns.length > 0) {
    const lastDataRow = txns.length + 1;
    const totalRow = ws.addRow([
      null,
      null,
      null,
      null,
      "TOTAL",
      null,
      null,
      { formula: `SUM(H2:H${lastDataRow})` },
      { formula: `SUM(I2:I${lastDataRow})` },
      { formula: `J${lastDataRow}` },
      null,
    ]);
    totalRow.eachCell({ includeEmpty: true }, (cell, colNumber) => {
      cell.fill = TOTAL_FILL;
      cell.font = TOTAL_FONT;
      cell.border = THIN_BORDER;
      if ([8, 9, 10].includes(colNumber)) {
        cell.numFmt = CURRENCY_FMT;
        cell.alignment = { horizontal: "right" };
      }
    });
  }

  ws.autoFilter = {
    from: { row: 1, column: 1 },
    to: { row: Math.max(2, txns.length + 1), column: headers.length },
  };
}

function writeSummarySheet(wb, title, stmt) {
  const ws = wb.addWorksheet(title);
  const meta = stmt.metadata;
  const rec = stmt.reconciliation;

  const titleRow = ws.addRow(["Bank Statement Reconciliation & Audit Report"]);
  titleRow.getCell(1).font = { name: "Calibri", size: 14, bold: true, color: { argb: "FF1F4E78" } };
  ws.addRow([]);

  const passed = Boolean(rec && rec.passed);
  const statusRow = ws.addRow([
    "Reconciliation Status",
    passed ? "PASS — 100% MATHEMATICALLY RECONCILED" : "FAIL — DISCREPANCIES DETECTED",
  ]);
  statusRow.getCell(1).font = BOLD_FONT;
  statusRow.getCell(2).fill = passed ? PASS_FILL : FAIL_FILL;
  statusRow.getCell(2).font = passed ? PASS_FONT : FAIL_FONT;
  ws.addRow([]);

  const metaHdr = ws.addRow(["Statement Metadata"]);
  metaHdr.getCell(1).font = SECTION_FONT;

  const metaRows = [
    ["Bank", meta.bank_name],
    ["Source PDF", meta.source_file],
    ["Account Holder", meta.account_holder],
    ["Account Number", meta.account_number],
    ["IFSC", meta.ifsc],
    ["Currency", meta.currency],
    ["Period From", isoToExcelDate(meta.period_from)],
    ["Period To", isoToExcelDate(meta.period_to)],
    ["Native Order", meta.order],
    ["PDF Pages", meta.total_pages],
    ["Parser Engine", "client-side deterministic (PDF.js)"],
  ];
  for (const [k, v] of metaRows) {
    const r = ws.addRow([k, v]);
    r.getCell(1).font = BOLD_FONT;
    if (v instanceof Date) r.getCell(2).numFmt = DATE_FMT;
  }

  ws.addRow([]);

  if (rec) {
    const finHdr = ws.addRow(["Computed Financial Summary"]);
    finHdr.getCell(1).font = SECTION_FONT;
    const finRows = [
      ["Total Transactions", rec.transaction_count, null],
      ["Debit Transactions", rec.debit_count, null],
      ["Credit Transactions", rec.credit_count, null],
      ["Opening Balance", paiseToNum(rec.opening_balance_paise), CURRENCY_FMT],
      ["Total Debits", paiseToNum(rec.total_debits_paise), CURRENCY_FMT],
      ["Total Credits", paiseToNum(rec.total_credits_paise), CURRENCY_FMT],
      ["Closing Balance", paiseToNum(rec.closing_balance_paise), CURRENCY_FMT],
      ["Row-by-Row Balance Checks", `${rec.row_checks_passed} / ${rec.row_checks_total}`, null],
    ];
    for (const [k, v, fmt] of finRows) {
      const r = ws.addRow([k, v]);
      r.getCell(1).font = BOLD_FONT;
      if (fmt && v !== null) r.getCell(2).numFmt = fmt;
    }

    if (rec.summary_checks.length > 0) {
      ws.addRow([]);
      const chkHdr = ws.addRow(["Cross-Check", "Result", "Details"]);
      styleHeaderRow(chkHdr);
      for (const chk of rec.summary_checks) {
        const r = ws.addRow([chk.label, chk.passed ? "PASS" : "FAIL", chk.detail]);
        r.getCell(2).fill = chk.passed ? PASS_FILL : FAIL_FILL;
        r.getCell(2).font = chk.passed ? PASS_FONT : FAIL_FONT;
      }
    }

    if (rec.issues.length > 0) {
      ws.addRow([]);
      const issHdr = ws.addRow(["Discrepancy Log"]);
      issHdr.getCell(1).font = SECTION_FONT;
      styleHeaderRow(ws.addRow(["Severity", "Code", "Page", "Row", "Message"]));
      for (const iss of rec.issues) {
        ws.addRow([iss.severity, iss.code, iss.page_number, iss.row_index, iss.message]);
      }
    }
  }

  ws.getColumn(1).width = 34;
  ws.getColumn(2).width = 40;
  ws.getColumn(3).width = 55;
  ws.getColumn(4).width = 12;
  ws.getColumn(5).width = 70;
}

function writeMultiOverviewSheet(wb, statements) {
  const ws = wb.addWorksheet("Audit Overview", { views: [{ state: "frozen", ySplit: 1 }] });
  const headers = [
    "Bank",
    "Account Number",
    "Source File",
    "Period From",
    "Period To",
    "Txns",
    "Opening Balance",
    "Total Debits",
    "Total Credits",
    "Closing Balance",
    "Balance Checks",
    "Status",
  ];
  const widths = [20, 20, 32, 13, 13, 9, 17, 17, 17, 17, 15, 10];
  ws.columns = headers.map((h, i) => ({ header: h, width: widths[i] }));
  styleHeaderRow(ws.getRow(1));

  statements.forEach((stmt, idx) => {
    const meta = stmt.metadata;
    const rec = stmt.reconciliation;
    const ok = Boolean(rec && rec.passed);
    const row = ws.addRow([
      meta.bank_name,
      meta.account_number,
      meta.source_file,
      isoToExcelDate(meta.period_from),
      isoToExcelDate(meta.period_to),
      rec ? rec.transaction_count : stmt.transactions.length,
      rec ? paiseToNum(rec.opening_balance_paise) : null,
      rec ? paiseToNum(rec.total_debits_paise) : 0,
      rec ? paiseToNum(rec.total_credits_paise) : 0,
      rec ? paiseToNum(rec.closing_balance_paise) : null,
      rec ? `${rec.row_checks_passed}/${rec.row_checks_total}` : "N/A",
      ok ? "PASS" : "FAIL",
    ]);
    styleDataRow(row, {
      dateCols: [4, 5],
      currencyCols: [7, 8, 9, 10],
      wrapCols: [],
      zebra: (idx + 1) % 2 === 0,
    });
    const statusCell = row.getCell(12);
    statusCell.fill = ok ? PASS_FILL : FAIL_FILL;
    statusCell.font = ok ? PASS_FONT : FAIL_FONT;
    statusCell.alignment = { horizontal: "center" };
  });
}

function writeCombinedTransactionsSheet(wb, statements, chronological) {
  const ws = wb.addWorksheet("All Transactions", { views: [{ state: "frozen", ySplit: 1 }] });
  const headers = [
    "Bank",
    "Account Number",
    "Txn Date",
    "Value Date",
    "Time",
    "Narration / Particulars",
    "Ref / Cheque No",
    "Mode / Branch",
    "Debit",
    "Credit",
    "Balance",
    "Source File",
    "PDF Page",
  ];
  const widths = [18, 18, 13, 13, 10, 54, 22, 18, 15, 15, 17, 28, 10];
  ws.columns = headers.map((h, i) => ({ header: h, width: widths[i] }));
  styleHeaderRow(ws.getRow(1));

  let count = 0;
  for (const stmt of statements) {
    const txns = orderedTransactions(stmt, chronological);
    for (const t of txns) {
      count++;
      const row = ws.addRow([
        stmt.metadata.bank_name,
        stmt.metadata.account_number,
        isoToExcelDate(t.txn_date),
        isoToExcelDate(t.value_date),
        t.txn_time || "",
        t.narration,
        t.ref_no || "",
        t.mode_or_branch || "",
        t.debit_paise > 0 ? paiseToNum(t.debit_paise) : null,
        t.credit_paise > 0 ? paiseToNum(t.credit_paise) : null,
        t.balance_paise !== null ? paiseToNum(t.balance_paise) : null,
        stmt.metadata.source_file,
        t.page_number,
      ]);
      styleDataRow(row, {
        dateCols: [3, 4],
        currencyCols: [9, 10, 11],
        wrapCols: [6],
        zebra: count % 2 === 0,
      });
    }
  }

  ws.autoFilter = {
    from: { row: 1, column: 1 },
    to: { row: Math.max(2, count + 1), column: headers.length },
  };
}

/**
 * Generate an `.xlsx` ArrayBuffer for one or multiple ParsedStatements using ExcelJS.
 * @param {object | object[]} statements
 * @param {object} ExcelJS - ExcelJS module (window.ExcelJS in browser or imported in Node)
 * @param {{ chronological?: boolean }} options
 * @returns {Promise<ArrayBuffer>}
 */
export async function buildExcelBuffer(statements, ExcelJS, { chronological = true } = {}) {
  const list = Array.isArray(statements) ? statements : [statements];
  if (list.length === 0) throw new Error("At least one statement is required.");

  const wb = new ExcelJS.Workbook();
  wb.creator = "Statement Ledger (pdf_to_excel)";
  wb.created = new Date();

  if (list.length === 1) {
    writeTransactionsSheet(wb, "Transactions", list[0], chronological);
    writeSummarySheet(wb, "Summary & Audit", list[0]);
  } else {
    writeMultiOverviewSheet(wb, list);
    writeCombinedTransactionsSheet(wb, list, chronological);
    const used = new Set(["Audit Overview", "All Transactions"]);
    list.forEach((stmt, idx) => {
      const suffix4 = (stmt.metadata.account_number || "").slice(-4) || String(idx + 1);
      const base = safeSheetName(`${stmt.metadata.bank_code.toUpperCase()}_${suffix4}`);
      let name = base;
      let n = 2;
      while (used.has(name)) {
        name = safeSheetName(`${base.slice(0, 28)}_${n++}`);
      }
      used.add(name);
      writeTransactionsSheet(wb, name, stmt, chronological);
    });
  }

  return wb.xlsx.writeBuffer();
}
