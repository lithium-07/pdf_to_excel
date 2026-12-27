/**
 * Canara Bank client-side PDF.js parser (stream-ordered).
 */

import {
  cleanNarration,
  cleanRef,
  extractTime,
  parseDateISO,
  parsePaise,
} from "../utils.js";

const TXN_DT_RE = /^\d{2}-\d{2}-\d{4}(?:\s+\d{2}:\d{2}:\d{2})?$/;

export const CANARA_BANK_NAME = "Canara Bank";

export function parseCanara(pdf) {
  const p0Text = pdf.pages[0]?.fullText || "";

  const extractAfter = (labelRe) => {
    const m = p0Text.match(labelRe);
    return m ? m[1].trim() : "";
  };

  const holder = extractAfter(/Account\s+Holders\s+Name\s*\n\s*([^\n]+)/i);
  const accNo = extractAfter(/Account\s+Number\s*\n\s*(\d+)/i);
  const ifsc = extractAfter(/IFSC\s+Code\s*\n\s*([A-Z0-9]+)/i);
  const currency = extractAfter(/Account\s+Currency\s*\n\s*([A-Z]+)/i) || "INR";
  const openStr = extractAfter(/Opening\s+Balance\s*\n\s*([^\n]+)/i);
  const closeStr = extractAfter(/Closing\s+Balance\s*\n\s*([^\n]+)/i);
  const searched = extractAfter(/Searched\s+By\s*\n\s*([^\n]+)/i);
  const pm = searched.match(/From\s+(.+?)\s+To\s+(.+)/i);

  const metadata = {
    bank_code: "canara",
    bank_name: CANARA_BANK_NAME,
    source_file: pdf.fileName,
    account_number: accNo,
    account_holder: holder,
    ifsc,
    currency,
    period_from: pm ? parseDateISO(pm[1]) : null,
    period_to: pm ? parseDateISO(pm[2]) : null,
    order: "chronological",
    total_pages: pdf.totalPages,
  };

  const summary = {
    opening_balance_paise: parsePaise(openStr),
    closing_balance_paise: parsePaise(closeStr),
  };

  const transactions = [];
  let rowCounter = 0;

  for (const page of pdf.pages) {
    const items = page.items;
    let startIdx = -1;
    for (let i = 0; i < items.length; i++) {
      if (items[i].str === "Balance" && items[i].x0 > 600) {
        startIdx = i + 1;
        break;
      }
    }
    if (startIdx < 0) continue;

    let current = null;

    const flush = () => {
      if (!current) return;
      rowCounter++;
      const branch = cleanRef(current.branch);
      transactions.push({
        txn_date: current.txn_date,
        value_date: current.value_date,
        txn_time: current.txn_time,
        narration: cleanNarration(current.description),
        ref_no: cleanRef(current.cheque),
        mode_or_branch: branch ? `Branch ${branch}` : "",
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

      if (/^Page\s+\d+\s+of\s+\d+/i.test(str) || str.startsWith("Disclaimer:") || str.includes("END OF STATEMENT")) {
        flush();
        break;
      }

      if (x0 < 95 && TXN_DT_RE.test(str)) {
        flush();
        const dt = parseDateISO(str);
        if (dt) {
          current = {
            txn_date: dt,
            txn_time: extractTime(str),
            value_date: null,
            cheque: [],
            description: [],
            branch: [],
            debit_paise: 0,
            credit_paise: 0,
            balance_paise: null,
          };
        }
        continue;
      }

      if (!current) continue;

      if (x0 >= 95 && x0 < 160) {
        const vd = parseDateISO(str);
        if (vd) current.value_date = vd;
      } else if (x0 >= 160 && x0 < 250) {
        current.cheque.push(str);
      } else if (x0 >= 250 && x0 < 408) {
        current.description.push(str);
      } else if (x0 >= 408 && x0 < 470) {
        current.branch.push(str);
      } else if (x0 >= 470 && x1 <= 552) {
        const amt = parsePaise(str);
        if (amt !== null) current.debit_paise = amt;
      } else if (x0 >= 550 && x1 <= 626) {
        const amt = parsePaise(str);
        if (amt !== null) current.credit_paise = amt;
      } else if (x0 >= 626) {
        const bal = parsePaise(str);
        if (bal !== null) current.balance_paise = bal;
      }
    }

    flush();
  }

  return { metadata, transactions, summary, page_totals: [] };
}
