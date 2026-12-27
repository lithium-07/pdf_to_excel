/**
 * HDFC Bank client-side PDF.js parser (visual Y-line + calibrated X-bands + summary verification).
 */

import {
  cleanNarration,
  cleanRef,
  groupItemsByY,
  parseDateISO,
  parsePaise,
  parsePaiseOrZero,
} from "../utils.js";

const DATE_RE = /^\d{2}\/\d{2}\/\d{2,4}$/;

const DEFAULT_BANDS = {
  date: [20, 66],
  narration: [66, 275],
  ref_no: [275, 358],
  value_dt: [358, 396],
  withdrawal: [396, 476],
  deposit: [476, 558],
  balance: [558, 660],
};

export const HDFC_BANK_NAME = "HDFC Bank";

function textInRange(items, [minX, maxX]) {
  return items
    .filter((it) => {
      const cx = (it.x0 + it.x1) / 2;
      return cx >= minX && cx < maxX;
    })
    .map((it) => it.str)
    .join(" ")
    .trim();
}

function calibrateBands(lineItems) {
  const findX = (pred) => lineItems.find(pred)?.x0;
  const xDate = findX((w) => w.str === "Date");
  const xRef = findX((w) => w.str.includes("Ref") || w.str.includes("Chq"));
  const xVal = findX((w) => w.str.startsWith("Value"));
  const xWd = findX((w) => w.str.startsWith("Withdrawal"));
  const xDep = findX((w) => w.str.startsWith("Deposit"));
  const xBal = findX((w) => w.str.startsWith("Closing"));

  if ([xDate, xRef, xVal, xWd, xDep, xBal].some((v) => v === undefined)) {
    return null;
  }

  return {
    date: [xDate - 20, xDate + 26],
    narration: [xDate + 26, xRef - 8],
    ref_no: [xRef - 8, xVal - 4],
    value_dt: [xVal - 4, xWd - 8],
    withdrawal: [xWd - 8, xDep - 12],
    deposit: [xDep - 12, xBal - 8],
    balance: [xBal - 8, 680],
  };
}

export function parseHDFC(pdf) {
  const p0Text = pdf.pages[0]?.fullText || "";
  const lastText = pdf.pages[pdf.pages.length - 1]?.fullText || "";

  const accM = p0Text.match(/Account\s+No\s*\n?\s*:?\s*(\d+)/i);
  const ifscM = p0Text.match(/IFSC\s*:\s*([A-Z0-9]+)/i);
  const periodM = p0Text.match(/Statement\s+From\s*:\s*([\d/]+)\s*\n?\s*To\s*:\s*([\d/]+)/i);
  const holderM = p0Text.match(/M\/S\.\s*\n\s*([^\n]+)/i);

  const metadata = {
    bank_code: "hdfc",
    bank_name: HDFC_BANK_NAME,
    source_file: pdf.fileName,
    account_number: accM ? accM[1] : "",
    account_holder: holderM ? holderM[1].trim() : "",
    ifsc: ifscM ? ifscM[1] : "",
    currency: "INR",
    period_from: periodM ? parseDateISO(periodM[1]) : null,
    period_to: periodM ? parseDateISO(periodM[2]) : null,
    order: "chronological",
    total_pages: pdf.totalPages,
  };

  const summary = {};
  const sumM = lastText.match(
    /STATEMENT\s+SUMMARY\s*:-\s*\n[\s\S]*?Closing\s+Bal\s*\n\s*([-\d,]+\.\d{2})\s*\n\s*(\d+)\s*\n\s*(\d+)\s*\n\s*([-\d,]+\.\d{2})\s*\n\s*([-\d,]+\.\d{2})\s*\n\s*([-\d,]+\.\d{2})/i
  );
  if (sumM) {
    summary.opening_balance_paise = parsePaise(sumM[1]);
    summary.debit_count = Number.parseInt(sumM[2], 10);
    summary.credit_count = Number.parseInt(sumM[3], 10);
    summary.total_debits_paise = parsePaise(sumM[4]);
    summary.total_credits_paise = parsePaise(sumM[5]);
    summary.closing_balance_paise = parsePaise(sumM[6]);
  }

  let bands = { ...DEFAULT_BANDS };
  const transactions = [];
  let rowCounter = 0;

  for (const page of pdf.pages) {
    const visualLines = groupItemsByY(page.items, 2.5);

    let startY = null;
    let bottomY = null;
    let stmtFromY = null;

    for (const { y, items } of visualLines) {
      const lineText = items.map((it) => it.str).join(" ");
      if (
        lineText.includes("Date") &&
        lineText.includes("Narration") &&
        lineText.includes("Closing") &&
        lineText.includes("Balance")
      ) {
        startY = y + 4;
        const cal = calibrateBands(items);
        if (cal) bands = cal;
      } else if (lineText.startsWith("Statement From")) {
        stmtFromY = y;
      } else if (
        y > 200 &&
        (lineText.startsWith("STATEMENT SUMMARY") ||
          lineText.startsWith("Generated On:") ||
          lineText.startsWith("*Closing balance") ||
          lineText.startsWith("HDFC BANK LIMITED"))
      ) {
        if (bottomY === null || y < bottomY) bottomY = y;
      }
    }

    if (startY === null && stmtFromY !== null) {
      startY = stmtFromY + 6;
    }
    if (startY === null) continue;

    for (const { y, items } of visualLines) {
      if (y <= startY) continue;
      if (bottomY !== null && y >= bottomY - 2) break;

      const dateStr = textInRange(items, bands.date);
      const narrPart = textInRange(items, bands.narration);

      if (DATE_RE.test(dateStr)) {
        const dt = parseDateISO(dateStr);
        if (!dt) continue;
        rowCounter++;
        transactions.push({
          txn_date: dt,
          value_date: parseDateISO(textInRange(items, bands.value_dt)),
          txn_time: "",
          narration: narrPart,
          ref_no: cleanRef(textInRange(items, bands.ref_no)),
          mode_or_branch: "",
          debit_paise: parsePaiseOrZero(textInRange(items, bands.withdrawal)),
          credit_paise: parsePaiseOrZero(textInRange(items, bands.deposit)),
          balance_paise: parsePaise(textInRange(items, bands.balance)),
          page_number: page.pageNumber,
          row_index: rowCounter,
        });
      } else if (narrPart && transactions.length > 0) {
        const prev = transactions[transactions.length - 1];
        prev.narration = cleanNarration(`${prev.narration} ${narrPart}`);
      }
    }
  }

  for (const t of transactions) {
    t.narration = cleanNarration(t.narration);
  }

  return { metadata, transactions, summary, page_totals: [] };
}
