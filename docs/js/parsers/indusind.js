/**
 * IndusInd Bank client-side PDF.js parser (stream-ordered).
 */

import {
  cleanNarration,
  cleanRef,
  extractTime,
  parseDateISO,
  parsePaise,
} from "../utils.js";

const VAL_DATE_RE = /^\d{2}\s+[A-Za-z]{3}\s+\d{4}$/;

export const INDUSIND_BANK_NAME = "IndusInd Bank";

export function parseIndusInd(pdf) {
  const p0Text = pdf.pages[0]?.fullText || "";
  const accM = p0Text.match(/Account\s+No\s*:\s*(\d+)/i);
  const holderM = p0Text.match(/\(Account Name\)\s*\n\s*([\s\S]+?)\s*\n\s*Account No/i);
  const fromM = p0Text.match(/From\s+Date\s*\n\s*([^\n]+)/i);
  const toM = p0Text.match(/To\s+Date\s*\n\s*([^\n]+)/i);

  const metadata = {
    bank_code: "indusind",
    bank_name: INDUSIND_BANK_NAME,
    source_file: pdf.fileName,
    account_number: accM ? accM[1] : "",
    account_holder: holderM ? cleanNarration(holderM[1]) : "",
    ifsc: "",
    currency: "INR",
    period_from: fromM ? parseDateISO(fromM[1]) : null,
    period_to: toM ? parseDateISO(toM[1]) : null,
    order: "chronological",
    total_pages: pdf.totalPages,
  };

  const transactions = [];
  let rowCounter = 0;

  for (const page of pdf.pages) {
    const items = page.items;
    if (items.length === 0) continue;

    // Locate end of table header ("Available" / "Balance")
    let startIdx = -1;
    for (let i = 0; i < items.length; i++) {
      if (items[i].str === "Balance" && items[i].x0 > 700) {
        startIdx = i + 1;
        break;
      }
    }
    if (startIdx < 0) continue;

    let pendingRef = [];
    let current = null;

    const flush = () => {
      if (!current || !current.txn_date) return;
      rowCounter++;
      transactions.push({
        txn_date: current.txn_date,
        value_date: current.value_date,
        txn_time: current.txn_time,
        narration: cleanNarration(current.narration),
        ref_no: cleanRef(current.bank_ref),
        mode_or_branch: cleanNarration(current.type),
        debit_paise: current.debit_paise,
        credit_paise: current.credit_paise,
        balance_paise: current.balance_paise,
        page_number: page.pageNumber,
        row_index: rowCounter,
      });
      current = null;
    };

    for (let i = startIdx; i < items.length; i++) {
      const { x0, x1, str } = items[i];

      // Column 0: Bank Reference (comes before Value Date, may wrap across 2 lines)
      if (x0 < 120) {
        if (current && current.balance_paise !== null) {
          flush();
        }
        pendingRef.push(str);
        continue;
      }

      // Column 1: Value Date ("01 Aug 2026") starts a new transaction row
      if (x0 >= 120 && x0 < 195 && VAL_DATE_RE.test(str)) {
        if (current) flush();
        const vd = parseDateISO(str);
        current = {
          bank_ref: pendingRef,
          value_date: vd,
          txn_date: vd,
          txn_time: "",
          type: [],
          narration: [],
          debit_paise: 0,
          credit_paise: 0,
          balance_paise: null,
        };
        pendingRef = [];
        continue;
      }

      if (!current) continue;

      if (x0 >= 195 && x0 < 296) {
        const td = parseDateISO(str);
        if (td) current.txn_date = td;
        const tm = extractTime(str);
        if (tm) current.txn_time = tm;
      } else if (x0 >= 296 && x0 < 346) {
        current.type.push(str);
      } else if (x0 >= 346 && x0 < 638) {
        current.narration.push(str);
      } else if (x0 >= 638 && x1 <= 696) {
        const amt = parsePaise(str);
        if (amt !== null) current.debit_paise = amt;
      } else if (x0 >= 696 && x1 <= 752) {
        const amt = parsePaise(str);
        if (amt !== null) current.credit_paise = amt;
      } else if (x0 >= 752) {
        const bal = parsePaise(str);
        if (bal !== null) current.balance_paise = bal;
      }
    }

    flush();
  }

  return { metadata, transactions, summary: {}, page_totals: [] };
}
