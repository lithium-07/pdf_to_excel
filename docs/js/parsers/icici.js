/**
 * ICICI Bank client-side PDF.js parser (stream-ordered + per-page Total verification).
 */

import {
  cleanNarration,
  parseDateISO,
  parsePaise,
} from "../utils.js";

const DATE_LINE_RE = /^(\d{2}-\d{2}-\d{4})(?:\s+(.+))?$/;

const DEFAULT_BANDS = {
  date: [0, 72],
  mode: [72, 136],
  particulars: [136, 355],
  deposits: [355, 422],
  withdrawals: [422, 502],
  balance: [502, 620],
};

export const ICICI_BANK_NAME = "ICICI Bank";

function findHeaderEnd(items) {
  for (let i = 0; i < items.length; i++) {
    if (items[i].str === "DATE") {
      const y0 = items[i].y0;
      for (let j = i + 1; j < Math.min(i + 10, items.length); j++) {
        if (items[j].str === "BALANCE" && Math.abs(items[j].y0 - y0) <= 5) {
          return j + 1;
        }
      }
    }
  }
  return -1;
}

function calibrateBands(items, headerEnd) {
  const hdr = items.slice(Math.max(0, headerEnd - 8), headerEnd);
  const pos = new Map();
  for (const it of hdr) pos.set(it.str, it);
  const required = ["DATE", "MODE", "PARTICULARS", "DEPOSITS", "WITHDRAWALS", "BALANCE"];
  if (!required.every((k) => pos.has(k))) return null;

  return {
    date: [0, pos.get("MODE").x0 - 4],
    mode: [pos.get("MODE").x0 - 4, pos.get("PARTICULARS").x0 - 4],
    particulars: [pos.get("PARTICULARS").x0 - 4, pos.get("DEPOSITS").x0 - 18],
    deposits: [pos.get("DEPOSITS").x0 - 18, pos.get("WITHDRAWALS").x0 - 10],
    withdrawals: [pos.get("WITHDRAWALS").x0 - 10, pos.get("BALANCE").x0 - 26],
    balance: [pos.get("BALANCE").x0 - 26, 640],
  };
}

function classifyX(x0, x1, bands) {
  if (x0 < bands.date[1]) return "date";
  if (x0 < bands.mode[1]) return "mode";
  if (x0 < bands.particulars[1]) return "particulars";
  if (x1 <= bands.deposits[1]) return "deposits";
  if (x1 <= bands.withdrawals[1]) return "withdrawals";
  return "balance";
}

export function parseICICI(pdf) {
  const sampleText = pdf.pages.slice(0, 4).map((p) => p.fullText).join("\n");
  const p0Text = pdf.pages[0]?.fullText || "";

  const holderM = sampleText.match(/ACCOUNT\s+HOLDERS\s*:\s*([^\n]+)/i);
  const accM = sampleText.match(/Current\s+Account\s+([X\d]+)|Current\s+A\/c\s+([X\d]+)/i);
  const periodM = sampleText.match(
    /for\s+the\s+period\s+([A-Za-z]+\s+\d{1,2},\s+\d{4})\s*-\s*([A-Za-z]+\s+\d{1,2},\s+\d{4})/i
  );

  let ifsc = "";
  for (let i = Math.max(0, pdf.pages.length - 2); i < pdf.pages.length; i++) {
    const m = pdf.pages[i].fullText.match(/\b(ICIC0[A-Z0-9]{6})\b/);
    if (m) {
      ifsc = m[1];
      break;
    }
  }

  const metadata = {
    bank_code: "icici",
    bank_name: ICICI_BANK_NAME,
    source_file: pdf.fileName,
    account_number: accM ? accM[1] || accM[2] || "" : "",
    account_holder: holderM ? holderM[1].trim() : "",
    ifsc,
    currency: "INR",
    period_from: periodM ? parseDateISO(periodM[1]) : null,
    period_to: periodM ? parseDateISO(periodM[2]) : null,
    order: "chronological",
    total_pages: pdf.totalPages,
  };

  const summary = {};
  const closeM = p0Text.match(/Current\s+Account\s+Balance\s*\n\s*([-\d,]+\.\d{2})/i);
  if (closeM) summary.closing_balance_paise = parsePaise(closeM[1]);

  const transactions = [];
  const pageTotals = [];
  let rowCounter = 0;

  for (const page of pdf.pages) {
    const items = page.items;
    const headerEnd = findHeaderEnd(items);
    if (headerEnd < 0) continue;

    const bands = calibrateBands(items, headerEnd) || DEFAULT_BANDS;

    let current = null;
    let inTotal = false;
    let totalDep = null;
    let totalWd = null;
    let totalBal = null;

    const flush = () => {
      if (!current) return;
      const narr = cleanNarration(current.particulars);
      if (narr.toUpperCase() === "B/F") {
        if (summary.opening_balance_paise === undefined && current.balance_paise !== null) {
          summary.opening_balance_paise = current.balance_paise;
        }
        current = null;
        return;
      }

      rowCounter++;
      transactions.push({
        txn_date: current.date,
        value_date: null,
        txn_time: "",
        narration: narr,
        ref_no: "",
        mode_or_branch: cleanNarration(current.mode),
        debit_paise: current.withdrawal_paise ?? 0,
        credit_paise: current.deposit_paise ?? 0,
        balance_paise: current.balance_paise,
        page_number: page.pageNumber,
        row_index: rowCounter,
      });
      current = null;
    };

    for (let i = headerEnd; i < items.length; i++) {
      const { x0, x1, str } = items[i];

      if (str.startsWith("Page ") && str.includes(" of ")) break;
      if (str.startsWith("Account Related Other Information")) break;

      if (str.startsWith("Total:")) {
        flush();
        inTotal = true;
        continue;
      }

      const col = classifyX(x0, x1, bands);

      if (inTotal) {
        const amt = parsePaise(str);
        if (amt !== null) {
          if (col === "deposits") totalDep = amt;
          else if (col === "withdrawals") totalWd = amt;
          else if (col === "balance") totalBal = amt;
        }
        continue;
      }

      if (col === "date") {
        const dm = str.match(DATE_LINE_RE);
        if (dm) {
          flush();
          const dt = parseDateISO(dm[1]);
          if (dt) {
            const inlineMode = dm[2] ? dm[2].trim() : "";
            current = {
              date: dt,
              mode: inlineMode ? [inlineMode] : [],
              particulars: [],
              deposit_paise: null,
              withdrawal_paise: null,
              balance_paise: null,
            };
          }
          continue;
        }
      }

      if (!current) continue;

      if (col === "mode") current.mode.push(str);
      else if (col === "particulars") current.particulars.push(str);
      else if (col === "deposits") {
        const amt = parsePaise(str);
        if (amt !== null) current.deposit_paise = amt;
      } else if (col === "withdrawals") {
        const amt = parsePaise(str);
        if (amt !== null) current.withdrawal_paise = amt;
      } else if (col === "balance") {
        const amt = parsePaise(str);
        if (amt !== null) current.balance_paise = amt;
      }
    }

    flush();

    if (inTotal && (totalDep !== null || totalWd !== null)) {
      pageTotals.push({
        page_number: page.pageNumber,
        expected_credits_paise: totalDep ?? 0,
        expected_debits_paise: totalWd ?? 0,
        expected_closing_balance_paise: totalBal,
      });
    }
  }

  return { metadata, transactions, summary, page_totals: pageTotals };
}
