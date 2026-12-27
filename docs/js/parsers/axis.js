/**
 * Axis Bank client-side PDF.js parser (stream-ordered).
 */

import {
  cleanNarration,
  cleanRef,
  parseDateISO,
  parsePaise,
  parsePaiseOrZero,
} from "../utils.js";

const DATE_RE = /^\d{2}-\d{2}-\d{4}$/;

export const AXIS_BANK_NAME = "Axis Bank";

export function parseAxis(pdf) {
  const p0Text = pdf.pages[0]?.fullText || "";
  const lines0 = p0Text.split("\n").map((s) => s.trim()).filter(Boolean);
  const holder = lines0[0] || "";
  const accM = p0Text.match(/Account\s+No\s*:\s*(\d+)/i);
  const ifscM = p0Text.match(/IFSC\s+Code\s*:\s*([A-Z0-9]+)/i);
  const periodM = p0Text.match(/From\s*:\s*([\d/-]+)\s+To\s*:\s*([\d/-]+)/i);

  const metadata = {
    bank_code: "axis",
    bank_name: AXIS_BANK_NAME,
    source_file: pdf.fileName,
    account_number: accM ? accM[1] : "",
    account_holder: holder,
    ifsc: ifscM ? ifscM[1] : "",
    currency: "INR",
    period_from: periodM ? parseDateISO(periodM[1]) : null,
    period_to: periodM ? parseDateISO(periodM[2]) : null,
    order: "chronological",
    total_pages: pdf.totalPages,
  };

  const summary = {};
  const transactions = [];
  let rowCounter = 0;

  for (const page of pdf.pages) {
    const items = page.items;
    let startIdx = -1;
    for (let i = 0; i < items.length; i++) {
      if (items[i].str === "Branch Name") {
        startIdx = i + 1;
        break;
      }
    }
    if (startIdx < 0) continue;

    let current = null;
    let markerMode = null; // "OPENING" | "TOTAL" | "CLOSING"

    const flush = () => {
      if (!current) return;
      rowCounter++;
      const drcr = current.drcr;
      const amt = current.amount_paise ?? 0;
      transactions.push({
        txn_date: current.txn_date,
        value_date: current.value_date,
        txn_time: "",
        narration: cleanNarration(current.particulars),
        ref_no: cleanRef(current.chq_no),
        mode_or_branch: cleanNarration(current.branch),
        debit_paise: drcr === "DR" ? amt : 0,
        credit_paise: drcr === "CR" ? amt : 0,
        balance_paise: current.balance_paise,
        page_number: page.pageNumber,
        row_index: rowCounter,
      });
      current = null;
    };

    for (let i = startIdx; i < items.length; i++) {
      const { x0, x1, str } = items[i];
      const upper = str.toUpperCase();

      if (upper.startsWith("UNLESS THE CONSTITUENT") || upper.startsWith("WITH EFFECT FROM")) {
        flush();
        break;
      }

      if (upper.includes("OPENING BALANCE")) {
        flush();
        markerMode = "OPENING";
        continue;
      }
      if (upper.includes("TRANSACTION TOTAL")) {
        flush();
        markerMode = "TOTAL";
        continue;
      }
      if (upper.includes("CLOSING BALANCE")) {
        flush();
        markerMode = "CLOSING";
        continue;
      }

      if (markerMode === "OPENING") {
        const bal = parsePaise(str);
        if (bal !== null) {
          summary.opening_balance_paise = bal;
          markerMode = null;
          continue;
        }
      } else if (markerMode === "TOTAL") {
        const m = str.match(/([\d,]+\.\d{2})\s*\/\s*([\d,]+\.\d{2})/);
        if (m) {
          summary.total_debits_paise = parsePaise(m[1]);
          summary.total_credits_paise = parsePaise(m[2]);
          markerMode = null;
          continue;
        }
      } else if (markerMode === "CLOSING") {
        const bal = parsePaise(str);
        if (bal !== null) {
          summary.closing_balance_paise = bal;
          markerMode = null;
          continue;
        }
      }

      // Column classification by X coordinates on 595pt page
      if (x0 < 78 && DATE_RE.test(str)) {
        markerMode = null;
        flush();
        const dt = parseDateISO(str);
        if (dt) {
          current = {
            txn_date: dt,
            value_date: null,
            particulars: [],
            chq_no: [],
            amount_paise: 0,
            drcr: "",
            balance_paise: null,
            branch: [],
          };
        }
        continue;
      }

      if (!current) continue;

      if (x0 >= 78 && x0 < 118 && DATE_RE.test(str)) {
        current.value_date = parseDateISO(str);
      } else if (x0 >= 118 && x0 < 296) {
        current.particulars.push(str);
      } else if (x0 >= 296 && x0 < 342) {
        current.chq_no.push(str);
      } else if (x0 >= 342 && x1 <= 406) {
        const amt = parsePaise(str);
        if (amt !== null) current.amount_paise = amt;
      } else if (x0 >= 406 && x0 < 434 && (upper === "DR" || upper === "CR")) {
        current.drcr = upper;
      } else if (x0 >= 434 && x1 <= 478) {
        const bal = parsePaise(str);
        if (bal !== null) current.balance_paise = bal;
      } else if (x0 >= 478) {
        current.branch.push(str);
      }
    }

    flush();
  }

  return { metadata, transactions, summary, page_totals: [] };
}
